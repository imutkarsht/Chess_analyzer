# Internationalization (i18n) Guide

Every user-facing string in Chess Analyzer Pro resolves through `src.i18n`
(`tr()` / `trn()`) against key-based JSON catalogs under
[`src/i18n/catalog/`](../src/i18n/catalog/). Adding a language is data-only: no
GUI widgets or settings code need changes.

See [ARCHITECTURE.md](../ARCHITECTURE.md) for package boundaries,
[conventions.md](conventions.md) for UI/code patterns, and
[AGENTS.md](../AGENTS.md) for hard rules.

---

## Namespaces

Each language directory holds up to seven flat JSON objects:

| File | Scope | Example keys |
| --- | --- | --- |
| `common.json` | Shared actions, classifications, `"vs"`, loading states | `action.cancel`, `common.vs` |
| `navigation.json` | Sidebar rail, window chrome, shortcuts, explorer, history, pagination, tours, welcome, shared controls, themes | `nav.history`, `history.filter.button` |
| `settings.json` | Every visible `SettingSpec` label, description, choice, settings cards, theme/board/sound/API settings | `settings.analysis_depth.label` |
| `stats.json` | Performance metrics dashboard, drill-down views, tactical motif names & descriptions | `stats.motif.fork.name` |
| `coach.json` | Analysis tabs, move list tooltips, coach card/summary, variations, evaluation, reports & share card | `coach.card.ask`, `share.md.title` |
| `dialogs.json` | Dialogs, setup wizard, import workspace, overlays, empty states, toasts | `dialog.load_game.title` |
| `errors.json` | User-facing error dialog/toast titles and messages | `error.coach.summary_failed_title` |

`en/context.json` (and optional per-language `context.json`) holds translator
notes and is never loaded as messages.

---

## Key rules

- **Format:** lowercase dotted hierarchy `area.feature.element` (e.g.
  `explorer.book.no_books`).
- **Static keys only:** always pass a string literal to `tr("...")` or
  `trn("...", count, ...)`. Never construct dynamic f-strings or concatenated
  keys; the AST audit in
  [`test_i18n_guardrails.py`](../tests/architecture/test_i18n_guardrails.py)
  rejects them.
- **No concatenated sentence fragments:** keep full sentences in one template
  with named placeholders (`"Welcome, {name}!"`), never `prefix + name + suffix`.
- **Plurals:** use `trn(key, count, count=count, ...)` with an object containing
  every CLDR category required for that language (e.g. `"one"` and `"other"`
  for English).
- **External data stays untouched:** player names, PGN tags, SAN/UCI moves, ECO
  codes, game source labels, custom sound packs, and user piece/theme bundles
  are interpolated as-is and never translated.

---

## Day-to-day workflow

### Adding or changing a UI string

1. Add or update the key in `src/i18n/catalog/en/<namespace>.json` (or run
   `python scripts/i18n_catalog.py new <namespace>.<area>.<field> "English text"`).
2. Reference it with `tr("...")` or `trn("...", count, ...)`.
3. Validate with:

```bash
python scripts/i18n_catalog.py sort
python scripts/i18n_catalog.py check --strict
pytest tests/architecture/test_i18n_guardrails.py -q
```

### Adding or updating a setting (`SettingSpec`)

`SettingSpec.label`, `SettingSpec.description`, and each `SettingChoice.label`
store catalog keys (`settings.<key>.label`, etc.), not raw English text. After
editing `src/config/settings_schema.py`:

```bash
python scripts/i18n_catalog.py sync-settings
```

Edit the scaffolded English prose in `src/i18n/catalog/en/settings.json` and
run `python scripts/i18n_catalog.py check --strict`.

---

## Adding a new language pack

Dropping in a language pack requires **zero Python changes**:

1. Mirror the `src/i18n/catalog/en/` JSON namespace files into
   `src/i18n/catalog/<code>/` (for example `src/i18n/catalog/fr/`), keeping the
   same keys, placeholder names (`{name}`), and required plural categories.
   - `status: "preview"` packs may omit keys and fall back per-key to English
     with a `check` warning.
   - `status: "supported"` packs must cover 100% of English keys and pass all
     placeholder checks.
2. Add one entry to [`languages.json`](../src/i18n/catalog/languages.json):

```json
"fr": { "native": "Français", "status": "supported" }
```

3. Validate parity, sorting, duplicates, and placeholders (runs with Python
   stdlib only):

```bash
python scripts/i18n_catalog.py missing fr
python scripts/i18n_catalog.py sort
python scripts/i18n_catalog.py check --strict
```

---

## CI & Release checklist

- **Code Hygiene CI** enforces `pytest tests/architecture -q` (blocking raw UI
  literals, dynamic `tr()` keys, missing English keys, and `SettingSpec` gaps)
  and `python scripts/i18n_catalog.py check --strict`.
- **Release pre-flight (`release.yml`)** runs
  `python3 scripts/i18n_catalog.py check --strict` before building installers:
  - Any missing key or placeholder mismatch in a `supported` language fails the
    release build.
  - Before tagging a release, verify `languages.json` statuses, ensure
    `scripts/i18n_catalog.py check --strict` passes cleanly, and run
    `pytest tests/i18n -q`.
