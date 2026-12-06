# ESP32-S3 + Adafruit MPU6050

Native ESP-IDF 6.x firmware. No Arduino libraries or PlatformIO needed.
The board streams calibrated 100 Hz samples to the existing Windows studio over
USB. Recording and laptop inference work without a firmware model or Wi-Fi.

## Wiring

Disconnect power before wiring. Use the GPIO numbers printed on your ESP32-S3:

| Adafruit MPU6050 | ESP32-S3 |
| --- | --- |
| VIN | 3V3 |
| GND | GND |
| SDA | GPIO 5 |
| SCL | GPIO 6 |

INT is not required. AD0 can stay at its default; the driver checks both 0x68
and 0x69 and verifies WHO_AM_I. Sensor axes follow the breakout markings. Keep
the same mounting and grip when recording and using a trained model.
See [Adafruit pinouts](https://learn.adafruit.com/mpu6050-6-dof-accelerometer-and-gyro/pinouts).

## Build and flash

Open EIM → Manage Installations → Open Dashboard → Open IDF Terminal for
ESP-IDF 6.x. Connect the board and identify its COM port in Device Manager.

```powershell
cd C:\Repos\motion-cue\firmware
idf.py menuconfig
idf.py build
idf.py -p COM5 flash
```

In menuconfig, check the board's flash size/mode and **Component config →
ESP System Settings → Channel for console output** (the exact menu placement
can vary by SDK version):

- The default uses the board's **USB-to-UART** connector, UART0 on GPIO43/44,
  at **460800 baud**. Select the connector marked UART if your board has two.
- For the ESP32-S3's **native USB** connector (GPIO19/20), select **USB
  Serial/JTAG Controller** as the primary console. Secondary USB output alone
  cannot receive host control messages. Flashing over native USB does not by
  itself select it as the firmware console.
- Keep the FreeRTOS tick rate at **1000 Hz**. Existing `sdkconfig` files override
  defaults; check this and the 460800 UART baud rate if upgrading an old build.

The first build downloads the pinned Espressif cJSON component. The optional
Makefile still provides `make build` and `make flash PORT=COM5`.

## Connect the studio

From the repository root, install the updated monitoring requirements, then:

```powershell
.venv/Scripts/python -m pip install -r monitoring/requirements.txt
.venv/Scripts/python -m monitoring.dashboard --serial COM5
```

Use your actual COM port. `--serial` without a port auto-detects a single
Espressif, CP210x, CH34x or FTDI adapter; with multiple adapters, specify the
port explicitly. Close `idf.py monitor` and other serial terminals first.
USB mode starts no broker and needs no network credentials. The host's existing
MQTT mode remains available when `--serial` is omitted.

Press RESET and keep the sensor still for at least two seconds. Calibration
retries motion for up to 30 seconds; failure stops acquisition and prints a
wiring/stillness message on the console. Fix the cause and press RESET again.
After calibration, the studio should show Controller connected, fresh telemetry,
and approximately 100 Hz. Choose Pre-model Data to record without a model.
The connection retries after unplug/replug; interrupted takes are invalidated.
Use `idf.py -p COM5 monitor` for diagnostics while the studio is closed.

## Sampling and control

The MPU6050 uses +/-8g acceleration, +/-500 degrees/s rotation, a 44 Hz low-pass
filter and 100 Hz output. Startup calibration estimates stationary gyro bias,
checks acceleration magnitude and movement, and preserves gravity. Axes stay in
the sensor frame; verify physical axis signs against your mounting before collecting
training data. Output is m/s² and rad/s, timestamped at acquisition.

A separate acquisition task keeps sampling during serial writes. Five samples
per batch go through a bounded queue; overflow drops data and leaves timestamp
gaps visible to the studio. Bad or missing batches must not be used for training.

USB carries newline-delimited JSON with the existing
[protocol envelopes](../docs/reference/mqtt-protocol.md) plus `kind` set to
`telemetry`, `status`, or `events`. Host control pulses use the existing session
and lease fields. Boot starts disarmed; loss of pulses disarms after 1200 ms,
and a new host session clears pending gesture capture. Telemetry runs while disarmed.

The label map is 0 `other`, 1 `swipe_left`, 2 `swipe_right`, 3 `twist`, and
4 `67`. Twist toggles armed mode. Swipes and `67` pass through only while armed;
rejected/disarmed gestures report `other`. An accepted `67` event displays the
host effect without sending a key. Exported headers support four or five
classes; legacy headers without a class-count macro default to four.

`gesture_model.h` is still a reject-all placeholder. Export a reviewed real-data
model to enable firmware gesture recognition. The native studio never sends keys.
Wi-Fi/MQTT device transport is not implemented. Real-board sampling, calibration,
axis direction and recognition accuracy still require a hardware trial.
