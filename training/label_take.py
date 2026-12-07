"""Label a single-gesture take: every detected gesture window gets the same label.

    python -m training.label_take data/partner1-day1                 # list episodes
    python -m training.label_take data/partner1-day1 1 swipe_left    # label episode 1
    python -m training.label_take data/partner1-day1/raw/left.json swipe_left

Episode numbers follow the studio's saved order. Use this only for takes that
contain one gesture type; label `other` takes need no boundaries.
"""
import argparse
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .preprocess import load_recording, segment

LABELS = json.loads((Path(__file__).resolve().parents[1] / "shared/labels.json").read_text())
IDS = {name: int(key) for key, name in LABELS.items()}
SETTLE_SECONDS = 0.5


def episodes(session):
    def saved_at(path):
        stat = path.stat()
        return getattr(stat, "st_birthtime_ns", stat.st_mtime_ns), path.name
    return sorted((session / "raw").glob("*.json"), key=saved_at)


def describe(path):
    doc = load_recording(path)
    samples = doc["samples"]
    windows = list(segment(samples))
    labels = sorted({LABELS[str(b["label"])] for b in doc["boundaries"]}) or ["unlabeled"]
    return (f"{samples[-1][0] - samples[0][0]:5.1f} s, {len(windows):2d} gestures detected, "
            f"{len(doc['boundaries']):2d} labeled ({', '.join(labels)})  {path.name}")


def label(path, label_id, replace):
    doc = json.loads(path.read_text(encoding="utf-8"))
    load_recording(path)  # same validation as preprocessing
    if doc["boundaries"] and not replace:
        raise SystemExit(f"{path.name} already has {len(doc['boundaries'])} labels; pass --replace to redo it")
    # Movement right after pressing Record is not a gesture; leave it unlabeled (class other).
    first = doc["samples"][0][0]
    windows = [w for w in segment(doc["samples"]) if w[0, 0] - first >= SETTLE_SECONDS]
    doc["boundaries"] = [{"start": round(float(w[0, 0]), 4), "end": round(float(w[-1, 0]), 4), "label": label_id}
                         for w in windows]
    temporary = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp")
    try:
        with temporary as stream:
            json.dump(doc, stream)
        Path(temporary.name).replace(path)
    finally:
        Path(temporary.name).unlink(missing_ok=True)
    return windows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("session", type=Path, help="Session folder, e.g. data/partner1-day1, or one recording file")
    parser.add_argument("episode", nargs="?", help="Episode number shown in the studio (omit for a file)")
    parser.add_argument("label", nargs="?", choices=[n for n in IDS if n != "other"])
    parser.add_argument("--replace", action="store_true", help="Overwrite existing labels")
    args = parser.parse_args()
    if args.session.is_file():
        if args.label is None and args.episode in IDS:
            args.label = args.episode
        if args.label not in IDS or args.label == "other":
            parser.error("Give a gesture label, e.g. swipe_left")
        windows = label(args.session, IDS[args.label], args.replace)
        print(f"Labeled {len(windows)} gestures as {args.label} in {args.session.name}")
        return
    if args.episode is not None:
        args.episode = int(args.episode)
    paths = episodes(args.session)
    if not paths:
        parser.error(f"No recordings in {args.session / 'raw'}")
    if args.episode is None:
        for number, path in enumerate(paths, 1):
            print(f"Episode {number}: {describe(path)}")
        return
    if args.label is None:
        parser.error("Give a label, e.g. swipe_left")
    if not 1 <= args.episode <= len(paths):
        parser.error(f"Episode must be 1–{len(paths)}")
    path = paths[args.episode - 1]
    windows = label(path, IDS[args.label], args.replace)
    print(f"Episode {args.episode}: labeled {len(windows)} gestures as {args.label} in {path.name}")
    for w in windows:
        print(f"  {w[0, 0]:8.2f}–{w[-1, 0]:8.2f} s  ({w[-1, 0] - w[0, 0]:.2f} s)")
    print("Check the count matches how many you performed. Extra windows (fidgets) get this label too;\n"
          "delete those entries from 'boundaries' in the file if needed.")


if __name__ == "__main__":
    main()
