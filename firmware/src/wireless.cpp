// AI-assisted implementation; ESP-IDF Wi-Fi station and ESP-MQTT APIs.
#include "wireless.h"
#if __has_include("config.h")
#include "config.h"
#endif
#if MOTIONCUE_WIRELESS
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "mqtt_client.h"
#include "nvs_flash.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include <atomic>
#include <cstring>
#include <string>

#ifndef MOTIONCUE_MQTT_USERNAME
#define MOTIONCUE_MQTT_USERNAME ""
#define MOTIONCUE_MQTT_PASSWORD ""
#endif

namespace {
constexpr const char* tag = "motioncue_wifi";
struct Control { char line[1024]; int64_t received; unsigned generation; };
QueueHandle_t controls;
esp_mqtt_client_handle_t client;
std::string prefix, control_topic;
std::atomic<bool> connected{false};
std::atomic<unsigned> generation{0};
unsigned applied_generation = 0;
int subscription_id = -1;

void disconnected() {
    connected = false;
    ++generation;
}
void wifi_event(void*, esp_event_base_t, int32_t id, void*) {
    if (id == WIFI_EVENT_STA_DISCONNECTED) {
        disconnected();
        ESP_LOGW(tag, "Wi-Fi disconnected; retrying");
    }
    if (id == WIFI_EVENT_STA_START || id == WIFI_EVENT_STA_DISCONNECTED)
        esp_wifi_connect();
}
void mqtt_event(void*, esp_event_base_t, int32_t id, void* data) {
    auto event = static_cast<esp_mqtt_event_handle_t>(data);
    if (id == MQTT_EVENT_CONNECTED) {
        disconnected();
        subscription_id = esp_mqtt_client_subscribe(client, control_topic.c_str(), 0);
        if (subscription_id < 0)
            ESP_LOGW(tag, "MQTT subscribe failed for %s: %d; restart after checking broker", control_topic.c_str(), subscription_id);
    } else if (id == MQTT_EVENT_SUBSCRIBED && event->msg_id == subscription_id) {
        subscription_id = -1;
        if (event->data_len != 1 || !event->data || static_cast<unsigned char>(event->data[0]) >= 0x80) {
            disconnected();
            ESP_LOGW(tag, "MQTT subscription rejected for %s; check broker topic permissions and restart", control_topic.c_str());
        } else {
            connected = true;
            ESP_LOGI(tag, "MQTT subscribed; awaiting disarmed host handshake");
        }
    } else if (id == MQTT_EVENT_DISCONNECTED || id == MQTT_EVENT_ERROR) {
        disconnected();
        subscription_id = -1;
        if (id == MQTT_EVENT_ERROR && event->error_handle &&
            event->error_handle->error_type == MQTT_ERROR_TYPE_CONNECTION_REFUSED)
            ESP_LOGW(tag, "MQTT connection refused: code %d (4=bad credentials, 5=not authorized)",
                     event->error_handle->connect_return_code);
        else
            ESP_LOGW(tag, "MQTT unavailable; controller disarmed");
    } else if (id == MQTT_EVENT_DATA && connected && !event->retain &&
               event->current_data_offset == 0 && event->data_len > 0 &&
               event->data_len == event->total_data_len && event->data_len < 1024 &&
               event->topic_len == static_cast<int>(control_topic.size()) &&
               event->topic && !memcmp(event->topic, control_topic.data(), control_topic.size()) &&
               !memchr(event->data, '\0', event->data_len)) {
        Control message{};
        memcpy(message.line, event->data, event->data_len);
        message.received = esp_timer_get_time();
        message.generation = generation;
        // Keep only the latest pulse; never replay a backlog of arm commands.
        xQueueOverwrite(controls, &message);
    }
}
}

namespace motioncue {
void wireless_start(const char* device) {
    static_assert(sizeof(MOTIONCUE_WIFI_SSID) > 1 && sizeof(MOTIONCUE_WIFI_SSID) <= 33,
                  "Set a Wi-Fi SSID of 1-32 bytes in config.h");
    static_assert(sizeof(MOTIONCUE_WIFI_PASSWORD) >= 9 && sizeof(MOTIONCUE_WIFI_PASSWORD) <= 65,
                  "Set a WPA2 Wi-Fi password of 8-64 bytes in config.h");
    ESP_ERROR_CHECK(nvs_flash_init());
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    ESP_ERROR_CHECK(esp_netif_create_default_wifi_sta() ? ESP_OK : ESP_ERR_NO_MEM);
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, wifi_event, nullptr));
    wifi_config_t wifi{};
    memcpy(wifi.sta.ssid, MOTIONCUE_WIFI_SSID, sizeof(MOTIONCUE_WIFI_SSID)-1);
    memcpy(wifi.sta.password, MOTIONCUE_WIFI_PASSWORD, sizeof(MOTIONCUE_WIFI_PASSWORD)-1);
    wifi.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wifi));
    controls = xQueueCreate(1, sizeof(Control));
    ESP_ERROR_CHECK(controls ? ESP_OK : ESP_ERR_NO_MEM);
    prefix = std::string("motioncue/") + device + "/";
    control_topic = prefix + "control";
    esp_mqtt_client_config_t mqtt{};
    mqtt.broker.address.uri = MOTIONCUE_MQTT_URI;
    mqtt.credentials.username = MOTIONCUE_MQTT_USERNAME;
    mqtt.credentials.authentication.password = MOTIONCUE_MQTT_PASSWORD;
    mqtt.session.protocol_ver = MQTT_PROTOCOL_V_3_1_1;
    mqtt.session.keepalive = 5;
    mqtt.network.timeout_ms = 100;
    mqtt.network.reconnect_timeout_ms = 1000;
    mqtt.buffer.size = 2048;
    client = esp_mqtt_client_init(&mqtt);
    ESP_ERROR_CHECK(client ? ESP_OK : ESP_ERR_NO_MEM);
    ESP_ERROR_CHECK(esp_mqtt_client_register_event(client, MQTT_EVENT_ANY, mqtt_event, nullptr));
    ESP_ERROR_CHECK(esp_wifi_start());
    ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));
    ESP_ERROR_CHECK(esp_mqtt_client_start(client));
}
bool wireless_reset() {
    unsigned current = generation;
    if (current == applied_generation) return false;
    applied_generation = current;
    return true;
}
bool wireless_control(char (&line)[1024]) {
    Control message;
    if (xQueueReceive(controls, &message, 0) != pdTRUE) return false;
    if (!connected || message.generation != applied_generation ||
        generation != applied_generation || esp_timer_get_time()-message.received > 400000)
        return false;
    memcpy(line, message.line, sizeof(line));
    return true;
}
void wireless_send(const char* kind, const char* payload) {
    if (!connected || generation != applied_generation) return;
    // QoS 0 direct publish: no offline outbox or replay after reconnect.
    if (esp_mqtt_client_publish(client, (prefix+kind).c_str(), payload, 0, 0, false) < 0)
        disconnected();
}
}
#endif
