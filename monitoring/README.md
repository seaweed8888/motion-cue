# Windows host

Use USB for training-data collection and Wi-Fi/MQTT for deployed inference.
Collection uses `MOTIONCUE_WIRELESS 0`; wireless use requires rebuilding and
flashing with `MOTIONCUE_WIRELESS 1`.

For wireless presentation control, follow the [wireless setup](../firmware/README.md#wireless-setup),
then run `python -m monitoring.dashboard --config monitoring/config.json`.
The broker must listen on a LAN interface; the automatic loopback broker cannot
accept connections from the board. The ESP32 firmware performs classification
using `models/FINAL/best.pkl` exported as C. To use a laptop model for
presentation instead, select it and click **Load model**. Twist to turn
Presentation mode on or off with either model. Gesture detection runs in both states.

For the ESP32-S3 with Adafruit MPU6050 (SDA GPIO5 / SCL GPIO6), follow the
[firmware wiring and flash guide](../firmware/README.md), install the requirements,
then run `python monitoring/dashboard.py --serial` from the repository root to
auto-detect a single supported adapter without waiting for Wi-Fi. Use `--serial COM5`
to select the port explicitly. Close the flash monitor,
press RESET, and keep the IMU still for startup calibration. USB streams directly
into the studio without a broker. It retries disconnections and invalidates
interrupted recordings. Use this USB path for ordinary takes and hard examples.
In the dashboard, choose **USB only** under **Connection & health** to switch to
USB immediately and use it on future launches. Choose **Automatic**
to restore wireless fallback. The selector is disabled during an active take.
With no transport option, the dashboard tries the primary MQTT broker in
`config.json` if present. An optional `fallback` object can override `broker`
and specify a saved Windows `wifi_profile`. The dashboard requests that profile
and tries its broker if the primary route fails. Fresh controller status keeps
Wi-Fi available for controller gestures even without live telemetry. Laptop
inference requires live telemetry. The dashboard switches to USB when neither
wireless route works. The right-side **Transport** row shows the selected route.
If USB also loses telemetry, the dashboard returns to the wireless routes.

Install `monitoring/requirements.txt`, then run `python monitoring/dashboard.py`
or `python -m monitoring.dashboard` from the repository root. This opens a native
PySide6/Qt studio, maximized on launch with normal title-bar window controls.
Model and recording controls sit on the
left, gesture motion and live inference in the center, and health on the right.
You can also run `python dashboard.py` from this folder; its default
config path does not depend on the working directory. Closing the window stops
the MQTT listener and any local broker started by this dashboard.
For plain loopback addresses (`127.0.0.1`, `localhost` or `::1`), the dashboard
reuses an existing listener or starts its bundled Python MQTT broker in the
background. No separate Mosquitto installation is needed. An existing broker
is left running when the window closes. Startup failures appear in the dashboard. Broker refusals and rejected subscriptions
show the cause or topic. The host becomes ready only after its subscriptions are
accepted. Any MQTT disconnect immediately invalidates an active take, including
reconnects between UI refreshes.
Remote brokers require separate configuration.
The requirements use PySide6-Essentials, which includes Qt Widgets without the
unused Qt add-ons and web engine.

The native studio sends keys for swipes only when Presentation mode is armed. Esc leaves fullscreen and F11 toggles it.
Selected model, inference thresholds, recording user and last session name are
remembered locally. On a shared laptop, launch `python -m monitoring.dashboard
--user partner1` to set the recording user. Without `--user`, the studio uses
the last saved recording user or the Windows account name.
Place trusted training `.pkl` artifacts under `models/` and use **Refresh library**
to find them. Select a model and click **Load model** to approve its current
contents. It starts live inference as soon as telemetry arrives. **Start session**
is for saving recordings. The studio
remembers the approved SHA-256 fingerprint. A file changed at the same path
requires fresh approval before loading. Live inference uses the same 55-feature extraction and
streaming segmentation as training; the confidence and onset controls affect
laptop inference only. They do not rewrite the model or device firmware. The
model's rejection threshold is the reset default. A fixture model is identified
as such, and synthetic telemetry remains marked synthetic in saved recordings.

The gesture ball follows gravity-compensated acceleration and gyroscope rotation,
then smoothly returns to center after 120 ms of rest. Translation uses sensor Y
for horizontal and sensor X for vertical movement; roll/yaw move horizontally
and pitch vertically. Motion is bounded and damped to limit drift. This is an
approximate 2D gesture trace, not a measured hand position. Start with the IMU
still so its initial gravity reference is stable. Holding a tilt settles back
to center. Without
fresh telemetry, the ball returns to center, turns gray and its trail clears.
The left inspector has a steady gray background. The ball and health readings
show telemetry state. Errors remain red. The native
Windows title bar stays visible; there is no extra in-app header.
Health includes broker and device state, telemetry freshness, actual timestamp
sample rate, expected rate, gap/invalid-batch counts, inference skips and recent predictions.
No values are fabricated when a sensor or trained model is absent.

Motion processes every validated sample and reads the newest position on a separate precise 16 ms display timer;
it does not wait for the 80 ms health refresh or ease toward old readings. The
trail fades independently and the instrument stops repainting once stationary.
Model discovery/loading and recording saves run in background workers. Prediction
runs outside the telemetry lock, with at most one waiting gesture window. Under
overload, older waiting windows are replaced and counted as Inference skips;
raw samples remain intact for recording. Results from an old model, threshold
configuration or connection are ignored. Results over two seconds old are ignored.
Display timing is best effort: device batching, USB/MQTT, OS scheduling and display
refresh add latency beyond the desktop timer.

### Data collection

Connect over USB and choose **Pre-model Data** to record without a model, using the same raw format
as `training.collect`: metadata, samples, synthetic flag, and empty boundaries.
Start a session, Record, Stop, then Save take. Files go to
`data/<session>/raw/recording-<id>.json`. Add labeled boundaries before preprocessing.
Captures stop after 300 seconds; gaps or disconnects invalidate the take.

### Hard example mining

For USB development captures, load a laptop model, then choose **Hard Example Mining** in **Data collection**.
Enter a session name, click **Start session**, then press **V** to record one
gesture. Start still,
let the controller settle after the gesture, and press **C** to stop. The studio
prefills the prediction from live inference on the exact window it classified.

Review the **Actual label** against the read-only **Inferred label**. Only the
actual label can be edited. **S** saves a mismatch, **X** discards the take, and **Q** closes the
studio. The session field keeps ordinary typing. Matching labels leave Save
disabled. Use **Pre-model Data** for baseline recordings.

Use **End session** when finished. The episode list appears after the first save
or when reopening a session with saved episodes. It scrolls by wheel or keyboard.
If a save fails, the take stays open for a retry. A requested close waits for an
in-progress save. The device must supply calibrated SI-unit batches over USB or,
for MQTT sources, publish them to `motioncue/<device_id>/telemetry`.

Each saved mismatch goes into `data/<session>/processed/hard_examples/` as a
separate JSON file containing the detected window, reviewed labels, and the
original model prediction. A take needs exactly one detected gesture and a completed
live prediction. See the [training guide](../training/README.md#hard-examples-and-warm-start)
to replay these windows.

### Presentation testing

Run `python monitoring/dashboard.py --config monitoring/config.example.json`
and `python shared/examples/simulate.py` to exercise twist and swipe events over
loopback MQTT. A twist arms keyboard output on Windows, so focus the app you
intend to control before running the simulator.

## Local wireless broker

Create a dedicated broker certificate with OpenSSL in a private directory:

```powershell
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -sha256 -nodes -days 3650 -subj /CN=motioncue-broker -addext subjectAltName=DNS:motioncue-broker -keyout broker-key.pem -out broker.pem
```

In ignored `monitoring/config.json`, set `start_local` and `tls` to `true`.
Set `tls_cert` and `tls_key` to the certificate and private key paths. Supply
distinct `username`/`password` and `device_username`/`device_password` pairs.
Only the dashboard can publish controls, and only the controller can publish
telemetry and events. Keep firewalls scoped to the controller and TCP port 1883.

Use `wifi_interface` (usually `Wi-Fi`) and the primary SSID as `network_name`
to bind to the adapter's current IPv4 address and announce it on UDP port 1884.
The `fallback.wifi_profile` supplies the saved Windows profile and SSID for the
alternate network. The board verifies the broker certificate after discovery.
When Windows is already connected to either configured network, the launcher
tries that network first before switching profiles.

## 67 gesture effect

Label ID 4 is `67`. Record reviewed examples of the gesture, include it in each
training/validation/test split, and train a new five-class model. Existing
four-class models still load but cannot recognize `67`.

In the desktop studio, a confident `67` prediction briefly displays a transparent
PNG of light-blue Arial Bold “6 7” at screen center for 800 ms. The digits move
vertically in opposite directions, up to about 43 pixels each, while the overlay stays
centered.
It does not take focus or send keys. Windows animation preferences are respected.
Armed device events also trigger the effect. Export and flash the new model and
firmware to recognize the gesture on the controller.

