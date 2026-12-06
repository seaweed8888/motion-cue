#include "motioncue.h"
#include "mpu6050.h"
#include "driver/i2c_master.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

namespace motioncue {
namespace {
i2c_master_bus_handle_t bus;
i2c_master_dev_handle_t device;
std::array<float, 3> bias{};
int64_t origin;

bool write_register(uint8_t reg, uint8_t value) {
    const uint8_t bytes[] = {reg, value};
    return i2c_master_transmit(device, bytes, sizeof(bytes), 20) == ESP_OK;
}
bool read_register(uint8_t reg, uint8_t* bytes, size_t length) {
    return i2c_master_transmit_receive(device, &reg, 1, bytes, length, 20) == ESP_OK;
}
bool raw_sample(Sample& sample) {
    uint8_t ready, bytes[14];
    if (!read_register(0x3a, &ready, 1) || !(ready & 1)) return false;
    const int64_t acquired = esp_timer_get_time();
    if (!read_register(0x3b, bytes, sizeof(bytes))) return false;
    sample.axis = mpu6050_axes(bytes);
    sample.t = float((acquired - origin) * 1e-6);
    return true;
}
}

bool imu_begin() {
    i2c_master_bus_config_t config{};
    config.i2c_port = I2C_NUM_0;
    config.sda_io_num = GPIO_NUM_5;
    config.scl_io_num = GPIO_NUM_6;
    config.clk_source = I2C_CLK_SRC_DEFAULT;
    config.glitch_ignore_cnt = 7;
    config.flags.enable_internal_pullup = true;
    if (i2c_new_master_bus(&config, &bus) != ESP_OK) return false;
    for (uint16_t address : {0x68, 0x69}) {
        if (i2c_master_probe(bus, address, 20) != ESP_OK) continue;
        i2c_device_config_t sensor{};
        sensor.dev_addr_length = I2C_ADDR_BIT_LEN_7;
        sensor.device_address = address;
        sensor.scl_speed_hz = 400000;
        if (i2c_master_bus_add_device(bus, &sensor, &device) != ESP_OK) return false;
        uint8_t identity = 0;
        if (read_register(0x75, &identity, 1) && identity == 0x68) break;
        i2c_master_bus_rm_device(device);
        device = nullptr;
    }
    if (!device || !write_register(0x6b, 0x80)) return false;
    vTaskDelay(pdMS_TO_TICKS(100));
    // PLL clock, all axes, 44 Hz DLPF, 100 Hz ODR, +/-8g and +/-500 deg/s.
    if (!write_register(0x6b, 1) || !write_register(0x6c, 0) ||
        !write_register(0x1a, 3) || !write_register(0x19, 9) ||
        !write_register(0x1b, 8) || !write_register(0x1c, 16) ||
        !write_register(0x38, 1)) return false;
    vTaskDelay(pdMS_TO_TICKS(100));
    ESP_LOGI("imu", "MPU6050 SDA=5 SCL=6; hold still for calibration");
    origin = esp_timer_get_time();
    // Require two consecutive stationary seconds, retrying movement for up to 30s.
    int count = 0;
    float previous = -1;
    std::array<float, 3> sum{}, reference{};
    while (esp_timer_get_time() - origin < 30000000 && count < 200) {
        vTaskDelay(pdMS_TO_TICKS(2));
        Sample sample;
        if (!raw_sample(sample)) continue;
        if (previous >= 0 && sample.t - previous > 0.025f) { count = 0; sum = {}; }
        previous = sample.t;
        if (!mpu6050_stationary(sample.axis, reference, count != 0)) {
            count = 0; sum = {}; continue;
        }
        if (!count) for (int i = 0; i < 3; ++i) reference[i] = sample.axis[i];
        for (int i = 0; i < 3; ++i) sum[i] += sample.axis[i + 3];
        ++count;
    }
    if (count != 200) return false;
    for (int i = 0; i < 3; ++i) bias[i] = sum[i] / count;
    origin = esp_timer_get_time();
    ESP_LOGI("imu", "Calibration ready; axes follow breakout markings, gravity retained");
    return true;
}

bool imu_read(Sample& sample) {
    if (!raw_sample(sample)) return false;
    for (int i = 0; i < 3; ++i) sample.axis[i + 3] -= bias[i];
    return true;
}
}
