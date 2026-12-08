import json
import sys

import numpy as np
import pytest

from training.augment import augment_features, augment_window
from training import train
from training.features import extract


def motion_window(marker=0, magnitude=1):
    return [[marker, 0, 0, 9.81, 0, 0, 0],
            [marker + .01, magnitude, 0, 9.81, 0, magnitude, 0],
            [marker + .02, 2 * magnitude, 0, 9.81, 0, 2 * magnitude, 0],
            [marker + .03, 0, 0, 9.81, 0, 0, 0]]


def test_augmentation_is_reproducible_and_preserves_class_proportions():
    windows = [motion_window(magnitude=magnitude) for magnitude in (1, 2, 3)]
    x = np.array([extract(window) for window in windows])
    y = [0, 1, 1]
    actual, labels = augment_features(windows, y, np.random.default_rng(250))
    repeated, repeated_labels = augment_features(windows, y, np.random.default_rng(250))
    np.testing.assert_array_equal(actual, repeated)
    np.testing.assert_array_equal(labels, repeated_labels)
    rng = np.random.default_rng(250)
    expected_jitter = x + rng.normal(0, .01 * x.std(axis=0), x.shape)
    np.testing.assert_array_equal(actual[:3], x)
    np.testing.assert_allclose(actual[3:6], expected_jitter, rtol=1e-6)
    expected_variants = [tuple(extract(variant) for variant in augment_window(window, rng))
                         for window in windows]
    np.testing.assert_array_equal(actual[6:], np.concatenate(list(zip(*expected_variants))))
    np.testing.assert_array_equal(labels, np.tile(y, 5))

    paired, paired_labels = augment_features(windows, y, np.random.default_rng(250), paired=True)
    np.testing.assert_array_equal(paired.reshape(9, len(windows), -1)[[0, 1, 3, 4, 5]].reshape(actual.shape), actual)
    np.testing.assert_allclose((paired[3:6] + paired[6:9]) / 2, x, rtol=1e-6)
    np.testing.assert_array_equal(paired_labels, np.tile(y, 9))


def test_raw_variants_preserve_window_order_and_resting_baseline():
    original = np.array(motion_window(marker=10), dtype=np.float32)
    speed, grip, intensity = augment_window(original, np.random.default_rng(42))
    duration = original[-1, 0] - original[0, 0]
    assert .85 <= speed[-1, 0] / duration <= 1.15
    assert speed[-1, 0] != duration and np.all(np.diff(speed[:, 0]) > 0)
    np.testing.assert_array_equal(speed[[0, -1], 1:], original[[0, -1], 1:])
    np.testing.assert_array_equal(grip[:, 0], original[:, 0])
    vectors = original[:, 1:].reshape(-1, 2, 3)
    rotated = grip[:, 1:].reshape(-1, 2, 3)
    np.testing.assert_allclose(rotated @ rotated.transpose(0, 2, 1),
                               vectors @ vectors.transpose(0, 2, 1), atol=1e-5)
    assert not np.array_equal(rotated, vectors)
    np.testing.assert_array_equal(intensity[:, 0], original[:, 0])
    np.testing.assert_array_equal(intensity[0], original[0])
    scale = intensity[1, 1] / original[1, 1]
    assert .9 <= scale <= 1.1 and scale != 1
    np.testing.assert_allclose(intensity[:, 1:] - original[0, 1:],
                               scale * (original[:, 1:] - original[0, 1:]))
    np.testing.assert_array_equal(original, np.array(motion_window(marker=10), dtype=np.float32))

    _, _, _, slower_or_faster, opposite_grip, opposite_intensity = augment_window(
        original, np.random.default_rng(42), paired=True)
    assert slower_or_faster[-1, 0] + speed[-1, 0] == pytest.approx(2 * duration)
    np.testing.assert_allclose((intensity + opposite_intensity) / 2, original, rtol=1e-6)
    assert grip[1, 2] * opposite_grip[1, 2] < 0

    half_speed, half_grip, half_intensity = augment_window(original, np.random.default_rng(42), strength=.5)
    assert half_speed[-1, 0] == pytest.approx((speed[-1, 0] + duration) / 2)
    full_shift = np.linalg.norm(grip[1, 1:4] - original[1, 1:4])
    half_shift = np.linalg.norm(half_grip[1, 1:4] - original[1, 1:4])
    assert half_shift == pytest.approx(full_shift / 2, rel=.01)
    np.testing.assert_allclose(half_intensity, (original + intensity) / 2, rtol=1e-6)

    windows = [motion_window(magnitude=1), motion_window(magnitude=2)]
    full, _ = augment_features(windows, [0, 1], np.random.default_rng(250))
    half, _ = augment_features(windows, [0, 1], np.random.default_rng(250), strength=.5)
    np.testing.assert_allclose(half[2:4], (full[:2] + full[2:4]) / 2, rtol=1e-6)


def test_nonfinite_features_are_rejected():
    with pytest.raises(ValueError, match="finite"):
        window = motion_window()
        window[0][1] = np.nan
        augment_features([window], [0], np.random.default_rng(1))


def test_train_routes_hard_examples_and_holds_out_other_sessions(tmp_path, monkeypatch):
    splits = {name: [f"user/{name}"] for name in ("train", "validation", "test")}
    events = [dict(user_id="user", session_id=name, recording_id=f"{name}-{label}", label=label,
                   samples=motion_window(marker=i, magnitude=label + 1))
              for i, name in enumerate(splits) for label in range(4)]
    extra = [{**events[1], "samples": motion_window(magnitude=9)}]
    for name, data in (("events", events), ("splits", splits)):
        (tmp_path / f"{name}.json").write_text(json.dumps(data))
    hard_dir = tmp_path / "hard_examples"
    hard_dir.mkdir()
    (hard_dir / "hard-example-take.json").write_text(json.dumps(extra))
    repeated = tmp_path / "overlapping-mining-batch.json"
    repeated.write_text(json.dumps(extra))
    calls = []

    def augment_spy(windows, y, rng, paired, strength):
        calls.append((windows, paired, strength))
        return augment_features(windows, y, rng, paired=paired, strength=strength)

    monkeypatch.setattr(train, "augment_features", augment_spy)
    monkeypatch.setattr(sys, "argv", ["train", str(tmp_path / "events.json"),
                        str(tmp_path / "splits.json"), "--output", str(tmp_path / "model"),
                        "--hard-examples", str(hard_dir), "--hard-examples", str(repeated), "--augment"])
    train.main()
    windows = [event["samples"] for event in events[:4] + extra]
    assert calls == [(windows, False, 1.0), (windows, True, 1.0)]
# Generated by Codex
