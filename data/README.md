# Data

sample/continuous.json is explicitly synthetic, 100 Hz, with one simulated motion
and surrounding idle context. tests/fixtures/window.json is derived from it.
These fixtures are for pipeline checks.

```text
data/
  partner1-day1/
    raw/           # one JSON file per recording
    processed/
      events.json      # output from preprocessing
      hard_examples/   # reviewed dashboard mismatches
  splits.json      # assigns each user/session to a split
  sample/          # synthetic fixture
```

Use a distinct session name for each collection session, for example
`partner1-day1`. New session names are saved in lowercase. Reuse the same name
for subsequent takes. If existing recordings use case variants for one session,
make their session IDs and the split manifest agree before preprocessing. Raw and
processed folders are ignored by Git.

Session names contain 1–80 letters, digits, spaces, hyphens or underscores,
start with a letter/digit, and exclude Windows reserved names plus `sample`,
`raw` and `processed`. User identity is separate from the lowercased session name.

Recording JSON carries user/session/recording IDs, acquisition timestamps,
sample_rate_hz, SI units, samples and labeled boundaries. New captures also store
`saved_at_ns`, an immutable save timestamp used to order studio episodes. Labeling
older captures preserves their existing filesystem ordering timestamp in this field. See the
[training guide](../training/README.md).
Training data is collected through the USB studio. Raw saves initially have empty `boundaries`;
add reviewed `{start, end, label}` annotations before preprocessing. IDs 0–4
are defined in [shared/labels.json](../shared/labels.json). Unannotated detected
windows become `other`; unmatched annotations remain in `missed_annotations`.
Invalid timestamps, restarts and acquisition gaps invalidate a capture.

Both partners must collect separate train/validation/test sessions and ordinary
handling; do not split windows from one recording across sets.

Offline mining writes `hard_examples.json` beside a single event source by default.
For several sources, pass an explicit output such as
`data/<training-session>/processed/hard_examples.json`. The batch keeps original
samples, human labels, session IDs, and predictions for review. See the
[training guide](../training/README.md#hard-examples-and-warm-start).
