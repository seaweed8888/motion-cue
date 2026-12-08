"""Exercise firmware framing and fallback with a host-side ESP-IDF shim."""
from pathlib import Path
from .cpp import compile_cpp, run


def test_wireless_control_freshness_and_reconnect(tmp_path):
    (tmp_path / "config.h").write_text('''
#define MOTIONCUE_WIRELESS 1
#define MOTIONCUE_WIFI_SSID "test"
#define MOTIONCUE_WIFI_PASSWORD "test-password"
#define MOTIONCUE_TCP_HOST "127.0.0.1"
#define MOTIONCUE_TCP_TOKEN "test-device-token-over-24"
#define MOTIONCUE_TCP_CA "test certificate"
#define MOTIONCUE_TCP_DISCOVERY 0
#define MOTIONCUE_FALLBACK_WIFI_SSID "hotspot"
#define MOTIONCUE_FALLBACK_WIFI_PASSWORD "hotspot-password"
#define MOTIONCUE_FALLBACK_TCP_HOST "192.0.2.2"
''')
    for name in ("esp_event.h", "esp_log.h", "esp_netif.h", "esp_timer.h",
                 "esp_wifi.h", "esp_tls.h", "esp_tls_errors.h", "nvs_flash.h",
                 "lwip/sockets.h", "unistd.h",
                 "freertos/FreeRTOS.h", "freertos/queue.h", "freertos/task.h"):
        header = tmp_path / name
        header.parent.mkdir(exist_ok=True)
        header.write_text('#include "esp_wireless_stub.h"\n')
    (tmp_path / "esp_wireless_stub.h").write_text('''
#pragma once
#include <cassert>
#include <cstdint>
#include <cstring>
#include <vector>
using esp_event_base_t = int;
struct Queue { std::vector<char> data; bool ready=false; };
using QueueHandle_t = Queue*;
QueueHandle_t xQueueCreate(int, size_t size) { return new Queue{std::vector<char>(size)}; }
int xQueueOverwrite(Queue* q, const void* v) {memcpy(q->data.data(),v,q->data.size());q->ready=true;return 1;}
int xQueueSend(Queue* q, const void* v, int) {if(q->ready)return 0;return xQueueOverwrite(q,v);}
int xQueueReceive(Queue* q, void* v, int) {if(!q->ready)return 0;memcpy(v,q->data.data(),q->data.size());q->ready=false;return 1;}
int xTaskCreate(void (*)(void*),const char*,int,void*,int,void*){return 1;}
constexpr int pdPASS=1, pdTRUE=1, ESP_OK=0, WIFI_EVENT=1, IP_EVENT=2, IP_EVENT_STA_GOT_IP=3,
    WIFI_EVENT_STA_START=4, WIFI_EVENT_STA_DISCONNECTED=5, ESP_EVENT_ANY_ID=-1, WIFI_STORAGE_RAM=0,
    WIFI_AUTH_WPA2_PSK=0, WIFI_MODE_STA=0, WIFI_IF_STA=0, WIFI_PS_NONE=0,
    ESP_TLS_ERR_SSL_WANT_READ=-10, ESP_TLS_ERR_SSL_WANT_WRITE=-11;
#define ESP_LOGW(...) ((void)0)
#define ESP_LOGI(...) ((void)0)
#define WIFI_INIT_CONFIG_DEFAULT() 0
using wifi_init_config_t=int;
struct wifi_config_t {struct {char ssid[32],password[64];struct {int authmode;} threshold;} sta;};
struct esp_tls_t {};
struct esp_tls_cfg_t {
    const unsigned char* cacert_buf;
    size_t cacert_bytes;
    const char* common_name;
    bool non_block;
    int timeout_ms;
};
#define TCP_NODELAY 1
#define IPPROTO_TCP 6
#define setsockopt(f,l,o,v,n) (0)
int64_t now=0;
int64_t esp_timer_get_time(){return now;}
void vTaskDelay(int milliseconds){now+=milliseconds*1000;}
constexpr int pdMS_TO_TICKS(int milliseconds){return milliseconds;}
int nvs_result=0;
int nvs_flash_init(){return nvs_result;}
int esp_netif_init(){return 0;}
int esp_event_loop_create_default(){return 0;}
void* esp_netif_create_default_wifi_sta(){return reinterpret_cast<void*>(1);}
int esp_wifi_init(wifi_init_config_t*){return 0;}
int esp_wifi_set_storage(int){return 0;}
template<class... T> int esp_event_handler_register(T...){return 0;}
int esp_wifi_set_mode(int){return 0;}
char ssid[33];
int esp_wifi_set_config(int,wifi_config_t* config){memcpy(ssid,config->sta.ssid,32);return 0;}
int esp_wifi_start(){return 0;}
int esp_wifi_stop(){return 0;}
int esp_wifi_set_ps(int){return 0;}
int esp_wifi_connect(){return 0;}
esp_tls_t* esp_tls_init(){return new esp_tls_t;}
int esp_tls_conn_new_async(const char*,int,int,const esp_tls_cfg_t*,esp_tls_t*){return 1;}
int esp_tls_get_conn_sockfd(esp_tls_t*,int*){return -1;}
int esp_tls_conn_read(esp_tls_t*,void*,size_t){return 0;}
int esp_tls_conn_destroy(esp_tls_t* tls){delete tls;return 0;}
int writes=0;
bool blocked=false;
int esp_tls_conn_write(esp_tls_t*,const char*,size_t length) {
    ++writes;
    if(blocked || writes == 1) return ESP_TLS_ERR_SSL_WANT_WRITE;
    return length == 1 ? 1 : length-1;
}
''')
    source = Path("firmware/src/wireless.cpp").resolve().as_posix()
    executable = compile_cpp(tmp_path, f'#include "{source}"\n' + r'''
int main() {
    nvs_result=-1; assert(!motioncue::wireless_start("controller01"));
    nvs_result=0; assert(motioncue::wireless_start("controller01"));
    assert(!strcmp(ssid,"test"));
    ip_event(nullptr,0,IP_EVENT_STA_GOT_IP,nullptr);
    active_generation=generation.load();
    assert(motioncue::wireless_reset()); assert(!motioncue::wireless_reset());
    ControlFrames frames;
    char line[1024];
    auto feed=[&](const char* bytes){frames.feed(bytes,strlen(bytes),generation);};
    feed("fir"); assert(!motioncue::wireless_control(line));
    feed("st\n"); assert(motioncue::wireless_control(line)); assert(!strcmp(line,"first"));
    feed("older\nlatest\n"); assert(motioncue::wireless_control(line)); assert(!strcmp(line,"latest"));
    frames.feed("a\0b\n",4,generation); assert(!motioncue::wireless_control(line));
    std::string large(1024,'x');
    feed((large+"\n").c_str()); assert(!motioncue::wireless_control(line));
    feed("old\n"); now+=400001; assert(!motioncue::wireless_control(line));
    feed("previous-link\n");
    wifi_event(nullptr,0,WIFI_EVENT_STA_DISCONNECTED,nullptr);
    ip_event(nullptr,0,IP_EVENT_STA_GOT_IP,nullptr);
    active_generation=generation.load();
    assert(motioncue::wireless_reset()); assert(!motioncue::wireless_control(line));
    feed("new-link\n"); assert(motioncue::wireless_control(line));
    assert(!strcmp(line,"new-link"));
    motioncue::wireless_send("{}");
    Outbound frame;
    assert(xQueueReceive(outgoing,&frame,0)); assert(!strcmp(frame.line,"{}\n"));
    esp_tls_t tls;
    auto epoch=generation.load();
    assert(write_frame(&tls,frame.line,now+100000,epoch));
    assert(writes==3);
    blocked=true;
    assert(!write_frame(&tls,frame.line,now+10000,epoch));
    connect_host("127.0.0.1",8765,epoch);
    assert(link_active(epoch));
    blocked=false;
    connect_host("127.0.0.1",8765,epoch);
    assert(motioncue::wireless_reset()); assert(!link_active(epoch));
    now+=8000000; assert(!motioncue::wireless_poll(false));
    assert(!strcmp(ssid,"hotspot"));
    now+=8000000; assert(motioncue::wireless_poll(false));
    assert(!strcmp(ssid,"test"));
    delete controls;
    delete outgoing;
}
''', includes=[tmp_path])
    run(executable, [])
# Generated by Codex
