#!/usr/bin/env python3
"""Downloads the English One Piece TCG catalog from PokeWallet and keeps it as JSON files.

  data/onepiece/index.json        the sets, with their card count and a hash of their file
  data/onepiece/sets/<id>.json    the cards of one set

It needs the API key in the POKEWALLET_API_KEY environment variable (never written anywhere).
Without it the script does nothing and exits normally.

Only what is new is asked for: a set is downloaded again only when its card count changed or its
file is missing. A normal run costs 1 request; the first one about 95. The free plan allows 100 per
hour, so the script stops by itself before the quota runs out and the next run continues.
Prices are NOT stored: they go stale in hours and the app asks for them live.

Source: PokeWallet (https://pokewallet.io) - "Data by PokeWallet".
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://api.pokewallet.io"
PAGE_SIZE = 200
SCHEMA = 1
# Leave a few requests of the hourly quota for the app's own searches.
STOP_AT_REMAINING = 3
PAUSE = 0.6

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "onepiece"
SETS_DIR = DATA / "sets"
INDEX = DATA / "index.json"


class QuotaLow(Exception):
    pass


class Client:
    def __init__(self, key):
        self.key = key
        self.remaining = None

    def get(self, path, retries=3):
        if self.remaining is not None and self.remaining <= STOP_AT_REMAINING:
            raise QuotaLow()
        url = API + path
        for attempt in range(1, retries + 1):
            req = urllib.request.Request(
                url,
                headers={
                    "X-API-Key": self.key,
                    "User-Agent": "foilio-catalog (github.com/sadesuu/foilio-catalog)",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=90) as response:
                    value = response.headers.get("x-ratelimit-remaining-hour")
                    self.remaining = int(value) if value and value.isdigit() else self.remaining
                    body = json.loads(response.read().decode("utf-8"))
                time.sleep(PAUSE)
                return body
            except urllib.error.HTTPError as error:
                if error.code == 429:
                    raise QuotaLow()
                if error.code in (401, 403):
                    raise SystemExit(f"PokeWallet refused the key (HTTP {error.code}).")
                if attempt == retries:
                    raise SystemExit(f"Giving up on {path}: HTTP {error.code}")
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
                if attempt == retries:
                    raise SystemExit(f"Giving up on {path}: {error}")
            time.sleep(3 * attempt)


def usable(item):
    """English sets with cards. Cardmarket-only (CM-*) and Japanese (*-JP) are not English cards."""
    code = item.get("set_code") or ""
    return (
        item.get("language") == "en"
        and not code.startswith("CM-")
        and not code.endswith("-JP")
        and (item.get("card_count") or 0) > 0
    )


def slug(code):
    return re.sub(r"[^a-z0-9]+", "-", code.lower()).strip("-")


def entry_of(raw):
    """The fields the app needs. Prices are left out on purpose."""
    cardmarket = raw.get("cardmarket") or {}
    entry = {
        "id": raw["id"],
        "number": raw["card_number"],
        "name": raw.get("name") or "",
    }
    if raw.get("sub_type_name"):
        entry["subType"] = raw["sub_type_name"]
    if raw.get("rarity"):
        entry["rarity"] = raw["rarity"]
    if cardmarket.get("product_url"):
        entry["cardmarketUrl"] = cardmarket["product_url"]
    return entry


def fetch_set(client, code):
    cards = {}
    page = 1
    while True:
        query = urllib.parse.quote(code, safe="")
        body = client.get(f"/op/sets/{query}?page={page}&limit={PAGE_SIZE}")
        batch = body.get("data") or []
        for raw in batch:
            if raw.get("card_number") and raw.get("product_type", "card") == "card":
                cards[raw["id"]] = entry_of(raw)
        if not batch or page * PAGE_SIZE >= (body.get("total") or 0):
            break
        page += 1
    return sorted(cards.values(), key=lambda c: (c["number"], c["id"]))


def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=1) + "\n"


def short_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="download every set again")
    args = parser.parse_args()

    key = os.environ.get("POKEWALLET_API_KEY", "").strip()
    if not key:
        print("POKEWALLET_API_KEY is not set: One Piece is skipped.")
        return 0

    previous = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else None
    known = {entry["id"]: entry for entry in previous["sets"]} if previous else {}

    client = Client(key)
    print("Reading the list of sets from PokeWallet")
    try:
        listed = [item for item in client.get("/op/sets")["data"] if usable(item)]
    except QuotaLow:
        print("The hourly quota is used up: trying again next run.")
        return 0
    if len(listed) < 20:
        raise SystemExit(f"Only {len(listed)} usable sets came back: not writing.")
    ids = [item["set_code"] for item in listed]
    files = {slug(code) for code in ids}
    if len(files) != len(ids):
        raise SystemExit("Two sets would share a file name: not writing.")

    SETS_DIR.mkdir(parents=True, exist_ok=True)
    entries, written, stopped = [], [], False
    for item in listed:
        code = item["set_code"]
        path = SETS_DIR / f"{slug(code)}.json"
        old = known.get(code)
        fresh = (
            old is not None
            and path.exists()
            and old.get("apiCardCount") == item["card_count"]
            and not args.force
        )
        if fresh:
            entries.append(old)
            continue
        if stopped:
            if old is not None and path.exists():
                entries.append(old)
            continue
        try:
            cards = fetch_set(client, code)
        except QuotaLow:
            print("Hourly quota almost used up: the rest is left for the next run.")
            stopped = True
            if old is not None and path.exists():
                entries.append(old)
            continue
        text = dump(
            {
                "set": {
                    "id": code,
                    "name": item.get("name") or code,
                    "releaseDate": item.get("release_date"),
                },
                "cards": cards,
            }
        )
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8", newline="\n")
            written.append(code)
        entries.append(
            {
                "id": code,
                "name": item.get("name") or code,
                "cards": len(cards),
                "apiCardCount": item["card_count"],
                "hash": short_hash(text),
                "file": f"sets/{slug(code)}.json",
            }
        )

    # Sets that disappeared from the source are removed, but only after a complete listing.
    removed = sorted(set(known) - set(ids))
    for code in removed:
        stale = SETS_DIR / f"{slug(code)}.json"
        if stale.exists():
            stale.unlink()

    entries.sort(key=lambda e: e["id"])
    old_entries = previous["sets"] if previous else None
    if not written and not removed and old_entries == entries:
        print("Nothing new: the catalog stays as it is.")
        return 0

    index = {
        "schema": SCHEMA,
        "game": "onePiece",
        "language": "en",
        "updatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": {"name": "PokeWallet", "url": "https://pokewallet.io"},
        "totalCards": sum(e["cards"] for e in entries),
        "complete": not stopped,
        "sets": entries,
    }
    INDEX.write_text(dump(index), encoding="utf-8", newline="\n")
    print(f"Updated: {len(written)} sets written, {len(removed)} removed, "
          f"{len(entries)}/{len(listed)} sets in the catalog.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
