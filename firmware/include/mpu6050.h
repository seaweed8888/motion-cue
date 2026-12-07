#pragma once
#include <array>
#include <cmath>
#include <cstdint>

namespace motioncue {
inline std::array<float, 6> mpu6050_axes(const uint8_t* bytes) {
    std::array<float, 6> axes{};
    for (int i = 0; i < 6; ++i) {
        const int offset = i < 3 ? i * 2 : i * 2 + 2;
        int value = (int(bytes[offset]) << 8) | bytes[offset + 1];
        if (value >= 32768) value -= 65536;
        axes[i] = value * (i < 3 ? 9.80665f / 4096.f : 0.01745329252f / 65.5f);
    }
    return axes;
}

// Gravity tolerance allows the factory accelerometer offset seen on some breakouts (~1.6 m/s^2).
inline bool mpu6050_stationary(const std::array<float, 6>& axes,
                               const std::array<float, 3>& reference, bool compare) {
    float gravity = 0, rotation = 0, change = 0;
    for (int i = 0; i < 3; ++i) {
        gravity += axes[i] * axes[i];
        rotation += axes[i + 3] * axes[i + 3];
        change += (axes[i] - reference[i]) * (axes[i] - reference[i]);
    }
    return std::abs(std::sqrt(gravity) - 9.80665f) < 2.5f &&
           rotation < 0.15f * 0.15f && (!compare || change < 0.25f * 0.25f);
}
}
