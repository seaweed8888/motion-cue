# Motion Cue

Motion Cue is an ESP32-S3 gesture controller in development for Windows
presentations. Implemented gesture logic uses twist to arm or disarm and left/right swipes
to send mapped keys while armed. Label `67` triggers a visual effect. Recognition
uses the final five-class model exported from `models/FINAL/best.pkl`.

The Windows dashboard and model training pipeline are implemented.
The ESP-IDF firmware reads an Adafruit MPU6050 on SDA GPIO5 / SCL GPIO6,
calibrates gyro bias at startup, and streams 100 Hz data over USB or Wi-Fi/MQTT.
See the [wiring and wireless setup guide](firmware/README.md). Wireless mode uses
a broker on your private LAN and runs gesture classification on the ESP32-S3.
The final model is marked non-synthetic; physical wireless reliability and
end-to-end recognition still require a board trial.

## Workflow: USB collection, wireless inference

Collect training data over USB with `MOTIONCUE_WIRELESS 0` and the studio's
**Pre-model Data** mode. Label, train, evaluate, and export on the laptop.
Then set `MOTIONCUE_WIRELESS 1`, configure Wi-Fi/MQTT, and rebuild/flash.
The ESP32 runs the exported model and sends gesture events wirelessly to the host.
A laptop model can also drive presentations from live telemetry.
The wireless build can fall back to USB after trying its configured Wi-Fi networks.

## Present wirelessly

Follow [wireless setup](firmware/README.md#wireless-setup) to configure the board,
start a LAN-accessible broker, and flash the final model. Then run:

```powershell
.venv/Scripts/python -m monitoring.dashboard --config monitoring/config.json
```

Focus your slideshow and twist to turn on Presentation mode. Use one host
at a time. The board needs power from a suitable USB supply or power bank;
it no longer needs a USB data connection to the laptop.

## Optional USB presentation check

Set `MOTIONCUE_WIRELESS 0` in the firmware config and rebuild/flash for USB data.
Run `python monitoring/dashboard.py --serial` on Windows after installing
`monitoring/requirements.txt`. Use `--serial COM5` to select a specific port.
Focus PowerPoint or your slideshow and twist to turn on **Presentation mode**
at the top right. Left/right swipes send arrow keys while armed. Twist again
to turn it off. The dashboard shows detected gestures in both modes.
Presentation mode starts off. An interruption pauses slide keys and leaves
Presentation mode on for up to 60 seconds while the controller reconnects.
Close other serial apps before launching.

Click **Load model** to run live inference as soon as telemetry arrives.
Presentation mode uses the loaded model or the exported firmware model when
no production laptop model is loaded. Start a recording session only to
collect training data.

## Run without a dashboard

Run `.venv/Scripts/python main.py` from the repository root for presentations.
It loads `models/FINAL/best.pkl`, tries Wi-Fi before USB, and prints each
classification with the current Presentation mode and connection in the terminal. Twist to
arm or disarm slide keys. A detected **67**
plays the desktop overlay in either state. Press Ctrl+C to exit. You can select
a USB port with `--serial COM5` or a trusted production model with `--model`.
If the controller disconnects, slide keys pause and resume on fresh gestures
if it reconnects within 60 seconds.
Close the dashboard before running `main.py`. The two apps share one
controller connection per laptop.

## Run the Windows studio

From the repository root, using Python 3.13 in PowerShell:

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r monitoring/requirements.txt
.venv/Scripts/python monitoring/dashboard.py
```

With the flashed ESP32 connected, close the flash monitor before opening the dashboard.
The dashboard tries Wi-Fi/MQTT first using `monitoring/config.json` when available.
The dashboard can keep Wi-Fi for controller gestures while controller status is
fresh. Laptop inference needs live telemetry. If Wi-Fi is unavailable, the
dashboard switches to USB and auto-detects a single supported adapter. The
right-side **Transport** row shows which connection it is using.
Add `--serial COM5` to go straight to a specific USB port.
Keep the IMU still for startup calibration. USB needs no MQTT broker.

The native Qt studio shows live motion and telemetry health, records hard
examples, and loads trusted local models for inference and presentation.
Presentation mode enables Windows keys for armed gestures. In MQTT mode it starts a broker for a free, plain loopback MQTT endpoint or reuses an
existing broker. You can open the studio without hardware. Live motion and
recording need calibrated samples over USB or
[MQTT telemetry](docs/reference/mqtt-protocol.md).

## Record, train, and evaluate

Install the training dependencies with
`.venv/Scripts/python -m pip install -r training/requirements.txt`.

1. **Record a session over USB.** Flash with `MOTIONCUE_WIRELESS 0`, then run
   `python -m monitoring.dashboard --serial COM5 --user partner1`. Use **Pre-model Data**
   and start a named session. The studio's [Hard Example Mining](monitoring/README.md#hard-example-mining)
   panel saves reviewed mismatches against a loaded model.
2. **Review and preprocess.** Check the gesture labels and boundaries. Run
   `.venv/Scripts/python -m training.preprocess data/partner1-day1` for a
   session named `partner1-day1`. Preprocessing reports annotations it could
   not match to a detected window.
3. **Split and train.** In `data/splits.json`, assign whole `user/session` groups
   to train, validation, or test. Train a Random Forest on 55 features per
   window. Each training run saves three models with one, five, or nine rows
   per training window and one image comparing their validation confusion
   matrices. Add `--tune-augmentation-strength` to select the strength for each
   augmented model on validation. See [data augmentation](training/README.md#data-augmentation).
4. **Evaluate and export.** Use validation to select the model and rejection
   threshold, then evaluate once on held-out test sessions. Reports record
   input hashes and keep segmentation misses separate from classifier scores.
   Export a reviewed model as a C header, then rebuild/flash with
   `MOTIONCUE_WIRELESS 1` for wireless inference.

### Training files

```text
data/
├── splits.json
└── <session>/
    ├── raw/
    └── processed/
        ├── events.json
        └── hard_examples/

models/<run>/
├── confusion_matrix.png
├── unaugmented/
│   ├── model.pkl
│   └── metadata.json
├── augmented-5/
│   ├── model.pkl
│   └── metadata.json
└── augmented-9/
    ├── model.pkl
    └── metadata.json
```

Explicit final evaluation writes `test/metrics.json` and
`test/confusion_matrix.png` under the chosen variant.

## Gesture labels

[shared/labels.json](shared/labels.json) maps IDs 0–4 to `other`, `swipe_left`,
`swipe_right`, `twist`, and `67`. Four-class models (0–3) remain supported.
Train a fresh five-class baseline with real `67` examples to recognize the new
gesture. The studio displays light-blue “6 7” for 800 ms, with the two digits
moving vertically in opposite directions; see the [effect guide](monitoring/README.md#67-gesture-effect).

## Software checks

```powershell
.venv/Scripts/python -m pip install -r monitoring/requirements.txt -r training/requirements.txt -r tests/requirements.txt
.venv/Scripts/python -m pytest -q
```

The full suite includes native C++ checks and needs Microsoft C++ Build Tools
on Windows. These tests are separate from an ESP-IDF board build. See the
[experiment log](docs/reports/experiments.md) for dated results and untested hardware.

Raw recordings and processed session data are ignored by Git.
See the [training commands](training/README.md), [data layout](data/README.md),
and [model artifacts](models/README.md).

AI assistance was used for code implementation and tests
