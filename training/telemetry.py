import numpy as np
from .features import validate

UNITS = {"acceleration": "m/s2", "gyroscope": "rad/s", "time": "s"}


def sample_rate(doc):
    if doc.get("units") != UNITS:
        raise ValueError("Telemetry needs calibrated SI units")
    rate = doc.get("sample_rate_hz")
    if type(rate) not in (int, float) or not 0 < rate <= 1000:
        raise ValueError("Invalid telemetry sample rate")
    return rate


def parse_telemetry(doc, device_id, retained):
    if (retained or not isinstance(doc, dict) or type(doc.get("v")) is not int
            or doc["v"] != 1 or doc.get("device_id") != device_id):
        raise ValueError("Invalid telemetry envelope")
    boot = doc.get("boot_id")
    if not isinstance(boot, str) or not boot:
        raise ValueError("Telemetry needs a boot ID")
    rate = sample_rate(doc)
    try:
        samples = validate(doc["samples"])
    except OverflowError as exc:
        raise ValueError("Telemetry samples exceed the numeric range") from exc
    return samples, dict(boot_id=boot, sample_rate_hz=rate, units=UNITS)


def count_gaps(times, rate, previous=None):
    if previous is not None and times[0] <= previous:
        raise ValueError("Out-of-order or duplicate telemetry")
    count = int(np.count_nonzero(np.diff(times) > 2.5 / rate))
    return count + int(previous is not None and float(times[0]) - previous > 2.5 / rate)
