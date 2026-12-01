import argparse
import json
from pathlib import Path
import pickle
from tempfile import TemporaryDirectory
import emlearn
from .features import FEATURE_VERSION, FEATURE_COUNT


def export(artifact, output):
    if artifact["feature_version"] != FEATURE_VERSION:
        raise ValueError("Feature version mismatch")
    if list(artifact["model"].classes_) != [0,1,2,3]:
        raise ValueError("Expected class IDs 0,1,2,3")
    threshold = float(artifact["threshold"])
    if not 0 <= threshold <= 1:
        raise ValueError("Rejection threshold must be between 0 and 1")
    output = Path(output)
    sidecar = output.with_suffix(".json")
    if output.suffix.lower() == ".json" or (output.exists() and sidecar.exists() and output.samefile(sidecar)):
        raise ValueError("Choose a header path distinct from its JSON metadata")
    model = emlearn.convert(artifact["model"], method="inline", dtype="float", leaf_bits=8)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temporary:
        header = Path(temporary) / output.name
        metadata = Path(temporary) / sidecar.name
        model.save(file=str(header), name="gesture_model")
        with header.open("a", encoding="utf-8") as f:
            f.write(f'\n#define MOTIONCUE_MODEL_READY 1\n#define MOTIONCUE_THRESHOLD {threshold}f\n')
        metadata.write_text(json.dumps(dict(feature_version=FEATURE_VERSION, feature_count=FEATURE_COUNT,
            synthetic=artifact["synthetic"], leaf_bits=8, dtype="float", threshold=threshold), indent=2),
            encoding="utf-8")
        backup = header.with_name(header.name + ".backup")
        if sidecar.exists():
            backup.write_bytes(sidecar.read_bytes())
        metadata.replace(sidecar)
        try:
            header.replace(output)
        except OSError:
            if backup.exists():
                backup.replace(sidecar)
            else:
                sidecar.unlink()
            raise
    return model


def main():
    p = argparse.ArgumentParser(description="Load only trusted local pickle models")
    p.add_argument("model")
    p.add_argument("--output", required=True)
    p.add_argument("--allow-synthetic", action="store_true")
    args = p.parse_args()
    artifact = pickle.loads(Path(args.model).read_bytes())
    if artifact["synthetic"] and not args.allow_synthetic:
        raise ValueError("Refusing fixture model deployment without --allow-synthetic")
    export(artifact, args.output)


if __name__ == "__main__":
    main()
