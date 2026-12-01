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
    events = [dict(user_id="one", session_id=name, recording_id=name,
                   label=label, samples=window, synthetic=True)
              for name in splits for label in range(4)]
    events_path, splits_path = tmp_path / "events.json", tmp_path / "splits.json"
    events_path.write_text(json.dumps(events))
    splits_path.write_text(json.dumps(splits))
    model_path = tmp_path / "baseline/model.pkl"
    monkeypatch.setattr(sys, "argv", ["train", str(events_path), str(splits_path),
                                     "--output", str(model_path.parent), "--allow-synthetic"])
    train.main()
    return events_path, splits_path, model_path


def test_mining_replay_and_warm_start(dataset, tmp_path, monkeypatch):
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
    output = tmp_path / "warm/model.pkl"
    monkeypatch.setattr(sys, "argv", ["train", str(events_path), str(splits_path),
        "--hard-examples", str(mined_path), "--warm-start", str(model_path),
        "--add-trees", "3", "--output", str(output.parent), "--config", str(config), "--allow-synthetic"])
    parent_bytes = model_path.read_bytes()
    train.main()
    before = pickle.loads(parent_bytes)
    after = pickle.loads(output.read_bytes())
    assert len(after["model"].estimators_) == 23
    assert model_path.read_bytes() == parent_bytes
    assert after["synthetic"]
    for old, retained in zip(before["model"].estimators_, after["model"].estimators_):
        np.testing.assert_array_equal(old.tree_.value, retained.tree_.value)
        np.testing.assert_array_equal(old.tree_.threshold, retained.tree_.threshold)
    assert after["model"].estimators_[-1].tree_.weighted_n_node_samples[0] == 8
    export_model.export(after, tmp_path / "gesture_model.h")
    assert "MOTIONCUE_MODEL_READY 1" in (tmp_path / "gesture_model.h").read_text()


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
    with pytest.raises(ValueError, match="Synthetic models"):
        train.main()
    for confidence in (-.1, 1.1, float("nan")):
        with pytest.raises(ValueError, match="confidence"):
            mine_hard_examples.mine(artifact, events, splits, confidence)


@pytest.mark.parametrize("args", [["--add-trees", "2"],
                                  ["--warm-start", "unused.pkl", "--add-trees", "0"]])
def test_invalid_tree_options(dataset, tmp_path, monkeypatch, args):
    events_path, splits_path, _ = dataset
    monkeypatch.setattr(sys, "argv", ["train", str(events_path), str(splits_path),
        "--output", str(tmp_path / "bad.pkl"), *args])
    with pytest.raises(SystemExit):
        train.main()
