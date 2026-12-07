# ESP32-S3 + Adafruit MPU6050

Native ESP-IDF 6.x firmware. No Arduino libraries or PlatformIO needed.
The board runs the final five-class Random Forest from `models/FINAL/best.pkl`
and streams calibrated 100 Hz samples over Wi-Fi/MQTT or USB. Recording and
laptop inference remain available independently of device gesture events.

## Collection and deployment

Collect training data over USB with `MOTIONCUE_WIRELESS 0` and the Windows studio.
Train and evaluate on the laptop, then export the reviewed model to
`firmware/include/gesture_model.h`. Set `MOTIONCUE_WIRELESS 1` and rebuild/flash
for wireless inference. The ESP32 classifies gestures; the host receives events
and sends presentation keys. Wireless telemetry remains available for diagnostics.
A USB cable in wireless mode supplies power/logs, not the USB collection transport.

## Wireless setup

Use a private 2.4 GHz WPA2-Personal network or hotspot with device-to-device
traffic allowed. Captive portals and enterprise Wi-Fi are not supported here.

1. Copy `firmware/include/config.example.h` to `firmware/include/config.h`.
   Fill in the SSID, Wi-Fi password, broker URI, and broker credentials. The URI
   must use the laptop/broker's LAN IPv4 address, not `127.0.0.1`. Match
   `MOTIONCUE_DEVICE_ID` with the host's `device_id`. Keep `MOTIONCUE_WIRELESS 1`.
   `config.h` is ignored by Git; credentials are compiled into the firmware.
2. Start a LAN-accessible MQTT broker. The studio's automatic broker binds only
   to loopback, so it cannot serve an ESP32. For example, install Mosquitto and
   create an account with `mosquitto_passwd -c C:\mosquitto\passwords motioncue`
   (it prompts for the password; omit `-c` when updating an existing password file).
   Create `C:\mosquitto` first if needed, and use the installed executable's full
   path if Mosquitto is not on PATH. Create a broker config such as:

   ```text
   listener 1883 0.0.0.0
   allow_anonymous false
   password_file C:/mosquitto/passwords
   persistence false
   ```

   Start `mosquitto -c C:\mosquitto\motioncue.conf -v`, using the file you created.
   Allow inbound TCP 1883 on the laptop's private-network firewall, restricted
   to the local subnet. Do not expose it to the Internet. This setup uses plain
   MQTT on a trusted private LAN; passwords and messages are not TLS-encrypted.
   See the [Mosquitto configuration reference](https://mosquitto.org/man/mosquitto-conf-5.html).
3. Copy `monitoring/config.example.json` to `monitoring/config.json`. Set
   `broker` to the same LAN IPv4 address, `port` to 1883, `username` to
   `motioncue`, and `password` to the broker password. Keep `tls: false` for
   this configuration. The host config is ignored by Git.
4. Build and flash using the instructions below. Keep the sensor still during
   startup calibration, then run from the repository root:

   ```powershell
   .venv/Scripts/python -m monitoring.dashboard --config monitoring/config.json
   ```

   Turn on Presentation mode, focus the slideshow, twist to arm, then swipe.
   For the browser host instead, run
   `.venv/Scripts/python -m monitoring.app --config monitoring/config.json --enable-keyboard`
   and open `http://127.0.0.1:8765`. Run only one control host per device.

USB can supply power or diagnostic logs in wireless mode, but USB control frames
are ignored so two transports cannot compete for ownership. A USB power bank
can power an untethered demo. Wi-Fi and MQTT reconnect automatically; a disconnect
clears the session and requires a fresh disarmed handshake. In the studio, enable
Presentation mode again, then twist to rearm.
If connection fails, check broker reachability, credentials, firewall, and access
point client isolation. Logs never print the configured passwords. The board waits for its control-topic
subscription acknowledgement before accepting controls or publishing telemetry.
Connection refusals log the MQTT code (4: bad credentials; 5: not authorized).
Subscription failures name the control topic; correct broker permissions and
restart the board. Host refusals and rejected topics appear in the studio.

To use USB data instead, set `MOTIONCUE_WIRELESS 0` and rebuild/flash. Builds
without `config.h` also default to USB. `python main.py` remains the USB launcher.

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

The first build downloads the managed Espressif cJSON and MQTT components;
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

A separate acquisition task keeps sampling during USB or MQTT writes. Three samples
per batch go through a bounded queue; overflow drops data and leaves timestamp
gaps visible to the studio. Bad or missing batches must not be used for training.

At 100 Hz, three-sample batches take 30 ms instead of 50 ms, reducing the oldest
sample's batching wait from 40 to 20 ms. Wi-Fi power saving is disabled and MQTT
events publish immediately with QoS 0. The trained segmentation still needs
200 ms of quiet to finish a gesture; shortening that would change model inputs.
These are configured timings, not measured end-to-end wireless latency.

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

The checked-in `gesture_model.h` is exported from `models/FINAL/best.pkl`:
20 trees, maximum depth 5, 55 features, five classes, threshold 0.4. To regenerate
from the repository root before building:

```powershell
.venv/Scripts/python -m training.export_model models/FINAL/best.pkl --output firmware/include/gesture_model.h
```

The verified ESP-IDF 6.0.2 three-sample wireless build is 961,824 bytes, leaving 86,752 bytes
in the current 1 MiB app partition. Check `idf.py size` after further changes;
see the [dated build and test results](../docs/reports/experiments.md#final-model-and-wireless-build--2026-12-06).

The native studio sends keys only with Presentation mode enabled. Selecting a
laptop model does not change the firmware model. Real-board calibration, axis
direction, wireless recovery and recognition accuracy still need a physical trial.
