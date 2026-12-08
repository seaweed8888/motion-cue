# Models

## Final deployed model

`FINAL/best.pkl` is the selected deployment artifact: 20 Random Forest trees,
maximum depth 5, 55 float features, classes 0–4 and rejection threshold 0.30.
It is marked non-synthetic. `firmware/include/gesture_model.h` and its JSON
sidecar are exported from this file. Re-export and rebuild whenever it changes;
the export parity test checks that the committed header matches the artifact.
Earlier run metrics are not automatically metrics for this final file.

```powershell
.venv/Scripts/python -m training.export_model models/FINAL/best.pkl --output firmware/include/gesture_model.h
```

Training creates `unaugmented/`, `augmented-5/`, and `augmented-9/` under each
run folder, for example `models/baseline/`. Each variant contains `model.pkl`
and `metadata.json`. The run folder contains one `confusion_matrix.png` showing
all three models side by side on the same validation sessions, with each model's
fitted sample count. Tuned runs also show the chosen augmentation strengths.
Metadata records the feature version, threshold, splits, training sources,
fitted row count, augmentation strength, and validation macro F1. For a full
evaluation report, pass the chosen `model.pkl`
to `training.evaluate`. It writes `metrics.json` and `confusion_matrix.png`
under `validation/` or `test/` inside that variant folder. Metrics identify the
input files and their SHA-256 hashes and report missed annotations separately
from classifier results. Use
`--overwrite` to replace an evaluation or `--output` to save a new one.
Replacement failures restore the prior pair; failed restoration leaves a backup
directory named in the error. See [recovery details](../training/README.md).

Models support four classes (IDs 0–3) or five (0–4, including `67`), with
feature version 1 and exactly 55 inputs. Existing models do not learn `67` when
the label map changes: collect examples and train a fresh five-class baseline.

The checked-in firmware header contains the final model. Export writes a
header plus JSON metadata, validates the input schema, and rejects paths that
overwrite the source model. The desktop asks for approval of each model’s
SHA-256 fingerprint before unpickling; training CLIs assume trusted input.

Only load trusted local pickles. See the [training guide](../training/README.md)
for training and firmware export commands.
