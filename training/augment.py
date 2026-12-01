"""Training feature augmentation and raw-window perturbations for fixtures."""
import warnings
import numpy as np
from imblearn.over_sampling import ADASYN
from sklearn.preprocessing import StandardScaler
from .features import validate


def augment(samples, rng):
    result = validate(samples).copy()
    angle = rng.uniform(-.08, .08)
    c, s = np.cos(angle), np.sin(angle)
    rotation = np.array([[c,-s,0],[s,c,0],[0,0,1]], dtype=np.float32)
    for start, noise in ((1, .015), (4, .003)):
        result[:, start:start+3] = result[:, start:start+3] @ rotation.T
        result[:, start:start+3] += rng.normal(0, noise, (len(result),3))
    return result


def augment_features(x, y, hard_examples, rng):
    """Keep originals; jitter all rows and apply ADASYN only to ordinary rows."""
    x, y = np.asarray(x, dtype=np.float32), np.asarray(y)
    hard_examples = np.asarray(hard_examples, dtype=bool)
    if (x.ndim != 2 or len(x) == 0 or y.shape != (len(x),)
            or hard_examples.shape != y.shape or not np.isfinite(x).all()):
        raise ValueError("Expected finite features with one label and hard-example flag per row")
    features = [x, x + rng.normal(0, .01 * x.std(axis=0), x.shape)]
    labels = [y, y]
    ordinary, targets = x[~hard_examples], y[~hard_examples]
    classes, counts = np.unique(targets, return_counts=True)
    if len(classes) > 1:
        scaler = StandardScaler().fit(ordinary)
        scaled = scaler.transform(ordinary)
        for label, count in zip(classes, counts):
            if count == counts.max():
                continue
            if count < 2:
                warnings.warn(f"ADASYN skipped class {label}: needs at least two ordinary events",
                              stacklevel=2)
                continue
            sampler = ADASYN(sampling_strategy={label: int(counts.max())},
                             n_neighbors=min(5, int(count) - 1),
                             random_state=int(rng.integers(2**31)))
            try:
                sampled, sampled_labels = sampler.fit_resample(scaled, targets)
            except (RuntimeError, ValueError) as error:
                if ("Not any neigbours belong to the majority class" not in str(error)
                        and "No samples will be generated" not in str(error)):
                    raise
                warnings.warn(f"ADASYN skipped class {label}: {error}", stacklevel=2)
                continue
            features.append(scaler.inverse_transform(sampled[len(ordinary):]))
            labels.append(sampled_labels[len(ordinary):])
    return np.concatenate(features).astype(np.float32), np.concatenate(labels)
