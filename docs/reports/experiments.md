# Experiment log

Initial implementation: AI-assisted host, portable firmware core and ML tools.
Synthetic software checks are separate from hardware/model evaluation.

Software verification on Windows, 2026-11-23: native C++ feature parity,
emlearn float-feature/soft-vote score parity, segmentation/mode assertions,
host routing and actual local MQTT integration passed. Browser dashboard loaded;
mapping edits reached the host, with no horizontal overflow at 1060 px.
Keyboard output stayed in dry-run during these checks.

## Software verification — 2026-12-05

After the USB, five-class and file-preservation changes, 179 Python tests passed
in this workspace. The command excluded tests requiring a native C++ compiler:

```powershell
.venv/Scripts/python -m pytest -q --disable-warnings --ignore=tests/test_export_parity.py --ignore=tests/test_feature_parity.py --ignore=tests/test_pipeline.py -k 'not mpu6050_si_conversion'
```

One compiler-dependent sensor conversion test was deselected by that filter.
The current Windows environment lacks Microsoft C++ Build Tools; native parity
tests could not be rerun. The earlier November result above is historical, not
evidence that the current firmware changes passed native compilation.

Covered behavior includes USB frame handling and disconnect recovery with a
mock serial device, live inference and recording, MQTT integration, armed event
routing, five-class Python model loading, the native `67` overlay lifecycle,
training/evaluation workflows, and export path/schema checks. Failure-injection
tests verify that failed writes preserve earlier results, that failed recovery
retains backups, and that later exports leave recovery backups intact. Keyboard
OS calls are mocked; no physical presentation-key delivery was tested.

The firmware still ships a reject-all model header. No physical ESP32 trial,
ESP-IDF build/flash verification or measured model accuracy was performed in
this session. Future checks must record their own
date and environment; do not treat this test count as a permanent project total.

## Physical evaluation

Pending measured trials:

| Trial | Result |
|---|---|
| Both partners, fresh sessions, all gesture classes | Not measured |
| Ordinary handling false commands per minute | Not measured |
| False arm/disarm, missed and duplicate gestures | Not measured |
| Endpoint delay, inference time and host delay | Not measured |
| RAM/flash, sampling timing and calibration | Not measured |
| Desktop slideshow and browser slideshow on Windows | Not tested |

For each run record date, users, session IDs, firmware/model versions, threshold,
grip orientation, platform and full pipeline counts. Do not subtract unsynchronized
device/host clocks for latency. Use local durations or an external synchronized
measurement. Compare baseline against augmentation on validation sessions only.
