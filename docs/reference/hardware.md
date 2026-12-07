# Implemented hardware and pending checks

The firmware targets ESP32-S3 and an Adafruit MPU6050 breakout. The exact
development-board model, revision and flash configuration still need confirmation
on the connected board. Use USB power initially.

| Connection | Firmware wiring |
|---|---|
| MPU6050 VIN | ESP32-S3 3V3 |
| MPU6050 GND | ESP32-S3 GND |
| MPU6050 SDA | GPIO5 |
| MPU6050 SCL | GPIO6 |
| INT | Not used; data-ready status is polled |
| I2C address | Probe 0x68, then 0x69; verify device identity |

The driver uses a 400 kHz I2C bus, 100 Hz output, ±8g acceleration,
±500 degrees/s rotation and a 44 Hz low-pass filter. Calibration requires 200
consecutive stationary samples, with a 30-second retry limit. It subtracts gyro
bias and retains gravity. Samples use SI units and seconds since calibration.

In USB mode the primary console carries JSON. UART mode defaults to 460800 baud;
native USB boards must select USB Serial/JTAG as the primary console. See the
[build, flash and connection guide](../../firmware/README.md) and
[wiring diagram](../wiring.svg). Wireless mode uses 2.4 GHz Wi-Fi and MQTT to a
LAN broker; USB remains available for power and diagnostic logs.

Twist toggles arm/disarm in code. A trained model is required for gesture
recognition; the committed header contains `models/FINAL/best.pkl`. Telemetry and raw
recording work without a model.

Before collecting a real dataset, verify wiring against the board markings,
stationary calibration, sensor axis signs, actual sample timing and unplug/replug
recovery. Keep the mounting and grip marked for both partners. No arbitrary-grip
support or measured physical accuracy is claimed. These hardware checks remain
pending; software tests do not establish them.
