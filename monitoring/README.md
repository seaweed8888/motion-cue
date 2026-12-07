# Windows host

Use USB for training-data collection and Wi-Fi/MQTT for deployed inference.
Collection uses `MOTIONCUE_WIRELESS 0`; wireless use requires rebuilding and
flashing with `MOTIONCUE_WIRELESS 1`.

For wireless presentation control, follow the [wireless setup](../firmware/README.md#wireless-setup),
then run `python -m monitoring.dashboard --config monitoring/config.json`.
The broker must listen on a LAN interface; the automatic loopback broker cannot
accept connections from the board. The ESP32 firmware performs classification
using `models/FINAL/best.pkl` exported as C; the studio model selector only
changes laptop inference. Enable Presentation mode and twist to arm.

For the ESP32-S3 with Adafruit MPU6050 (SDA GPIO5 / SCL GPIO6), follow the
[firmware wiring and flash guide](../firmware/README.md), install the requirements,
then run `python -m monitoring.dashboard --serial COM5` with the board's port.
`--serial` alone auto-detects a single supported adapter. Close the flash monitor,
press RESET, and keep the IMU still for startup calibration. USB streams directly
into the studio without a broker. It retries disconnections and invalidates
interrupted recordings. Use this USB path for ordinary takes and hard examples.
Omit `--serial` and supply the LAN broker config for wireless inference.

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
Remote brokers and TLS/username/password configurations still require a separately
configured broker; automatic startup never replaces those with an anonymous server.
The requirements use PySide6-Essentials, which includes Qt Widgets without the
unused Qt add-ons and web engine.

The native studio injects keys only when Presentation mode is enabled on the right. Esc leaves fullscreen and F11 toggles it.
Selected model, inference thresholds, recording user and last session name are
remembered locally. On a shared laptop, launch `python -m monitoring.dashboard
--user partner1` to set the recording user. Without `--user`, the studio uses
the last saved recording user or the Windows account name.
Place trusted training `.pkl` artifacts under `models/` and use Refresh model
library to find them. Select a model to approve its current contents. The studio
remembers the approved SHA-256 fingerprint. A file changed at the same path
requires fresh approval before loading. Live inference uses the same 55-feature extraction and
streaming segmentation as training; the confidence and onset controls affect
laptop testing only. They do not rewrite the model or device firmware. The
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
The left inspector also turns gray when telemetry is inactive. Gray means off
or idle; orange means active/live/recognized. Errors remain red. The native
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

### Browser presentation host (MQTT)

The wireless firmware runs the exported classifier and publishes gesture events
over MQTT. The browser host consumes those events, not the studio’s laptop
predictions. `--serial COM5` remains available for optional USB presentation checks.

The separate browser host supports native Windows key
injection using SendInput; it is disabled unless `--enable-keyboard` is supplied.
No browser extension or administrator rights are needed for ordinary desktop
apps. Elevated foreground apps may reject input from a normal process.
One press/release pair is sent immediately per accepted swipe.

Copy config.example.json to config.json and pass `--config monitoring/config.json`.
For network MQTT sources, use an authenticated broker on the laptop. Bind the broker
to the laptop LAN address, allow the port only on the private network firewall,
and give the device write access to its status/events/telemetry and read access
to its control topic. Give the host the inverse rights. Keep passwords in ignored
config files. TLS is supported with the system CA store (`tls: true`).

The optional browser dashboard supports `--serial COM5` for USB. In MQTT mode,
`python -m monitoring.app --config monitoring/config.json` requires a separate
MQTT broker and binds its HTTP server only to 127.0.0.1,
uses same-origin request tokens for mutations,
and streams bounded history through SSE. No remote hosting or database.
The native dashboard calls the shared router directly and starts no HTTP server.
Run one host at a time so gestures are not processed twice.
The browser dashboard accepts only arrows, PageUp, PageDown and Space for mappings.
Mappings are not persisted.

Run `python shared/examples/simulate.py` with the browser host in dry-run mode
to exercise twist, swipes and other events. Its interactive menu does not expose
`67`. Never count manual fixture
events as recognized gestures. Focus the slideshow before actual use.

## 67 gesture effect

Label ID 4 is `67`. Record reviewed examples of the gesture, include it in each
training/validation/test split, and train a new five-class model. Existing
four-class models still load but cannot recognize `67`.

In the desktop studio, a confident `67` prediction briefly displays a transparent
PNG of light-blue Arial Bold “6 7” at screen center for 800 ms. The digits move
vertically in opposite directions, up to 36 pixels each, while the overlay stays
centered.
It does not take focus or send keys. Windows animation preferences are respected.
Armed device events also trigger the effect; the browser host displays it inside
its page and respects reduced-motion preferences. Export and flash the new model
and firmware to recognize the gesture on the controller.

