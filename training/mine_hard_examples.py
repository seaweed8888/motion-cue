"""Save misclassified and uncertain training windows for human review."""
import argparse
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

from .features import extract
from .preprocess import load_events
from .train import load_model, split_events


def mine(artifact, events, splits, min_confidence):
    if not 0 <= min_confidence <= 1:
        raise ValueError("Minimum confidence must be between 0 and 1")
    rows = split_events(events, splits, coverage=("train",))["train"]
    scores = artifact["model"].predict_proba([extract(e["samples"]) for e in rows])
    mined = []
    for event, probabilities in zip(rows, scores):
        confidence = float(np.max(probabilities))
        raw = int(artifact["model"].classes_[np.argmax(probabilities)])
        prediction = raw if confidence >= artifact["threshold"] else 0
        reasons = []
        if prediction != event["label"]:
            reasons.append("misclassified")
        if confidence < min_confidence:
            reasons.append("low_confidence")
        if reasons:
            mined.append({**event, "synthetic": bool(artifact["synthetic"] or event.get("synthetic")),
                          "hard_example": {"reasons": reasons, "prediction": prediction,
                                           "raw_prediction": raw, "confidence": confidence,
                                           "probabilities": probabilities.tolist()}})
    return mined


def main():
    parser = argparse.ArgumentParser(description="Mine training sessions using a trusted local model")
    parser.add_argument("model")
    parser.add_argument("events", nargs="+", help="Session folders or processed event JSON files")
    parser.add_argument("splits")
    parser.add_argument("--output", help="Required with multiple sources; otherwise saves beside the events")
    parser.add_argument("--min-confidence", type=float, default=.75)
    parser.add_argument("--allow-synthetic", action="store_true")
    args = parser.parse_args()
    splits = json.loads(Path(args.splits).read_text())
    artifact = load_model(args.model, splits)
    if args.output is None and len(args.events) != 1:
        parser.error("--output is required when mining multiple event sources")
    events = load_events(args.events)
    if (artifact["synthetic"] or any(e.get("synthetic") for e in events)) and not args.allow_synthetic:
        raise ValueError("Synthetic models/data require --allow-synthetic")
    mined = mine(artifact, events, splits, args.min_confidence)
    for event in mined:
        event["hard_example"]["source_model"] = str(Path(args.model))
    source = Path(args.events[0])
    directory = source / "processed" if source.is_dir() else source.parent
    output = Path(args.output) if args.output else directory / "hard_examples.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent,
                                   suffix=".partial", delete=False)
    try:
        with temporary as stream:
            json.dump(mined, stream, indent=2)
        # Publish complete output without replacing an existing reviewed file.
        if os.name == "nt":
            os.rename(temporary.name, output)
        else:
            os.link(temporary.name, output)
    finally:
        Path(temporary.name).unlink(missing_ok=True)
    print(f"Saved {len(mined)} hard examples to {output}; review labels before training")


if __name__ == "__main__":
    main()
