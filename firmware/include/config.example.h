#pragma once
// Copy to ignored config.h, then fill in your private LAN settings before building.
#define MOTIONCUE_DEVICE_ID "controller01"
#define MOTIONCUE_WIRELESS 1
#define MOTIONCUE_WIFI_SSID "YOUR_2_4_GHZ_WIFI"
#define MOTIONCUE_WIFI_PASSWORD "YOUR_WIFI_PASSWORD"
#define MOTIONCUE_TCP_HOST "192.168.1.100"
#define MOTIONCUE_TCP_PORT 8765
#define MOTIONCUE_TCP_TOKEN "YOUR_RANDOM_CONTROLLER_TOKEN"
// Define MOTIONCUE_TCP_CA as a C string containing the PEM certificate for motioncue-host.
// #define MOTIONCUE_TCP_DISCOVERY 0  // Optional: use configured addresses only.
// Optional second Wi-Fi network and laptop address.
// #define MOTIONCUE_FALLBACK_WIFI_SSID "YOUR_2_4_GHZ_HOTSPOT"
// #define MOTIONCUE_FALLBACK_WIFI_PASSWORD "YOUR_HOTSPOT_PASSWORD"
// #define MOTIONCUE_FALLBACK_TCP_HOST "192.168.2.100"
// Wireless builds can fall back to USB. Set MOTIONCUE_WIRELESS to 0 for USB-only.
