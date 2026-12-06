# Motion Cue

Motion Cue is an ESP32-S3 gesture controller in development for Windows
presentations. The planned controls are a twist to arm or disarm and left and
right swipes to send mapped keys while armed.

The Windows studio, browser host, and model training pipeline are implemented.
The ESP-IDF firmware reads an Adafruit MPU6050 on SDA GPIO5 / SCL GPIO6,
calibrates gyro bias at startup, and streams 100 Hz data to the studio over USB.
See the [wiring and flashing guide](firmware/README.md). Wi-Fi transport is not implemented.
This checkout contains a synthetic recording for
pipeline checks. A real dataset, trained gesture model, and measured accuracy
are still pending.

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
examples, and loads trusted local models for testing. It never sends presentation
keys. It starts a broker for a free, plain loopback MQTT endpoint or reuses an
existing broker. You can open the studio without hardware. Live motion and
recording need a source that publishes
[calibrated MQTT telemetry](docs/reference/mqtt-protocol.md).

### Browser controls

With a separate MQTT broker running, launch the browser host and open
`http://127.0.0.1:8765`:

```powershell
.venv/Scripts/python -m monitoring.app
```

The default is a dry run. On Windows, add `--enable-keyboard` to send keys to the
focused presentation when an armed controller reports an accepted swipe. Run one
control host per device. See the [host guide](monitoring/README.md) for broker
configuration and the [deployment guide](docs/reference/kubernetes.md) for the
optional Kubernetes dashboard, which is accessed through local port forwarding.

## Record, train, and evaluate

Install the training dependencies with
`.venv/Scripts/python -m pip install -r training/requirements.txt`.

1. **Record a session.** Use the [terminal collector](training/README.md) to
   gather baseline recordings. It prompts for the session name on first save
   if you omit it. The studio's [Hard Example Mining](monitoring/README.md#hard-example-mining)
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

Raw recordings and processed session data are ignored by Git.
See the [training commands](training/README.md), [data layout](data/README.md),
and [model artifacts](models/README.md).

AI assistance was used for code implementation and tests
