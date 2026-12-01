# Recording and ML

Install training/requirements.txt. Run modules from the repository root.

The native dashboard (`python monitoring/dashboard.py`) can also collect labeled
takes from live telemetry. Enter the user, choose a gesture, and record. After
Stop, enter or edit the session name and click Save take. The dashboard writes
continuous JSON under `data/<session>/raw/` with a label boundary covering that take. Review boundaries before
preprocessing. All takes sharing a user/session belong in the same split.

Export settings follow the [emlearn tree documentation](https://emlearn.readthedocs.io/en/latest/tree_based_models.html).

```powershell
python -m training.collect --user partner1
python -m training.preprocess data/partner1-day1
# Preprocess each other session the same way, then list all sessions.
$sessions = @('data/partner1-day1', 'data/partner1-day2', 'data/partner1-day3', 'data/partner2-day1', 'data/partner2-day2', 'data/partner2-day3')
python -m training.train @sessions data/splits.json --output models/baseline
python -m training.evaluate models/baseline/model.pkl @sessions --split validation
python -m training.evaluate models/baseline/model.pkl @sessions --split test
python -m training.export_model models/baseline/model.pkl --output firmware/include/gesture_model.h
```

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

If you omit `--session`, the collector asks for a name when you first save a
stopped recording. Subsequent takes in that run use the same name. Each take gets
a unique recording ID and a JSON file under `data/<session>/raw/`. With an explicit
`--output`, subsequent files use suffixes such as `day1-002.json`. Existing files
are never overwritten. Add manual gesture annotations after saving.

For a single timed capture that saves automatically, pass `--seconds 30`. Timed
capture also works without an interactive terminal when you supply `--session`.
A working MQTT broker and
device telemetry publisher are required; the firmware publisher is still pending.

Preprocessing a session folder reads its `raw/*.json` files and writes
`processed/events.json` in that session. It lists detected windows under
`events` and unmatched labels under `missed_annotations`. Each miss is printed
with its file and timestamp. Capture
records continuous calibrated six-channel samples. Add `boundaries` entries
`{"start":1.0,"end":1.4,"label":3}` in acquisition seconds before preprocessing.
Unannotated segments become class 0 (other). Review segment boundaries and
missed gestures; automatic segmentation is not a substitute for annotations.

The split JSON assigns complete sessions, e.g.
`{"train":["partner1/partner1-day1","partner2/partner2-day1"],"validation":["partner1/partner1-day2","partner2/partner2-day2"],"test":["partner1/partner1-day3","partner2/partner2-day3"]}`.
Use globally unique recording IDs. Every split needs all four labels and both
users. Choose splits before augmentation; `--augment` affects training only.
Mark externally augmented recordings or events with `"augmented": true`.
Training and evaluation reject marked events assigned to validation or test.
No augmentation is the baseline. Tune rejection threshold on validation only.
Run untouched test evaluation once the model and threshold are fixed.
Evaluation reports segmentation misses separately from classification scores.
Reprocess older event lists to get complete miss counts. The report records
SHA-256 hashes for the model and event files. Choose a new output folder or
pass `--overwrite` when repeating an evaluation.

With `--augment`, originals are retained and every training feature vector gets
one Gaussian-jittered copy (noise standard deviation: 1% of that feature's
training standard deviation). Constant features stay unchanged. Ordinary labeled
events also receive ADASYN oversampling toward the largest ordinary class size;
neighbor distances use standardized ordinary training features. ADASYN's rounded
allocations can leave class counts slightly unequal. Balanced classes need no
ADASYN samples; classes with fewer than two events, no cross-class neighbors, or
rounded allocations of zero are skipped with a warning and still receive jitter.

Reviewed events supplied through `--hard-examples`, or carrying `hard_example`
metadata, receive jitter only and are excluded from ADASYN's neighbor pool.
Mining itself still saves original windows for review. Augmentation runs after
session splitting, never on validation/test events, and uses a fixed seed.

## Hard examples and warm start

These commands refine the local gesture Random Forest. Mine reviewed, labeled
training sessions for wrong predictions or confidence below `--min-confidence`
(default 0.75). Predictions include the model's rejection threshold. Validation
and test sessions are never mined. New recordings must be preprocessed and their
sessions assigned to train; retain the original held-out assignments.

```powershell
$hard = 'data/partner1-day1/processed/hard_examples.json'
python -m training.mine_hard_examples models/baseline/model.pkl @sessions data/splits.json --output $hard
# Review labels and samples in $hard, then:
python -m training.train @sessions data/splits.json --hard-examples $hard --warm-start models/baseline/model.pkl --add-trees 20 --output models/refined
```

The mining output is a JSON array of ordinary processed events: `user_id`,
`session_id`, `recording_id`, `label`, `samples`, and `synthetic`. Each event also
has `hard_example` metadata with `reasons` (`misclassified`, `low_confidence`),
`prediction`, `raw_prediction`, `confidence`, four class `probabilities`, and
`source_model`. Human labels remain unchanged; predictions never become labels.
With a single event source the output defaults to `hard_examples.json` beside
its events file. For multiple sources, specify `--output`. Existing mining output
is never overwritten.

`--hard-examples` appends the reviewed batch to training only. Existing training
windows are deliberately replayed once, giving difficult windows extra weight.
Keep the original training data for class coverage and ordinary examples. This
is replay of difficult data, not generation of new measurements. Mine fresh
training sessions to find failures beyond those already fitted by the model.

`--warm-start` loads a trusted local pickle, retains all existing trees, and fits
`--add-trees` new trees (default 20) on the combined training data. Old trees do
not change. Without `--warm-start`, training fits a fresh forest; hard-example
replay works in either mode. Warm start requires matching feature/class schemas
and configuration parameters other than tree count. Config `n_estimators` only
controls fresh training. Existing split assignments must stay fixed, though new
training sessions may be added. Synthetic ancestry stays marked and requires
`--allow-synthetic` throughout. Use a new output model path to keep the baseline.

Evaluate the refined model on validation before final test evaluation. More
trees increase firmware size and inference cost; check export and device limits
before deploying. Warm start does not guarantee better accuracy.

Labels are 0 other, 1 swipe left, 2 swipe right, and 3 twist.
The default forest has 20 trees at depth 5. emlearn
uses float features and soft voting with 8-bit leaves; native tests verify scores
and clear-winner labels. Near ties/rejection boundaries require real-data checks.
Pickle artifacts must come from trusted local training, never untrusted downloads.

data/sample contains synthetic pipeline fixtures only. Training/export refuse
synthetic data unless `--allow-synthetic` is explicit. Do not deploy such models
or report their scores as gesture accuracy. Add full continuous-stream metrics
(false commands/minute, misses, mode errors and latency) from physical trials.
