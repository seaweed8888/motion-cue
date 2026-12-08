import argparse
from contextlib import contextmanager
import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import pickle
import shutil
from tempfile import TemporaryDirectory, mkdtemp
from sklearn.metrics import classification_report, confusion_matrix
from .features import extract
from .preprocess import check_unique_events, read_event_sources
from .report import predict_labels, save_confusion_matrix
from .train import held_out_misses, holdout_fingerprint, split_events


@contextmanager
def evaluation_lock(output):
    output = output.resolve()
    # Keep the file in place so all writers lock the same file even across process exits.
    with (output.parent / f".{output.name}.evaluation.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN):
                raise
            raise SystemExit(f"Another evaluation is writing to {output}") from None
        yield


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
    for target in (output / "metrics.json", output / "confusion_matrix.png"):
        for source in (model_path, *(Path(item["path"]) for item in sources)):
            if target.resolve() == source.resolve() or (target.exists() and target.samefile(source)):
                parser.error("Evaluation output would replace an input file")
    splits = artifact["splits"]
    check_unique_events(events)
    rows = split_events(events, splits, coverage=())[args.split]
    misses = held_out_misses(misses, splits)[args.split]
    expected = artifact.get("holdout_fingerprints", {}).get(args.split)
    if expected is not None and holdout_fingerprint(rows, misses) != expected:
        raise ValueError(f"Held-out {args.split} data changed since model training")
    synthetic = artifact["synthetic"] or any(e.get("synthetic", False) for e in (*rows, *misses))
    prediction = (predict_labels(artifact["model"], [extract(e["samples"]) for e in rows], artifact["threshold"])
                  if rows else [])
    truth = [e["label"] for e in rows]
    labels = sorted(set(map(int, artifact["model"].classes_)) | set(truth) | {e["label"] for e in misses})
    metrics = dict(split=args.split, synthetic=synthetic,
                   model_sha256=sha256(model_bytes).hexdigest(), event_sources=sources,
                   holdout_verified=expected is not None, missing_detected_labels=[label for label in labels if label not in truth],
                   segmentation=dict(complete=all(source["has_missed_annotations"] for source in sources),
                                     missed_annotation_count=len(misses), missed_annotations=misses),
                   report=classification_report(truth, prediction, labels=labels, output_dict=True, zero_division=0),
                   confusion_matrix=confusion_matrix(truth, prediction, labels=labels).tolist(),
                   full_pipeline_metrics="Not measured: requires continuous real handling trials")
    output.parent.mkdir(parents=True, exist_ok=True)
    with evaluation_lock(output), TemporaryDirectory(dir=output.parent) as temporary:
        if output.exists() and not args.overwrite:
            parser.error(f"Evaluation folder already exists: {output}. Use --overwrite or choose another --output.")
        staging = Path(temporary)
        save_confusion_matrix(truth, prediction, staging / "confusion_matrix.png",
                              f"{'SYNTHETIC FIXTURE · ' if synthetic else ''}{args.split}",
                              labels)
        (staging / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
        if args.overwrite and output.is_dir():
            # Keep backups outside staging so a failed rollback cannot delete them.
            backup = Path(mkdtemp(prefix=f".{output.name}-backup-", dir=output.parent))
            installed = []
            try:
                for name in ("confusion_matrix.png", "metrics.json"):
                    if (output / name).exists():
                        shutil.copy2(output / name, backup / name)
                for name in ("confusion_matrix.png", "metrics.json"):
                    (staging / name).replace(output / name)
                    installed.append(name)
            except OSError:
                try:
                    for name in reversed(installed):
                        if (backup / name).exists():
                            (backup / name).replace(output / name)
                        else:
                            (output / name).unlink()
                except OSError as exc:
                    raise OSError(f"Could not restore evaluation; previous files retained in {backup}") from exc
                shutil.rmtree(backup)
                raise
            else:
                shutil.rmtree(backup)
        else:
            staging.rename(output)


if __name__ == "__main__":
    main()
# Generated by Codex
