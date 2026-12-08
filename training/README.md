# Recording and ML

Install training/requirements.txt. Run modules from the repository root.

Collect training data over USB using the studio’s **Pre-model Data** mode.
Flash with `MOTIONCUE_WIRELESS 0`, connect by USB, and close other serial apps.
Add label boundaries before preprocessing. All takes sharing a user/session belong in the same split.
Use [dashboard hard example mining](../monitoring/README.md#hard-example-mining)
to capture and review mismatches against a loaded model. Pass `--user` when
launching the dashboard to set the recording user.

Use `python -m training.label_take data/<session>` to list studio episode numbers.
Mined examples keep their numbers but cannot be relabeled with this command.
For a session shared by multiple users, add `--user` matching the studio recording user.
Labeling and relabeling preserve episode order using the recording’s saved timestamp.

Export settings follow the [emlearn tree documentation](https://emlearn.readthedocs.io/en/latest/tree_based_models.html).

```powershell
python -m monitoring.dashboard --serial COM5 --user partner1
python -m training.preprocess data/partner1-day1
# Preprocess each other session the same way, then list all sessions.
$sessions = @('data/partner1-day1', 'data/partner1-day2', 'data/partner1-day3', 'data/partner2-day1', 'data/partner2-day2', 'data/partner2-day3')
python -m training.train @sessions data/splits.json --output models/baseline
# Open models/baseline/confusion_matrix.png, then evaluate and export the chosen variant.
python -m training.evaluate models/baseline/unaugmented/model.pkl @sessions --split test
python -m training.export_model models/baseline/unaugmented/model.pkl --output firmware/include/gesture_model.h
```

After export, set `MOTIONCUE_WIRELESS 1`, configure Wi-Fi, and rebuild/flash
for [wireless inference](../firmware/README.md#wireless-setup). Classification runs
on the ESP32; laptop models remain available for development checks.

## Optional wireless collector

Use `training.collect` for diagnostic Wi-Fi recording. Install the monitoring
requirements and run `python -m training.collect --config monitoring/config.json
--user partner1`. This uses the [same listener settings](../monitoring/README.md#wireless-listener)
as the studio. Close the studio before starting the collector.
The collector opens an interactive Windows terminal workflow by default. Keys
work immediately, without Enter:

```text
Session (name on save) | User partner1
V start | C stop | S save stopped recording | X discard | Q quit (no Enter needed)
Ready. Start telemetry on the device, then press V. Maximum recording: 300 seconds.

Recording 1 started. C stop | X discard
Session (unnamed) - 250 samples (recording 1)
Session (unnamed) - 250 samples (recording 1, stopped)
S save | X discard
Session name: partner1-day1
```

Press V to start receiving samples, C to stop and review, then S to save or X to
discard. X also discards an active recording. Q (or Ctrl+C) exits only when no
recording is pending; save or explicitly discard first. The count is raw sensor
samples, not recognized gestures. Collection stops for review after 300 seconds.
An active take with no telemetry for more than 1.5 seconds is invalid and cannot
be saved, even when the socket stays open. Discard it and record again.

If you omit `--session`, the collector asks for a name when you first save a
stopped recording. Subsequent takes in that run use the same name. Each take gets
a unique recording ID and a JSON file under `data/<session>/raw/`. With an explicit
`--output`, subsequent files use suffixes such as `day1-002.json`. Existing files
are never overwritten. Add manual gesture annotations after saving.

For a single timed capture that saves automatically, pass `--seconds 30`. Timed
capture also works without an interactive terminal when you supply `--session`.
Use the studio for USB serial collection.
Neither collector labels raw captures automatically.

## Preprocess and split USB recordings

Preprocessing a session folder reads its `raw/*.json` files and writes
`processed/events.json` in that session. It lists detected windows under
`events` and unmatched labels under `missed_annotations`. Each miss is printed
with its file and timestamp. Capture
records continuous calibrated six-channel samples. Add `boundaries` entries
`{"start":1.0,"end":1.4,"label":3}` in acquisition seconds before preprocessing.
The default motion onset thresholds are 1.2 m/s² and 0.7 rad/s. Use the
original processed events when evaluating a model with saved holdout fingerprints.
Give each gesture its own annotation. Preprocessing flags an annotation that
matches multiple detected windows. Unannotated segments become class 0 (other).
Review segment boundaries and
missed gestures; automatic segmentation is not a substitute for annotations.

The split JSON assigns complete sessions, e.g.
`{"train":["partner1/partner1-day1","partner2/partner2-day1"],"validation":["partner1/partner1-day2","partner2/partner2-day2"],"test":["partner1/partner1-day3","partner2/partner2-day3"]}`.
Every session named in the split manifest must be present in the supplied events
or missed annotations, including training sessions and warm-start inputs. Missing
sessions are rejected before fitting. Use globally unique recording IDs. Training requires every supported class and
each participating user in train and validation. With no label 4 in the event
sources, coverage is IDs 0–3; if label 4 is present, coverage is IDs 0–4. Test
sessions must be represented by events or missed annotations, but may lack
detected classes. Collect all gesture classes from both users in every split
for a useful evaluation. Choose splits before augmentation. Augmentation affects training only.
Mark externally augmented recordings or events with `"augmented": true`.
Training and evaluation reject marked events assigned to validation or test.
Tune rejection threshold on validation only.
Run untouched test evaluation once the model and threshold are fixed.
Evaluation reports segmentation misses separately from classification scores,
including classes with zero detected windows. Provide each event source once.
Explicit hard-example replay is the way to repeat selected training examples.
Reprocess older event lists to get complete miss counts. The report records
SHA-256 hashes for the model and event files. Choose a new output folder or
pass `--overwrite` when repeating an evaluation. Overwrite preserves unrelated
files and restores the previous chart/metrics if replacement fails. If recovery
also fails, the error names a `.NAME-backup-*` directory containing the previous
files. Preserve it for manual recovery. This handles file-operation errors;
replacing two files is not a single crash-atomic operation.

## Data augmentation

Every `training.train` run produces three models.

- `unaugmented/` uses one feature row per original window.
- `augmented-5/` adds one copy per method for five rows per window.
- `augmented-9/` uses those same five rows at a given strength and adds an
  opposite copy per method for nine rows per window. Copies use opposite feature noise, shorter and
  longer durations, opposite rotations around the same axis, and weaker and
  stronger motion around the same resting baseline.

Each variant folder contains a pickle and metadata. The run folder contains one
`confusion_matrix.png` with three side-by-side panels. Each panel shows its fitted
training sample count. The title gives the shared validation sample count. The
old `--augment` flag is optional and produces the same three models.

| Variant | How it is generated |
| --- | --- |
| Feature jitter | Add Gaussian noise with a standard deviation of 1% of each feature's training standard deviation. |
| Speed | Linearly resample all six IMU channels together with the window duration scaled by 0.85–1.15. |
| Grip rotation | Rotate the accelerometer and gyroscope vectors together by up to 8° around a random axis. |
| Motion intensity | Scale all six channels' deviations from the first sample by 0.9–1.1, retaining that initial baseline. |

Add `--tune-augmentation-strength` to try **0.5×, 0.75×, and 1.0×** of the
perturbations above. The multiplier scales the noise, duration change, rotation
angle, and intensity change together. For example, 0.5× halves the rotation
range to ±4° and the intensity range to 0.95–1.05. Omit the flag for fixed 1.0×
strength.

Tuning picks the highest validation macro F1 at the configured rejection
threshold independently for Augmented 5 and Augmented 9. Ties favor the weaker
strength. The selected strength appears in the comparison PNG and in the
variant's `metadata.json`, which also records the validation score for each
candidate. With warm-start sample-weight tuning enabled, the run tries every
strength and weight combination and records the best score per strength plus
the weight scores at the winning strength. That runs 28 candidate fits across
the three variants.

The three waveform variants are applied to segmented IMU windows before feature
extraction. Augmentation uses a fixed seed, runs in memory after session splitting,
and applies only to training rows, including any `--hard-examples` replays.
Validation and test use their original windows, and the recording and event files
stay intact.

```powershell
python -m training.train @sessions data/splits.json --tune-augmentation-strength --output models/baseline
# Preprocess new sessions, then add them to $sessions and the train split.
python -m training.train @sessions data/splits.json --warm-start models/baseline --tune-augmentation-strength --tune-new-sample-weight --output models/refined
```

The augmented warm-start branches augment the combined original and newly
collected training windows when fitting the added trees. The unaugmented branch
omits windows marked `augmented`. Validation-selected weights follow each source
window and its variants. Compare the three matrices before choosing a model for
final test evaluation.

## Hard examples and warm start

The dashboard saves reviewed mismatches directly as segmented windows. Add the
mining session's `user/session` to the `train` list, pass your ordinary processed
sessions as `@sessions`, and pass the mining folder through `--hard-examples`.
The mining folder already contains model-ready windows and needs no preprocessing.
Repeat `--hard-examples` to include additional dashboard folders or CLI batches.

```powershell
python -m training.train @sessions data/splits.json --warm-start models/baseline --hard-examples data/partner1-mining/processed/hard_examples --output models/refined
```

The offline miner can also find hard examples in previously collected sessions.
These commands refine the local gesture Random Forest. Mine reviewed, labeled
training sessions for wrong predictions or confidence below `--min-confidence`
(default 0.75). Predictions include the model's rejection threshold. Validation
and test sessions are never mined. New recordings must be preprocessed and their
sessions assigned to train; retain the original held-out assignments.

```powershell
$hard = 'data/partner1-day1/processed/hard_examples.json'
python -m training.mine_hard_examples models/baseline/unaugmented/model.pkl @sessions data/splits.json --output $hard
# Review labels and samples in $hard, then:
python -m training.train @sessions data/splits.json --hard-examples $hard --warm-start models/baseline --add-trees 20 --output models/refined
```

The mining output is a JSON array of ordinary processed events: `user_id`,
`session_id`, `recording_id`, `label`, `samples`, and `synthetic`. Each event also
has `hard_example` metadata with `reasons` (`misclassified`, `low_confidence`),
`prediction`, `raw_prediction`, `confidence`, four or five class `probabilities`, and
`source_model`. Human labels remain unchanged; predictions never become labels.
With a single event source the output defaults to `hard_examples.json` beside
its events file. For multiple sources, specify `--output`. Existing mining output
is never overwritten.

`--hard-examples` appends the reviewed batch to training only. Existing training
windows are deliberately replayed once, giving difficult windows extra weight.
Keep the original training data for class coverage and ordinary examples. This
is replay of difficult data, not generation of new measurements. Mine fresh
training sessions to find failures beyond those already fitted by the model.

Pass the prior run folder to `--warm-start` to extend each variant from its
matching parent. For an older two-model run, both augmented variants extend its
`augmented/model.pkl`. Passing a trusted model pickle uses that parent for all
three variants. Each warm start retains all parent trees and fits `--add-trees`
new trees (default 20) on the combined training data. A fresh run fits all three
forests from scratch. Warm start requires
a supported feature/class schema and matching configuration parameters other than tree
count. Config `n_estimators` only
controls fresh training. Existing split assignments must stay fixed, though new
training sessions may be added. Warm start verifies the saved fingerprints of
validation and test windows and missed annotations. Train a fresh baseline if
the parent predates holdout fingerprints or the held-out data has been corrected.
Evaluation can report older artifacts with their holdouts marked unverified.
Synthetic ancestry stays marked. Training, mining and export require
`--allow-synthetic`; evaluation marks synthetic results automatically. Use a new
output model path to keep the baseline.

Add `--tune-new-sample-weight` to the warm-start command to try weights of
0.5, 1, 2, and 4 for events from training sessions absent from the parent model's
split file. Replayed events and augmented variants get the weight of their source
session. Earlier sessions have weight 1. Each candidate starts
from the same parent and adds the same number of trees. The candidate with the
highest validation macro F1 at the configured rejection threshold wins. Ties
prefer 1, then 0.5, then 2, then 4. `metadata.json` records the selected weight
and all four scores. Test scores are calculated only by a separate evaluation run.

Evaluate the refined model on validation before final test evaluation. More
trees increase firmware size and inference cost; check export and device limits
before deploying. Warm start does not guarantee better accuracy.

## Labels and firmware export

The source label map is [shared/labels.json](../shared/labels.json).
Labels are 0 other, 1 swipe left, 2 swipe right, 3 twist, and 4 `67`.
Existing four-class datasets and models remain supported. To recognize `67`,
record and label real examples in every split, then train a fresh five-class
baseline and export it. Adding the label does not retrain existing models.
The default forest has 20 trees at depth 5. emlearn
uses float features and soft voting with 8-bit leaves; native tests verify scores
and clear-winner labels. Near ties/rejection boundaries require real-data checks.
Export validates feature version 1, 55 inputs, class IDs 0–3 or 0–4, and a
rejection threshold from 0 to 1. It writes the C header and a same-stem JSON
metadata file. The header defines model readiness, class count and threshold.
The CLI refuses outputs that overlap the input model, including file aliases.
A failed header replacement restores prior metadata. If restoration also fails,
the error names a `.NAME-*.backup` file retained beside the output; later exports
do not remove it. Rebuild and flash firmware after a successful export.

Pickle artifacts must come from trusted local training, never untrusted downloads.

data/sample contains synthetic pipeline fixtures only. Training/export refuse
synthetic data unless `--allow-synthetic` is explicit. Do not deploy such models
or report their scores as gesture accuracy. Add full continuous-stream metrics
(false commands/minute, misses, mode errors and latency) from physical trials.
