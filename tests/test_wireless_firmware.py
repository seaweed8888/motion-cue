"""Exercise the actual firmware callbacks with a small host-side ESP-IDF shim."""
from pathlib import Path
from .cpp import compile_cpp, run


def test_wireless_control_freshness_and_reconnect(tmp_path):
    (tmp_path / "config.h").write_text('''
#define MOTIONCUE_WIRELESS 1
#define MOTIONCUE_WIFI_SSID "test"
#define MOTIONCUE_WIFI_PASSWORD "test-password"
#define MOTIONCUE_MQTT_URI "mqtt://localhost"
#define MOTIONCUE_FALLBACK_WIFI_SSID "hotspot"
#define MOTIONCUE_FALLBACK_WIFI_PASSWORD "hotspot-password"
#define MOTIONCUE_FALLBACK_MQTT_URI "mqtt://hotspot"
''')
    for name in ("esp_event.h", "esp_log.h", "esp_netif.h", "esp_timer.h",
                 "esp_wifi.h", "mqtt_client.h", "nvs_flash.h",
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
using esp_mqtt_client_handle_t = void*;
struct Queue { std::vector<char> data; bool ready=false; };
using QueueHandle_t = Queue*;
QueueHandle_t xQueueCreate(int, size_t size) { return new Queue{std::vector<char>(size)}; }
int xQueueOverwrite(Queue* q, const void* v) {memcpy(q->data.data(),v,q->data.size());q->ready=true;return 1;}
int xQueueSend(Queue* q, const void* v, int) {if(q->ready)return 0;return xQueueOverwrite(q,v);}
int xQueueReceive(Queue* q, void* v, int) {if(!q->ready)return 0;memcpy(v,q->data.data(),q->data.size());q->ready=false;return 1;}
int xTaskCreate(void (*)(void*),const char*,int,void*,int,void*){return 1;}
constexpr int pdPASS=1, portMAX_DELAY=1000;
constexpr int pdTRUE=1, ESP_OK=0, ESP_ERR_NO_MEM=-1, WIFI_EVENT=1,
    WIFI_EVENT_STA_START=2, WIFI_EVENT_STA_DISCONNECTED=3, ESP_EVENT_ANY_ID=-1,
    MQTT_EVENT_CONNECTED=4, MQTT_EVENT_DISCONNECTED=5, MQTT_EVENT_ERROR=6,
    MQTT_EVENT_DATA=7, MQTT_EVENT_SUBSCRIBED=8, MQTT_ERROR_TYPE_CONNECTION_REFUSED=9, MQTT_EVENT_ANY=-1, WIFI_STORAGE_RAM=0, WIFI_AUTH_WPA2_PSK=0,
    WIFI_MODE_STA=0, WIFI_IF_STA=0, WIFI_PS_NONE=0, MQTT_PROTOCOL_V_3_1_1=4;
#define ESP_ERROR_CHECK(x) assert((x)==0)
#define ESP_LOGW(...) ((void)0)
#define ESP_LOGI(...) ((void)0)
#define WIFI_INIT_CONFIG_DEFAULT() 0
using wifi_init_config_t=int;
struct wifi_config_t {struct {char ssid[32],password[64];struct {int authmode;} threshold;} sta;};
struct esp_mqtt_client_config_t {
    struct {struct {const char* uri;} address;} broker;
    struct {const char* username;struct {const char* password;} authentication;} credentials;
    struct {int protocol_ver,keepalive;} session;
    struct {int timeout_ms,reconnect_timeout_ms;} network;
    struct {int size;} buffer;
};
struct Error {int error_type=0,connect_return_code=0;};
struct Event {int msg_id=1;Error* error_handle=nullptr;bool retain=false;int current_data_offset=0,data_len=0,total_data_len=0,topic_len=0;
    char* topic=nullptr;char* data=nullptr;};
using esp_mqtt_event_handle_t=Event*;
int64_t now=0;
int64_t esp_timer_get_time(){return now;}
int nvs_result=0;
int nvs_flash_init(){return nvs_result;}
int esp_netif_init(){return 0;}
int esp_event_loop_create_default(){return 0;}
void* esp_netif_create_default_wifi_sta(){return reinterpret_cast<void*>(1);}
int esp_wifi_init(wifi_init_config_t*){return 0;}
int esp_wifi_set_storage(int){return 0;}
template<class... T> int esp_event_handler_register(T...){return 0;}
int esp_wifi_set_mode(int){return 0;}
int esp_wifi_set_config(int,wifi_config_t*){return 0;}
int esp_wifi_start(){return 0;}
int esp_wifi_stop(){return 0;}
int esp_wifi_set_ps(int){return 0;}
int esp_wifi_connect(){return 0;}
esp_mqtt_client_handle_t esp_mqtt_client_init(esp_mqtt_client_config_t*){return reinterpret_cast<void*>(1);}
template<class... T> int esp_mqtt_client_register_event(T...){return 0;}
int esp_mqtt_client_start(void*){return 0;}
int esp_mqtt_client_stop(void*){return 0;}
const char* broker_uri;
int esp_mqtt_client_set_uri(void*,const char* uri){broker_uri=uri;return 0;}
int subscribe_result=1;
int esp_mqtt_client_subscribe(void*,const char*,int){return subscribe_result;}
int publications=0,publish_result=0;
int esp_mqtt_client_publish(void*,const char*,const char*,int,int qos,bool retain){
    assert(qos==0 && !retain);++publications;return publish_result;
}
''')
    source = Path("firmware/src/wireless.cpp").resolve().as_posix()
    executable = compile_cpp(tmp_path, f'#include "{source}"\n' + '''
int main(){
nvs_result=-1;assert(!motioncue::wireless_start("controller01"));
nvs_result=0;assert(motioncue::wireless_start("controller01"));
char line[1024];
auto drain=[](){Outbound msg;if(xQueueReceive(outgoing,&msg,0))publish_one(msg);};
auto connect=[](){
mqtt_event(nullptr,0,MQTT_EVENT_CONNECTED,nullptr);assert(!connected);
char granted=0;Event ack;ack.data=&granted;ack.data_len=1;
mqtt_event(nullptr,0,MQTT_EVENT_SUBSCRIBED,&ack);assert(connected);
};
connect();assert(motioncue::wireless_reset());assert(!motioncue::wireless_reset());
Event e;e.topic=const_cast<char*>(control_topic.c_str());e.topic_len=control_topic.size();
e.data=const_cast<char*>("first");e.data_len=e.total_data_len=5;
auto receive=[&](){mqtt_event(nullptr,0,MQTT_EVENT_DATA,&e);};
receive();assert(motioncue::wireless_control(line));assert(!strcmp(line,"first"));
e.retain=true;receive();assert(!motioncue::wireless_control(line));e.retain=false;
e.current_data_offset=1;receive();assert(!motioncue::wireless_control(line));e.current_data_offset=0;
e.total_data_len=8;receive();assert(!motioncue::wireless_control(line));e.total_data_len=5;
e.data_len=e.total_data_len=1024;receive();assert(!motioncue::wireless_control(line));
e.data_len=e.total_data_len=5;
e.topic_len=1;receive();assert(!motioncue::wireless_control(line));e.topic_len=control_topic.size();
char nul[5]={'a',0,'b','c','d'};e.data=nul;receive();assert(!motioncue::wireless_control(line));
e.data=const_cast<char*>("first");receive();now=400001;assert(!motioncue::wireless_control(line));
receive();e.data=const_cast<char*>("latest");e.data_len=e.total_data_len=6;receive();
assert(motioncue::wireless_control(line));assert(!strcmp(line,"latest"));
receive();mqtt_event(nullptr,0,MQTT_EVENT_DISCONNECTED,nullptr);connect();
assert(motioncue::wireless_reset());assert(!motioncue::wireless_control(line));
receive();assert(motioncue::wireless_control(line));
motioncue::wireless_send("status","{}");assert(publications==0);drain();assert(publications==1);
wifi_event(nullptr,0,WIFI_EVENT_STA_DISCONNECTED,nullptr);
motioncue::wireless_send("events","{}");assert(publications==1);
assert(motioncue::wireless_reset());connect();
motioncue::wireless_send("events","{}");assert(publications==1);
assert(motioncue::wireless_reset());publish_result=-1;
motioncue::wireless_send("status","{}");drain();assert(motioncue::wireless_reset());
assert(!connected);
subscribe_result=-1;mqtt_event(nullptr,0,MQTT_EVENT_CONNECTED,nullptr);assert(!connected);
subscribe_result=1;mqtt_event(nullptr,0,MQTT_EVENT_CONNECTED,nullptr);
char denied=char(0x80);Event ack;ack.data=&denied;ack.data_len=1;
mqtt_event(nullptr,0,MQTT_EVENT_SUBSCRIBED,&ack);assert(!connected);
assert(motioncue::wireless_reset());
Error error;error.error_type=MQTT_ERROR_TYPE_CONNECTION_REFUSED;error.connect_return_code=4;
Event refusal;refusal.error_handle=&error;mqtt_event(nullptr,0,MQTT_EVENT_ERROR,&refusal);
assert(!connected);publish_result=0;connect();assert(motioncue::wireless_reset());
motioncue::wireless_send("status","{}");drain();assert(connected);
motioncue::wireless_send("status","{}");now+=300001;drain();assert(publications==3);
assert(!strcmp(broker_uri,"mqtt://localhost"));
assert(!motioncue::wireless_poll(true));
now+=8000000;assert(!motioncue::wireless_poll(false));
assert(!strcmp(broker_uri,"mqtt://hotspot"));
now+=8000000;assert(motioncue::wireless_poll(false));
assert(!strcmp(broker_uri,"mqtt://localhost"));
delete controls;
delete outgoing;
}
''', includes=[tmp_path])
    run(executable, [])
