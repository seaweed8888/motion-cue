import argparse
import json
from pathlib import Path
import pickle
import numpy as np
from sklearn.ensemble import RandomForestClassifier
import yaml
from .features import extract, FEATURE_VERSION, FEATURE_COUNT
from .augment import augment_features
from .preprocess import load_events
from .session_paths import check_session_spelling, session_key


def split_events(events, splits):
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
    for name, rows in result.items():
        if set(e["label"] for e in rows) != set(range(4)):
            raise ValueError(f"{name} needs all four classes")
    users = {e["user_id"] for e in events}
    if any({e["user_id"] for e in rows} != users for rows in result.values()):
        raise ValueError("Every split must include each user")
    return result


def load_model(path, splits):
    """Load a trusted forest while preserving its held-out sessions."""
    artifact = pickle.loads(Path(path).read_bytes())
    model = artifact["model"]
    if (artifact["feature_version"] != FEATURE_VERSION
            or not isinstance(model, RandomForestClassifier)
            or model.n_features_in_ != FEATURE_COUNT
            or not np.array_equal(model.classes_, np.arange(4))):
        raise ValueError("Incompatible model features or classes")
    if (any(set(splits[k]) != set(artifact["splits"][k]) for k in ("validation", "test"))
            or not set(artifact["splits"]["train"]) <= set(splits["train"])):
        raise ValueError("Keep prior split assignments; only add new training sessions")
    return artifact


def main():
    parser = argparse.ArgumentParser(description="Train or warm-start trusted local forest models")
    parser.add_argument("events", nargs="+", help="Session folders or processed event JSON files")
    parser.add_argument("splits")
    parser.add_argument("--output", required=True, help="New model folder, e.g. models/baseline")
    parser.add_argument("--config", default="training/configs/random_forest.yaml")
    parser.add_argument("--augment", action="store_true")
    parser.add_argument("--allow-synthetic", action="store_true")
    parser.add_argument("--hard-examples", help="Reviewed mined event JSON to replay in training")
    parser.add_argument("--warm-start", help="Trusted local model pickle to extend")
    parser.add_argument("--add-trees", type=int, help="Number of new trees (warm start only; default 20)")
    args = parser.parse_args()
    if args.add_trees is not None and (not args.warm_start or args.add_trees <= 0):
        parser.error("--add-trees requires --warm-start and a positive integer")
    output = Path(args.output)
    if output.exists():
        parser.error(f"Model folder already exists: {output}")
    events = load_events(args.events)
    splits = json.loads(Path(args.splits).read_text())
    if args.hard_examples:
        extra = json.loads(Path(args.hard_examples).read_text())
        for event in extra:
            if session_key(event) not in splits["train"]:
                raise ValueError("Hard examples must belong to training sessions")
            if event["label"] not in range(4):
                raise ValueError("Hard examples need a reviewed label from 0 to 3")
            event.setdefault("hard_example", {})
        events += extra
    if any(e.get("synthetic") for e in events) and not args.allow_synthetic:
        raise ValueError("Synthetic fixtures require --allow-synthetic; not measured performance")
    split = split_events(events, splits)
    config = yaml.safe_load(Path(args.config).read_text())
    threshold = config.pop("rejection_threshold")
    if not 0 <= threshold <= 1:
        raise ValueError("Rejection threshold must be between 0 and 1")
    train = split["train"]
    x, y = [extract(e["samples"]) for e in train], [e["label"] for e in train]
    if args.augment:
        rng = np.random.default_rng(250)
        x, y = augment_features(x, y, ["hard_example" in e for e in train], rng)
    parent = load_model(args.warm_start, splits) if args.warm_start else None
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
    model.fit(x, y)
    artifact = dict(model=model, feature_version=FEATURE_VERSION, threshold=threshold,
                    synthetic=bool(parent and parent["synthetic"]) or any(e.get("synthetic") for e in events),
                    splits=splits)
    metadata = dict(name=output.name, feature_count=FEATURE_COUNT, parameters=model.get_params(),
                    training_events=len(train), augmented=args.augment, event_sources=args.events,
                    hard_examples=args.hard_examples, parent_model=args.warm_start,
                    **{k: v for k, v in artifact.items() if k != "model"})
    metadata_json = json.dumps(metadata, indent=2)
    model_bytes = pickle.dumps(artifact)
    output.mkdir(parents=True)
    try:
        (output / "metadata.json").write_text(metadata_json, encoding="utf-8")
        (output / "model.pkl").write_bytes(model_bytes)
    except BaseException:
        (output / "model.pkl").unlink(missing_ok=True)
        (output / "metadata.json").unlink(missing_ok=True)
        output.rmdir()
        raise
    print(f"Saved model to {output}; trained on {len(train)} events with validation/test held out")


if __name__ == "__main__":
    main()
