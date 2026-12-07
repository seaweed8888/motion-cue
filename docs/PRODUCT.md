# Motion Cue

<!-- impeccable:product-schema 1 -->

## Platform

Native Windows desktop, built with Python and PySide6 / Qt Widgets. The studio
is a standalone window, not a browser app. A separate local browser host exists
for presentation keyboard output.

## Users

The user and their partner are developing and evaluating an ESP32-S3 handheld
presentation controller. Both collect labeled sensor data across separate
sessions and test gesture models on a Windows laptop.

## Product Purpose

Make it possible to inspect live IMU movement, test trained gesture models,
collect reviewed hard examples, adjust inference thresholds, and diagnose device
health. The controller's presentation gestures are left swipe, right swipe,
and twist, with an other/unknown movement class and optional `67` class. Twist
controls armed mode; accepted swipes navigate presentations through mapped
Windows keys. `67` produces a brief visual effect without a key press.

The studio supports development and evaluation. Presentation keyboard output is enabled explicitly with the right-side toggle and starts off.

## Operating Context

- Run the native studio with `python monitoring/dashboard.py`. Start maximized
  with normal minimize/maximize/close controls; Esc leaves optional fullscreen
  and F11 toggles it.
- Collect calibrated six-channel IMU training data over USB (`--serial COMx`)
  with `MOTIONCUE_WIRELESS 0`. Rebuild/flash with `MOTIONCUE_WIRELESS 1` for
  deployed inference on the ESP32 and wireless gesture delivery to the host.
- For development checks and USB hard-example mining, load trusted local `.pkl`
  training artifacts from `models/` and run inference on the laptop. Remember the selected model and inference thresholds.
- Set the recording user at launch with `--user`, then start a named session.
  Pre-model Data saves raw takes with empty boundaries under `data/<session>/raw/`.
  Hard Example Mining saves reviewed model mismatches under
  `data/<session>/processed/hard_examples/`. Stop before saving or discarding.
- The optional MQTT CLI collector remains a diagnostic utility; planned training
  collection uses the USB studio.
- Keep recordings from the same user/session together in training splits.
  Use the existing CLI tools for preprocessing, training, evaluation and export.

## Capabilities and Constraints

- The studio sends Windows presentation keys only with Presentation mode enabled.
  The browser host requires `--enable-keyboard`. Both consume firmware gesture
  events; run only one host at a time.
- The center shows a bounded motion trace driven by gravity-compensated
  acceleration and gyroscope rotation, with Idle or the inferred gesture above
  it. The trace is approximate, not a measured physical position; roll/pitch
  are shown separately.
- The left controls model selection, laptop inference thresholds and labeled
  recording. The right shows connection, sampling and model health.
- Fine tuning covers collection/labeling and confidence/movement thresholds.
  Studio changes do not rewrite model artifacts or device firmware.
- Health includes broker/device connection, telemetry freshness, actual and
  expected sample rates, data-gap warnings, armed state and recent predictions.
- Empty or invalid recordings cannot be saved; unsaved takes require an
  explicit save/discard decision before closing. Existing files are preserved.
- ESP32-S3 firmware reads an Adafruit MPU6050 at 100 Hz over I2C (GPIO5/6),
  calibrates gyro bias while stationary, and streams USB or MQTT JSON. Exact development
  board revision and physical performance remain unverified. Firmware model
  inference is disabled until a model is exported.
- Four-class and five-class models use 55 inputs. A confident local `67`
  prediction or an accepted armed device event shows the light-blue “6 7”
  effect for 800 ms. Animation preferences are respected.

## Brand Commitments

The product name is Motion Cue. The user's binding references are PowerPoint
for color and Apple for minimal interface language: mostly white, with restrained
pops of color. The user supplied and confirmed the three-column dashboard sketch.
No logo, invented app mark or in-app header. Keep the existing three-column
layout and visually light controls. Apply gray when off and orange when on:
the ball and inspector activate with fresh telemetry, recognized gestures are
orange, and idle/disconnected states are gray. The ball has a short movement
trail. Avoid filler
copy and empty ready messages. Preserve real status, counts, errors and save feedback.
The user requested a bolder colorized left control panel and a mostly symmetric,
controller-like arrangement around the central tilt display.
For the white surfaces, the user also requested Apple and Google inspiration:
clear tonal layering and an elevated finish, while preserving the orange palette.

## Evidence on Hand

- `monitoring/dashboard.py`, `monitoring/live.py`: native studio and live processing.
- `training/`: collection, segmentation, feature extraction, training and export.
- `tests/`: automated software checks, including Python/C++ comparisons.
- `data/sample/` and test fixtures: synthetic demonstrations only.
- No real dataset, trained release model or measured gesture accuracy exists yet.
  Hardware behavior and presentation compatibility must not be claimed as verified.

## Product Principles

- Turn presentation-key output off during recording.
- Show real device/model state; distinguish missing readings and synthetic fixtures.
- Preserve recordings, labels and session boundaries throughout the training flow.
- Keep the primary jobs accessible: inspect movement, test a model, collect a take.
