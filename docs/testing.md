# Testing Guide

This is the single convention guide for the test suite. For commands and hard
rules, see [AGENTS.md](../AGENTS.md). For production patterns, see
[conventions.md](conventions.md).

---

## Principles

1. **Cover behaviour, not lines.** A test must fail when a real contract breaks.
2. **Test at the lowest stable seam.** Prefer public functions, signals, and
   state over private attributes and widget internals.
3. **One reason to fail.** A failing test should point at one behaviour.
4. **Deterministic and offline.** No real sleeps, network calls, engines, LLMs,
   keychain access, or user data.
5. **No scaffolding.** Temporary development tests are deleted before merge.

### Test value contract

A test stays only if it does at least one of these:

- Protects a business invariant or user-visible contract.
- Covers a failure, fallback, cancellation, or security path.
- Reproduces a real regression that could return.
- Verifies an integration seam that is easy to break.

It must also assert an observable outcome and survive a refactor of internals.
Tests that only check construction, mirror private fields, or exist to raise
coverage are deleted or merged.

---

## Layout

```
tests/
  conftest.py              # global safety only
  support/                 # factories, fakes, data loaders, helpers
  data/                    # PGN, FEN, API payloads, golden files
  backend/                 # mirrors src/backend
  workers/                 # headless workers, no widgets
  gui/                     # mirrors src/gui
  i18n/                    # catalog parity, runtime fallback, and passthrough checks
  integration/             # cross-module flows
  architecture/            # layer and hygiene guardrails
  utils/                   # mirrors src/utils
  tour/                    # mirrors src/config/tour
```

- Test files mirror the module they protect.
- Worker tests belong in `tests/workers/`, not `tests/gui/`.
- A new feature extends an existing package. Do not add a standalone test file
  for a tiny widget or helper.
- `tests/conftest.py` owns only global isolation: user-data redirection, no
  keychain, no provider keys, no update check, no explorer network worker, and
  engine-cache reset. Domain fixtures belong in package conftests.

---

## Naming

- Test modules: `test_<module_or_flow>.py`.
- Test functions: `test_<behaviour>_when_<condition>`.
- Group related tests with a class only when they share setup or a parameter
  matrix. Do not use `unittest.TestCase`.
- Every test module starts with a one-line purpose docstring.

---

## Shared data and factories

Use `tests.support.factories` for model graphs:

```python
from tests.support.factories import make_game, make_metadata, make_move

game = make_game(game_id="g1", metadata=make_metadata(white="Carol"))
move = make_move(san="d4", uci="d2d4")
```

Use `tests.support.data` for multi-line fixtures:

```python
from tests.support.data import load_fen, load_pgn

pgn = load_pgn("chesscom")
fen = load_fen("after_e4")
```

Rules:

- Multi-line PGNs and any position reused by more than one test belong in
  `tests/data/`. A one-off FEN that is the test's own subject may stay local.
- No repeated `GameAnalysis` / `GameMetadata` / `MoveAnalysis` / `GameInfo`
  construction by hand.
- Factories use real model classes and keyword overrides.
- Prefer one canonical fixture over near-duplicate variants.

---

## Fakes and mocks

- Use `tests.support.fakes.make_config()` when code only reads settings.
- Use the real `ConfigManager` with a temporary path when config behaviour is
  under test.
- Use the real `GameHistoryManager` / `AnalysisCache` with `tmp_path` for
  storage tests.
- Patch at the boundary (HTTP client, engine, LLM client, file dialog), not deep
  inside the unit under test.
- `MagicMock(spec=...)` is preferred over bare `MagicMock()` for external
  collaborators.
- Every HTTP and LLM call must be mocked. Tests must pass offline.

---

## GUI tests

- Assert signals, state changes, enabled/disabled state, navigation, and
  user-visible text.
- Do not assert private widget fields, exact QSS strings, hex colours, pixel
  geometry, or animation implementation unless that visual contract is the
  feature being protected.
- Use `qtbot.waitUntil` / `qtbot.waitSignal` only for unavoidable Qt layout or
  debounce events, with a tight timeout and an immediately-true condition.
- Never use `time.sleep()` or `QTest.qWait()`.
- Reuse `tests.support.ui.show_widget` and `find_button` where they improve
  readability.

---

## Protected algorithms

Accuracy, move classification, tactics/motifs, and move explanation are
protected behaviour. Each has four layers:

1. **Golden regression cases** in `tests/data/golden/`.
2. **Boundary tests** at every threshold and ±1 around it.
3. **Invariant tests** (range, symmetry, determinism, no false positives).
4. **Integration tests** with fake engine lines and fake LLM responses.

Golden rules:

- Initial expected values are hand-reviewed, not blindly generated.
- `UPDATE_GOLDENS=1` works locally only; CI never sets it.
- An intentional behaviour change updates the golden files in the same PR and
  explains why. Unintentional changes fail CI.
- Golden files use stable serialisation: sorted keys, fixed rounding, no
  timestamps, paths, or environment data.

---

## Regression tests

Every bug fix adds one focused regression test at the seam where it broke. Name
it after the behaviour, not the ticket number. Add the ticket number in the
docstring if useful.

---

## Hygiene guardrails

`tests/architecture/test_test_hygiene.py` enforces these without allowlists:

- Every test asserts an observable outcome.
- No local `FakeConfig` / `StubConfig` classes; use `tests.support.fakes.make_config`.
- No imports between test modules; shared helpers live in `tests.support`.
- No `sys.path` mutation.
- No `unittest.TestCase` classes.
- Every protected algorithm has committed golden files.

`tests/architecture/test_widget_ownership.py` owns the cross-GUI widget,
`Card`, card-QSS, thread, and message-box rules. Component tests stay focused on behaviour.
`tests/architecture/test_i18n_guardrails.py` blocks untranslated UI literals,
dynamic `tr()` keys, and catalog parity regressions (see [i18n-guide.md](i18n-guide.md)).

---

## Review checklist

- Does this test fail if the feature breaks?
- Does it assert the actual outcome, not just that code ran?
- Would it survive a refactor of internals?
- Is it deterministic and offline?
- Is it in the owning package?
- Does an existing test already cover this behaviour?
- Is the data in `tests/data/` or a factory?
- Is this temporary scaffolding that should be deleted?

---

## Commands

```bash
pytest tests/                                      # full suite
pytest tests/backend/analysis/test_analyzer.py     # one file
pytest tests/architecture -q                       # guardrails
python scripts/i18n_catalog.py check --strict    # i18n catalog & parity gate
pytest tests/ --cov=src --cov-branch --cov-report=term-missing
ruff check .
```
