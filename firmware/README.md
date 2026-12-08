# ESP32-S3 + Adafruit MPU6050

Native ESP-IDF 6.x firmware. No Arduino libraries or PlatformIO needed.
The board runs the final five-class Random Forest from `models/FINAL/best.pkl`
and streams calibrated 100 Hz samples over Wi-Fi or USB. Recording and
laptop inference remain available independently of device gesture events.

## Collection and deployment

Collect training data over USB with `MOTIONCUE_WIRELESS 0` and the Windows studio.
Train and evaluate on the laptop, then export the reviewed model to
`firmware/include/gesture_model.h`. Set `MOTIONCUE_WIRELESS 1` and rebuild/flash
for wireless inference. The ESP32 classifies gestures; the host receives events
and sends presentation keys. Wireless telemetry remains available for diagnostics.
The wireless build can also stream over USB when neither wireless profile works.

## Wireless setup

Use a private 2.4 GHz WPA2-Personal network or hotspot with device-to-device
traffic allowed. Captive portals and enterprise Wi-Fi are not supported here.

1. Create a dedicated TLS certificate named `motioncue-host` and set up the
   [Windows listener](../monitoring/README.md#wireless-listener).
2. Copy `firmware/include/config.example.h` to ignored `firmware/include/config.h`.
   Set the Wi-Fi credentials, the laptop's IPv4 address in `MOTIONCUE_TCP_HOST`,
   and the matching `MOTIONCUE_TCP_TOKEN`. Set `MOTIONCUE_TCP_PORT` to match the
   host port. Match `MOTIONCUE_DEVICE_ID` with the host's `device_id`. Put the
   host certificate in `MOTIONCUE_TCP_CA` as a PEM string with newline escapes.
   For a certificate with a different DNS name, set `MOTIONCUE_TCP_SERVER_NAME`.
   Discovery can find the laptop when its address changes. Keep the configured
   IPv4 address for networks that block broadcasts.

3. Build and flash using the instructions below. Keep the sensor still during
   startup calibration, then run from the repository root:

   ```powershell
   .venv/Scripts/python -m monitoring.dashboard --config monitoring/config.json
   ```

   Focus the slideshow, twist to turn on Presentation mode, then swipe.

Wireless firmware tries the primary network, then the optional fallback network
from `config.h`. After one failed pass, it can accept a USB host while it
continues looking for Wi-Fi. When USB stops receiving host pulses, the controller
releases it and tries Wi-Fi again. A USB power bank can power an untethered demo. A disconnect
clears the session and requires a fresh disarmed handshake. The studio restores
Presentation mode after a reconnect within 60 seconds. After a longer
disconnect, twist to turn it on again.
If connection fails, check the laptop address, certificate, controller token,
firewall, and access point client isolation. Connection and authentication
errors appear in the studio or on the board console.

For a dedicated USB build, set `MOTIONCUE_WIRELESS 0` and rebuild/flash. Builds
without `config.h` also default to USB. The dashboard command
`python monitoring/dashboard.py --serial` goes directly to USB.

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
- Set **Main task stack size** to **8192 bytes**, matching `sdkconfig.defaults`.
  Older `sdkconfig` files may retain 3584; the larger stack covers JSON, feature
  extraction and wireless control handling.

The first build downloads the managed Espressif cJSON component;
`dependencies.lock` records the resolved versions. The optional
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
USB mode needs no network credentials. Omit `--serial` to allow Wi-Fi.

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

A separate acquisition task keeps sampling during USB or TCP writes. Three samples
per batch go through a bounded queue; overflow drops data and leaves timestamp
gaps visible to the studio. Bad or missing batches must not be used for training.

At 100 Hz, three-sample batches take 30 ms instead of 50 ms, reducing the oldest
sample's batching wait from 40 to 20 ms. Wi-Fi power saving is disabled. The
network task sends events as soon as the connection can accept them. The trained segmentation still needs
200 ms of quiet to finish a gesture; shortening that would change model inputs.
These are configured timings, not measured end-to-end wireless latency.

USB and Wi-Fi carry newline-delimited JSON with `kind` set to
`telemetry`, `status`, or `events`. Host control pulses use the existing session
and lease fields. Boot starts disarmed; loss of pulses disarms after 1200 ms,
and a new host session clears pending gesture capture. Telemetry runs while disarmed.

The label map is 0 `other`, 1 `swipe_left`, 2 `swipe_right`, 3 `twist`, and
4 `67`. Twist toggles armed mode. The firmware reports each detected label
with its armed state. The host suppresses disarmed swipes and `67`. An accepted
`67` event displays the host effect without sending a key. Exported headers
support four or five classes. Legacy headers without a class-count macro default
to four.

The checked-in `gesture_model.h` is exported from `models/FINAL/best.pkl`:
20 trees, maximum depth 5, 55 features, five classes, threshold 0.4. To regenerate
from the repository root before building:

```powershell
.venv/Scripts/python -m training.export_model models/FINAL/best.pkl --output firmware/include/gesture_model.h
```

The verified ESP-IDF 6.0.2 three-sample wireless build is 961,824 bytes, leaving 86,752 bytes
in the current 1 MiB app partition. Check `idf.py size` after further changes.

The native studio sends keys only with Presentation mode enabled. Selecting a
laptop model does not change the firmware model. Real-board calibration, axis
direction, wireless recovery and recognition accuracy still need a physical trial.
