# Staff exchange

The maintainer publishes licence-checked staves, with reader suggestions.
A person fetches one staff at a time into Lodovico, corrects it, ticks the
staff, and fetches the next. After ten ticked staves Lodovico zips them and
uploads the bundle. GitHub is the go-between: the private repository
`adammgriggs/lodovico-exchange`.

## Repository layout

- `queue/<item-id>/item.png` — the staff image: the staff with its margins as cropped from the page (grey or RGB, native resolution, no rescaling).
- `queue/<item-id>/item.json` — `{format:"lodovico-exchange-item", format_version:1, id, source:{title, holding_library, shelfmark, url, licence, licence_url, page}, suggestions:[{cls, x, y, w, h, pos}] in item.png pixels, reader:{model, profile}, published (ISO)}`. The id is the first 16 hex characters of the SHA-256 of `item.png`.
- `incoming/<UTC yyyymmddThhmmssZ>-<n>.zip` — uploads from Lodovico.
- `processed/` — the maintainer tool moves handled zips here.

## Setting up Lodovico

1. On GitHub, open **Settings › Developer settings › Personal access tokens › Fine-grained tokens**.
2. Make a token whose repository access is only `adammgriggs/lodovico-exchange`, with **Contents** set to **Read and write**.
3. In Lodovico, open **File › Staff exchange…**. Leave the repository as `adammgriggs/lodovico-exchange` unless you were given another name. Paste the token into the access-key field. The key stays on this computer only. The screens never show it again; they only say whether a key is saved.
4. **Test connection** checks that the key can read the repository.

## Fetching and checking

**File › Next exchange staff**, or **Next staff** in the Facsimile toolbar when the Staff exchange project is open, fetches one random staff that is not already in the project. The first fetch creates (or reopens) a project named **Staff exchange** in the usual projects folder.

Each fetched staff becomes one page. The source and licence come from the published record. The suggestions appear as dashed boxes. Staff lines are traced on that page.

Correct the symbols, then tick the staff. After ten ticked staves that have not yet been sent, Lodovico zips them and uploads the bundle in the background. **File › Send checked exchange staves now** sends a smaller batch. A successful send shows **Sent N staves.** A failure leaves the staves unsent and shows the reason; the next tick or a manual send tries again.

Only pages whose licence is PDM-1.0 or CC0-1.0 are packed.

## Maintainer tools

These run on the maintainer's machine, with the `gh` CLI signed in or with `GITHUB_TOKEN` set.

```bash
python tools/exchange/publish.py CROPS_DIR --notes NOTES.tsv [--limit N] [--dry-run]
python tools/exchange/collect.py --real-dir DIR [--dry-run]
```

`NOTES.tsv` has columns `line_name`, `print`, `source`, `why_chosen`. Each crop file is named after `line_name`. The publisher looks the source up in `docs/SOURCES.md`, publishes only PDM-1.0 and CC0-1.0 sources, and lists every refused crop with the reason. Crops are shuffled before a `--limit` batch, so a batch mixes prints. The first run writes the repository layout into the exchange README.

The collector downloads each zip in `incoming/`, checks the checksums, adds the staves to the real-strip folder, moves the zip to `processed/`, and deletes the matching queue items.
