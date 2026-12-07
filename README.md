# Motion Cue

Motion Cue is an ESP32-S3 gesture controller in development for Windows
presentations. Implemented gesture logic uses twist to arm or disarm and left/right swipes
to send mapped keys while armed. Label `67` triggers a visual effect. Recognition
uses the final five-class model exported from `models/FINAL/best.pkl`.

The Windows studio, browser host, and model training pipeline are implemented.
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
A laptop model is optional for development checks, not required for presentation.
Switching transports currently requires rebuilding/flashing.

## Present wirelessly

Follow [wireless setup](firmware/README.md#wireless-setup) to configure the board,
start a LAN-accessible broker, and flash the final model. Then run:

```powershell
.venv/Scripts/python -m monitoring.dashboard --config monitoring/config.json
```

Enable Presentation mode, focus your slideshow, and twist to arm. Use one host
at a time. The board needs power from a suitable USB supply or power bank;
it no longer needs a USB data connection to the laptop.

## Optional USB presentation check

Set `MOTIONCUE_WIRELESS 0` in the firmware config and rebuild/flash for USB data.
Run `python main.py` on Windows after installing `monitoring/requirements.txt`.
Use `python main.py --serial COM5` if automatic port detection cannot choose your board.
Turn on **Presentation mode** at the top right, focus PowerPoint or your slideshow,
and twist to arm. Left/right swipes send arrow keys; twist again to disarm.
The toggle starts off and turns off on disconnect, recording or closing the dashboard.
Close other serial apps before launching.

Presentation controls use firmware gesture events. Build and flash the exported
final model. Selecting a laptop model in
the studio does not replace the firmware model.

## Run the Windows studio

From the repository root, using Python 3.13 in PowerShell:

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r monitoring/requirements.txt
.venv/Scripts/python -m monitoring.dashboard
```

With the flashed ESP32 connected, close the flash monitor and run
`.venv/Scripts/python -m monitoring.dashboard --serial COM5` (use your port).
`--serial` alone auto-detects a single supported USB serial adapter.
Keep the IMU still for startup calibration. USB needs no MQTT broker.

The native Qt studio shows live motion and telemetry health, records hard
examples, and loads trusted local models for testing. Presentation mode enables Windows keys for armed firmware gestures. In MQTT mode it starts a broker for a free, plain loopback MQTT endpoint or reuses an
existing broker. You can open the studio without hardware. Live motion and
recording need calibrated samples over USB or
[MQTT telemetry](docs/reference/mqtt-protocol.md).

### Browser controls

With a separate MQTT broker running, launch the browser host and open
`http://127.0.0.1:8765`:

```powershell
.venv/Scripts/python -m monitoring.app
```

The default is a dry run. On Windows, add `--enable-keyboard` to send keys to the
focused presentation when an armed controller reports an accepted swipe. Run one
control host per device. Use `--config monitoring/config.json` for your wireless
broker, or `--serial COM5` for a USB firmware build. See the
[host guide](monitoring/README.md) for broker configuration.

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
