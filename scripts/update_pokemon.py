#!/usr/bin/env python3
"""Downloads the Pokemon TCG catalog from TCGdex and keeps it as JSON files.

Only what changed is written, so a run with nothing new leaves the repository untouched:

  data/pokemon/index.json        the sets, with their card count and a hash of their file
  data/pokemon/sets/<id>.json    the cards of one set

The app reads index.json first and downloads only the set files whose hash changed.
Prices are stored separately (data/pokemon/prices/, see update_pokemon_prices.py).

Source: TCGdex (https://tcgdex.dev), MIT licensed. No key is needed.
Uses only the standard library.
"""

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://api.tcgdex.net/v2"
LANGUAGE = "en"
PAGE_SIZE = 2000
SCHEMA = 1

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "pokemon"
SETS_DIR = DATA / "sets"
INDEX = DATA / "index.json"

# Digital-only series (Pokemon TCG Pocket): the app does not scan these.
EXCLUDED_SERIES = ["tcgp"]

CARDS_QUERY = """
query ($page: Int!, $size: Int!) {
  cards(pagination: {page: $page, itemsPerPage: $size}, filters: {}) {
    id localId name image
    variants { normal holo reverse firstEdition }
    set { id name cardCount { official total } }
  }
}
"""


def request(url, body=None, retries=4):
    """GET (or POST of a GraphQL body) with a few polite retries."""
    data = None if body is None else json.dumps(body).encode()
    headers = {"User-Agent": "foilio-catalog (github.com/sadesuu/foilio-catalog)"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=120) as response:
                return json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            if attempt == retries:
                raise SystemExit(f"Giving up on {url}: {error}")
            wait = 3 * attempt
            print(f"  retry {attempt} after error ({error}); waiting {wait}s")
            time.sleep(wait)


def fetch_excluded_set_ids():
    excluded = set()
    for series in EXCLUDED_SERIES:
        body = request(f"{API}/{LANGUAGE}/series/{series}")
        excluded.update(item["id"] for item in body.get("sets", []))
    return excluded


def fetch_all_cards():
    cards = {}
    page = 1
    while True:
        body = request(
            f"{API}/graphql",
            {"query": CARDS_QUERY, "variables": {"page": page, "size": PAGE_SIZE}},
        )
        if body.get("errors"):
            raise SystemExit(f"TCGdex answered with errors: {body['errors']}")
        batch = body["data"]["cards"] or []
        print(f"  page {page}: {len(batch)} cards")
        for card in batch:
            cards[card["id"]] = card
        if len(batch) < PAGE_SIZE:
            return list(cards.values())
        page += 1


def variant_names(flags):
    flags = flags or {}
    return [name for name in ("normal", "holo", "reverse", "firstEdition") if flags.get(name)]


def build_sets(cards, excluded):
    """Groups the cards by set. Returns {set_id: (meta, [card dicts])}, ordered."""
    sets = {}
    for card in cards:
        info = card.get("set") or {}
        set_id = info.get("id")
        if not set_id or set_id in excluded:
            continue
        meta, items = sets.setdefault(
            set_id,
            (
                {
                    "id": set_id,
                    "name": info.get("name") or set_id,
                    "printedTotal": (info.get("cardCount") or {}).get("official"),
                },
                [],
            ),
        )
        entry = {
            "id": card["id"],
            "localId": card["localId"],
            "name": card["name"],
            "variants": variant_names(card.get("variants")),
        }
        if card.get("image"):
            entry["image"] = card["image"]
        items.append(entry)
    for _, items in sets.values():
        items.sort(key=lambda item: item["id"])
    return dict(sorted(sets.items()))


def dump(value):
    """Stable text: same data always gives the same bytes, so git sees real changes only."""
    return json.dumps(value, ensure_ascii=False, indent=1, sort_keys=False) + "\n"


def short_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def read_index():
    if not INDEX.exists():
        return None
    return json.loads(INDEX.read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="do not write files")
    args = parser.parse_args()

    print("Reading the catalog from TCGdex")
    excluded = fetch_excluded_set_ids()
    cards = fetch_all_cards()
    sets = build_sets(cards, excluded)
    total = sum(len(items) for _, items in sets.values())
    print(f"{total} cards in {len(sets)} sets")

    previous = read_index()
    if previous:
        before = sum(entry["cards"] for entry in previous["sets"])
        # A broken or partial answer must never wipe the catalog.
        if total < before * 0.9:
            raise SystemExit(
                f"Only {total} cards came back and there were {before}: not writing."
            )
    if total < 1000:
        raise SystemExit(f"Only {total} cards came back: not writing.")

    SETS_DIR.mkdir(parents=True, exist_ok=True)
    # The prices of a set live in their own file, added by update_pokemon_prices.py: keep them.
    known = {entry["id"]: entry for entry in previous["sets"]} if previous else {}
    changed, entries = [], []
    for set_id, (meta, items) in sets.items():
        text = dump({"set": meta, "cards": items})
        path = SETS_DIR / f"{set_id}.json"
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            changed.append(set_id)
            if not args.dry_run:
                path.write_text(text, encoding="utf-8", newline="\n")
        entry = {
            "id": set_id,
            "name": meta["name"],
            "printedTotal": meta["printedTotal"],
            "cards": len(items),
            "hash": short_hash(text),
            "file": f"sets/{set_id}.json",
        }
        if "prices" in known.get(set_id, {}):
            entry["prices"] = known[set_id]["prices"]
        entries.append(entry)

    removed = []
    if previous:
        gone = {entry["id"] for entry in previous["sets"]} - set(sets)
        removed = sorted(gone)
        for set_id in removed:
            path = SETS_DIR / f"{set_id}.json"
            if path.exists() and not args.dry_run:
                path.unlink()

    old_entries = previous["sets"] if previous else None
    if not changed and not removed and old_entries == entries:
        print("Nothing new: the catalog stays as it is.")
        return 0

    index = {
        "schema": SCHEMA,
        "game": "pokemon",
        "language": LANGUAGE,
        "updatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": {"name": "TCGdex", "url": "https://tcgdex.dev", "license": "MIT"},
        "totalCards": total,
        "sets": entries,
    }
    if previous and "pricesUpdatedAt" in previous:
        index["pricesUpdatedAt"] = previous["pricesUpdatedAt"]
    if not args.dry_run:
        INDEX.write_text(dump(index), encoding="utf-8", newline="\n")
    print(f"Updated: {len(changed)} sets written, {len(removed)} removed.")
    for set_id in changed[:20]:
        print(f"  - {set_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
