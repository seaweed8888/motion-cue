import json
import os
from pathlib import Path
from ntpath import isreserved
import re
from tempfile import NamedTemporaryFile


def save_new_json(path, doc, *, indent=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                   suffix=".partial", delete=False)
    try:
        with temporary as stream:
            json.dump(doc, stream, indent=indent)
        if os.name == "nt":
            os.rename(temporary.name, path)
        else:
            os.link(temporary.name, path)
    finally:
        Path(temporary.name).unlink(missing_ok=True)


def session_name(value):
    name = value.strip()
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,79}", name)
            or isreserved(name)
            or name.lower() in {"sample", "raw", "processed"}):
        raise ValueError("Enter a session name of 1–80 letters, digits, spaces, hyphens or underscores. "
                         "Start with a letter or digit and use a name such as partner1-day1.")
    return name.lower()


def session_key(record):
    return f"{record['user_id']}/{record['session_id']}"


def check_session_spelling(keys):
    spellings = {}
    for key in keys:
        user, name = key.rsplit("/", 1) if "/" in key else ("", key)
        canonical = (user, name.lower())
        if spellings.setdefault(canonical, key) != key:
            raise ValueError(f"Session names differ only by case: {spellings[canonical]!r} and {key!r}. "
                             "Use the same session ID in recordings and the split manifest.")


def episode_saved_at(path, doc):
    if "saved_at_ns" in doc:
        value = doc["saved_at_ns"]
        if type(value) is not int or value <= 0:
            raise ValueError("saved_at_ns must be a positive integer")
        return value
    stat = path.stat()
    return getattr(stat, "st_birthtime_ns", stat.st_mtime_ns)


def saved_episodes(directory, user=None, session=None):
    directory = Path(directory)
    session = session if session is not None else directory.name
    paths = [*directory.glob("raw/*.json"),
             *directory.glob("processed/hard_examples/hard-example-*.json")]
    episodes = []
    users = set()
    for path in paths:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(doc, list):
                doc, = doc
            if doc.get("session_id") != session or (user is not None and doc.get("user_id") != user):
                continue
            saved_at = episode_saved_at(path, doc)
            users.add(doc.get("user_id"))
            boundaries = doc.get("boundaries", [])
            label = doc.get("label", boundaries[0].get("label") if boundaries else None)
            episodes.append((saved_at, path.name, (path, label, doc.get("hard_example", {}).get("prediction"))))
        except (OSError, ValueError, AttributeError, TypeError):
            continue
    if user is None and len(users) > 1:
        raise ValueError("Session contains multiple users; pass --user matching the studio")
    return [episode for _, _, episode in sorted(episodes)]
