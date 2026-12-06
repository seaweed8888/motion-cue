# Motion Cue

Motion Cue is an ESP32-S3 gesture controller in development for Windows
presentations. Implemented gesture logic uses twist to arm or disarm and left/right swipes
to send mapped keys while armed. Label `67` triggers a visual effect. Recognition
requires a trained model; the checked-in firmware model is a reject-all placeholder.

The Windows studio, browser host, and model training pipeline are implemented.
The ESP-IDF firmware reads an Adafruit MPU6050 on SDA GPIO5 / SCL GPIO6,
calibrates gyro bias at startup, and streams 100 Hz data to the studio over USB.
See the [wiring and flashing guide](firmware/README.md). Wi-Fi transport is not implemented.
This checkout contains a synthetic recording for
pipeline checks. A real dataset, trained gesture model, and measured accuracy
are still pending.

## Present over USB

Run `python main.py` on Windows after installing `monitoring/requirements.txt`.
Use `python main.py --serial COM5` if automatic port detection cannot choose your board.
Turn on **Presentation mode** at the top right, focus PowerPoint or your slideshow,
and twist to arm. Left/right swipes send arrow keys; twist again to disarm.
The toggle starts off and turns off on disconnect, recording or closing the dashboard.
Close other serial apps before launching.

Presentation controls use firmware gesture events. Export and flash a trained model;
the checked-in placeholder cannot recognize gestures. Selecting a laptop model in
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
control host per device. The browser host accepts MQTT events, not USB serial;
the current board firmware streams USB only. See the [host guide](monitoring/README.md) for broker
configuration.

## Record, train, and evaluate

Install the training dependencies with
`.venv/Scripts/python -m pip install -r training/requirements.txt`.

1. **Record a session.** For the USB board, use the studio’s **Pre-model Data**
   mode. For an MQTT source, use the [terminal collector](training/README.md);
   it prompts for a session name on first save if you omit it. The studio's [Hard Example Mining](monitoring/README.md#hard-example-mining)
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
   Export a reviewed model as a C header for the firmware.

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
