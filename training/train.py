import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import pickle
from tempfile import TemporaryDirectory
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import f1_score
import yaml
from .features import extract, FEATURE_VERSION, FEATURE_COUNT
from .augment import augment_features
from .preprocess import check_unique_events, event_window_key, read_event_sources
from .report import predict_labels, save_confusion_comparison
from .session_paths import check_session_spelling, session_key


def split_events(events, splits, *, coverage=("train", "validation", "test")):
    sets = {k: set(splits[k]) for k in ("train", "validation", "test")}
    check_session_spelling(set.union(*sets.values()) | {session_key(event) for event in events})
    if any(not group for group in sets.values()):
        raise ValueError("Each split requires sessions")
    if any(sets[a] & sets[b] for a,b in (("train","validation"),("train","test"),("validation","test"))):
        raise ValueError("Session leakage across splits")
    result = {k: [] for k in sets}
    recordings = {}
    for event in events:
        session = session_key(event)
        recording = event["recording_id"]
        if recording in recordings and recordings[recording] != session:
            raise ValueError("recording_id must be globally unique")
        recordings[recording] = session
        target = [k for k,v in sets.items() if session in v]
        if len(target) != 1:
            raise ValueError(f"Unassigned session: {session}")
        name = target[0]
        if name != "train" and event.get("augmented"):
            raise ValueError(f"Augmented recording {recording} cannot enter the {name} split")
        result[name].append(event)
    expected = set(range(5 if any(e["label"] == 4 for e in events) else 4))
    for name in coverage:
        if set(e["label"] for e in result[name]) != expected:
            raise ValueError(f"{name} needs all {len(expected)} classes")
    users = {e["user_id"] for e in events}
    if any({e["user_id"] for e in result[name]} != users for name in coverage):
        raise ValueError("Every split must include each user")
    return result


def holdout_fingerprint(events, misses):
    def digest_rows(rows):
        return sorted(sha256(json.dumps(row, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
                      for row in rows)

    return sha256(json.dumps([digest_rows(events), digest_rows(misses)]).encode()).hexdigest()


def held_out_misses(misses, splits):
    sessions = set().union(*splits.values())
    missed_sessions = {session_key(miss) for miss in misses}
    check_session_spelling(sessions | missed_sessions)
    if unknown := missed_sessions - sessions:
        raise ValueError(f"Missed annotations from unassigned sessions: {', '.join(sorted(unknown))}")
    result = {name: [miss for miss in misses if session_key(miss) in splits[name]]
              for name in ("validation", "test")}
    for name, rows in result.items():
        if any(row.get("augmented") for row in rows):
            raise ValueError(f"Augmented recordings cannot enter the {name} split")
    return result


def load_model(path, splits, fingerprints=None):
    """Load a trusted forest while preserving its held-out sessions."""
    artifact = pickle.loads(Path(path).read_bytes())
    model = artifact["model"]
    if (artifact["feature_version"] != FEATURE_VERSION
            or not isinstance(model, RandomForestClassifier)
            or model.n_features_in_ != FEATURE_COUNT
            or list(model.classes_) not in ([0, 1, 2, 3], [0, 1, 2, 3, 4])):
        raise ValueError("Incompatible model features or classes")
    if (any(set(splits[k]) != set(artifact["splits"][k]) for k in ("validation", "test"))
            or not set(artifact["splits"]["train"]) <= set(splits["train"])):
        raise ValueError("Keep prior split assignments; only add new training sessions")
    if fingerprints is not None:
        previous = artifact.get("holdout_fingerprints")
        if previous is None:
            raise ValueError("Parent model has no holdout fingerprints. Train a fresh baseline to verify its data.")
        if previous != fingerprints:
            raise ValueError("Held-out validation or test data changed since parent training")
    return artifact


def tune_new_sample_weight(model, x, y, new_samples, validation_x, validation_y, threshold):
    best_model, best_score, best_weight = None, -1, 1.0
    scores = {}
    for weight in (1.0, 0.5, 2.0, 4.0):
        sample_weight = None if weight == 1.0 else np.where(new_samples, weight, 1.0)
        candidate = deepcopy(model).fit(x, y, sample_weight=sample_weight)
        predictions = predict_labels(candidate, validation_x, threshold)
        score = f1_score(validation_y, predictions, labels=list(candidate.classes_), average="macro", zero_division=0)
        scores[str(weight)] = float(score)
        if score > best_score:
            best_model, best_score, best_weight = candidate, score, weight
    return best_model, dict(weight=best_weight, validation_macro_f1=scores)


def fit_variant(args, variant, train, splits, config, validation_x, validation_y, threshold, fingerprints):
    augmented = variant != "unaugmented"
    windows = [e["samples"] for e in train]
    labels = [e["label"] for e in train]
    parent_path = Path(args.warm_start) if args.warm_start else None
    if parent_path is not None and parent_path.is_dir():
        run = parent_path
        parent_path = run / variant / "model.pkl"
        legacy_augmented = run / "augmented" / "model.pkl"
        if augmented and not parent_path.exists() and legacy_augmented.is_file():
            parent_path = legacy_augmented
    parent = load_model(parent_path, splits, fingerprints) if parent_path is not None else None
    if parent:
        if parent["synthetic"] and not args.allow_synthetic:
            raise ValueError("Synthetic models require --allow-synthetic")
        model = parent["model"]
        for key, value in config.items():
            if key not in ("n_estimators", "warm_start") and model.get_params()[key] != value:
                raise ValueError(f"Warm start must keep model parameter: {key}")
        model.set_params(warm_start=True,
                         n_estimators=len(model.estimators_) + (args.add_trees or 20))
    else:
        model = RandomForestClassifier(**config)
    new_samples = None
    if args.tune_new_sample_weight:
        prior_sessions = set(parent["splits"]["train"])
        new_samples = np.array([session_key(event) not in prior_sessions for event in train])
        if not new_samples.any():
            raise ValueError(f"Weight tuning requires events from a new training session in {variant}")
    strengths = (0.5, 0.75, 1.0) if augmented and args.tune_augmentation_strength else (1.0,)
    scores = {}
    best_score = -1.0
    for strength in strengths:
        if augmented:
            x, y = augment_features(windows, labels, np.random.default_rng(250),
                                    paired=variant == "augmented-9", strength=strength)
        else:
            x, y = [extract(window) for window in windows], labels
        weight_tuning = None
        if new_samples is not None:
            mask = np.tile(new_samples, len(x) // len(train))
            candidate, weight_tuning = tune_new_sample_weight(
                model, x, y, mask, validation_x, validation_y, threshold)
        else:
            candidate = (deepcopy(model) if len(strengths) > 1 else model).fit(x, y)
        predictions = predict_labels(candidate, validation_x, threshold)
        score = float(f1_score(validation_y, predictions, average="macro"))
        scores[str(strength)] = score
        if score > best_score:
            best_score, best_model, best_predictions = score, candidate, predictions
            details = dict(validation_macro_f1=score, augmentation_strength=strength if augmented else None)
            if weight_tuning is not None:
                details["new_sample_weight_tuning"] = weight_tuning
    if len(strengths) > 1:
        details["augmentation_strength_tuning"] = dict(validation_macro_f1=scores)
    return best_model, len(x), parent_path, bool(parent and parent["synthetic"]), best_predictions, details


def main():
    parser = argparse.ArgumentParser(description="Train or warm-start trusted local forest models")
    parser.add_argument("events", nargs="+", help="Session folders or processed event JSON files")
    parser.add_argument("splits")
    parser.add_argument("--output", required=True, help="New model folder, e.g. models/baseline")
    parser.add_argument("--config", default="training/configs/random_forest.yaml")
    parser.add_argument("--augment", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--allow-synthetic", action="store_true")
    parser.add_argument("--hard-examples", action="append",
                        help="Reviewed event JSON or dashboard mining folder to replay (repeatable)")
    parser.add_argument("--warm-start", help="Trusted local training run folder or model pickle to extend")
    parser.add_argument("--add-trees", type=int, help="Number of new trees (warm start only; default 20)")
    parser.add_argument("--tune-new-sample-weight", action="store_true",
                        help="Select a weight for new training sessions using validation macro F1 (warm start only)")
    parser.add_argument("--tune-augmentation-strength", action="store_true",
                        help="Select 0.5, 0.75, or 1 times the default augmentation strength using validation macro F1")
    args = parser.parse_args()
    if args.add_trees is not None and (not args.warm_start or args.add_trees <= 0):
        parser.error("--add-trees requires --warm-start and a positive integer")
    if args.tune_new_sample_weight and not args.warm_start:
        parser.error("--tune-new-sample-weight requires --warm-start")
    output = Path(args.output)
    if output.exists():
        parser.error(f"Model folder already exists: {output}")
    events, misses = [], []
    for _, _, doc in read_event_sources(args.events):
        events.extend(doc["events"])
        misses.extend(doc.get("missed_annotations", []))
    check_unique_events(events)
    labels_by_window = {event_window_key(event): event["label"] for event in events} if args.hard_examples else {}
    replayed = {}
    synthetic_replay = False
    splits = json.loads(Path(args.splits).read_text())
    for source in args.hard_examples or ():
        path = Path(source)
        files = sorted(path.glob("hard-example-*.json")) if path.is_dir() else [path]
        if not files:
            raise ValueError(f"No saved hard examples in {path}")
        extra = [event for file in files for event in json.loads(file.read_text(encoding="utf-8"))]
        for event in extra:
            session = session_key(event)
            if session not in splits["train"]:
                raise ValueError("Hard examples must belong to training sessions")
            if event["label"] not in range(5):
                raise ValueError("Hard examples need a reviewed label from 0 to 4")
            window = event_window_key(event)
            if labels_by_window.setdefault(window, event["label"]) != event["label"]:
                raise ValueError(f"Conflicting labels for recording {window[0]} at {window[1]}–{window[2]} s")
            synthetic_replay |= bool(event.get("synthetic"))
            if window in replayed:
                if replayed[window] != session:
                    raise ValueError("recording_id must be globally unique")
                continue
            replayed[window] = session
            events.append(event)
    synthetic_data = synthetic_replay or any(e.get("synthetic") for e in (*events, *misses))
    if synthetic_data and not args.allow_synthetic:
        raise ValueError("Synthetic fixtures require --allow-synthetic; not measured performance")
    coverage = ("train", "validation")
    split = split_events(events, splits, coverage=coverage)
    held_out = held_out_misses(misses, splits)
    supplied_sessions = {session_key(row) for row in (*events, *misses)}
    for name in ("train", "validation", "test"):
        missing = set(splits[name]) - supplied_sessions
        if missing:
            raise ValueError(f"Missing {name} sessions: {', '.join(sorted(missing))}")
    fingerprints = {name: holdout_fingerprint(split[name], rows) for name, rows in held_out.items()}
    config = yaml.safe_load(Path(args.config).read_text())
    threshold = config.pop("rejection_threshold")
    if not 0 <= threshold <= 1:
        raise ValueError("Rejection threshold must be between 0 and 1")
    train = split["train"]
    unaugmented = train
    if any(event.get("augmented") for event in train):
        unaugmented = split_events([event for event in events if not event.get("augmented")],
                                  splits, coverage=coverage)["train"]
    validation_x = [extract(event["samples"]) for event in split["validation"]]
    validation_y = [event["label"] for event in split["validation"]]

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temporary:
        staging = Path(temporary) / "run"
        comparison = []
        synthetic_run = False
        for variant, label, training_rows in (("unaugmented", "Non-augmented", unaugmented),
                                              ("augmented-5", "Augmented 5", train),
                                              ("augmented-9", "Augmented 9", train)):
            model, fitted_rows, parent_path, synthetic_parent, predictions, details = fit_variant(
                args, variant, training_rows, splits, config, validation_x, validation_y, threshold, fingerprints)
            artifact = dict(model=model, feature_version=FEATURE_VERSION, threshold=threshold,
                            synthetic=synthetic_parent or synthetic_data, splits=splits, holdout_fingerprints=fingerprints)
            metadata = dict(name=f"{output.name}/{variant}", feature_count=FEATURE_COUNT,
                            parameters=model.get_params(), training_events=len(training_rows), fitted_rows=fitted_rows,
                            rows_per_window=fitted_rows // len(training_rows),
                            augmented=variant != "unaugmented", event_sources=args.events,
                            hard_examples=args.hard_examples, parent_model=str(parent_path) if parent_path else None,
                            **details,
                            **{k: v for k, v in artifact.items() if k != "model"})
            if "augmentation_strength_tuning" in details:
                label += f" · {details['augmentation_strength']:g}× strength"
            folder = staging / variant
            folder.mkdir(parents=True)
            (folder / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
            (folder / "model.pkl").write_bytes(pickle.dumps(artifact))
            comparison.append((label, fitted_rows, predictions))
            synthetic_run |= artifact["synthetic"]
        save_confusion_comparison(validation_y, comparison, staging / "confusion_matrix.png", synthetic_run)
        if output.exists():
            raise FileExistsError(f"Model folder already exists: {output}")
        staging.rename(output)
    print(f"Saved all three model variants and their validation comparison to {output}")


if __name__ == "__main__":
    main()
# Generated by Codex
