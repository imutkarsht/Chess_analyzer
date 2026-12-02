# Guided Tours

The guided-tour system provides short, accessible, versioned page tours with
a dimmed spotlight overlay, persisted completion/dismissal state, and manual
replay from **Settings → About & Links → Guided Tours** or `Ctrl+T`.

---

## Architecture

Pure tour logic is split from Qt presentation so state gates, versioning, and
definition validation are covered without booting a window:

| Module | Responsibility |
| --- | --- |
| `src/config/tour/defaults.py` | Default `tours` config schema (`TOUR_STATE_SCHEMA = 1`) |
| `src/config/tour/state.py` | Version comparison, `should_autostart`, completion/dismissal persistence, legacy `tour_seen_pages` migration |
| `src/config/tour/registry.py` | `Tour`, `TourStep`, `TourRegistry`, and definition validation |
| `src/gui/tour/anchors.py` | Target providers returning a visible `QWidget` or `None` |
| `src/gui/tour/definitions/` | Page tour definitions and `build_registry()` |
| `src/gui/tour/manager.py` | `TourManager`: single-active rule, queue, pause/resume, `jump_to`, persisted outcomes |
| `src/gui/tour/overlay.py` | `TourOverlay` & `TourBubble`: dimmed cutout, interactive spotlight mode, bubble CTA, caret placement, focus trap, scroll/resize tracking, reduced motion |
| `src/gui/tour/journey.py` | `FirstAnalysisJourneyController`: reactive Load Game, import workspace, and analysis gates |
| `src/gui/main_window/tour_mixin.py` | `MainWindow` lifecycle hooks, startup What's New/journey/sidebar gates, `OverlayManager.stack_changed` pause/resume, `Ctrl+T`, replay |
| `src/gui/views/settings/tour_settings.py` | **Settings → About & Links → Guided Tours** replay card |

`src/config/tour/` must never import PyQt6 or `src.gui` (`tests/architecture/test_boundaries.py`).

---

## Page-tour length and copy rules

- Page tours are limited to **at most 5 active steps** (`MAX_PAGE_STEPS = 5`,
  enforced by `TourRegistry.validate()`).
- Keep step titles short (2–5 words) and bodies concise and action-oriented
  (1–2 sentences). Detailed reference belongs in [How_to_use.md](../How_to_use.md)
  or tooltips, not onboarding bubbles.
- Do not add separate tour steps for empty states unless `ready(host)` is
  explicitly true there; pages that need data (`page.analyze`, `page.history`,
  `page.metrics`, `page.metrics_drilldown`) provide a `ready(host)` predicate so
  auto-start waits until meaningful content is visible.

---

## Adding a step

1. Add or reuse a target provider in `src/gui/tour/anchors.py`.
2. Append a `TourStep` to the relevant module in `src/gui/tour/definitions/`:
   - `id`: globally unique, permanent dotted ID (for example
     `"page.history.filters"`). Never reuse an existing ID.
   - `title`: short heading.
   - `body`: concise explanation.
   - `since`: current `APP_VERSION` (or explicit version string `<= APP_VERSION`).
   - `target`: target-provider callable `(host) -> QWidget | None`.
   - `placement` (optional): `"above"`, `"below"`, `"left"`, or `"right"`.
3. Keep active step count `<= 5` for `kind="page"` tours.
4. Run `pytest tests/tour/` — `test_definitions.py` runs `build_registry()` in
   strict mode.

---

## Bumping a tour version

Each `Tour` has an integer `version` (starting at `1`).

- Auto-start runs when `completed.get(tour.id, 0) < tour.version` and
  `dismissed.get(tour.id, 0) < tour.version`.
- Increment `version` on a `Tour` **only** when a page layout or workflow
  changes materially enough that existing users (including those who already
  completed or dismissed the previous version) should see the updated tour once
  on their next sidebar visit.
- Small copy tweaks do not require bumping `version`.

---

## Retiring a step with `deprecated`

Never delete a `TourStep` ID or reuse it for another control:

1. Set `deprecated="<app_version>"` on the `TourStep` (for example
   `deprecated="2.8.0"`).
2. `TourRegistry.active_steps(tour, APP_VERSION)` automatically omits any step
   where `deprecated <= APP_VERSION`, and excludes retired steps from the 5-step
   active cap.
3. Keep the retired step entry in the definition module (setting `target=None`
   if the underlying anchor widget was removed) so its ID remains reserved.

---

## Target-provider rules

Every target provider in `src/gui/tour/anchors.py`:

- Accepts the `MainWindow` host and returns a `QWidget` or `None`.
- Must guard with `sip.isdeleted(widget)` and `widget.isVisible()` (via `_visible()`
  and `_widget()`).
- Must return `None` whenever the target widget is missing, deleted, or hidden.
- Must never raise on partial or uninitialized views.

When a step's provider returns `None` at presentation time, `TourManager` skips
forward to the next available step. If the active target disappears while a step
is visible, `TourOverlay` asks `TourManager` to pause cleanly.

---

## State schema and migration policy

Tour persistence lives under the single internal `tours` setting in
`config.json` (`TOUR_STATE_SCHEMA = 1`):

```json
{
  "schema": 1,
  "completed": { "page.explore": 1 },
  "dismissed": { "page.settings": 1 }
}
```

- **Outcomes**:
  - Completing the last step (`Finish`) records `tour.version` in `completed`.
  - Clicking `Skip tour`, pressing `Esc`, closing with `×`, or closing the app
    mid-tour records `tour.version` in `dismissed`.
  - Leaving the page via navigation or drill-down transitions stops the tour
    silently without writing `completed` or `dismissed`.
- **Forward/backward compatibility**: `migrate_state()` normalises known keys
  while preserving unknown tour IDs and unknown top-level keys on disk so newer
  configs survive older builds.
- **Legacy migration**: `ConfigManager._migrate_tours()` runs before the
  missing-defaults pass in `load_config()`. When `tours` is absent and legacy
  `tour_seen_pages` is present, `state_from_legacy()` maps seen entries to
  `completed` at version `1`. `tour_seen_pages` stays in `config.json` untouched
  for downgrade compatibility.

---

## Auto-start, first-analysis journey, What's New, and replay

- **Startup priority**: After `MainWindow.showEvent()` (never during `SetupWizard`,
  modal dialogs, or open `OverlayManager` cards), `TourMixin` checks:
  1. **What's New** (`whats_new.release`): runs once after an upgrade when
     `last_seen_app_version < APP_VERSION` and unseen `whats_new` steps exist
     (capped at 5 steps, restoring the origin page on close). Fresh installs
     seed `last_seen_app_version = APP_VERSION` so new users skip What's New.
  2. **First-Analysis Journey** (`journey.first_analysis`): runs once on a fresh
     launch when no analyzed games exist and the journey has not been
     completed or dismissed. It guides Load/Paste → `LoadGamePanel` (handling
     empty usernames and no-games-found states) → multi-game `GameImportView`
     or direct open → Stockfish analysis (pausing non-blockingly while analysis
     runs) → engine lines, tabs, variations → **Explore from here** into the
     Explorer sandbox → conditional overviews of History, Stats, and Settings.
  3. **Sidebar navigation & conditional page readiness**: Unseen page tours
     auto-start when switching to a page via sidebar (`user_initiated=True`) or
     when deferred UI becomes ready while on the page (e.g., `MetricsWidget`
     completing async dashboard load or `HistoryView` revealing **Batch analyze**).
     Hidden targets are deferred via `seen_steps` until visible, while explicit
     Skip/close dismisses the tour for that version. Programmatic switches never
     auto-start tours.
- **In-window overlays**: `OverlayManager.stack_changed` pauses page/What's New
  tours while an overlay card is open and resumes when the stack clears. During
  `journey.first_analysis`, `TourOverlay` cooperates with `OverlayManager` above
  `LoadGamePanel` so spotlighted controls remain interactive.
- **Replay**: `Ctrl+T` replays the active page tour (or `page.metrics_drilldown`
  when inspecting a drill-down). **Settings → About & Links → Guided Tours**
  can replay any page tour, the First-Analysis Journey, or What's New. If
  another tour is active, the request is queued in `TourManager` instead of
  stacking.
