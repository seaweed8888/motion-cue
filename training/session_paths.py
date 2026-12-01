from ntpath import isreserved
import re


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
