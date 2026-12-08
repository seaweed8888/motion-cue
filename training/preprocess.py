"""Segment continuous recordings before training. Parameters match firmware."""
import argparse
from collections import deque
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
import numpy as np
from .features import validate
from .session_paths import check_session_spelling, session_key
from .telemetry import count_gaps, sample_rate

DEFAULT_ACCELERATION_ONSET = 1.2
DEFAULT_ROTATION_ONSET = 0.7


class Segmenter:
    def __init__(self, acceleration_onset=DEFAULT_ACCELERATION_ONSET, rotation_onset=DEFAULT_ROTATION_ONSET):
        self.acceleration_onset, self.rotation_onset = acceleration_onset, rotation_onset
        self.baseline = None
        self.pre = deque(maxlen=32)
        self.state, self.onset, self.quiet = "idle", None, None
        self.started = self.ended = 0
        self.rest = 0.
        self.window = []

    def remember(self, row, t):
        self.pre.append(row.copy())
        while self.pre and t-float(self.pre[0][0]) > .15:
            self.pre.popleft()

    def rearm_after_key(self, window_end):
        if self.state == "wait" and self.ended == window_end:
            self.state, self.onset, self.quiet = "idle", None, None

    def push(self, row):
        if self.baseline is None:
            self.baseline = row[1:4].copy()
        t = float(row[0])
        acceleration = np.linalg.norm(row[1:4]-self.baseline)
        rotation = np.linalg.norm(row[4:7])
        moving = acceleration > self.acceleration_onset or rotation > self.rotation_onset
        # Settling ignores final tilt: a handheld controller rarely returns to its exact start angle.
        # During capture, the still reading before onset is also accepted, since vigorous
        # motion can drag the running baseline away from rest.
        magnitude = np.linalg.norm(row[1:4])
        near_rest = (abs(magnitude-np.linalg.norm(self.baseline)) < 0.6
                     or (self.state == "capturing" and abs(magnitude-self.rest) < 0.6))
        settled = near_rest and rotation < 0.35
        if self.state == "idle":
            self.baseline += np.float32(.02)*(row[1:4]-self.baseline)
            self.remember(row, t)
            self.onset = (t if self.onset is None else self.onset) if moving else None
            if self.onset is not None and t-self.onset >= .04:
                self.window, self.started, self.quiet, self.state = list(self.pre), t, None, "capturing"
                self.rest = np.linalg.norm(self.pre[0][1:4])
        elif self.state == "capturing":
            self.window.append(row.copy())
            self.quiet = (t if self.quiet is None else self.quiet) if settled else None
            overlong = t-self.started >= 2.0 or len(self.window) >= 256
            if overlong or (self.quiet is not None and t-self.quiet >= .2):
                self.state, self.ended, self.quiet = "wait", t, None
                if not overlong:
                    self.pre.clear()
                    self.pre.extend(self.window[-32:])
                    return np.asarray(self.window, dtype=np.float32)
        else:
            self.baseline += np.float32(.02)*(row[1:4]-self.baseline)
            self.remember(row, t)
            self.quiet = (t if self.quiet is None else self.quiet) if settled else None
            if self.quiet is not None and t-self.quiet >= .2 and t-self.ended >= .5:
                self.state, self.onset, self.quiet = "idle", None, None
                self.pre.clear()


def segment(samples):
    segmenter = Segmenter()
    for row in validate(samples):
        window = segmenter.push(row)
        if window is not None:
            yield window


def load_recording(path):
    doc = json.loads(Path(path).read_text())
    required = ("user_id", "session_id", "recording_id", "sample_rate_hz", "units", "samples", "boundaries")
    if any(k not in doc for k in required):
        raise ValueError(f"Missing recording metadata: {path}")
    if count_gaps(validate(doc["samples"])[:, 0], sample_rate(doc)):
        raise ValueError("Acquisition gap; repair or split the recording before segmentation")
    for b in doc["boundaries"]:
        if b["label"] not in range(5) or not b["start"] < b["end"]:
            raise ValueError("Invalid annotation boundary")
    return doc


def read_event_sources(paths):
    seen = set()
    for source in map(Path, paths):
        path = (source / "processed/events.json" if source.is_dir() else source).resolve()
        if path in seen:
            raise ValueError(f"Duplicate event source: {path}")
        seen.add(path)
        raw = path.read_bytes()
        doc = json.loads(raw)
        if isinstance(doc, list):
            doc = {"events": doc}
        yield path, raw, doc


def load_events(paths):
    events = [event for _, _, doc in read_event_sources(paths) for event in doc["events"]]
    check_unique_events(events)
    return events


def event_window_key(event):
    samples = event["samples"]
    if not samples:
        raise ValueError(f"Empty event window in recording {event['recording_id']}")
    return event["recording_id"], samples[0][0], samples[-1][0]


def check_unique_events(events):
    seen = set()
    for event in events:
        key = event_window_key(event)
        if key in seen:
            raise ValueError(f"Duplicate event window in recording {event['recording_id']}")
        seen.add(key)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("recordings", nargs="+", help="One session folder or explicit recording JSON files")
    parser.add_argument("--output", help="Defaults to processed/events.json inside a session folder")
    args = parser.parse_args()
    recordings = list(map(Path, args.recordings))
    output = args.output
    if len(recordings) == 1 and recordings[0].is_dir():
        session = recordings[0]
        recordings = sorted((session / "raw").glob("*.json"))
        if not recordings:
            parser.error(f"No recordings in {session / 'raw'}")
        output = output or session / "processed/events.json"
    if output is None:
        parser.error("--output is required when passing individual recordings")
    output = Path(output)
    target = output.resolve()
    if any(target == path.resolve() or (target.exists() and path.exists() and target.samefile(path))
           for path in recordings):
        parser.error(f"Output would replace an input recording: {output}")
    events, missed, sessions = [], [], set()
    for path in recordings:
        doc = load_recording(path)
        sessions.add(session_key(doc))
        identity = {k: doc[k] for k in ("user_id", "session_id", "recording_id")}
        identity.update(synthetic=doc.get("synthetic", False), augmented=doc.get("augmented", False))
        matched = set()
        for window in segment(doc["samples"]):
            matches = [i for i, b in enumerate(doc["boundaries"])
                       if b["start"] < window[-1,0] and b["end"] > window[0,0]]
            if len(matches) > 1:
                raise ValueError("Segment overlaps multiple labels; inspect segmentation")
            if matched.intersection(matches):
                raise ValueError(f"Annotation matches multiple segments in {path}; review its boundaries")
            matched.update(matches)
            events.append({**identity, "label": doc["boundaries"][matches[0]]["label"] if matches else 0,
                           "samples": window.tolist()})
        for i, boundary in enumerate(doc["boundaries"]):
            if i not in matched:
                missed.append({**identity, **{k: boundary[k] for k in ("start", "end", "label")}})
                print(f"No window for annotation in {path} (recording {doc['recording_id']}, "
                      f"{boundary['start']}–{boundary['end']} s, label {boundary['label']})")
    check_session_spelling(sessions)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False)
    tmp_path = Path(temporary.name)
    try:
        with temporary as stream:
            json.dump(dict(events=events, missed_annotations=missed), stream)
        tmp_path.replace(output)
    finally:
        tmp_path.unlink(missing_ok=True)
    print(f"Wrote {len(events)} segmented events and {len(missed)} missed annotations to {output}")


if __name__ == "__main__":
    main()
# Generated by Codex
