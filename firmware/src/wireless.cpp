#include "wireless.h"
#if __has_include("config.h")
#include "config.h"
#endif
#if MOTIONCUE_WIRELESS
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_timer.h"
#include "esp_tls.h"
#include "esp_tls_errors.h"
#include "esp_wifi.h"
#include "nvs_flash.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "lwip/sockets.h"
#include <unistd.h>
#include <atomic>
#include <cstdlib>
#include <cstring>
#include <string>
#include <string_view>

#ifndef MOTIONCUE_TCP_PORT
#define MOTIONCUE_TCP_PORT 8765
#endif
#ifndef MOTIONCUE_TCP_SERVER_NAME
#define MOTIONCUE_TCP_SERVER_NAME "motioncue-host"
#endif
#ifndef MOTIONCUE_TCP_DISCOVERY
#define MOTIONCUE_TCP_DISCOVERY 1
#endif

namespace {
constexpr const char* tag = "motioncue_wifi";
constexpr int64_t wifi_timeout_us = 8000000;
constexpr int64_t pulse_timeout_us = 1200000;
constexpr int64_t control_age_us = 400000;
constexpr int64_t output_age_us = 300000;
constexpr char device_auth[] = MOTIONCUE_TCP_TOKEN "\n";
struct Network { std::string_view ssid, password; const char* host; };
constexpr Network networks[] = {
    {MOTIONCUE_WIFI_SSID, MOTIONCUE_WIFI_PASSWORD, MOTIONCUE_TCP_HOST},
#ifdef MOTIONCUE_FALLBACK_WIFI_SSID
    {MOTIONCUE_FALLBACK_WIFI_SSID, MOTIONCUE_FALLBACK_WIFI_PASSWORD, MOTIONCUE_FALLBACK_TCP_HOST},
#endif
};
constexpr size_t network_count = sizeof(networks) / sizeof(networks[0]);
std::atomic<size_t> selected_network{0};
int64_t wifi_deadline;
bool usb_ready = false;
std::atomic<bool> wifi_running{false}, has_ip{false};
struct Control { char line[1024]; int64_t received; unsigned generation; };
struct Outbound { char line[1025]; int64_t created; unsigned generation; };
QueueHandle_t controls;
QueueHandle_t outgoing;
std::atomic<unsigned> generation{1}, active_generation{0};
unsigned applied_generation = 0;

bool checked(int result, const char* operation) {
    if (result == ESP_OK) return true;
    ESP_LOGW(tag, "%s failed (%d)", operation, int(result));
    return false;
}

bool current(unsigned epoch) {
    return wifi_running && has_ip && generation == epoch;
}

bool link_active(unsigned epoch) {
    return current(epoch) && active_generation == epoch;
}

void wifi_event(void*, esp_event_base_t, int32_t id, void*) {
    if (!wifi_running) return;
    if (id == WIFI_EVENT_STA_DISCONNECTED) {
        has_ip = false;
        ++generation;
        ESP_LOGW(tag, "Wi-Fi disconnected; retrying");
    }
    if (id == WIFI_EVENT_STA_START || id == WIFI_EVENT_STA_DISCONNECTED)
        esp_wifi_connect();
}

void ip_event(void*, esp_event_base_t, int32_t, void*) {
    if (wifi_running) has_ip = true;
}

#if MOTIONCUE_TCP_DISCOVERY
std::string discovery_prefix;

void discover(char (&host)[INET_ADDRSTRLEN], int& port, unsigned epoch) {
    int fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (fd < 0) return;
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_port = htons(1884);
    if (bind(fd, reinterpret_cast<sockaddr*>(&address), sizeof(address)) == 0) {
        const int64_t deadline = esp_timer_get_time() + 650000;
        while (current(epoch) && esp_timer_get_time() < deadline) {
            char packet[180];
            sockaddr_in sender{};
            socklen_t size = sizeof(sender);
            int count = recvfrom(fd, packet, sizeof(packet) - 1, MSG_DONTWAIT,
                                 reinterpret_cast<sockaddr*>(&sender), &size);
            if (count > 0) {
                packet[count] = '\0';
                std::string_view frame(packet, count);
                if (frame.substr(0, discovery_prefix.size()) == discovery_prefix) {
                    const char* start = packet + discovery_prefix.size();
                    char* end;
                    unsigned long candidate = strtoul(start, &end, 10);
                    if (end == packet + count && candidate >= 1 && candidate <= 65535 &&
                        inet_ntop(AF_INET, &sender.sin_addr, host, sizeof(host))) {
                        port = candidate;
                        break;
                    }
                }
            }
            vTaskDelay(pdMS_TO_TICKS(20));
        }
    }
    close(fd);
}
#endif

bool would_block(int result) {
    return result == ESP_TLS_ERR_SSL_WANT_READ || result == ESP_TLS_ERR_SSL_WANT_WRITE;
}

bool write_frame(esp_tls_t* tls, const char* line, int64_t deadline, unsigned epoch) {
    size_t remaining = strlen(line);
    while (remaining && current(epoch) && esp_timer_get_time() < deadline) {
        int count = esp_tls_conn_write(tls, line, remaining);
        if (count > 0) {
            line += count;
            remaining -= count;
        } else if (would_block(count)) {
            vTaskDelay(pdMS_TO_TICKS(5));
        } else {
            break;
        }
    }
    return remaining == 0;
}

struct ControlFrames {
    Control message{};
    size_t used = 0;
    bool invalid = false;

    void feed(const char* bytes, size_t count, unsigned epoch) {
        for (size_t i = 0; i < count; ++i) {
            if (bytes[i] == '\n') {
                if (!invalid && used) {
                    message.line[used] = '\0';
                    message.received = esp_timer_get_time();
                    message.generation = epoch;
                    xQueueOverwrite(controls, &message);
                }
                used = 0;
                invalid = false;
            } else if (!invalid) {
                if (!bytes[i] || used == sizeof(message.line) - 1) invalid = true;
                else message.line[used++] = bytes[i];
            }
        }
    }
};

void exchange_frames(esp_tls_t* tls, unsigned epoch) {
    ControlFrames input;
    int64_t last_control = esp_timer_get_time();
    while (current(epoch) && esp_timer_get_time() - last_control <= pulse_timeout_us) {
        char chunk[512];
        const int count = esp_tls_conn_read(tls, chunk, sizeof(chunk));
        if (count > 0) {
            input.feed(chunk, count, epoch);
            if (input.message.received) last_control = input.message.received;
        } else if (!would_block(count)) {
            break;
        }

        Outbound message;
        if (xQueueReceive(outgoing, &message, pdMS_TO_TICKS(5)) != pdTRUE ||
            message.generation != epoch) continue;
        const int64_t expires = message.created + output_age_us;
        if (esp_timer_get_time() < expires && !write_frame(tls, message.line, expires, epoch))
            break;
    }
}

void connect_host(const char* host, int port, unsigned epoch) {
    if (!*host || !current(epoch)) return;
    auto* tls = esp_tls_init();
    if (!tls) return;
    esp_tls_cfg_t config{};
    config.cacert_buf = reinterpret_cast<const unsigned char*>(MOTIONCUE_TCP_CA);
    config.cacert_bytes = sizeof(MOTIONCUE_TCP_CA);
    config.common_name = MOTIONCUE_TCP_SERVER_NAME;
    config.non_block = true;
    config.timeout_ms = 50;
    const int64_t deadline = esp_timer_get_time() + 1500000;
    int result = 0;
    while (result == 0 && current(epoch) && esp_timer_get_time() < deadline) {
        result = esp_tls_conn_new_async(host, strlen(host), port, &config, tls);
        if (result == 0) vTaskDelay(pdMS_TO_TICKS(10));
    }
    if (result == 1 && current(epoch)) {
        int fd;
        if (esp_tls_get_conn_sockfd(tls, &fd) == ESP_OK) {
            const int enabled = 1;
            setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &enabled, sizeof(enabled));
        }
        if (write_frame(tls, device_auth, esp_timer_get_time() + control_age_us, epoch)) {
            active_generation = epoch;
            ESP_LOGI(tag, "Direct Wi-Fi connection established");
            exchange_frames(tls, epoch);
            const auto next_epoch = epoch + 1;
            generation.compare_exchange_strong(epoch, next_epoch);
        }
    }
    esp_tls_conn_destroy(tls);
}

void network_task(void*) {
    while (true) {
        const auto epoch = generation.load();
        if (current(epoch)) {
            const auto& network = networks[selected_network.load()];
#if MOTIONCUE_TCP_DISCOVERY
            char discovered[INET_ADDRSTRLEN]{};
            int port = MOTIONCUE_TCP_PORT;
            discover(discovered, port, epoch);
            connect_host(discovered, port, epoch);
#endif
            connect_host(network.host, MOTIONCUE_TCP_PORT, epoch);
        }
        vTaskDelay(pdMS_TO_TICKS(150));
    }
}

void start_network() {
    const auto& network = networks[selected_network.load()];
    wifi_deadline = esp_timer_get_time() + wifi_timeout_us;
    wifi_config_t wifi{};
    memcpy(wifi.sta.ssid, network.ssid.data(), network.ssid.size());
    memcpy(wifi.sta.password, network.password.data(), network.password.size());
    wifi.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
    ESP_LOGI(tag, "Trying Wi-Fi network %u of %u", unsigned(selected_network + 1), unsigned(network_count));
    if (!checked(esp_wifi_set_config(WIFI_IF_STA, &wifi), "Set Wi-Fi profile")) return;
    wifi_running = true;
    if (!checked(esp_wifi_start(), "Start Wi-Fi") ||
        !checked(esp_wifi_set_ps(WIFI_PS_NONE), "Keep Wi-Fi awake")) motioncue::wireless_stop();
}
}

namespace motioncue {
bool wireless_start(const char* device) {
    static_assert([] {
        for (const auto& network : networks)
            if (network.ssid.empty() || network.ssid.size() > 32 ||
                network.password.size() < 8 || network.password.size() > 64) return false;
        return true;
    }(), "Set a Wi-Fi SSID of 1-32 bytes and WPA2 password of 8-64 bytes for each network");
    static_assert(sizeof(device_auth) >= 26 && sizeof(device_auth) <= 130,
                  "Set a device token of 24-128 characters");
    static_assert(MOTIONCUE_TCP_PORT > 0 && MOTIONCUE_TCP_PORT <= 65535, "Set a valid TCP port");
    if (!checked(nvs_flash_init(), "Initialize network storage") ||
        !checked(esp_netif_init(), "Initialize network interface") ||
        !checked(esp_event_loop_create_default(), "Create network event loop") ||
        !esp_netif_create_default_wifi_sta()) return false;
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    if (!checked(esp_wifi_init(&init), "Initialize Wi-Fi") ||
        !checked(esp_wifi_set_storage(WIFI_STORAGE_RAM), "Set Wi-Fi storage") ||
        !checked(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, wifi_event, nullptr), "Register Wi-Fi events") ||
        !checked(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, ip_event, nullptr), "Register Wi-Fi address event") ||
        !checked(esp_wifi_set_mode(WIFI_MODE_STA), "Select Wi-Fi station mode")) return false;
    controls = xQueueCreate(1, sizeof(Control));
    outgoing = xQueueCreate(4, sizeof(Outbound));
#if MOTIONCUE_TCP_DISCOVERY
    discovery_prefix = std::string("motioncue/") + device + "/tcp ";
#else
    (void)device;
#endif
    if (!controls || !outgoing ||
        xTaskCreate(network_task, "motioncue_tcp", 8192, nullptr, 4, nullptr) != pdPASS) return false;
    wireless_resume();
    return true;
}
void wireless_resume() {
    selected_network = 0;
    usb_ready = false;
    start_network();
}
void wireless_stop() {
    wifi_running = false;
    has_ip = false;
    ++generation;
    esp_wifi_stop();
}
bool wireless_poll(bool host_live) {
    const int64_t now = esp_timer_get_time();
    if (link_active(generation) && host_live) wifi_deadline = now + wifi_timeout_us;
    if (now >= wifi_deadline) {
        wireless_stop();
        selected_network = (selected_network + 1) % network_count;
        usb_ready |= selected_network == 0;
        start_network();
    }
    return usb_ready;
}
bool wireless_reset() {
    unsigned epoch = generation;
    if (epoch == applied_generation) return false;
    applied_generation = epoch;
    return true;
}
bool wireless_control(char (&line)[1024]) {
    Control message;
    if (xQueueReceive(controls, &message, 0) != pdTRUE ||
        message.generation != applied_generation || !link_active(applied_generation) ||
        esp_timer_get_time() - message.received > control_age_us) return false;
    memcpy(line, message.line, sizeof(line));
    return true;
}
void wireless_send(const char* payload) {
    if (!link_active(applied_generation)) return;
    Outbound message{};
    const size_t length = strlen(payload);
    if (length >= sizeof(message.line) - 1) return;
    memcpy(message.line, payload, length);
    message.line[length] = '\n';
    message.created = esp_timer_get_time();
    message.generation = applied_generation;
    xQueueSend(outgoing, &message, 0);
}
}
#endif
// Generated by Codex
