# Language catalogs

Project-owned, key-based translation catalogs. Not a third-party package:
`src/i18n/` is the runtime, this directory is the data.

## Layout

```
catalog/
  languages.json        # registry: native name, status, plural rule
  catalog.schema.json   # editor/CI schema for message files
  en/
    common.json         # shared actions: cancel, save, retry
    navigation.json
    settings.json
    stats.json
    coach.json
    dialogs.json
    errors.json
    context.json        # translator notes (tooling only, never shipped)
  <code>/               # e.g. fr/, de/ — mirrors en/ filenames
```

- Namespace files are merged at load; one flat map of dotted keys.
- `languages.json` is the source of truth for selectable languages.
  `status` is `source` (English), `supported`, or `preview`.
- `context.json` entries reference real keys and explain ambiguous terms to
  translators. Preview catalogs may omit messages and fall back per key.

## Entry format

```json
{
  "settings.app_language.label": "Language",
  "history.game_count": { "one": "{n} game", "other": "{n} games" }
}
```

Values are non-empty strings or plural maps. Plural maps must include the
`other` category for the language's CLDR rule. Placeholders are named.

## Key rules

- lowercase dot-separated, `snake_case`; first segment is the namespace.
- Derive from stable IDs: `settings.<key>.label/.description/.choice.<value>`,
  `stats.motif.<key>.name/.description`, `classification.<lower>.name`.
- Keys are immutable; rewording English changes only the value.
- Never build keys dynamically; composable text uses one key + placeholders.
- Identical English text uses different keys unless the meaning is identical
  everywhere (then it belongs in `common.json`).
- Text is never an identifier; lookup is by key only.

## Commands

```bash
python scripts/i18n_catalog.py check
python scripts/i18n_catalog.py sort
python scripts/i18n_catalog.py find fork
python scripts/i18n_catalog.py missing fr
python scripts/i18n_catalog.py new stats.example.title "Example"
python scripts/i18n_catalog.py sync-settings
```

`check` fails on missing/empty/stale keys for supported languages, placeholder
mismatches, duplicate keys, unsorted files, and unknown plural categories.
Warnings (duplicate English values, unused keys) are reported but not blocking
until the CI hardening issue.

## Adding a language

1. Copy `en/` to `catalog/<code>/` (same filenames).
2. Translate values; keep keys and placeholders exactly.
3. Add an entry to `languages.json` with `"status": "preview"`.
4. Run `python scripts/i18n_catalog.py check`.
5. After review, change `status` to `"supported"`. The selector, language
   resolution, and release gate pick it up with no Python changes.

## Passthrough data

Player names, PGN content, SAN/UCI, ECO codes, game sources, API errors, LLM
prose, and imported sound/piece pack names are not translated. Only app-authored
interface text lives here.
