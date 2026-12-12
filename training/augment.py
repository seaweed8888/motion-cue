"""Training feature and IMU window augmentation."""
import numpy as np
from .features import extract, validate


def augment(samples, rng):
    result = validate(samples).copy()
    angle = rng.uniform(-.08, .08)
    c, s = np.cos(angle), np.sin(angle)
    rotation = np.array([[c,-s,0],[s,c,0],[0,0,1]], dtype=np.float32)
    for start, noise in ((1, .015), (4, .003)):
        result[:, start:start+3] = result[:, start:start+3] @ rotation.T
        result[:, start:start+3] += rng.normal(0, noise, (len(result),3))
    return result


def augment_window(samples, rng, paired=False, strength=1.0):
    """Make separate speed, grip rotation, and motion intensity variants."""
    samples = validate(samples)
    t = samples[:, 0].astype(np.float64) - float(samples[0, 0])
    duration_scale = rng.uniform(.85, 1.15)
    axis = rng.normal(size=3)
    axis /= np.linalg.norm(axis)
    angle = strength * rng.uniform(-np.deg2rad(8), np.deg2rad(8))
    intensity_scale = rng.uniform(.9, 1.1)
    vectors = samples[:, 1:].reshape(-1, 2, 3)
    rest = samples[0, 1:]
    variants = []
    for direction in ((1, -1) if paired else (1,)):
        scale = 1 + direction * strength * (duration_scale - 1)
        count = max(3, round((len(t) - 1) * scale) + 1)
        source_times = np.linspace(0, t[-1], count)
        speed = np.column_stack([source_times * scale,
                                 *(np.interp(source_times, t, channel) for channel in samples[:, 1:].T)])

        c, s = np.cos(angle), np.sin(direction * angle)
        grip = samples.copy()
        rotated = c * vectors + s * np.cross(axis, vectors) + (1 - c) * (vectors @ axis)[..., None] * axis
        grip[:, 1:] = rotated.reshape(-1, 6)

        intensity = samples.copy()
        scale = 1 + direction * strength * (intensity_scale - 1)
        intensity[:, 1:] = rest + scale * (samples[:, 1:] - rest)
        variants.extend((speed, grip, intensity))
    return variants


def augment_features(windows, y, rng, paired=False, strength=1.0):
    """Return features in blocks, with each block following source window order."""
    x = np.asarray([extract(window) for window in windows], dtype=np.float32)
    y = np.asarray(y)
    if x.ndim != 2 or len(x) == 0 or y.shape != (len(x),) or not np.isfinite(x).all():
        raise ValueError("Expected finite features with one label per row")
    noise = strength * rng.normal(0, .01 * x.std(axis=0), x.shape)
    jittered = (x + noise, x - noise) if paired else (x + noise,)
    raw_variants = [tuple(extract(variant) for variant in augment_window(window, rng, paired, strength))
                    for window in windows]
    blocks = (x, *jittered, *zip(*raw_variants))
    return np.concatenate(blocks).astype(np.float32), np.tile(y, len(blocks))
