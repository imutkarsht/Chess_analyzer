# GUI

The GUI is a PyQt6 presentation layer. Widgets render state and dispatch user
actions; workflows live in controllers, and background work lives in
`src/workers/`.

---

## Composition

- `MainWindow` builds the layout, constructs controllers, connects their
  signals, and keeps the QWidget drag/drop hooks.
- `src/gui/app/` owns workflows: single-game analysis, batch analysis, and game
  loading.
- `src/gui/main_window/` contains focused mixins for navigation, variations,
  theming, the status bar, the tour, and updates.
- `src/gui/tour/` owns the data-driven guided-tour definitions, target
  providers, `TourManager`, and `TourOverlay` (see [tour.md](tour.md)).
- `src/gui/views/` contains pages and their page-specific sub-widgets.
- `src/gui/analysis/` contains the analysis workspace: tabs, move list, coach,
  variations, and captured pieces.
- `src/gui/components/` contains the shared component library. Import from the
  package facade, never from a subpackage at a call site.

## Components

Use the shared controls for every UI control: `Card`, `CardGroup`, `Button`,
`Checkbox`, `Input`, `TextArea`, `Select`, `PathField`, `RadioChoice`,
`SliderCounter`, `ProgressBar`, `Tabs`, `DatePicker`, `ListView`, `Toast`,
`PaginationBar`, `EmptyState`, `StatusBadge`, `SegmentedControl`, `MiniBar`,
`SegmentedBar`, `Icon`, `IconLabel`, and `ElidedLabel`.

All selectable and surface cards outside `src/gui/components/` build on `Card`
and `CardGroup` instead of custom `QFrame`/`QWidget`/`Button`/`QToolButton`
cards or card-specific `#*Card` QSS. Settings sections remain `QGroupBox`
containers with `settingsCard="true"`, and large tables (`GameImportView`,
`SortableItemList`) stay delegate-driven for scrolling performance.

Settings booleans use the animated `CheckboxVariant.SWITCH`; analysis/explorer
filters and table selection keep the checkbox variants. The switch is
custom-painted with a 160 ms thumb/track animation because QSS cannot animate
the knob smoothly.

`SliderCounter` renders a progress-style track with a ringed thumb and circular
step buttons. Increment/decrement tween the value through
`MotionPresets.STATE`, snap to the step grid, and defer `editingFinished` until
the tween settles; pressing or dragging the slider stops the tween so direct
manipulation always wins.

`SortableItemList` owns its drag loop: only the grip starts a drag, the source
row is hidden, the insertion gap and remaining rows shift with
`MotionPresets.STATE`, and a quick drop settles through `LIST_SETTLE`. Native
item-view autoscroll is disabled so the 60 fps edge autoscroll is the only
scroll driver. Hover is suppressed while dragging and immediately after a drop
so no stale row highlight is left behind, and one wheel notch moves one row.

### Analysis presets

Analysis settings expose three Stockfish profiles: Light, Balanced, and Deep.
The preset table lives in `src/config/analysis_presets.py` and is the single
source of truth for threads, hash, depth, time cap, Multi-PV, and live-analysis
values. Presets never change the engine path, cache, books, or API settings.

Light is the default. Manual changes to any managed setting set
`analysis_preset` to `custom` while preserving the user’s values. Selecting a
preset again applies the full profile. Existing configs are migrated by
inferring the closest exact preset match; custom values are never overwritten.

### Motion

`src/gui/theme/motion/` is the single motion package. `motion/motion.py` owns
durations, easings, semantic presets, frame/loop intervals, slide distances,
parallel and sequential groups, scroll timing, reduced-motion policy, and the
code-level speed multiplier. `motion/motion_patterns.py` owns reusable
choreography shared by multiple widgets, such as `fade_slide` and `pulse`.

- Use `Motion.animate` / `Motion.fade` / `Motion.animate_value`.
- Build combined motion with `Motion.parallel` / `Motion.sequence`.
- Release a tween or group with `Motion.stop_animation`; `animate_value` accepts
  `on_finished` for value-driven animations.
- Use shared recipes from `motion_patterns` instead of rebuilding the same
  fade/slide/pulse choreography in each widget.
- Use `MotionPresets` rather than raw durations.
- Use `Motion.interval` for spinner, shimmer, pulse, and autoscroll loops.
- Use `Motion.should_animate()` for decorative motion and
  `Motion.should_animate(essential=True)` for progress indicators.
- The Appearance → Window & Layout → Motion setting controls `System`, `Full`,
  `Reduced`, and `Off` modes.
- Board moves slide the moving piece (and castling rook) to its destination with
  a source snapshot mask; uncorrelated page/position loads cross-fade the board.
- `tests/architecture/test_motion_guardrails.py` rejects direct Qt animation
  construction, raw duration/easing calls, hardcoded visual loop intervals, and
  widget imports inside the pattern module.

Construct `Button` directly with a variant and size. Do not reintroduce
`create_button` or `create_icon_button` factories.

### Tooltips

`TooltipManager` owns one custom popup for the whole app: inverted surface,
painted caret, shadow, fade-and-zoom, screen-edge clamping, keyboard focus,
item-view tooltips, tab tooltips, and disabled reasons. It is installed once
in `main.py`; existing `setToolTip` calls are routed through it.

Use the semantic `Tooltip` factories from `src.gui.components` for new copy.
Copy rules live in [conventions.md](../conventions.md#tooltips). Use
`ElidedLabel` instead of adding a label tooltip by hand, and rely on
`Button`'s tooltip-to-accessible-name default for icon-only controls.

Documented exceptions are board swatches, theme cards, star rating, variation
graph nodes, the move-cell variation badge, pixmap labels, the toast hairline
progress bar, and the domain-specific move table.

Guardrails: `tests/architecture/test_widget_ownership.py` and the shared control tests under `tests/gui/components/`.

### Icons

`src/gui/icons/` is the only module that imports `qtawesome`. It owns
`IconSpec`, `IconVariant`, icon packs, `IconStyleManager`, and the resolver.
The `Icon` widget lives in `src/gui/components/display/icon.py` and is exported
through the component facade.

- Use semantic keys (`play`, `history`, `close`) or asset paths. Do not pass
  `fa5s.*` / `fa6s.*` names from call sites.
- `IconSpec` carries key, variant, size, tone, colour, and fallback.
- Variants are pack-defined: `solid` and `outline`. Font Awesome provides the
  solid pack; Phosphor provides the outline pack. The resolver falls back to
  the pack default and then the default pack when a glyph is unavailable.
- QtAwesome glyphs resolve to cached 1x/2x raster `QIcon`s so Qt never invokes
  QtAwesome's Python icon engine during a paint event. SVG and asset paths keep
  Qt's vector icon engine.
- `IconStyleManager.set_pack()` re-resolves every subscribed icon. The
  `icon_style` Appearance setting selects `Solid (Font Awesome)` or
  `Outline (Phosphor)`.
- Brand glyphs and content artwork (logos, board pieces, previews, charts) are
  explicit exceptions; they may use asset helpers directly.

Guardrail: `tests/architecture/test_icon_guardrails.py` rejects direct
`qtawesome` imports, raw font names, and raw `QIcon` / `setIcon` use outside
the allowed content exceptions.

## Theming

`src/gui/theme/theme_template.qss` is the single source of truth for static
chrome. Widgets publish dynamic properties such as `btnVariant`, `inputSize`,
`checkboxVariant`, `settingsCard`, `cellState`, `selected`, and `compact`.
Only canvas and data-driven widgets keep `refresh_styles()`.

`ThemeManager.set_mode()`, `set_accent()`, and `set_bundle()` apply the global
stylesheet before emitting their signals. `ThemeMixin.refresh_theme()` must not
apply it again; it refreshes the palette, canvas widgets, and the visible page.
Hidden pages flush when navigation makes them visible.

Rules:

- Never use declaration-only stylesheets such as a bare `background` rule. They
  apply to every descendant and override the app stylesheet.
- Never add a universal `QWidget` background rule.
- Never style descendant `QWidget`s from an ancestor rule.
- Never hardcode hex colours in widget files. Use `Styles.COLOR_*` and
  `Styles.apply_transparent()`.
- Stateful looks are dynamic properties followed by `unpolish()` and `polish()`
  on that widget.
- Instance-specific values that QSS cannot express stay in a small
  selector-scoped sheet, never a bare declaration.

Guardrails: `tests/architecture/test_theme_guardrails.py` and
`tests/architecture/test_theme_tokens.py`.

A new theme is one `ThemeBundle` in `src/gui/theme/bundles/`, registered in
`src/gui/theme/__init__.py`. The appearance picker discovers it automatically.
Do not add theme-specific branches to `ThemeManager.set_mode()`.

Accent tint is a modifier, not a bundle: `tint_enabled` rebuilds the active
Light or Dark palette from the live accent in `bundles/tinted.py`.

UI text scaling (`ui_text_scale`, presets `90%`–`155%`) and UI font selection
(`ui_font_family`, empty string = OS default) flow through `ThemeManager`:

- `ThemeManager.set_text_scale()`, `set_font_family()`, and
  `apply_typography_preferences()` update the base `QApplication` font, scale
  `ROLE_SPECS` / `ALLOWED_SIZES`, scale `font-size: <N>px` and `{INPUT_*_H}`
  tokens during QSS compilation, and emit `theme_changed`. Output at `100%` +
  System default stays byte-identical.
- Painted widgets, custom controls, delegates, and inline HTML fragments must
  route explicit pixel font sizes and tight container heights through
  `ThemeManager.scaled_px()` (and recompute heights in `refresh_styles()`),
  keeping `MONO_FAMILIES` for tabular numeric/move displays and keeping board
  coordinates proportional to board size.

## Board and live engine

- `Board` is the single configurable board used across Analysis, Explorer, and
  shared previews. Wheel navigation is opt-in through `BoardConfig`.
- `MiniBoardWidget` and `render_mini_board_pixmap()` share one cached renderer
  for import tables, history cards, and drill-down rows.
- Board surface textures (`Plain`, `Wood`, `Rock`, `Steel`, `Marble`) live in a
  single registry in `src/gui/board/textures.py` (`BoardTextureSpec` +
  `register_board_texture()`). Procedural monochrome tiles compose over any
  `BOARD_THEMES` palette at configurable opacity (`board_texture_strength`), and
  cached square slices keep piece-slide transition masks textured.
- `LiveEngineSession` owns one Stockfish process per surface. `EngineLinesWidget`
  renders its output, and `MainWindow.closeEvent()` shuts every session down.

## UI contracts

- The status bar shows only the engine-ready pill when idle. The separator and
  status label appear for real progress, warning, or error messages.
- New installs use `DEFAULT_BOARD_THEME`, `DEFAULT_BOARD_TEXTURE`, and
  `DEFAULT_BOARD_TEXTURE_STRENGTH` from `src/constants.py`. Keep fallbacks
  wired to that constant, never a literal theme name.
- Horizontal toolbars/headers with variable-length labels must use
  `ElidedLabel` (whose `minimumSizeHint()` stays bounded) so enlarged text
  scales or long opening names never push `MainWindow` wider than the screen.
