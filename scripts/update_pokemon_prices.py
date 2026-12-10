#!/usr/bin/env python3
"""Downloads the Pokemon TCG prices from TCGdex and keeps them as JSON files.

  data/pokemon/prices/<set>.json   Cardmarket (EUR) and TCGplayer (USD) prices of one set

TCGdex only gives prices card by card, so a full run is one request per card (about 21,000). They
are made with a few parallel workers and a polite pause, and only once every two weeks.

It must run after update_pokemon.py: it reads the cards from data/pokemon/sets/ and adds the
`prices` entry of every set to data/pokemon/index.json.

Source: TCGdex (https://tcgdex.dev), MIT licensed. No key is needed.
Uses only the standard library.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pricefile

API = "https://api.tcgdex.net/v2/en/cards"
WORKERS = 4
# A run in which too many cards could not be read is dropped instead of half-written.
MAX_FAILED_SHARE = 0.05

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "pokemon"
SETS_DIR = DATA / "sets"
PRICES_DIR = DATA / "prices"
INDEX = DATA / "index.json"

# Only what the app reads is kept, so the files stay small.
CARDMARKET_KEYS = [
    f"{name}{suffix}"
    for suffix in ("", "-holo")
    for name in ("trend", "low", "avg7", "avg30")
]


def positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def trim(pricing):
    """The part of a TCGdex `pricing` object the app uses. {} when there is no usable price."""
    if not isinstance(pricing, dict):
        return {}
    result = {}

    cardmarket = pricing.get("cardmarket")
    if isinstance(cardmarket, dict):
        kept = {key: cardmarket[key] for key in CARDMARKET_KEYS if positive(cardmarket.get(key))}
        if kept:
            if cardmarket.get("updated"):
                kept["updated"] = cardmarket["updated"]
            result["cardmarket"] = kept

    tcgplayer = pricing.get("tcgplayer")
    if isinstance(tcgplayer, dict):
        kept = {}
        for finish, prices in tcgplayer.items():
            if not isinstance(prices, dict):
                continue
            sub = {k: prices[k] for k in ("marketPrice", "lowPrice") if positive(prices.get(k))}
            if sub:
                kept[finish] = sub
        if kept:
            if tcgplayer.get("updated"):
                kept["updated"] = tcgplayer["updated"]
            result["tcgplayer"] = kept
    return result


def fetch_card(card_id, retries=3):
    """The trimmed prices of a card, or None when TCGdex could not be reached."""
    url = f"{API}/{urllib.parse.quote(card_id, safe='')}"
    headers = {"User-Agent": "foilio-catalog (github.com/sadesuu/foilio-catalog)"}
    for attempt in range(1, retries + 1):
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=60) as response:
                body = json.loads(response.read().decode("utf-8"))
            return trim(body.get("pricing")) if isinstance(body, dict) else {}
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return {}
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            pass
        time.sleep(2 * attempt)
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="do not write files")
    args = parser.parse_args()
    # Set by the workflow: on a push (not on the schedule) recent prices are not asked again.
    max_age = float(os.environ.get("PRICES_MAX_AGE_DAYS", "0") or 0)

    if not INDEX.exists():
        raise SystemExit("data/pokemon/index.json is missing: run update_pokemon.py first.")
    index = json.loads(INDEX.read_text(encoding="utf-8"))

    PRICES_DIR.mkdir(parents=True, exist_ok=True)
    stamp = pricefile.now_utc()
    todo, kept = [], {}
    for entry in index["sets"]:
        old = entry.get("prices")
        path = PRICES_DIR / f"{entry['id']}.json"
        if old and path.exists() and pricefile.is_recent(old.get("updatedAt"), max_age):
            kept[entry["id"]] = old
        else:
            todo.append(entry)

    cards_of = {}
    for entry in todo:
        data = json.loads((DATA / entry["file"]).read_text(encoding="utf-8"))
        cards_of[entry["id"]] = [card["id"] for card in data["cards"]]
    wanted = [card_id for ids in cards_of.values() for card_id in ids]
    print(f"{len(wanted)} cards to read in {len(todo)} sets ({len(kept)} sets are recent)")

    started = time.time()
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = dict(zip(wanted, pool.map(fetch_card, wanted)))
    failed = [card_id for card_id, value in results.items() if value is None]
    print(f"Read in {time.time() - started:.0f}s; {len(failed)} cards could not be read")
    if wanted and len(failed) > len(wanted) * MAX_FAILED_SHARE:
        raise SystemExit("Too many cards failed: the prices are left as they were.")

    entries, changed = {}, []
    for entry in todo:
        set_id = entry["id"]
        path = PRICES_DIR / f"{set_id}.json"
        previous = pricefile.read(path)
        old_cards = previous["cards"] if previous else {}
        cards = {}
        for card_id in cards_of[set_id]:
            value = results[card_id]
            if value is None:
                # Not reachable now: keep what the file had, if anything.
                if card_id in old_cards:
                    cards[card_id] = old_cards[card_id]
            else:
                cards[card_id] = value
        if args.dry_run:
            text, updated, did_change = pricefile.render(set_id, stamp, cards), stamp, True
        else:
            text, updated, did_change = pricefile.write_if_changed(
                path, set_id, cards, previous, stamp
            )
        if did_change:
            changed.append(set_id)
        entries[set_id] = {
            "file": f"prices/{set_id}.json",
            "hash": pricefile.short_hash(text),
            "cards": len(cards),
            "updatedAt": updated,
        }

    if args.dry_run:
        print(f"Dry run: {len(changed)} sets would change.")
        return 0

    # Price files of sets that no longer exist go away.
    live = {entry["id"] for entry in index["sets"]}
    for path in PRICES_DIR.glob("*.json"):
        if path.stem not in live:
            path.unlink()

    for entry in index["sets"]:
        entry["prices"] = entries.get(entry["id"]) or kept.get(entry["id"]) or entry.get("prices")
        if entry["prices"] is None:
            del entry["prices"]
    dates = [e["prices"]["updatedAt"] for e in index["sets"] if "prices" in e]
    if dates:
        index["pricesUpdatedAt"] = max(dates)
    text = json.dumps(index, ensure_ascii=False, indent=1) + "\n"
    if INDEX.read_text(encoding="utf-8") != text:
        INDEX.write_text(text, encoding="utf-8", newline="\n")
    print(f"Prices: {len(changed)} sets changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
