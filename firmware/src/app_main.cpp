#include "motioncue.h"
#include <stdio.h>

extern "C" void app_main() {
    constexpr const char* tag = "motioncue";
    motioncue::Session session;
    session.disconnect();
    printf("%s: Motion Cue ESP32-S3: disarmed\n", tag);
    if (!motioncue::imu_begin()) {
        printf("%s: IMU driver is not configured; gesture control is disabled\n", tag);
        return;
    }
    printf("%s: Acquisition and MQTT transport are not integrated; staying disarmed\n", tag);
}
