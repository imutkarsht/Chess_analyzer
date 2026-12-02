# SPDX-License-Identifier: GPL-3.0-only
"""TourManager lifecycle, gates, queueing, and persistence."""

from __future__ import annotations

from copy import deepcopy

from src.config.tour.registry import Tour, TourRegistry, TourStep
from src.gui.tour.manager import TourManager

APP_VERSION = "2.7.0"


class _MemoryState:
    def __init__(self, data: dict | None = None) -> None:
        self.data = deepcopy(data) if data is not None else {}

    def read(self) -> dict:
        return deepcopy(self.data)

    def write(self, value: dict) -> None:
        self.data = deepcopy(value)


class _FakeOverlay:
    def __init__(self, unavailable: set[str] | None = None) -> None:
        self.unavailable = unavailable or set()
        self.presented: list[str] = []
        self.hidden = 0

    def present(self, step, tour, index, total) -> bool:
        self.presented.append(step.id)
        return step.id not in self.unavailable

    def hide_tour(self) -> None:
        self.hidden += 1


def _step(step_id: str, *, target=None, **overrides) -> TourStep:
    values = {
        "id": step_id,
        "title": f"Title {step_id}",
        "body": f"Body {step_id}",
        "since": APP_VERSION,
        "target": target,
    }
    values.update(overrides)
    return TourStep(**values)


def _tour(
    tour_id: str = "page.history",
    *,
    version: int = 1,
    page_index: int = 2,
    steps: tuple[TourStep, ...] | None = None,
) -> Tour:
    return Tour(
        id=tour_id,
        version=version,
        kind="page",
        title="Tour",
        page_index=page_index,
        steps=steps or (_step(f"{tour_id}.one"), _step(f"{tour_id}.two")),
    )


def _manager(
    tours: tuple[Tour, ...],
    state: _MemoryState | None = None,
    overlay: _FakeOverlay | None = None,
) -> TourManager:
    state = state or _MemoryState()
    manager = TourManager(
        TourRegistry(tours),
        state_reader=state.read,
        state_writer=state.write,
        app_version=APP_VERSION,
    )
    manager.set_overlay(overlay or _FakeOverlay())
    return manager


def test_start_next_back_and_finish(qapp) -> None:
    tour = _tour()
    overlay = _FakeOverlay()
    state = _MemoryState()
    manager = _manager((tour,), state, overlay)
    events: list[tuple] = []
    manager.started.connect(lambda value: events.append(("started", value.id)))
    manager.step_changed.connect(
        lambda _tour, step, index, _total: events.append(("step", step.id, index))
    )
    manager.finished.connect(
        lambda tour_id, outcome: events.append(("finished", tour_id, outcome))
    )

    assert manager.start_tour(tour.id) is True
    assert manager.active is True
    assert manager.current_index == 0
    assert manager.current_step.id == "page.history.one"

    assert manager.next() is True
    assert manager.current_index == 1

    assert manager.back() is True
    assert manager.current_index == 0

    assert manager.next() is True
    assert manager.next() is False
    assert manager.active is False
    assert state.data["completed"] == {tour.id: 1}
    assert events[-1] == ("finished", tour.id, "completed")
    assert overlay.presented == [
        "page.history.one",
        "page.history.two",
        "page.history.one",
        "page.history.two",
    ]


def test_skip_and_dismiss_persist_at_the_current_version(qapp) -> None:
    tour = _tour()
    state = _MemoryState()
    manager = _manager((tour,), state)

    assert manager.start_tour(tour.id) is True
    manager.skip()
    assert state.data["dismissed"] == {tour.id: 1}

    assert manager.start_tour(tour.id) is False
    assert manager.start_tour(tour.id, force=True) is True
    manager.dismiss()
    assert state.data["dismissed"] == {tour.id: 1}


def test_version_bump_reopens_the_tour(qapp) -> None:
    state = _MemoryState(
        {"schema": 1, "completed": {"page.history": 1}, "dismissed": {}}
    )
    v1 = _manager((_tour(version=1),), state)
    assert v1.start_tour("page.history") is False

    v2 = _manager((_tour(version=2),), state)
    assert v2.start_tour("page.history") is True


def test_queued_tour_starts_when_the_active_tour_finishes(qapp) -> None:
    first = _tour("page.history", page_index=2)
    second = _tour("page.settings", page_index=4)
    manager = _manager((first, second))

    assert manager.start_tour(first.id) is True
    assert manager.start_tour(second.id) is False
    assert manager.pending == (second.id,)

    manager.finish()
    assert manager.active is True
    assert manager.current_tour.id == second.id
    assert manager.pending == ()


def test_missing_targets_are_skipped(qapp) -> None:
    steps = (_step("one"), _step("two"), _step("three"))
    tour = _tour(steps=steps)
    overlay = _FakeOverlay(unavailable={"one", "two"})
    manager = _manager((tour,), overlay=overlay)

    assert manager.start_tour(tour.id) is True
    assert manager.current_step.id == "three"
    assert overlay.presented == ["one", "two", "three"]


def test_all_missing_targets_complete_silently(qapp) -> None:
    tour = _tour(steps=(_step("one"), _step("two")))
    state = _MemoryState()
    overlay = _FakeOverlay(unavailable={"one", "two"})
    manager = _manager((tour,), state, overlay)
    finished: list[tuple[str, str]] = []
    manager.finished.connect(lambda tour_id, outcome: finished.append((tour_id, outcome)))

    assert manager.start_tour(tour.id) is False
    assert manager.active is False
    assert state.data["completed"] == {tour.id: 1}
    assert finished == [(tour.id, "completed")]


def test_pause_and_resume_keep_the_current_step(qapp) -> None:
    tour = _tour()
    overlay = _FakeOverlay()
    manager = _manager((tour,), overlay=overlay)
    paused: list[str] = []
    resumed: list[bool] = []
    manager.tour_paused.connect(paused.append)
    manager.resumed.connect(lambda: resumed.append(True))

    manager.start_tour(tour.id)
    manager.pause("Overlay open")
    assert manager.paused is True
    assert overlay.hidden == 1
    assert paused == ["Overlay open"]
    assert manager.next() is False

    assert manager.resume() is True
    assert manager.paused is False
    assert resumed == [True]
    assert manager.current_index == 0


def test_target_loss_pauses_the_tour(qapp) -> None:
    manager = _manager((_tour(),))
    messages: list[str] = []
    manager.tour_paused.connect(messages.append)

    manager.start_tour("page.history")
    manager.on_target_lost()

    assert manager.paused is True
    assert messages == ["The highlighted control is no longer available."]


def test_page_change_stops_without_persisting(qapp) -> None:
    tour = _tour(page_index=2)
    state = _MemoryState()
    manager = _manager((tour,), state)
    finished: list[tuple[str, str]] = []
    manager.finished.connect(lambda tour_id, outcome: finished.append((tour_id, outcome)))

    manager.start_tour(tour.id)
    manager.on_page_changed(4)

    assert manager.active is False
    assert state.data == {}
    assert finished == [(tour.id, "stopped")]
    assert manager.start_tour(tour.id) is True


def test_page_tour_lookup_and_drilldown(qapp) -> None:
    metrics = _tour("page.metrics", page_index=3)
    drilldown = _tour("page.metrics_drilldown", page_index=3)
    manager = _manager((metrics, drilldown))

    assert manager.start_page_tour(3, drilldown=True) is True
    assert manager.current_tour.id == "page.metrics_drilldown"


def test_start_requires_an_overlay(qapp) -> None:
    manager = TourManager(TourRegistry((_tour(),)), app_version=APP_VERSION)
    assert manager.start_tour("page.history") is False


def test_shutdown_persists_dismissal(qapp) -> None:
    tour = _tour()
    state = _MemoryState()
    overlay = _FakeOverlay()
    manager = _manager((tour,), state, overlay)

    manager.start_tour(tour.id)
    manager.shutdown()

    assert manager.active is False
    assert state.data["dismissed"] == {tour.id: 1}
    assert overlay.hidden == 1


def test_whats_new_start_and_jump_to(qapp) -> None:
    from src.config.tour.registry import WHATS_NEW_TOUR_ID

    wn = Tour(
        id=WHATS_NEW_TOUR_ID,
        version=1,
        kind="whats_new",
        title="What's New",
        steps=(
            _step("wn.one", since="2.7.0"),
            _step("wn.two", since="2.7.0"),
        ),
    )
    state = _MemoryState(
        {"schema": 1, "completed": {}, "dismissed": {}, "last_seen_app_version": "2.6.0"}
    )
    manager = _manager((wn,), state)

    assert manager.has_unseen_whats_new() is True
    assert manager.start_whats_new() is True
    assert manager.current_step.id == "whats_new.intro"
    assert manager.jump_to("wn.two") is True
    assert manager.current_step.id == "wn.two"
    manager.finish()
    assert state.data["last_seen_app_version"] == APP_VERSION
    assert set(state.data["seen_steps"]) == {"wn.one", "wn.two"}
    assert manager.has_unseen_whats_new() is False


def test_partial_page_tour_defers_hidden_steps_until_visible(qapp) -> None:
    visible_batch = False
    steps = (
        _step("page.history.filters", target=lambda _h: object()),
        _step(
            "page.history.batch",
            target=lambda _h: object() if visible_batch else None,
        ),
    )
    tour = _tour("page.history", page_index=2, steps=steps)
    state = _MemoryState()
    overlay = _FakeOverlay(unavailable={"page.history.batch"})
    manager = _manager((tour,), state, overlay)

    assert manager.start_page_tour(2) is True
    assert manager.current_step.id == "page.history.filters"
    assert manager.next() is False  # page.history.batch unavailable -> finishes
    assert overlay.presented == ["page.history.filters", "page.history.batch"]
    assert state.data["completed"] == {}
    assert state.data["seen_steps"] == {"page.history.filters": "1"}
    assert manager.has_visible_unseen_steps(2, host=object()) is False

    visible_batch = True
    overlay.unavailable.clear()
    overlay.presented.clear()
    assert manager.has_visible_unseen_steps(2, host=object()) is True
    assert manager.start_page_tour(2) is True
    assert overlay.presented == ["page.history.batch"]
    manager.finish()
    assert state.data["completed"] == {"page.history": 1}

    # Explicit skip still suppresses future auto-starts even if partial.
    state2 = _MemoryState()
    overlay2 = _FakeOverlay(unavailable={"page.history.batch"})
    manager2 = _manager((tour,), state2, overlay2)
    manager2.start_page_tour(2)
    manager2.skip()
    assert state2.data["dismissed"] == {"page.history": 1}
    assert manager2.has_visible_unseen_steps(2, host=object()) is False
