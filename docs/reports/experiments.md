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

## Final model and wireless build — 2026-12-06

Exported `models/FINAL/best.pkl` into the firmware header. Source SHA-256:
`e01796eb94fee8b6945a94a92aeeef2fa2ef71eb8e0bb9ff25316bedd3d262f6`.
It contains 20 trees with maximum depth 5, five classes, 55 features and a 0.4
rejection threshold. Its synthetic flag is false. Earlier model test metrics
must not be attributed to this file without a matching evaluation.

ESP-IDF 6.0.2 built and linked both Wi-Fi/MQTT and USB configurations for
ESP32-S3. The generated model is included in only one translation unit to avoid
duplicate exported function definitions. The wireless build used example network
settings, an 8192-byte main-task stack, and the existing 1 MiB app partition:

| Measurement | Result |
|---|---|
| Wireless binary | 961,840 bytes |
| App partition remaining | 86,736 bytes (8%) |
| Static DIRAM usage | 106,095 bytes of 341,760 |
| USB binary | 237,280 bytes |

Static memory figures are not runtime free heap; Wi-Fi, MQTT, queues and task
stacks allocate memory at runtime. Recheck `idf.py size` after adding features.

With the Visual Studio 2022 x64 environment activated and `DISTUTILS_USE_SDK=1`,
the full Python/native suite produced 193 passes and one desktop fixture failure.
Adding the final model exposed a fixed-index assumption in that test. The test
now selects its fixture by path; rerunning all 15 desktop tests passed. The full
run included final-model C/Python probability parity, header reproducibility,
wireless callback tests, and existing MQTT/USB integration tests. `pytest.ini`
limits discovery to project tests, excluding downloaded MQTT dependency tests.

Wireless callback tests cover retained and fragmented controls, wrong topics,
oversized and embedded-NUL payloads, stale pulses, latest-only delivery,
disconnect/reconnect generation changes, and failed publishes. They use ESP-IDF
stubs on the host; they do not measure the actual radio or access point.

No board was flashed in this session. Wi-Fi credentials, broker reachability,
physical gestures, reconnection behavior on the real LAN, runtime heap/stack
headroom and presentation key delivery still need a hardware trial.

## Physical evaluation

Follow-up network and latency check, 2026-12-06: the selected residence SSID
advertises 2.4 GHz WPA2-Personal/CCMP access points. The supplied broker address
belonged to a VirtualBox host-only adapter; ignored configs now use the actual
Wi-Fi adapter address. No serial device or MQTT listener was present, so board
association, broker connectivity and access-point client isolation remain unverified.
Network credentials are kept out of this report.

Changed acquisition batches from five to three samples at 100 Hz. This reduces
the maximum within-batch sample wait from 40 to 20 ms. Wi-Fi power saving was
already disabled; direct QoS 0 event publishing was already enabled. The 200 ms
quiet period used by training and firmware segmentation remains unchanged.
Wireless build passed at 961,824 bytes; 55 live-monitor, MQTT-integration and USB
tests passed (one unrelated native sensor-conversion test deselected).
These results do not measure real wireless or gesture-to-key latency.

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
