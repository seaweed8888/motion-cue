import argparse
import json
from pathlib import Path
import pickle
from tempfile import NamedTemporaryFile, TemporaryDirectory
import emlearn
from .features import FEATURE_VERSION, FEATURE_COUNT


def export(artifact, output):
    if artifact["feature_version"] != FEATURE_VERSION:
        raise ValueError("Feature version mismatch")
    if artifact["model"].n_features_in_ != FEATURE_COUNT:
        raise ValueError(f"Model must use {FEATURE_COUNT} features")
    if list(artifact["model"].classes_) not in ([0,1,2,3], [0,1,2,3,4]):
        raise ValueError("Expected class IDs 0-3 or 0-4")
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
            f.write(f'\n#define MOTIONCUE_CLASS_COUNT {len(artifact["model"].classes_)}\n#define MOTIONCUE_MODEL_READY 1\n#define MOTIONCUE_THRESHOLD {threshold}f\n')
        metadata.write_text(json.dumps(dict(feature_version=FEATURE_VERSION, feature_count=FEATURE_COUNT,
            synthetic=artifact["synthetic"], leaf_bits=8, dtype="float", threshold=threshold), indent=2),
            encoding="utf-8")
        backup, retain_backup = None, False
        try:
            if sidecar.exists():
                # Recovery files must survive cleanup of the generated header.
                with NamedTemporaryFile(dir=output.parent, prefix=f".{sidecar.name}-",
                                        suffix=".backup", delete=False) as stream:
                    backup = Path(stream.name)
                    stream.write(sidecar.read_bytes())
            metadata.replace(sidecar)
            try:
                header.replace(output)
            except OSError:
                try:
                    if backup is not None:
                        backup.replace(sidecar)
                    else:
                        sidecar.unlink()
                except OSError as exc:
                    retain_backup = True
                    recovery = (f"previous metadata retained in {backup}" if backup is not None
                                else f"remove new metadata at {sidecar}")
                    raise OSError(f"Could not restore export; {recovery}") from exc
                raise
        finally:
            if backup is not None and not retain_backup:
                backup.unlink(missing_ok=True)
    return model


def main():
    p = argparse.ArgumentParser(description="Load only trusted local pickle models")
    p.add_argument("model")
    p.add_argument("--output", required=True)
    p.add_argument("--allow-synthetic", action="store_true")
    args = p.parse_args()
    source, output = Path(args.model), Path(args.output)
    for target in (output, output.with_suffix(".json")):
        if target.resolve() == source.resolve() or (target.exists() and target.samefile(source)):
            p.error("Export output would replace the input model")
    artifact = pickle.loads(source.read_bytes())
    if artifact["synthetic"] and not args.allow_synthetic:
        raise ValueError("Refusing fixture model deployment without --allow-synthetic")
    export(artifact, args.output)


if __name__ == "__main__":
    main()
