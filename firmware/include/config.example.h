#pragma once
// Copy to ignored config.h, then fill in your private LAN settings before building.
#define MOTIONCUE_DEVICE_ID "controller01"
#define MOTIONCUE_WIRELESS 1
#define MOTIONCUE_WIFI_SSID "YOUR_2_4_GHZ_WIFI"
#define MOTIONCUE_WIFI_PASSWORD "YOUR_WIFI_PASSWORD"
#define MOTIONCUE_MQTT_URI "mqtt://192.168.1.100:1883"
#define MOTIONCUE_MQTT_USERNAME "motioncue"
#define MOTIONCUE_MQTT_PASSWORD "YOUR_BROKER_PASSWORD"
// Set MOTIONCUE_WIRELESS to 0 for USB serial. MPU6050: SDA=5, SCL=6.
