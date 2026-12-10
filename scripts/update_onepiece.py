#!/usr/bin/env python3
"""Downloads the English One Piece TCG catalog and its prices from PokeWallet as JSON files.

  data/onepiece/index.json          the sets, with their card count and a hash of their files
  data/onepiece/sets/<id>.json      the cards of one set
  data/onepiece/prices/<id>.json    Cardmarket (EUR) and TCGplayer (USD) prices of one set

It needs the API key in the POKEWALLET_API_KEY environment variable (never written anywhere).
Without it the script does nothing and exits normally.

The listing of a set already carries the prices, so a full run is one request for the list of sets
plus one or two per set: about 90 requests. The free plan allows 100 per hour, so the script stops
before the quota runs out, waits a while for it to come back and, if it still cannot finish, leaves
the sets it did not reach with their old prices. The least recently updated sets go first, so the
next run continues where this one stopped.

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

import pricefile

API = "https://api.pokewallet.io"
PAGE_SIZE = 200
SCHEMA = 1
# Leave a few requests of the hourly quota for the app's own searches.
STOP_AT_REMAINING = 3
PAUSE = 0.6
# When the hourly quota runs low, wait for it to come back (in steps) before giving up.
WAIT_STEP = 300
MAX_WAIT = 75 * 60

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "onepiece"
SETS_DIR = DATA / "sets"
PRICES_DIR = DATA / "prices"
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
    """The fields of the card itself. Its prices go to their own file (see price_of)."""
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


def positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def price_of(raw):
    """The prices of an entry as the app reads them. {} when the source has none."""
    result = {}
    for key, fields in (
        ("cardmarket", ("trend", "low", "avg7", "avg30")),
        ("tcgplayer", ("market_price", "low_price")),
    ):
        prices = (raw.get(key) or {}).get("prices")
        if not isinstance(prices, dict):
            continue
        kept = {name: prices[name] for name in fields if positive(prices.get(name))}
        if kept:
            if prices.get("updated_at"):
                kept["updated_at"] = prices["updated_at"]
            result[key] = kept
    return result


def fetch_set(client, code):
    cards, prices = {}, {}
    page = 1
    while True:
        query = urllib.parse.quote(code, safe="")
        body = client.get(f"/op/sets/{query}?page={page}&limit={PAGE_SIZE}")
        batch = body.get("data") or []
        for raw in batch:
            if raw.get("card_number") and raw.get("product_type", "card") == "card":
                cards[raw["id"]] = entry_of(raw)
                prices[raw["id"]] = price_of(raw)
        if not batch or page * PAGE_SIZE >= (body.get("total") or 0):
            break
        page += 1
    return sorted(cards.values(), key=lambda c: (c["number"], c["id"])), prices


def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=1) + "\n"


def short_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def fetch_with_wait(client, code, waited):
    """fetch_set, waiting for the hourly quota to come back when it runs low.

    Returns (result, seconds waited so far); result is None when it gave up waiting.
    """
    while True:
        try:
            return fetch_set(client, code), waited
        except QuotaLow:
            if waited >= MAX_WAIT:
                return None, waited
            print(f"  quota low: waiting {WAIT_STEP // 60} minutes")
            time.sleep(WAIT_STEP)
            waited += WAIT_STEP
            client.remaining = None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-wait", action="store_true", help="stop instead of waiting for quota")
    args = parser.parse_args()
    # Set by the workflow: on a push (not on the schedule) recent prices are not asked again.
    max_age = float(os.environ.get("PRICES_MAX_AGE_DAYS", "0") or 0)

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
    PRICES_DIR.mkdir(parents=True, exist_ok=True)

    def priced_at(item):
        old = known.get(item["set_code"]) or {}
        return (old.get("prices") or {}).get("updatedAt") or ""

    # Sets never priced first, then the least recently priced: a partial run leaves the freshest
    # ones for last, and the next run picks up where this one stopped.
    order = sorted(listed, key=lambda item: (priced_at(item), item["set_code"]))

    entries, written, repriced, gave_up = {}, [], [], False
    stamp = pricefile.now_utc()
    waited = 0 if not args.no_wait else MAX_WAIT
    for item in order:
        code = item["set_code"]
        name_path = SETS_DIR / f"{slug(code)}.json"
        price_path = PRICES_DIR / f"{slug(code)}.json"
        old = known.get(code)
        old_prices = (old or {}).get("prices")

        recent = (
            old is not None
            and old_prices
            and name_path.exists()
            and price_path.exists()
            and old.get("apiCardCount") == item["card_count"]
            and pricefile.is_recent(old_prices.get("updatedAt"), max_age)
        )
        if recent or gave_up:
            if old is not None and name_path.exists():
                entries[code] = old
            continue

        result, waited = fetch_with_wait(client, code, waited)
        if result is None:
            print("Hourly quota not back in time: the rest keeps its old prices.")
            gave_up = True
            if old is not None and name_path.exists():
                entries[code] = old
            continue
        (cards, prices) = result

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
        if not name_path.exists() or name_path.read_text(encoding="utf-8") != text:
            name_path.write_text(text, encoding="utf-8", newline="\n")
            written.append(code)

        price_text, price_date, price_changed = pricefile.write_if_changed(
            price_path, code, prices, pricefile.read(price_path), stamp
        )
        if price_changed:
            repriced.append(code)
        entries[code] = {
            "id": code,
            "name": item.get("name") or code,
            "cards": len(cards),
            "apiCardCount": item["card_count"],
            "hash": short_hash(text),
            "file": f"sets/{slug(code)}.json",
            "prices": {
                "file": f"prices/{slug(code)}.json",
                "hash": pricefile.short_hash(price_text),
                "cards": len(prices),
                "updatedAt": price_date,
            },
        }

    # Sets that disappeared from the source are removed, but only after a complete listing.
    removed = sorted(set(known) - set(ids))
    for code in removed:
        for folder in (SETS_DIR, PRICES_DIR):
            stale = folder / f"{slug(code)}.json"
            if stale.exists():
                stale.unlink()

    ordered = [entries[code] for code in sorted(entries)]
    old_entries = previous["sets"] if previous else None
    if not written and not repriced and not removed and old_entries == ordered:
        print("Nothing new: the catalog stays as it is.")
        return 0

    dates = [e["prices"]["updatedAt"] for e in ordered if e.get("prices")]
    index = {
        "schema": SCHEMA,
        "game": "onePiece",
        "language": "en",
        "updatedAt": pricefile.now_utc(),
        "source": {"name": "PokeWallet", "url": "https://pokewallet.io"},
        "totalCards": sum(e["cards"] for e in ordered),
        "complete": len(entries) == len(listed),
        "sets": ordered,
    }
    if dates:
        index["pricesUpdatedAt"] = max(dates)
    INDEX.write_text(dump(index), encoding="utf-8", newline="\n")
    print(
        f"Updated: {len(written)} sets written, {len(repriced)} repriced, {len(removed)} removed, "
        f"{len(entries)}/{len(listed)} sets in the catalog."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
