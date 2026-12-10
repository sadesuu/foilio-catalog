"""Shared helpers for the price files (data/<game>/prices/<set>.json).

A price file looks like this, one card per line so a git diff shows what really changed:

  {"set":"sv03.5","updatedAt":"2026-12-10T04:30:00Z","cards":{
  "sv03.5-006":{...prices of the card...},
  "sv03.5-007":{},
  }}

An empty object means "checked, the source has no price"; a card that is not in the file was not
checked yet (for example a card newer than the file), so the app may ask the source live.
"""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path


def now_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def render(set_id, updated_at, cards):
    body = ",\n".join(
        f"{json.dumps(key, ensure_ascii=False)}:"
        f"{json.dumps(value, ensure_ascii=False, separators=(',', ':'))}"
        for key, value in sorted(cards.items())
    )
    head = (
        f'{{"set":{json.dumps(set_id, ensure_ascii=False)},'
        f'"updatedAt":{json.dumps(updated_at)},"cards":{{'
    )
    return f"{head}\n{body}\n}}}}\n"


def short_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def read(path):
    """The parsed price file, or None when it does not exist or is broken."""
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) and isinstance(data.get("cards"), dict) else None


def is_recent(updated_at, max_age_days):
    """True when [updated_at] is younger than [max_age_days] days (0 means never recent)."""
    if not max_age_days or not updated_at:
        return False
    try:
        moment = datetime.strptime(updated_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    return datetime.now(timezone.utc) - moment < timedelta(days=max_age_days)


def write_if_changed(path, set_id, cards, previous, stamp):
    """Writes the file when the prices differ from the previous ones.

    Returns (text, updated_at, changed). Unchanged prices keep their old date and file, so a run
    that finds the same prices leaves git untouched.
    """
    if previous is not None and previous["cards"] == cards:
        text = path.read_text(encoding="utf-8")
        return text, previous.get("updatedAt") or stamp, False
    text = render(set_id, stamp, cards)
    path.write_text(text, encoding="utf-8", newline="\n")
    return text, stamp, True
