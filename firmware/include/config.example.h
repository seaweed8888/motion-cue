#pragma once
// Copy to ignored config.h, then fill in your private LAN settings before building.
#define MOTIONCUE_DEVICE_ID "controller01"
#define MOTIONCUE_WIRELESS 1
#define MOTIONCUE_WIFI_SSID "YOUR_2_4_GHZ_WIFI"
#define MOTIONCUE_WIFI_PASSWORD "YOUR_WIFI_PASSWORD"
#define MOTIONCUE_MQTT_URI "mqtts://192.168.1.100:1883"
#define MOTIONCUE_MQTT_USERNAME "motioncue-device"
#define MOTIONCUE_MQTT_PASSWORD "YOUR_CONTROLLER_PASSWORD"
// Define MOTIONCUE_MQTT_CA as a C string containing the PEM certificate for motioncue-broker.
// #define MOTIONCUE_MQTT_DISCOVERY 1
// Optional second Wi-Fi network and laptop broker address.
// #define MOTIONCUE_FALLBACK_WIFI_SSID "YOUR_2_4_GHZ_HOTSPOT"
// #define MOTIONCUE_FALLBACK_WIFI_PASSWORD "YOUR_HOTSPOT_PASSWORD"
// #define MOTIONCUE_FALLBACK_MQTT_URI "mqtts://192.168.2.100:1883"
// Wireless builds can fall back to USB. Set MOTIONCUE_WIRELESS to 0 for USB-only.
