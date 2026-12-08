"""Label a single-gesture take: every detected gesture window gets the same label.

    python -m training.label_take data/partner1-day1                 # list episodes
    python -m training.label_take data/partner1-day1 1 swipe_left    # label episode 1
    python -m training.label_take data/partner1-day1/raw/left.json swipe_left

Episode numbers follow the studio's saved order. Use this only for takes that
contain one gesture type; label `other` takes need no boundaries. Mined examples
keep their episode numbers but cannot be relabeled here. For sessions shared by
multiple users, pass --user with the same recording user as the studio.
"""
import argparse
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .preprocess import load_recording, segment
from .session_paths import saved_episodes, episode_saved_at

LABELS = json.loads((Path(__file__).resolve().parents[1] / "shared/labels.json").read_text())
IDS = {name: int(key) for key, name in LABELS.items()}
SETTLE_SECONDS = 0.5


def episodes(session, user=None):
    return [path for path, _, _ in saved_episodes(session, user)]


def describe(path):
    if path.parent.name == "hard_examples":
        return f"Mined example (already labeled; cannot relabel here)  {path.name}"
    doc = load_recording(path)
    samples = doc["samples"]
    windows = list(segment(samples))
    labels = sorted({LABELS[str(b["label"])] for b in doc["boundaries"]}) or ["unlabeled"]
    return (f"{samples[-1][0] - samples[0][0]:5.1f} s, {len(windows):2d} gestures detected, "
            f"{len(doc['boundaries']):2d} labeled ({', '.join(labels)})  {path.name}")


def label(path, label_id, replace):
    if path.parent.name == "hard_examples":
        raise SystemExit("Mined examples cannot be labeled with label_take; choose a raw recording")
    doc = json.loads(path.read_text(encoding="utf-8"))
    load_recording(path)  # same validation as preprocessing
    if doc["boundaries"] and not replace:
        raise SystemExit(f"{path.name} already has {len(doc['boundaries'])} labels; pass --replace to redo it")
    # Movement right after pressing Record is not a gesture; leave it unlabeled (class other).
    first = doc["samples"][0][0]
    windows = [w for w in segment(doc["samples"]) if w[0, 0] - first >= SETTLE_SECONDS]
    if not windows:
        raise SystemExit(f"No gestures detected after settling in {path.name}. Recording left intact.")
    doc["boundaries"] = [{"start": round(float(w[0, 0]), 4), "end": round(float(w[-1, 0]), 4), "label": label_id}
                         for w in windows]
    doc["saved_at_ns"] = episode_saved_at(path, doc)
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
    parser.add_argument("--user", help="Studio recording user; required when a session contains multiple users")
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
    try:
        paths = episodes(args.session, args.user)
    except ValueError as exc:
        parser.error(str(exc))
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
# Generated by Codex
