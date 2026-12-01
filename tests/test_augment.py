import json
import sys

import numpy as np
import pytest

from training.augment import augment_features
from training import train


def test_adasyn_uses_only_ordinary_events_and_jitter_is_reproducible():
    x = np.array([[v, 7] for v in [0, 1, .1, .2, .3, .8, .9, 1.1, 100]],
                 dtype=np.float32)
    y = np.array([0, 0, 1, 1, 1, 1, 1, 1, 2])
    hard = np.array([False] * 8 + [True])
    actual, labels = augment_features(x, y, hard, np.random.default_rng(250))
    repeated, repeated_labels = augment_features(x, y, hard, np.random.default_rng(250))
    np.testing.assert_array_equal(actual, repeated)
    np.testing.assert_array_equal(labels, repeated_labels)
    np.testing.assert_array_equal(actual[:9], x)
    expected_jitter = x + np.random.default_rng(250).normal(0, .01 * x.std(axis=0), x.shape)
    np.testing.assert_allclose(actual[9:18], expected_jitter, rtol=1e-6)
    assert len(actual) == 22
    assert np.all(labels[18:] == 0)
    assert np.all((actual[18:, 0] >= 0) & (actual[18:, 0] <= 1))
    assert np.all(actual[:, 1] == 7)
    assert np.sum(labels == 2) == 2


@pytest.mark.parametrize("hard", [[True] * 4, [False] * 4])
def test_balanced_or_all_hard_events_only_get_jitter(hard):
    x = np.arange(8).reshape(4, 2)
    actual, labels = augment_features(x, [0, 0, 1, 1], hard, np.random.default_rng(1))
    assert actual.shape == (8, 2)
    np.testing.assert_array_equal(labels, [0, 0, 1, 1] * 2)


@pytest.mark.parametrize("values, labels, warning", [
    ([0, 1, 2], [0, 1, 1], "at least two"),
    ([0, .1, 10, 11, 12, 13], [0, 0, 1, 1, 1, 1], "neigbours"),
    ([0, 1, .1, .9, 2], [0, 0, 1, 1, 1], "No samples"),
])
def test_unsupported_adasyn_class_still_gets_jitter(values, labels, warning):
    x = np.asarray(values).reshape(-1, 1)
    with pytest.warns(UserWarning, match=warning):
        actual, result = augment_features(x, labels, [False] * len(x), np.random.default_rng(1))
    assert len(actual) == 2 * len(x)
    np.testing.assert_array_equal(result, labels * 2)


def test_nonfinite_features_are_rejected():
    with pytest.raises(ValueError, match="finite"):
        augment_features([[np.nan]], [0], [False], np.random.default_rng(1))


def test_train_routes_hard_examples_and_holds_out_other_sessions(tmp_path, monkeypatch):
    splits = {name: [f"user/{name}"] for name in ("train", "validation", "test")}
    events = [dict(user_id="user", session_id=name, recording_id=name, label=label,
                   samples=[i, label])
              for i, name in enumerate(splits) for label in range(4)]
    events[0]["hard_example"] = {}
    extra = [{**events[1], "samples": [0, 9]}]
    for name, data in (("events", events), ("splits", splits), ("hard", extra)):
        (tmp_path / f"{name}.json").write_text(json.dumps(data))
    monkeypatch.setattr(train, "extract", lambda samples: np.asarray(samples))
    calls = []

    def augment_spy(x, y, hard, rng):
        calls.append(hard)
        assert len(x) == 5
        assert all(row[0] == 0 for row in x)
        return x, y

    monkeypatch.setattr(train, "augment_features", augment_spy)
    monkeypatch.setattr(sys, "argv", ["train", str(tmp_path / "events.json"),
                        str(tmp_path / "splits.json"), "--output", str(tmp_path / "model"),
                        "--hard-examples", str(tmp_path / "hard.json"), "--augment"])
    train.main()
    assert calls == [[True, False, False, False, True]]
