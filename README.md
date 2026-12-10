# foilio-catalog

The card catalog used by the [Foilio](https://github.com/sadesuu/cardscanner) app, kept as plain JSON so
the app can look cards up quickly and without a connection.

It holds the card data (set, number, name, finishes and the address of the picture) and the **prices** of
every card (Cardmarket in EUR, TCGplayer in USD), both read again every two weeks. A price is therefore up
to two weeks old when the catalog is published: each price file carries the date it was read, and the app
shows that date next to the price.

## What is here

| Game | Source | State |
| --- | --- | --- |
| Pokémon TCG | [TCGdex](https://tcgdex.dev) (MIT) | Published |
| One Piece TCG | [PokéWallet](https://pokewallet.io) ("Data by PokéWallet") | Published (English sets) |

## Files

```
data/pokemon/index.json        the sets, with their card count and a hash of each file
data/pokemon/sets/<id>.json    the cards of one set
data/pokemon/prices/<id>.json  the prices of the cards of one set
data/onepiece/index.json       the same for One Piece
data/onepiece/sets/<id>.json
data/onepiece/prices/<id>.json
```

An app reads `index.json` first and downloads only the files whose `hash` changed.

`index.json`:

```json
{
  "schema": 1,
  "game": "pokemon",
  "language": "en",
  "updatedAt": "2026-12-04T10:09:19Z",
  "source": { "name": "TCGdex", "url": "https://tcgdex.dev", "license": "MIT" },
  "totalCards": 21439,
  "sets": [
    { "id": "sv03.5", "name": "151", "printedTotal": 165, "cards": 207,
      "hash": "…", "file": "sets/sv03.5.json",
      "prices": { "file": "prices/sv03.5.json", "hash": "…", "cards": 207,
                  "updatedAt": "2026-12-10T04:30:00Z" } }
  ],
  "pricesUpdatedAt": "2026-12-10T04:30:00Z"
}
```

`sets/<id>.json`:

```json
{
  "set": { "id": "sv03.5", "name": "151", "printedTotal": 165 },
  "cards": [
    { "id": "sv03.5-001", "localId": "001", "name": "Bulbasaur",
      "variants": ["normal", "reverse"],
      "image": "https://assets.tcgdex.net/en/sv/sv03.5/001" }
  ]
}
```

- `variants` lists the finishes the card exists in: `normal`, `holo`, `reverse`, `firstEdition`.
- `image` is the base address of the picture at TCGdex (add `/high.webp`). The pictures are not copied here.
- Digital-only cards (Pokémon TCG Pocket) are left out.

One Piece (`data/onepiece/sets/<id>.json`) lists one entry per card and finish, as PokéWallet does:

```json
{
  "set": { "id": "OP01", "name": "Romance Dawn", "releaseDate": "2022-12-02" },
  "cards": [
    { "id": "op_…", "number": "OP01-001", "name": "Roronoa Zoro (001) (Parallel)",
      "subType": "Foil", "rarity": "L", "cardmarketUrl": "https://www.cardmarket.com/…" }
  ]
}
```

- Only English sets are kept (Japanese and Cardmarket-only lists are left out).
- `id` is PokéWallet's entry id; the picture is served by PokéWallet at `https://api.pokewallet.io/images/<id>`
  and needs an API key, so it is not part of this catalog.
- Its `index.json` has `complete: false` while some sets are still missing (see below).

### Prices

`prices/<id>.json` has the date the prices were read and one entry per card (Pokémon) or per entry id
(One Piece), one per line:

```json
{"set":"sv03.5","updatedAt":"2026-12-10T04:30:00Z","cards":{
"sv03.5-006":{"cardmarket":{"trend":8.12,"low":3.44,"avg7":8.27,"avg30":7.98,"updated":"2026-12-09T12:29:53.290Z"},
              "tcgplayer":{"holofoil":{"marketPrice":8.86,"lowPrice":5.27},"updated":"2026-12-09T12:29:54.165Z"}},
"sv03.5-007":{}
}}
```

- The fields keep the names the source uses (TCGdex `pricing` for Pokémon, PokéWallet `prices` for One Piece),
  reduced to what the app reads. Empty or zero prices are left out.
- `{}` means the card was checked and the source has no price for it. A card that is not in the file at
  all was not checked yet (it is newer than the file).
- If the prices of a set did not change, its file and its `updatedAt` are left as they were.

## How it stays up to date

A GitHub Actions workflow ([update-catalog.yml](.github/workflows/update-catalog.yml)) runs on the 1st and
15th of each month, reads the cards and their prices from the sources and rewrites only the files that
changed. If nothing is new, nothing is committed. It can also be run by hand from the Actions tab.

It never replaces the catalog with a smaller or partial answer: if far fewer cards come back than are
stored, it stops without writing.

- **Pokémon prices:** TCGdex only gives prices card by card, so a full run is one request per card (about
  21,000), made four at a time. It has no published quota and asks for nothing else.
- **One Piece:** PokéWallet gives the prices inside the listing of each set, so cards and prices cost about 90
  requests together. Its free quota is 100 per hour: the script stops before it runs out, waits for it to come
  back (up to 75 minutes) and, if it still cannot finish, leaves the sets it did not reach with their old prices.
  The least recently priced sets go first, so the next run continues where this one stopped.
  It needs the repository secret `POKEWALLET_API_KEY`; without it the One Piece step is skipped.

To run it yourself: `python scripts/update_pokemon.py`, then `python scripts/update_pokemon_prices.py`, and for
One Piece `POKEWALLET_API_KEY=… python scripts/update_onepiece.py` (Python 3, no packages needed).

## Credits and legal

- Pokémon data: [TCGdex](https://tcgdex.dev), MIT licensed (see [NOTICE-tcgdex-license.txt](NOTICE-tcgdex-license.txt)).
- One Piece data: Data by [PokéWallet](https://pokewallet.io).
- The scripts in this repository are MIT licensed ([LICENSE](LICENSE)).
- Card names, artwork and game text belong to their owners. This project is independent and is not
  affiliated with, endorsed by or sponsored by The Pokémon Company, Nintendo, Bandai, Cardmarket or TCGplayer.
