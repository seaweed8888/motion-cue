#include "motioncue.h"
#include "wireless.h"
#include "cJSON.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "driver/uart.h"
#include "driver/uart_vfs.h"
#include "driver/usb_serial_jtag.h"
#include "driver/usb_serial_jtag_vfs.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <unistd.h>

#if __has_include("config.h")
#include "config.h"
#endif
#ifndef MOTIONCUE_WIRELESS
#define MOTIONCUE_WIRELESS 0
#endif
#ifndef MOTIONCUE_DEVICE_ID
#define MOTIONCUE_DEVICE_ID "controller01"
#endif

namespace {
constexpr int batch_samples = 3;
struct Batch { motioncue::Sample samples[batch_samples]; };
QueueHandle_t batches;
char boot[33];
uint64_t sequence = 0;
motioncue::Session session;
motioncue::Segmenter segmenter;
bool usb_selected = !MOTIONCUE_WIRELESS;
#if MOTIONCUE_WIRELESS
bool wifi_available;
#endif

void send(cJSON* doc) {
    char* line = cJSON_PrintUnformatted(doc);
    if (line) {
#if MOTIONCUE_WIRELESS
        if (!usb_selected)
            motioncue::wireless_send(cJSON_GetObjectItemCaseSensitive(doc, "kind")->valuestring, line);
#endif
        if (usb_selected) puts(line);
        free(line);
    }
    cJSON_Delete(doc);
}
cJSON* envelope(const char* kind) {
    cJSON* doc = cJSON_CreateObject();
    cJSON_AddStringToObject(doc, "kind", kind);
    cJSON_AddNumberToObject(doc, "v", 1);
    cJSON_AddStringToObject(doc, "device_id", MOTIONCUE_DEVICE_ID);
    cJSON_AddStringToObject(doc, "boot_id", boot);
    return doc;
}
void status(const char* gesture = nullptr) {
    cJSON* doc = envelope(gesture ? "events" : "status");
    cJSON_AddNumberToObject(doc, "seq", ++sequence);
    cJSON_AddStringToObject(doc, "session", session.id.c_str());
    cJSON_AddStringToObject(doc, "lease", session.lease.c_str());
    cJSON_AddStringToObject(doc, "command_id", session.command_id.c_str());
    cJSON_AddBoolToObject(doc, "armed", session.mode.armed);
    cJSON_AddBoolToObject(doc, "online", true);
    cJSON_AddStringToObject(doc, "model_version", motioncue::model_ready ? "exported" : "untrained");
    cJSON_AddNumberToObject(doc, "feature_version", 1);
    if (gesture) cJSON_AddStringToObject(doc, "gesture", gesture);
    send(doc);
}
const char* token(cJSON* doc, const char* key) {
    cJSON* item = cJSON_GetObjectItemCaseSensitive(doc, key);
    return cJSON_IsString(item) && strlen(item->valuestring) > 0 &&
           strlen(item->valuestring) <= 128 ? item->valuestring : nullptr;
}
void control(char* line, bool from_usb) {
    cJSON* doc = cJSON_ParseWithOpts(line, nullptr, true);
    const char* device = token(doc, "device_id");
    const char* id = token(doc, "session");
    const char* lease = token(doc, "lease");
    cJSON* version = cJSON_GetObjectItemCaseSensitive(doc, "v");
    cJSON* command = cJSON_GetObjectItemCaseSensitive(doc, "command");
    const char* command_id = token(command, "id");
    cJSON* armed = cJSON_GetObjectItemCaseSensitive(command, "armed");
    bool valid_command = !command || cJSON_IsNull(command) ||
                         (cJSON_IsObject(command) && command_id && cJSON_IsBool(armed));
    if (device && strcmp(device, MOTIONCUE_DEVICE_ID) == 0 && id && lease &&
        cJSON_IsNumber(version) && version->valuedouble == 1 && valid_command) {
        if (from_usb && !usb_selected) {
            usb_selected = true;
#if MOTIONCUE_WIRELESS
            motioncue::wireless_stop();
#endif
            session.disconnect();
        }
        if (!session.live || session.id != id) {
            segmenter = motioncue::Segmenter{};
            xQueueReset(batches);
        }
        session.pulse(id, lease, uint32_t(esp_timer_get_time() / 1000),
                      command_id ? command_id : "", cJSON_IsTrue(armed));
        status();
    }
    cJSON_Delete(doc);
}
void poll_control() {
    bool allow_usb = usb_selected;
#if MOTIONCUE_WIRELESS
    if (!usb_selected) {
        allow_usb = motioncue::wireless_poll(session.live);
        if (motioncue::wireless_reset()) {
            session.disconnect();
            segmenter = motioncue::Segmenter{};
            xQueueReset(batches);
        }
        char line[1024];
        if (motioncue::wireless_control(line)) control(line, false);
        allow_usb &= !session.live;
    }
#endif
    static char line[1024];
    static size_t used = 0;
    static bool overflow = false;
    char ch;
    for (int n = 0; n < 1024 && read(STDIN_FILENO, &ch, 1) == 1; ++n) {
        if (ch == '\n') {
            line[used] = 0;
            if (allow_usb && !overflow && used) control(line, true);
            used = 0; overflow = false;
        } else if (ch != '\r') {
            if (used < sizeof(line) - 1) line[used++] = ch;
            else overflow = true;
        }
    }
}
void acquire(void*) {
    Batch batch;
    int count = 0;
    while (true) {
        if (motioncue::imu_read(batch.samples[count])) {
            if (++count == batch_samples) {
                // Drop rather than block sampling; original timestamps expose loss to the host.
                xQueueSend(batches, &batch, 0);
                count = 0;
            }
        }
        vTaskDelay(pdMS_TO_TICKS(1));
    }
}
}

extern "C" void app_main() {
#if CONFIG_ESP_CONSOLE_UART
    ESP_ERROR_CHECK(uart_driver_install(static_cast<uart_port_t>(CONFIG_ESP_CONSOLE_UART_NUM),
                                       2048, 0, 0, nullptr, 0));
    uart_vfs_dev_use_driver(CONFIG_ESP_CONSOLE_UART_NUM);
#elif CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
    usb_serial_jtag_driver_config_t usb = USB_SERIAL_JTAG_DRIVER_CONFIG_DEFAULT();
    usb.rx_buffer_size = 2048;
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb));
    usb_serial_jtag_vfs_use_driver();
#else
#error "Select UART or USB Serial/JTAG as the primary console"
#endif
    setvbuf(stdout, nullptr, _IONBF, 0);
    fcntl(STDIN_FILENO, F_SETFL, O_NONBLOCK);
    snprintf(boot, sizeof(boot), "%08lx%08lx%08lx%08lx",
             (unsigned long)esp_random(), (unsigned long)esp_random(),
             (unsigned long)esp_random(), (unsigned long)esp_random());
    puts("Motion Cue ESP32-S3: disarmed; MPU6050 SDA=5 SCL=6");
    if (!motioncue::imu_begin()) {
        puts("IMU initialization/calibration failed. Check wiring and hold still, then press RESET.");
        return;
    }
    batches = xQueueCreate(4, sizeof(Batch));
    if (!batches || xTaskCreate(acquire, "imu", 4096, nullptr, 6, nullptr) != pdPASS) {
        puts("Unable to start acquisition");
        return;
    }
#if MOTIONCUE_WIRELESS
    wifi_available = motioncue::wireless_start(MOTIONCUE_DEVICE_ID);
    if (!wifi_available) {
        puts("Wireless initialization failed; waiting for USB.");
        usb_selected = true;
    }
#endif
    while (true) {
        bool was_live = session.live;
        session.tick(uint32_t(esp_timer_get_time() / 1000));
        if (was_live && !session.live) {
            xQueueReset(batches);
#if MOTIONCUE_WIRELESS
            if (usb_selected && wifi_available) {
                usb_selected = false;
                motioncue::wireless_resume();
            }
#endif
        }
        if (!session.live) segmenter = motioncue::Segmenter{};
        poll_control();
        Batch batch;
        if (xQueueReceive(batches, &batch, pdMS_TO_TICKS(10)) != pdTRUE) continue;
        cJSON* doc = envelope("telemetry");
        cJSON_AddNumberToObject(doc, "sample_rate_hz", 100);
        cJSON* units = cJSON_AddObjectToObject(doc, "units");
        cJSON_AddStringToObject(units, "acceleration", "m/s2");
        cJSON_AddStringToObject(units, "gyroscope", "rad/s");
        cJSON_AddStringToObject(units, "time", "s");
        cJSON* rows = cJSON_AddArrayToObject(doc, "samples");
        for (const auto& sample : batch.samples) {
            cJSON* row = cJSON_CreateArray();
            cJSON_AddItemToArray(row, cJSON_CreateNumber(sample.t));
            for (float value : sample.axis) cJSON_AddItemToArray(row, cJSON_CreateNumber(value));
            cJSON_AddItemToArray(rows, row);
            // Device gestures stay disabled until a real model is exported.
            if (motioncue::model_ready) {
                int label = motioncue::process_sample(segmenter, session, sample);
                const char* labels[] = {"other", "swipe_left", "swipe_right", "twist", "67"};
                if (label >= 0 && label <= 4) status(labels[label]);
            }
        }
        send(doc);
    }
}
