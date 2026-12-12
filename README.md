# Motion Cue

**A handheld gesture controller for Windows presentations.** Twist to arm it, then swipe left or right to change slides. An ESP32-S3 reads motion from an MPU6050 and classifies gestures on the device. The Windows dashboard shows what the controller sees and lets you review and record sensor data.

[Quick start](#quick-start) · [Hardware setup](firmware/README.md) · [Training pipeline](training/README.md)

![Motion Cue dashboard showing Swipe right, Presentation mode on, and a 100 Hz telemetry stream](docs/previews/dashboard-live.png)

*Presentation mode with simulated controller events and synthetic IMU telemetry over loopback TCP.*

## Quick start

On Windows, use Python 3.13 to set up and launch the dashboard from PowerShell.

```powershell
git clone https://github.com/seaweed8888/motion-cue.git
cd motion-cue
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r monitoring/requirements.txt
.\.venv\Scripts\python.exe -m monitoring.dashboard --config monitoring/config.example.json
```

To try gesture routing without a board, run the controller simulator in a second PowerShell window from the repository root. Have both terminals ready so the simulator can connect before the dashboard switches to USB discovery.

```powershell
.\.venv\Scripts\python.exe shared/examples/simulate.py
```

Type `swipe_right` to see an event in the dashboard. Type `twist` to turn Presentation mode on, then type it again to turn it off. While armed, swipes send arrow keys to the focused window. The simulator sends gesture events. A connected controller supplies the IMU telemetry for live motion and recording.

## Connect a controller

Follow the [firmware guide](firmware/README.md) to wire and flash an ESP32-S3 with an Adafruit MPU6050. Start with USB for calibration and data collection, or follow the [Wi-Fi setup](firmware/README.md#wireless-setup) for untethered presentation control.

| Connection | Dashboard command |
| --- | --- |
| USB | `.\.venv\Scripts\python.exe -m monitoring.dashboard --serial` |
| Wi-Fi | `.\.venv\Scripts\python.exe -m monitoring.dashboard --config monitoring/config.json` |

Keep the controller still during startup calibration. Presentation mode starts disarmed. Focus the slideshow, twist to arm slide keys, and twist again to disarm. For a terminal-only host, run `.\.venv\Scripts\python.exe main.py`. See the [Windows host guide](monitoring/README.md) for port selection, connection recovery, and model loading.

## Inside Motion Cue

| Component | What it does |
| --- | --- |
| [Firmware](firmware/) | ESP-IDF C++ firmware samples six-axis motion at 100 Hz, segments gesture windows, and runs the exported Random Forest. The board can send gesture events and telemetry to the host over Wi-Fi TCP with TLS. |
| [Windows studio](monitoring/) | A native PySide6 dashboard visualizes motion, sample timing, and recent predictions. It routes armed gestures to the focused slideshow and can run local inference from live telemetry. |
| [Training and export](training/) | The Python pipeline extracts 55 features per window, splits data by session, and compares Random Forest variants. It exports the selected model to a C header for on-device inference. See the [bundled model](models/README.md). |

![Motion Cue dashboard comparing a recorded Twist label with the model's Other prediction](docs/previews/dashboard-capture.png)

*Hard-example review with the bundled model and synthetic replay. The studio can save a misclassified gesture for retraining after the operator confirms its label.*

## Verification

The test suite covers USB and TCP handling, dashboard workflows, and Python/C++ feature and model parity. Run it from the repository root. Native checks require a C++ toolchain, such as Microsoft C++ Build Tools on Windows.

```powershell
.\.venv\Scripts\python.exe -m pip install -r monitoring/requirements.txt -r training/requirements.txt -r tests/requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Motion Cue is a prototype. Physical wireless reliability and end-to-end recognition still need board validation. AI-assisted development was used for parts of the implementation and tests.
