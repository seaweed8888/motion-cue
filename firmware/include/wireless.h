#pragma once
#include <cstdint>

namespace motioncue {
bool wireless_start(const char* device);
void wireless_resume();
bool wireless_poll(bool host_live);
void wireless_stop();
// Called only by the application task; callbacks never touch gesture state.
bool wireless_reset();
bool wireless_control(char (&line)[1024]);
void wireless_send(const char* kind, const char* payload);
}
