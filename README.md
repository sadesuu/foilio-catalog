# foilio-catalog

The card catalog used by the [Foilio](https://github.com/sadesuu/cardscanner) app, kept as plain JSON so
the app can look cards up quickly and without a connection.

It holds **card data only** (set, number, name, finishes and the address of the picture). It does **not**
hold prices: they go out of date within hours, so the app always asks for them live.

## What is here

| Game | Source | State |
| --- | --- | --- |
| Pokémon TCG | [TCGdex](https://tcgdex.dev) (MIT) | Published |
| One Piece TCG | PokéWallet | Not published (waiting for the source's permission) |

## Files

```
data/pokemon/index.json        the sets, with their card count and a hash of each file
data/pokemon/sets/<id>.json    the cards of one set
```

An app reads `index.json` first and downloads only the set files whose `hash` changed.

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
      "hash": "…", "file": "sets/sv03.5.json" }
  ]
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

## How it stays up to date

A GitHub Actions workflow ([update-catalog.yml](.github/workflows/update-catalog.yml)) runs on the 1st and
15th of each month, reads the catalog from the source and rewrites only the set files that changed. If
nothing is new, nothing is committed. It can also be run by hand from the Actions tab.

It never replaces the catalog with a smaller or partial answer: if far fewer cards come back than are
stored, it stops without writing.

To run it yourself: `python scripts/update_pokemon.py` (Python 3, no packages needed).

## Credits and legal

- Card data: [TCGdex](https://tcgdex.dev), MIT licensed (see [NOTICE-tcgdex-license.txt](NOTICE-tcgdex-license.txt)).
- The scripts in this repository are MIT licensed ([LICENSE](LICENSE)).
- Card names, artwork and game text belong to their owners. This project is independent and is not
  affiliated with, endorsed by or sponsored by The Pokémon Company, Nintendo, Bandai, Cardmarket or TCGplayer.
