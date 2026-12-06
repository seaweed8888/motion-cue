# Feature specification v1

Input: at least 3 samples, `[t, ax, ay, az, gx, gy, gz]`, increasing acquisition
time in seconds, acceleration in m/s² (gravity retained), angular velocity in rad/s.
Subtract measured gyro bias in the driver before recording AND inference.
Do not independently normalize, reorder axes, or remove gravity during training.
Use a marked, consistent grip. The current driver uses float32 seconds since calibration completed, not
wall-clock timestamps. Very long continuous uptime loses timestamp precision;
reset and recalibrate between collection sessions.

Output: 55 float32 values, no scaling. First event duration (`last t - first t`).
For each axis in ax/ay/az/gx/gy/gz order append:

1. Minimum, maximum, arithmetic mean.
2. Population standard deviation, mean square, last minus first.
3. Mean of each of three sequential partitions with boundaries `floor(k*N/3)`.

Movement gate uses acceleration minus slowly tracked gravity/baseline, and gyro
magnitude. Acceleration onset/settle thresholds: 1.2/0.6 m/s²; gyro: 0.7/0.35 rad/s.
Onset persists 40 ms; pre-trigger 150 ms; completion after 200 ms quiet;
capture timeout 2 s; cooldown 500 ms plus 200 ms settled. Baseline alpha 0.02
per sample. Freeze baseline while capturing. All are provisional for ~100 Hz.
Capacity 256 event samples, 32 pre-trigger samples. Select a supported IMU rate
before hardware use and change both implementations together if tuning. The
implemented MPU6050 driver uses 100 Hz. Desktop onset controls change local
segmentation only, not firmware defaults or offline preprocessing.

Feature tests compare identical windows in Python/C++. Export uses emlearn inline
float thresholds and 8-bit soft-vote leaves. Probability parity tolerance accounts
for quantization; validate near-threshold rejection on real held-out windows.

Class IDs are defined in [shared/labels.json](../../shared/labels.json): 0 other,
1 swipe left, 2 swipe right, 3 twist, 4 `67`. Supported models have IDs 0–3 or
0–4 in order. Below the model’s confidence threshold, the prediction becomes 0.
Export validates 55 inputs and emits `MOTIONCUE_CLASS_COUNT`,
`MOTIONCUE_MODEL_READY` and `MOTIONCUE_THRESHOLD`.
