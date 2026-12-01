import argparse
from hashlib import sha256
import json
from pathlib import Path
import pickle
from tempfile import TemporaryDirectory
import numpy as np
from sklearn.metrics import classification_report, confusion_matrix, ConfusionMatrixDisplay
from .features import extract
from .preprocess import read_event_sources
from .session_paths import check_session_spelling, session_key
from .train import split_events


def main():
    parser = argparse.ArgumentParser(description="Load only trusted local pickle models")
    parser.add_argument("model")
    parser.add_argument("events", nargs="+", help="Session folders or processed event JSON files")
    parser.add_argument("--split", choices=["validation", "test"], default="validation")
    parser.add_argument("--output", help="Defaults to the validation or test subfolder alongside the model")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing metrics and plot")
    args = parser.parse_args()
    model_path = Path(args.model)
    output = Path(args.output) if args.output else model_path.parent / args.split
    if output.exists() and not args.overwrite:
        parser.error(f"Evaluation folder already exists: {output}. Use --overwrite or choose another --output.")
    model_bytes = model_path.read_bytes()
    artifact = pickle.loads(model_bytes)
    events, misses, sources = [], [], []
    for path, raw, doc in read_event_sources(args.events):
        events.extend(doc["events"])
        misses.extend(doc.get("missed_annotations", []))
        sources.append(dict(path=str(path.resolve()), sha256=sha256(raw).hexdigest(),
                            has_missed_annotations="missed_annotations" in doc))
    splits = artifact["splits"]
    known_sessions = set().union(*splits.values())
    miss_sessions = {session_key(miss) for miss in misses}
    check_session_spelling(known_sessions | miss_sessions)
    if unknown := miss_sessions - known_sessions:
        raise ValueError(f"Missed annotations from unassigned sessions: {', '.join(sorted(unknown))}")
    rows = split_events(events, splits)[args.split]
    selected = set(splits[args.split])
    misses = [miss for miss in misses if session_key(miss) in selected]
    if any(miss.get("augmented", False) for miss in misses):
        raise ValueError(f"Augmented recordings cannot enter the {args.split} split")
    synthetic = artifact["synthetic"] or any(e.get("synthetic", False) for e in (*rows, *misses))
    scores = artifact["model"].predict_proba([extract(e["samples"]) for e in rows])
    prediction = np.argmax(scores, axis=1)
    prediction[np.max(scores, axis=1) < artifact["threshold"]] = 0
    truth = [e["label"] for e in rows]
    metrics = dict(split=args.split, synthetic=synthetic,
                   model_sha256=sha256(model_bytes).hexdigest(), event_sources=sources,
                   segmentation=dict(complete=all(source["has_missed_annotations"] for source in sources),
                                     missed_annotation_count=len(misses), missed_annotations=misses),
                   report=classification_report(truth, prediction, labels=list(range(4)), output_dict=True, zero_division=0),
                   confusion_matrix=confusion_matrix(truth, prediction, labels=list(range(4))).tolist(),
                   full_pipeline_metrics="Not measured: requires continuous real handling trials")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temporary:
        staging = Path(temporary)
        ConfusionMatrixDisplay.from_predictions(truth, prediction, labels=list(range(4)))
        try:
            plt.title(f"{'SYNTHETIC FIXTURE · ' if synthetic else ''}{args.split}")
            plt.savefig(staging / "confusion_matrix.png")
        finally:
            plt.close()
        (staging / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
        if args.overwrite and output.is_dir():
            for name in ("confusion_matrix.png", "metrics.json"):
                (staging / name).replace(output / name)
        else:
            staging.rename(output)


if __name__ == "__main__":
    main()
