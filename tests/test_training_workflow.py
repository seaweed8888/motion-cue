import json
from hashlib import sha256
from pathlib import Path
import sys
import pickle
import numpy as np
import pytest
from sklearn.ensemble import RandomForestClassifier
from training import train, evaluate, export_model, preprocess
from training.augment import augment


def test_training_evaluation_export_and_preprocess(tmp_path,monkeypatch):
    from matplotlib.figure import Figure

    window=json.loads(Path("tests/fixtures/window.json").read_text())
    rng=np.random.default_rng(4)
    events=[]
    splits={"train":[],"validation":[],"test":[]}
    for split in splits:
        for user in ("one","two"):
            splits[split].append(f"{user}/{split}")
            for label in range(4):
                for repeat in range(3):
                    samples = window
                    if split == "train" and repeat == 2:
                        samples = augment(window, rng)
                        samples[:, 1] += label
                        samples = samples.tolist()
                    events.append(dict(user_id=user,session_id=split,
                        recording_id=f"{user}-{split}-{label}-{repeat}",label=label,
                        synthetic=True, augmented=split == "train" and repeat == 2, samples=samples))
    sources = []
    for split in splits:
        session = tmp_path / split
        events_path = session / "processed/events.json"
        events_path.parent.mkdir(parents=True)
        missed = [dict(user_id="one", session_id="test", recording_id="missing",
                       start=.01, end=.06, label=3)] if split == "test" else []
        events_path.write_text(json.dumps(dict(events=[e for e in events if e["session_id"] == split],
                                              missed_annotations=missed)))
        sources.append(str(session))
    splits_path=tmp_path/"splits.json"
    splits_path.write_text(json.dumps(splits))
    run = tmp_path / "baseline"
    savefig = Figure.savefig
    comparison_titles = []

    def inspect_comparison(fig, path, *args, **kwargs):
        if Path(path).parent.name == "run":
            assert len(fig.axes) == 3
            comparison_titles.extend([fig.get_suptitle(), *(ax.get_title() for ax in fig.axes)])
            assert len({ax.images[0].get_clim() for ax in fig.axes}) == 1
        return savefig(fig, path, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", inspect_comparison)
    monkeypatch.setattr(sys, "argv", ["train", *sources, str(splits_path), "--output", str(run),
                                     "--allow-synthetic", "--tune-augmentation-strength"])
    train.main()
    assert {p.name for p in run.iterdir()} == {"augmented-5", "augmented-9", "unaugmented", "confusion_matrix.png"}
    assert (run / "confusion_matrix.png").read_bytes().startswith(b"\x89PNG")
    assert comparison_titles == ["SYNTHETIC FIXTURE · Validation confusion matrices · 24 validation samples per model",
                                 "Non-augmented\n16 training samples", "Augmented 5 · 0.5× strength\n120 training samples",
                                 "Augmented 9 · 0.5× strength\n216 training samples"]
    for variant, fitted_rows in (("unaugmented", 16), ("augmented-5", 120), ("augmented-9", 216)):
        folder = run / variant
        assert {p.name for p in folder.iterdir()} == {"model.pkl", "metadata.json"}
        metadata = json.loads((folder / "metadata.json").read_text())
        assert metadata["splits"] == splits and metadata["event_sources"] == sources
        assert metadata["augmented"] is (variant != "unaugmented")
        assert metadata["fitted_rows"] == fitted_rows
        assert metadata["rows_per_window"] == fitted_rows // metadata["training_events"]
        if variant == "unaugmented":
            assert metadata["augmentation_strength"] is None
            assert "augmentation_strength_tuning" not in metadata
        else:
            assert metadata["augmentation_strength"] == .5
            assert metadata["augmentation_strength_tuning"]["validation_macro_f1"] == {
                "0.5": .1, "0.75": .1, "1.0": .1}
    model_folder = run / "unaugmented"
    model = model_folder / "model.pkl"
    for split in ("validation", "test"):
        monkeypatch.setattr(sys, "argv", ["evaluate", str(model), *sources, "--split", split])
        evaluate.main()
        metrics_path = model_folder / split / "metrics.json"
        metrics = json.loads(metrics_path.read_text())
        assert metrics["synthetic"] and metrics["segmentation"]["complete"]
        assert metrics["segmentation"]["missed_annotation_count"] == (1 if split == "test" else 0)
        assert metrics["event_sources"][2]["sha256"] == sha256(events_path.read_bytes()).hexdigest()
        assert (model_folder / split / "confusion_matrix.png").exists()
    with pytest.raises(SystemExit):
        evaluate.main()
    events_path.write_bytes(events_path.read_bytes() + b" ")
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--overwrite"])
    evaluate.main()
    assert json.loads(metrics_path.read_text())["event_sources"][2]["sha256"] == sha256(events_path.read_bytes()).hexdigest()
    monkeypatch.setattr(sys,"argv",["export",str(model),"--output",str(tmp_path/"gesture_model.h"),"--allow-synthetic"])
    export_model.main()
    assert "MOTIONCUE_MODEL_READY 1" in (tmp_path/"gesture_model.h").read_text()
    session = tmp_path / "capture"
    raw = session / "raw/first.json"
    raw.parent.mkdir(parents=True)
    recording = json.loads(Path("data/sample/continuous.json").read_text())
    recording["boundaries"].append({"start": .01, "end": .06, "label": 3})
    raw.write_text(json.dumps(recording))
    monkeypatch.setattr(sys,"argv",["preprocess",str(session)])
    preprocess.main()
    result = json.loads((session / "processed/events.json").read_text())
    assert len(result["events"]) == 1
    assert result["missed_annotations"][0]["recording_id"] == recording["recording_id"]
    assert result["missed_annotations"][0]["start"] == .01


def test_preprocess_preserves_raw_and_previous_output(tmp_path, monkeypatch):
    raw, output = tmp_path / "raw.json", tmp_path / "events.json"
    original = Path("data/sample/continuous.json").read_bytes()
    raw.write_bytes(original)
    monkeypatch.setattr(sys, "argv", ["preprocess", str(raw), "--output", str(raw)])
    with pytest.raises(SystemExit):
        preprocess.main()
    assert raw.read_bytes() == original

    output.write_text("previous data")
    monkeypatch.setattr(sys, "argv", ["preprocess", str(raw), "--output", str(output)])

    def interrupted_dump(data, stream):
        stream.write("partial")
        raise OSError("disk full")

    monkeypatch.setattr(preprocess.json, "dump", interrupted_dump)
    with pytest.raises(OSError, match="disk full"):
        preprocess.main()
    assert output.read_text() == "previous data"
    assert set(tmp_path.iterdir()) == {raw, output}


def test_legacy_session_case_conflicts_are_reported(tmp_path, monkeypatch):
    recording = json.loads(Path("data/sample/continuous.json").read_text())
    recordings = [tmp_path / "one.json", tmp_path / "two.json"]
    for path, name in zip(recordings, ("Day1", "day1")):
        path.write_text(json.dumps(dict(recording, session_id=name)))
    output = tmp_path / "events.json"
    monkeypatch.setattr(sys, "argv", ["preprocess", *map(str, recordings), "--output", str(output)])
    with pytest.raises(ValueError, match="Session names differ only by case"):
        preprocess.main()
    assert not output.exists()
    with pytest.raises(ValueError, match="Session names differ only by case"):
        train.split_events([], {"train": ["one/Day1"], "validation": ["one/day1"], "test": ["one/day2"]})


@pytest.mark.parametrize("split", ["validation", "test"])
def test_augmented_recording_cannot_enter_held_out_split(tmp_path, monkeypatch, split):
    recording = json.loads(Path("data/sample/continuous.json").read_text())
    recording.update(user_id="one", session_id=split, augmented=True)
    raw, processed = tmp_path / "raw.json", tmp_path / "events.json"
    raw.write_text(json.dumps(recording))
    monkeypatch.setattr(sys, "argv", ["preprocess", str(raw), "--output", str(processed)])
    preprocess.main()

    splits = {name: [f"one/{name}"] for name in ("train", "validation", "test")}
    with pytest.raises(ValueError, match=f"Augmented recording .* cannot enter the {split} split"):
        train.split_events(preprocess.load_events([processed]), splits)


@pytest.mark.parametrize("model_synthetic", [False, True])
@pytest.mark.parametrize("data_synthetic", [False, True])
def test_evaluation_labels_synthetic_model_or_data(tmp_path, monkeypatch,
                                                 model_synthetic, data_synthetic):
    window = json.loads(Path("tests/fixtures/window.json").read_text())
    splits = {name: [f"one/{name}"] for name in ("train", "validation", "test")}
    events = [dict(user_id="one", session_id=name, recording_id=name, label=label,
                   samples=window, synthetic=data_synthetic and label == 1)
              for name in splits for label in range(4)]
    model = RandomForestClassifier(n_estimators=1, max_depth=1, random_state=1).fit(
        np.zeros((4, 55)), [0, 1, 2, 3])
    artifact = dict(model=model, feature_version=1, threshold=.75, splits=splits,
                    synthetic=model_synthetic)
    model_path, events_path = tmp_path/"model.pkl", tmp_path/"events.json"
    model_path.write_bytes(pickle.dumps(artifact))
    events_path.write_text(json.dumps(events))
    import matplotlib.pyplot as plt
    titles = []
    def savefig(path):
        titles.append(plt.gca().get_title())
        path.write_bytes(b"plot")

    monkeypatch.setattr(plt, "savefig", savefig)
    monkeypatch.setattr(sys, "argv", ["evaluate", str(model_path), str(events_path),
                                     "--output", str(tmp_path/"evaluation")])
    evaluate.main()
    metrics = json.loads((tmp_path/"evaluation/metrics.json").read_text())
    assert metrics["synthetic"] is (model_synthetic or data_synthetic)
    assert not metrics["segmentation"]["complete"]
    assert ("SYNTHETIC FIXTURE" in titles[0]) is (model_synthetic or data_synthetic)
