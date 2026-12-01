# Models

Training creates a new folder for each run, for example `models/baseline/`.
It contains `model.pkl` and `metadata.json` with the feature version, threshold,
split assignments, model parameters, and training sources. Evaluation writes
`metrics.json` and `confusion_matrix.png` under `validation/` or `test/`
inside that model folder. Metrics identify the input files and their SHA-256
hashes and report missed annotations separately from classifier results. Use
`--overwrite` to replace an evaluation or `--output` to save a new one.
Generated model folders are ignored by Git.

Only load trusted local pickles. See the [training guide](../training/README.md)
for training and firmware export commands.
