import json
import pickle
import sys
from pathlib import Path

import numpy as np
import pytest

from training import export_model, mine_hard_examples, train


@pytest.fixture
def dataset(tmp_path, monkeypatch):
    window = json.loads(Path("tests/fixtures/window.json").read_text())
    splits = {name: [f"one/{name}"] for name in ("train", "validation", "test")}
    test_window = [[row[0], row[1] + 10, *row[2:]] for row in window]
    events = [dict(user_id="one", session_id=name, recording_id=f"{name}-{label}",
                   label=label, samples=test_window if name == "test" else window, synthetic=True)
              for name in splits for label in range(4)]
    events_path, splits_path = tmp_path / "events.json", tmp_path / "splits.json"
    events_path.write_text(json.dumps(events))
    splits_path.write_text(json.dumps(splits))
    run = tmp_path / "baseline"
    model_path = run / "unaugmented/model.pkl"
    monkeypatch.setattr(sys, "argv", ["train", str(events_path), str(splits_path),
                                     "--output", str(run), "--allow-synthetic"])
    train.main()
    return events_path, splits_path, model_path


def test_replayed_window_cannot_override_its_original_label(dataset, tmp_path, monkeypatch):
    events_path, splits_path, _ = dataset
    original = json.loads(events_path.read_text())[0]
    conflicting = dict(original, label=(original["label"] + 1) % 4)
    replay = tmp_path / "replay.json"
    replay.write_text(json.dumps([conflicting]), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["train", str(events_path), str(splits_path),
                                     "--hard-examples", str(replay), "--output", str(tmp_path / "reject")])
    with pytest.raises(ValueError, match="Conflicting labels"):
        train.main()


@pytest.mark.parametrize("legacy", [False, True])
def test_mining_replay_and_warm_start(dataset, tmp_path, monkeypatch, legacy):
    events_path, splits_path, model_path = dataset
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["mine", str(model_path), str(events_path),
                                     str(splits_path), "--allow-synthetic"])
    mine_hard_examples.main()
    mined_path = tmp_path / "hard_examples.json"
    mined = json.loads(mined_path.read_text())
    assert len(mined) == 4
    assert {e["session_id"] for e in mined} == {"train"}
    assert [e["label"] for e in mined] == list(range(4))
    assert mined[0]["hard_example"]["reasons"] == ["low_confidence"]
    assert mined[1]["hard_example"]["reasons"] == ["misclassified", "low_confidence"]
    assert all(e["synthetic"] for e in mined)
    with pytest.raises(FileExistsError):
        mine_hard_examples.main()
    config = tmp_path / "config.yaml"
    config.write_text("n_estimators: 20\nmax_depth: 5\nrandom_state: 250\nrejection_threshold: 0.75\n")
    parent_run = model_path.parent.parent
    if legacy:
        original_run = parent_run
        parent_run = tmp_path / "previous-run"
        for variant, source in (("unaugmented", "unaugmented"), ("augmented", "augmented-5")):
            folder = parent_run / variant
            folder.mkdir(parents=True)
            (folder / "model.pkl").write_bytes((original_run / source / "model.pkl").read_bytes())
    output = tmp_path / "warm"
    monkeypatch.setattr(sys, "argv", ["train", str(events_path), str(splits_path),
        "--hard-examples", str(mined_path), "--warm-start", str(parent_run),
        "--add-trees", "3", "--output", str(output), "--config", str(config), "--allow-synthetic"])
    parents = {path.parent.name: path.read_bytes() for path in parent_run.glob("*/model.pkl")}
    train.main()
    for variant, row_count in (("unaugmented", 8), ("augmented-5", 40), ("augmented-9", 72)):
        parent_variant = "augmented" if legacy and variant != "unaugmented" else variant
        parent = parent_run / parent_variant / "model.pkl"
        after = pickle.loads((output / variant / "model.pkl").read_bytes())
        before = pickle.loads(parents[parent_variant])
        assert len(after["model"].estimators_) == 23
        assert parent.read_bytes() == parents[parent_variant]
        assert after["synthetic"]
        for old, retained in zip(before["model"].estimators_, after["model"].estimators_):
            np.testing.assert_array_equal(old.tree_.value, retained.tree_.value)
            np.testing.assert_array_equal(old.tree_.threshold, retained.tree_.threshold)
        assert after["model"].estimators_[-1].tree_.weighted_n_node_samples[0] == row_count
        metadata = json.loads((output / variant / "metadata.json").read_text())
        assert metadata["parent_model"] == str(parent)
    export_model.export(after, tmp_path / "gesture_model.h")
    assert "MOTIONCUE_MODEL_READY 1" in (tmp_path / "gesture_model.h").read_text()


@pytest.mark.parametrize("tune_strength", [False, True])
def test_validation_tunes_new_session_weights_and_augmentation_strength(dataset, tmp_path, monkeypatch,
                                                                        tune_strength):
    events_path, splits_path, model_path = dataset
    parent_bytes = model_path.read_bytes()
    events = json.loads(events_path.read_text())
    new = [dict(event, session_id="new", recording_id=f"new-{event['label']}") for event in events[:4]]
    test_window = next(event["samples"] for event in events if event["session_id"] == "test")
    extract = train.extract

    def training_extract(window):
        assert window != test_window
        return extract(window)

    monkeypatch.setattr(train, "extract", training_extract)
    events_path.write_text(json.dumps(events + new))
    splits = json.loads(splits_path.read_text())
    splits["train"].append("one/new")
    splits_path.write_text(json.dumps(splits))
    hard_path = tmp_path / "hard.json"
    hard_path.write_text(json.dumps(new))

    fit = train.RandomForestClassifier.fit
    augment_features = train.augment_features
    candidate_weights = []
    strengths = {12: None}
    winning_strengths = {12: None, 60: .75 if tune_strength else 1., 108: .5 if tune_strength else 1.}

    def record_strength(windows, y, rng, paired, strength):
        features, labels = augment_features(windows, y, rng, paired=paired, strength=strength)
        strengths[len(features)] = strength
        return features, labels

    def record_fit(model, x, y, sample_weight=None):
        assert len(model.estimators_) == 20
        weights = np.ones(len(x)) if sample_weight is None else sample_weight
        model.checked_weight = float(weights[4])
        model.checked_strength = strengths[len(x)]
        model.winning_strength = winning_strengths[len(x)]
        np.testing.assert_array_equal(weights, ([1] * 4 + [model.checked_weight] * 8) * (len(x) // 12))
        candidate_weights.append((len(x), model.checked_strength, model.checked_weight))
        return fit(model, x, y, sample_weight=sample_weight)

    def predict_proba(model, x):
        assert len(x) == 4
        confidence = 1 if model.checked_strength == model.winning_strength and model.checked_weight in (2, 4) else .7
        return confidence * np.eye(4) + (1 - confidence) * np.roll(np.eye(4), 1, axis=1)

    monkeypatch.setattr(train.RandomForestClassifier, "fit", record_fit)
    monkeypatch.setattr(train.RandomForestClassifier, "predict_proba", predict_proba)
    monkeypatch.setattr(train, "augment_features", record_strength)
    output = tmp_path / "tuned"
    argv = ["train", str(events_path), str(splits_path), "--warm-start", str(model_path),
            "--add-trees", "3", "--hard-examples", str(hard_path), "--tune-new-sample-weight",
            "--allow-synthetic", "--output", str(output)]
    monkeypatch.setattr(sys, "argv", argv + (["--tune-augmentation-strength"] if tune_strength else []))
    train.main()

    augmented_strengths = (.5, .75, 1.) if tune_strength else (1.,)
    assert candidate_weights == [(size, strength, weight)
                                 for size, candidates in ((12, (None,)), (60, augmented_strengths),
                                                          (108, augmented_strengths))
                                 for strength in candidates for weight in (1, .5, 2, 4)]
    for variant, size in (("unaugmented", 12), ("augmented-5", 60), ("augmented-9", 108)):
        folder = output / variant
        metadata = json.loads((folder / "metadata.json").read_text())
        tuning = metadata["new_sample_weight_tuning"]
        assert tuning["validation_macro_f1"] == {"1.0": .1, "0.5": .1, "2.0": 1, "4.0": 1}
        selected = pickle.loads((folder / "model.pkl").read_bytes())["model"]
        assert tuning["weight"] == selected.checked_weight == 2
        assert len(selected.estimators_) == 23
        assert metadata["augmentation_strength"] == selected.checked_strength == winning_strengths[size]
        if tune_strength and size != 12:
            assert metadata["augmentation_strength_tuning"]["validation_macro_f1"] == {
                str(strength): 1 if strength == winning_strengths[size] else .1 for strength in augmented_strengths}
        else:
            assert "augmentation_strength_tuning" not in metadata
    assert model_path.read_bytes() == parent_bytes


def test_mining_write_failure_allows_retry(dataset, tmp_path, monkeypatch):
    events_path, splits_path, model_path = dataset
    output = tmp_path / "hard_examples.json"
    monkeypatch.setattr(sys, "argv", ["mine", str(model_path), str(events_path),
                                     str(splits_path), "--allow-synthetic"])
    existing = set(tmp_path.iterdir())
    original_dump = json.dump

    def fail_write(doc, stream, **kwargs):
        stream.write("[")
        raise OSError("disk full")

    monkeypatch.setattr(json, "dump", fail_write)
    with pytest.raises(OSError, match="disk full"):
        mine_hard_examples.main()
    assert set(tmp_path.iterdir()) == existing
    monkeypatch.setattr(json, "dump", original_dump)
    mine_hard_examples.main()
    saved = output.read_bytes()
    assert len(json.loads(saved)) == 4
    with pytest.raises(FileExistsError):
        mine_hard_examples.main()
    assert output.read_bytes() == saved
    assert set(tmp_path.iterdir()) == existing | {output}


def test_training_publishes_variants_only_after_comparison_plot_succeeds(dataset, tmp_path, monkeypatch):
    events_path, splits_path, _ = dataset
    output = tmp_path / "retry"
    existing = set(tmp_path.iterdir())

    def save_plot(truth, variants, path, synthetic):
        assert {model.parent.name for model in path.parent.glob("*/model.pkl")} == {
            "augmented-5", "augmented-9", "unaugmented"}
        raise OSError("plot failed")

    monkeypatch.setattr(train, "save_confusion_comparison", save_plot)
    monkeypatch.setattr(sys, "argv", ["train", str(events_path), str(splits_path),
                                     "--output", str(output), "--allow-synthetic"])
    with pytest.raises(OSError, match="plot failed"):
        train.main()
    assert set(tmp_path.iterdir()) == existing


@pytest.mark.parametrize("session", ["validation", "test", "unknown"])
def test_replay_rejects_nontraining_sessions(dataset, tmp_path, monkeypatch, session):
    events_path, splits_path, model_path = dataset
    event = json.loads(events_path.read_text())[0]
    event["session_id"] = session
    extra = tmp_path / "extra.json"
    extra.write_text(json.dumps([event]))
    monkeypatch.setattr(sys, "argv", ["train", str(events_path), str(splits_path),
        "--hard-examples", str(extra), "--output", str(tmp_path / "bad.pkl"), "--allow-synthetic"])
    with pytest.raises(ValueError, match="training sessions"):
        train.main()


def test_warm_start_guards(dataset, tmp_path, monkeypatch):
    events_path, splits_path, model_path = dataset
    splits = json.loads(splits_path.read_text())
    splits["train"], splits["test"] = splits["test"], splits["train"]
    with pytest.raises(ValueError, match="prior split"):
        train.load_model(model_path, splits)
    splits = json.loads(splits_path.read_text())
    artifact = pickle.loads(model_path.read_bytes())
    artifact["feature_version"] = -1
    incompatible = tmp_path / "incompatible.pkl"
    incompatible.write_bytes(pickle.dumps(artifact))
    with pytest.raises(ValueError, match="Incompatible"):
        train.load_model(incompatible, splits)
    events = json.loads(events_path.read_text())
    for event in events:
        event["synthetic"] = False
    events_path.write_text(json.dumps(events))
    monkeypatch.setattr(sys, "argv", ["train", str(events_path), str(splits_path),
        "--warm-start", str(model_path), "--output", str(tmp_path / "bad.pkl")])
    with pytest.raises(ValueError, match="Held-out validation or test data changed"):
        train.main()
    synthetic_parent = pickle.loads(model_path.read_bytes())
    synthetic_parent["holdout_fingerprints"] = {
        name: train.holdout_fingerprint(rows, []) for name, rows in train.split_events(events, splits).items()
        if name in ("validation", "test")}
    model_path.write_bytes(pickle.dumps(synthetic_parent))
    with pytest.raises(ValueError, match="Synthetic models"):
        train.main()
    for confidence in (-.1, 1.1, float("nan")):
        with pytest.raises(ValueError, match="confidence"):
            mine_hard_examples.mine(artifact, events, splits, confidence)


@pytest.mark.parametrize("args", [["--add-trees", "2"],
                                  ["--warm-start", "unused.pkl", "--add-trees", "0"],
                                  ["--tune-new-sample-weight"]])
def test_invalid_tree_options(dataset, tmp_path, monkeypatch, args):
    events_path, splits_path, _ = dataset
    monkeypatch.setattr(sys, "argv", ["train", str(events_path), str(splits_path),
        "--output", str(tmp_path / "bad.pkl"), *args])
    with pytest.raises(SystemExit):
        train.main()
# Generated by Codex


@pytest.mark.parametrize("warm_start", [False, True])
def test_missing_training_session_rejected_before_fit(dataset, tmp_path, monkeypatch, warm_start):
    events_path, splits_path, model_path = dataset
    splits = json.loads(splits_path.read_text())
    splits["train"].append("one/forgotten-session")
    splits_path.write_text(json.dumps(splits))
    output = tmp_path / "incomplete"
    argv = ["train", str(events_path), str(splits_path), "--output", str(output), "--allow-synthetic"]
    if warm_start:
        argv += ["--warm-start", str(model_path)]
    monkeypatch.setattr(sys, "argv", argv)
    def unexpected_fit(*args, **kwargs):
        pytest.fail("Missing sessions must be rejected before fitting")
    monkeypatch.setattr(train, "fit_variant", unexpected_fit)
    with pytest.raises(ValueError, match="Missing train sessions: one/forgotten-session"):
        train.main()
    assert not output.exists()


def test_training_session_with_only_missed_annotations_is_present(dataset, tmp_path, monkeypatch):
    events_path, splits_path, _ = dataset
    splits = json.loads(splits_path.read_text())
    splits["train"].append("one/missed-only")
    splits_path.write_text(json.dumps(splits))
    events = json.loads(events_path.read_text())
    events_path.write_text(json.dumps(dict(events=events, missed_annotations=[
        dict(user_id="one", session_id="missed-only", recording_id="missed", start=0, end=1, label=1, synthetic=True)])))
    output = tmp_path / "with-miss"
    monkeypatch.setattr(sys, "argv", ["train", str(events_path), str(splits_path),
                                     "--output", str(output), "--allow-synthetic"])
    train.main()
    artifact = pickle.loads((output / "unaugmented/model.pkl").read_bytes())
    assert "one/missed-only" in artifact["splits"]["train"]
