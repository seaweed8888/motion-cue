import json
import sys
from unittest.mock import Mock

import pytest
from monitoring import live
from training import label_take


def test_numbered_labels_match_studio_with_mining_and_multiple_users(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "ROOT", tmp_path)
    session = tmp_path / "data/day1"
    raw = session / "raw"
    mining = session / "processed/hard_examples"
    raw.mkdir(parents=True)
    mining.mkdir(parents=True)
    for path, user in ((mining / "hard-example-a.json", "one"),
                       (raw / "b.json", "one"), (raw / "c.json", "two"),
                       (raw / "d.json", "one")):
        doc = dict(user_id=user, session_id="day1", boundaries=[])
        path.write_text(json.dumps([dict(doc, label=1)] if path.parent == mining else doc))
    expected = [row[0] for row in live.saved_episodes("one", "day1")]
    assert len(expected) == 3
    assert label_take.episodes(session, "one") == expected
    with pytest.raises(ValueError, match="multiple users"):
        label_take.episodes(session)
    selected = raw / "d.json"
    action = Mock(return_value=[])
    monkeypatch.setattr(label_take, "label", action)
    monkeypatch.setattr(sys, "argv", ["label_take", str(session), str(expected.index(selected)+1),
                                    "twist", "--user", "one"])
    label_take.main()
    action.assert_called_once_with(selected, 3, False)


def test_mined_episode_is_listed_but_never_rewritten(tmp_path):
    path = tmp_path / "processed/hard_examples/hard-example-a.json"
    path.parent.mkdir(parents=True)
    original = '[{"label": 1}]'
    path.write_text(original)
    assert "Mined example" in label_take.describe(path)
    with pytest.raises(SystemExit, match="Mined examples cannot"):
        label_take.label(path, 3, True)
    assert path.read_text() == original


def test_relabel_keeps_annotation_when_no_gesture_is_detected(tmp_path):
    from training.telemetry import UNITS

    take = tmp_path / "take.json"
    original = json.dumps(dict(user_id="one", session_id="day1", recording_id="take",
                               sample_rate_hz=100, units=UNITS,
                               samples=[[i/100, 0, 0, 9.81, 0, 0, 0] for i in range(100)],
                               boundaries=[dict(start=.6, end=.8, label=1)]))
    take.write_text(original)
    with pytest.raises(SystemExit, match="No gestures detected after settling"):
        label_take.label(take, 2, True)
    assert take.read_text() == original


@pytest.mark.parametrize("stored_timestamp", [False, True])
def test_labeling_and_relabeling_preserve_episode_order(tmp_path, monkeypatch, stored_timestamp):
    from training.session_paths import episode_saved_at
    from training.telemetry import UNITS
    monkeypatch.setattr(live, "ROOT", tmp_path)
    session = tmp_path / "data/day1"
    raw = session / "raw"
    raw.mkdir(parents=True)
    samples = [[i/100, 0, 0, 9.81, 2 if 80 <= i < 110 else 0, 0, 0] for i in range(200)]
    for i, name in enumerate(("a.json", "b.json")):
        doc = dict(user_id="one", session_id="day1", recording_id=name, sample_rate_hz=100,
                   units=UNITS, samples=samples, boundaries=[])
        if stored_timestamp:
            doc["saved_at_ns"] = 100 + i
        (raw / name).write_text(json.dumps(doc))
    order = label_take.episodes(session)
    timestamps = {path: episode_saved_at(path, json.loads(path.read_text())) for path in order}
    for path in order:
        assert len(label_take.label(path, 1, False)) == 1
        assert label_take.episodes(session) == order
        assert [row[0] for row in live.saved_episodes("one", "day1")] == order
        assert len(label_take.label(path, 3, True)) == 1
        doc = json.loads(path.read_text())
        assert doc["saved_at_ns"] == timestamps[path]
        assert doc["samples"] == samples and doc["boundaries"][0]["label"] == 3
        assert label_take.episodes(session) == order
