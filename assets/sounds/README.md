# Sound Effects (CC0)

Every WAV in this directory tree is synthesized from scratch by
[`_generate_sounds.py`](_generate_sounds.py) — no external samples, dedicated
to the public domain (CC0 1.0). See the Sound Effects section of
[CREDITS.md](../../CREDITS.md) for the full table and licence statement.

## Themes

| Directory | Instruments | Register |
| --- | --- | --- |
| `classic_wood/` | Wooden knocks, wood-on-board scraping, dry heavier blocks. | Root A3 |
| `stone/` | High mineral pings with beating partials, glassy 1 ms cracks, slate squeaks. | Root A5 |
| `soft/` | Felt pats, cloth brushing, warm hums. | Root D4 |

Rules of the pack:

- Every theme ships **every event** — no partial packs.
- One gesture per event, three instruments per theme: themes change timbre
  and register, never meaning — a cue stays recognisable across packs.
- Peak levels are per event (`LEVELS`, dBFS); frequent cues are the quietest,
  and nothing normalizes to full volume.
- `classic_wood` is the permanent fallback when a theme or file is missing.

## Regenerating

```bash
python assets/sounds/_generate_sounds.py
```

Requires `numpy` only. The script is deterministic (fixed RNG seeds), so
re-running reproduces the same bytes. Adding a sound means adding a
`SCORES` entry (plus an optional `LEVELS` override), registering the event in
`src/utils/sound_events.py`, and regenerating all three themes.

Do not add downloaded or third-party audio here — the whole tree is
project-authored CC0.
