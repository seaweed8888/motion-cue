# Models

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
Generated model folders are ignored by Git.

Only load trusted local pickles. See the [training guide](../training/README.md)
for training and firmware export commands.
