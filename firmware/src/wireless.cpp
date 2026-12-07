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
#include "freertos/task.h"
#include <atomic>
#include <cstring>
#include <cstdlib>
#include <string>
#include <string_view>
#if defined(MOTIONCUE_MQTT_CA) && defined(MOTIONCUE_MQTT_DISCOVERY)
#include "lwip/sockets.h"
#include <unistd.h>
#endif

#ifndef MOTIONCUE_MQTT_USERNAME
#define MOTIONCUE_MQTT_USERNAME ""
#define MOTIONCUE_MQTT_PASSWORD ""
#endif

namespace {
constexpr const char* tag = "motioncue_wifi";
constexpr int64_t wifi_timeout_us = 8000000;
struct Network { std::string_view ssid, password; const char* broker; };
constexpr Network networks[] = {
    {MOTIONCUE_WIFI_SSID, MOTIONCUE_WIFI_PASSWORD, MOTIONCUE_MQTT_URI},
#ifdef MOTIONCUE_FALLBACK_WIFI_SSID
    {MOTIONCUE_FALLBACK_WIFI_SSID, MOTIONCUE_FALLBACK_WIFI_PASSWORD, MOTIONCUE_FALLBACK_MQTT_URI},
#endif
};
constexpr size_t network_count = sizeof(networks) / sizeof(networks[0]);
size_t selected_network = 0;
int64_t wifi_deadline;
bool usb_ready = false;
std::atomic<bool> wifi_running{false};
struct Control { char line[1024]; int64_t received; unsigned generation; };
struct Outbound { char kind[10], payload[1024]; int64_t created; unsigned generation; };
QueueHandle_t controls;
QueueHandle_t outgoing;
esp_mqtt_client_handle_t client;
std::string prefix, control_topic;
std::atomic<bool> connected{false};
std::atomic<unsigned> generation{0};
unsigned applied_generation = 0;
int subscription_id = -1;
void disconnected();

bool checked(int result, const char* operation) {
    if (result == ESP_OK) return true;
    ESP_LOGW(tag, "%s failed (%d)", operation, int(result));
    return false;
}

#if defined(MOTIONCUE_MQTT_CA) && defined(MOTIONCUE_MQTT_DISCOVERY)
int discovery_socket = -1;
bool address_discovered;
std::string discovery_prefix;

void open_discovery() {
    discovery_socket = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    address_discovered = false;
    if (discovery_socket < 0) return;
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_port = htons(1884);
    address.sin_addr.s_addr = htonl(INADDR_ANY);
    if (bind(discovery_socket, reinterpret_cast<sockaddr*>(&address), sizeof(address)) < 0) {
        close(discovery_socket);
        discovery_socket = -1;
    }
}

void discover_broker() {
    if (discovery_socket < 0 || connected || address_discovered) return;
    char packet[180];
    sockaddr_in sender{};
    socklen_t size = sizeof(sender);
    int count = recvfrom(discovery_socket, packet, sizeof(packet) - 1, MSG_DONTWAIT,
                         reinterpret_cast<sockaddr*>(&sender), &size);
    if (count <= 0) return;
    packet[count] = '\0';
    if (std::string_view(packet, count).substr(0, discovery_prefix.size()) != discovery_prefix) return;
    const char* port_text = packet + discovery_prefix.size();
    char* end;
    unsigned long port = strtoul(port_text, &end, 10);
    if (end != packet + count || port < 1 || port > 65535) return;
    char ip[INET_ADDRSTRLEN];
    if (!inet_ntop(AF_INET, &sender.sin_addr, ip, sizeof(ip))) return;
    const auto uri = std::string("mqtts://") + ip + ":" + std::to_string(port);
    if (uri == networks[selected_network].broker) return;
    address_discovered = true;
    disconnected();
    esp_mqtt_client_stop(client);
    if (!checked(esp_mqtt_client_set_uri(client, uri.c_str()), "Set discovered MQTT address"))
        esp_mqtt_client_set_uri(client, networks[selected_network].broker);
    checked(esp_mqtt_client_start(client), "Start discovered MQTT broker");
}
#endif

void disconnected() {
    connected = false;
    ++generation;
}
void wifi_event(void*, esp_event_base_t, int32_t id, void*) {
    if (!wifi_running) return;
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

void publish_one(const Outbound& message) {
    if (!connected || message.generation != generation ||
        esp_timer_get_time() - message.created > 300000) return;
    const int result = esp_mqtt_client_publish(client, (prefix + message.kind).c_str(),
                                               message.payload, 0, 0, false);
    if (result < 0 && message.generation == generation) disconnected();
}

void publish_task(void*) {
    Outbound message;
    while (true)
        if (xQueueReceive(outgoing, &message, portMAX_DELAY) == pdTRUE) publish_one(message);
}

void start_network() {
    const auto& network = networks[selected_network];
    wifi_deadline = esp_timer_get_time() + wifi_timeout_us;
    wifi_config_t wifi{};
    memcpy(wifi.sta.ssid, network.ssid.data(), network.ssid.size());
    memcpy(wifi.sta.password, network.password.data(), network.password.size());
    wifi.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
    ESP_LOGI(tag, "Trying Wi-Fi network %u of %u", unsigned(selected_network + 1), unsigned(network_count));
    if (!checked(esp_wifi_set_config(WIFI_IF_STA, &wifi), "Set Wi-Fi profile") ||
        !checked(esp_mqtt_client_set_uri(client, network.broker), "Set MQTT address")) return;
    wifi_running = true;
    if (!checked(esp_wifi_start(), "Start Wi-Fi") ||
        !checked(esp_wifi_set_ps(WIFI_PS_NONE), "Keep Wi-Fi awake") ||
        !checked(esp_mqtt_client_start(client), "Start MQTT")) motioncue::wireless_stop();
#if defined(MOTIONCUE_MQTT_CA) && defined(MOTIONCUE_MQTT_DISCOVERY)
    if (wifi_running) open_discovery();
#endif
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
    if (!checked(nvs_flash_init(), "Initialize network storage") ||
        !checked(esp_netif_init(), "Initialize network interface") ||
        !checked(esp_event_loop_create_default(), "Create network event loop") ||
        !esp_netif_create_default_wifi_sta()) return false;
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    if (!checked(esp_wifi_init(&init), "Initialize Wi-Fi") ||
        !checked(esp_wifi_set_storage(WIFI_STORAGE_RAM), "Set Wi-Fi storage") ||
        !checked(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, wifi_event, nullptr), "Register Wi-Fi events") ||
        !checked(esp_wifi_set_mode(WIFI_MODE_STA), "Select Wi-Fi station mode")) return false;
    controls = xQueueCreate(1, sizeof(Control));
    outgoing = xQueueCreate(4, sizeof(Outbound));
    if (!controls || !outgoing) return false;
    prefix = std::string("motioncue/") + device + "/";
    control_topic = prefix + "control";
#if defined(MOTIONCUE_MQTT_CA) && defined(MOTIONCUE_MQTT_DISCOVERY)
    discovery_prefix = prefix + "broker ";
#endif
    esp_mqtt_client_config_t mqtt{};
    mqtt.broker.address.uri = networks[0].broker;
    mqtt.credentials.username = MOTIONCUE_MQTT_USERNAME;
    mqtt.credentials.authentication.password = MOTIONCUE_MQTT_PASSWORD;
#ifdef MOTIONCUE_MQTT_CA
    mqtt.broker.verification.certificate = MOTIONCUE_MQTT_CA;
    mqtt.broker.verification.common_name = "motioncue-broker";
#endif
    mqtt.session.protocol_ver = MQTT_PROTOCOL_V_3_1_1;
    mqtt.session.keepalive = 5;
    mqtt.network.timeout_ms = 1000;
    mqtt.network.reconnect_timeout_ms = 1000;
    mqtt.buffer.size = 2048;
    client = esp_mqtt_client_init(&mqtt);
    if (!client || !checked(esp_mqtt_client_register_event(client, MQTT_EVENT_ANY, mqtt_event, nullptr),
                           "Register MQTT events") ||
        xTaskCreate(publish_task, "mqtt_out", 4096, nullptr, 4, nullptr) != pdPASS) return false;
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
    disconnected();
    esp_mqtt_client_stop(client);
    esp_wifi_stop();
#if defined(MOTIONCUE_MQTT_CA) && defined(MOTIONCUE_MQTT_DISCOVERY)
    if (discovery_socket >= 0) close(discovery_socket);
    discovery_socket = -1;
#endif
}
bool wireless_poll(bool host_live) {
#if defined(MOTIONCUE_MQTT_CA) && defined(MOTIONCUE_MQTT_DISCOVERY)
    discover_broker();
#endif
    const int64_t now = esp_timer_get_time();
    if (connected && host_live) wifi_deadline = now + wifi_timeout_us;
    if (now >= wifi_deadline) {
        wireless_stop();
        selected_network = (selected_network + 1) % network_count;
        usb_ready |= selected_network == 0;
        start_network();
    }
    return usb_ready;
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
    Outbound message{};
    if (strlen(kind) >= sizeof(message.kind) || strlen(payload) >= sizeof(message.payload)) return;
    strcpy(message.kind, kind);
    strcpy(message.payload, payload);
    message.created = esp_timer_get_time();
    message.generation = applied_generation;
    xQueueSend(outgoing, &message, 0);
}
}
#endif
