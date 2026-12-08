import json
from pathlib import Path
import pickle
import sys

import numpy as np
import pytest
from sklearn.ensemble import RandomForestClassifier

from training import evaluate, export_model


@pytest.mark.parametrize("collision", ["same", "relative", "header_alias", "metadata_alias"])
def test_export_rejects_input_collisions_before_loading(tmp_path, monkeypatch, collision):
    source = tmp_path / "model.pkl"
    source.write_bytes(b"original model")
    output = tmp_path / "gesture_model.h"
    if collision == "same":
        output = source
    elif collision == "relative":
        monkeypatch.chdir(tmp_path)
        output = Path("model.pkl")
    else:
        target = output if collision == "header_alias" else output.with_suffix(".json")
        target.hardlink_to(source)
    monkeypatch.setattr(sys, "argv", ["export", str(source), "--output", str(output)])
    with pytest.raises(SystemExit):
        export_model.main()
    assert source.read_bytes() == b"original model"
    if collision.endswith("alias"):
        assert target.read_bytes() == b"original model"


@pytest.mark.parametrize("features", [2, 56])
def test_export_rejects_wrong_feature_count_without_changing_outputs(tmp_path, features):
    model = RandomForestClassifier(n_estimators=1, random_state=1).fit(np.zeros((4, features)), range(4))
    header = tmp_path / "model.h"
    metadata = header.with_suffix(".json")
    header.write_bytes(b"old header")
    metadata.write_bytes(b"old metadata")
    with pytest.raises(ValueError, match="55 features"):
        export_model.export(dict(model=model, feature_version=1, threshold=.75, synthetic=False), header)
    assert header.read_bytes() == b"old header"
    assert metadata.read_bytes() == b"old metadata"


@pytest.fixture
def evaluation(tmp_path, monkeypatch):
    model = RandomForestClassifier(n_estimators=1, random_state=1).fit(np.zeros((4, 55)), range(4))
    model_path = tmp_path / "model.pkl"
    model_path.write_bytes(pickle.dumps(dict(model=model, threshold=.75, synthetic=True,
        splits={name: [f"one/{name}"] for name in ("train", "validation", "test")})))
    window = json.loads(Path("tests/fixtures/window.json").read_text())
    events = tmp_path / "events.json"
    events.write_text(json.dumps([dict(user_id="one", session_id="test", recording_id=str(i),
                                      label=i, samples=window) for i in range(4)]))
    output = tmp_path / "evaluation"
    output.mkdir()
    (output / "confusion_matrix.png").write_bytes(b"old plot")
    (output / "metrics.json").write_bytes(b"old metrics")
    (output / "notes.txt").write_bytes(b"keep notes")
    monkeypatch.setattr(evaluate, "save_confusion_matrix", lambda truth, prediction, path, *args: path.write_bytes(b"new plot"))
    monkeypatch.setattr(sys, "argv", ["evaluate", str(model_path), str(events), "--split", "test",
                                     "--output", str(output), "--overwrite"])
    return output


@pytest.mark.parametrize("failure", ["first", "second", "missing_plot", "rollback"])
def test_evaluation_overwrite_preserves_previous_results(evaluation, monkeypatch, failure):
    output = evaluation
    if failure == "missing_plot":
        (output / "confusion_matrix.png").unlink()
    replace = Path.replace
    def install(source, target):
        restoring = source.parent.name.startswith(".evaluation-backup-")
        if restoring and failure == "rollback":
            raise PermissionError("cannot restore plot")
        if not restoring and target.name == ("confusion_matrix.png" if failure == "first" else "metrics.json"):
            raise PermissionError("output locked")
        return replace(source, target)
    monkeypatch.setattr(Path, "replace", install)
    with pytest.raises(OSError, match="retained in" if failure == "rollback" else "output locked"):
        evaluate.main()
    assert (output / "metrics.json").read_bytes() == b"old metrics"
    assert (output / "notes.txt").read_bytes() == b"keep notes"
    backups = list(output.parent.glob(".evaluation-backup-*"))
    if failure == "rollback":
        assert len(backups) == 1
        assert (backups[0] / "confusion_matrix.png").read_bytes() == b"old plot"
        assert (backups[0] / "metrics.json").read_bytes() == b"old metrics"
    else:
        assert not backups
        if failure == "missing_plot":
            assert not (output / "confusion_matrix.png").exists()
        else:
            assert (output / "confusion_matrix.png").read_bytes() == b"old plot"
        monkeypatch.setattr(Path, "replace", replace)
        evaluate.main()
        assert (output / "confusion_matrix.png").read_bytes() == b"new plot"
        assert json.loads((output / "metrics.json").read_text())["split"] == "test"
        assert not list(output.parent.glob(".evaluation-backup-*"))


def test_evaluation_rejects_second_writer_during_publication(evaluation, monkeypatch):
    replace = Path.replace
    competing_writes = []

    def install(source, target):
        result = replace(source, target)
        if target == evaluation / "confusion_matrix.png" and not competing_writes:
            competing_writes.append(target)
            with pytest.raises(SystemExit, match="Another evaluation is writing"):
                evaluate.main()
        return result

    monkeypatch.setattr(Path, "replace", install)
    evaluate.main()
    assert len(competing_writes) == 1
    assert (evaluation / "confusion_matrix.png").read_bytes() == b"new plot"
    assert json.loads((evaluation / "metrics.json").read_text())["split"] == "test"
    monkeypatch.setattr(Path, "replace", replace)
    evaluate.main()


@pytest.mark.parametrize("alias", [False, True])
def test_evaluation_rejects_input_collision(evaluation, monkeypatch, alias):
    source = evaluation.parent / "events.json"
    target = evaluation / "metrics.json"
    target.unlink()
    if alias:
        target.hardlink_to(source)
    else:
        source.rename(target)
        monkeypatch.setattr(sys, "argv", [arg if arg != str(source) else str(target) for arg in sys.argv])
    original = target.read_bytes()
    with pytest.raises(SystemExit):
        evaluate.main()
    assert target.read_bytes() == original
    assert (evaluation / "confusion_matrix.png").read_bytes() == b"old plot"
# Generated by Codex
