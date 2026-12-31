"""
Tests for HistoryView, CsvImportWorker, and CSV export/import fidelity.
"""

import csv
import io
import threading

import chess
import chess.pgn
import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QLabel, QPushButton

from src.backend.storage.game_history import GAME_CSV_COLUMNS, GameHistoryManager
from src.backend.storage.game_query import (
    ANALYSIS_ANALYZED,
    ANALYSIS_PAUSED,
    ANALYSIS_UNANALYZED,
    FAVORITE_ONLY,
    OWNERSHIP_MINE,
    OWNERSHIP_OTHER,
    GameQuery,
)
from src.backend.storage.models import GameAnalysis, GameMetadata, MoveAnalysis
from src.gui.board import MiniBoardWidget
from src.gui.components import ChipLabel, OverlayManager
from src.gui.components.lists.game_list_item_widget import GameListItemWidget
from src.gui.views.history_tags import TagPickerPanel
from src.gui.views.history_view import (
    HistoryView,
)
from src.workers.history import AnnotatedPGNExportWorker, CsvImportWorker
from tests.support.fakes import make_config


def _wait_idle(view: HistoryView, qtbot) -> None:
    qtbot.waitUntil(lambda: not view.is_loading, timeout=5000)


def test_annotated_pgn_export_worker_exports_history_off_thread(tmp_path, qtbot):
    manager = GameHistoryManager(str(tmp_path / "export.db"))
    board = chess.Board()
    move = board.parse_san("e4")
    game = GameAnalysis(
        game_id="exported-game",
        metadata=GameMetadata(white="Alice", black="Bob", headers={}),
        moves=[
            MoveAnalysis(
                move_number=1,
                ply=0,
                san="e4",
                uci=move.uci(),
                fen_before=board.fen(),
                classification="Brilliant",
                eval_after_cp=25,
            )
        ],
        pgn_content='[Event "Export"]\n[White "Alice"]\n[Black "Bob"]\n[Result "*"]\n\n1. e4 *',
    )
    manager.save_game(game, game.pgn_content)
    output = tmp_path / "history.pgn"
    worker = AnnotatedPGNExportWorker(manager, str(output))

    with qtbot.waitSignal(worker.finished, timeout=5000):
        with qtbot.waitSignal(worker.exported, timeout=5000) as result:
            worker.start()

    assert result.args == [1, 0]
    exported = output.read_text(encoding="utf-8")
    parsed = chess.pgn.read_game(io.StringIO(exported))
    assert parsed is not None
    assert parsed.variation(0).nags == {3}
    assert "[%eval +0.25]" in parsed.variation(0).comment


def test_history_export_buttons_preserve_csv_and_export_annotated_pgn(
    tmp_path, qtbot, qapp, monkeypatch
):
    from PyQt6.QtWidgets import QFileDialog

    from src.gui.components.feedback.toast import ToastManager

    manager = GameHistoryManager(str(tmp_path / "history-export.db"))
    board = chess.Board()
    move = board.parse_san("e4")
    game = GameAnalysis(
        game_id="history-export",
        metadata=GameMetadata(white="Alice", black="Bob", headers={}),
        moves=[
            MoveAnalysis(
                move_number=1,
                ply=0,
                san="e4",
                uci=move.uci(),
                fen_before=board.fen(),
                classification="Brilliant",
                eval_after_cp=25,
            )
        ],
        pgn_content=(
            '[Event "Export"]\n[White "Alice"]\n[Black "Bob"]\n[Result "*"]\n\n1. e4 *'
        ),
    )
    manager.save_game(game, game.pgn_content)
    manager.save_games_bulk(
        [
            {
                "id": "unfiltered-game",
                "white": "Bob",
                "black": "Carol",
                "event": "Other",
                "result": "*",
                "pgn": '[Event "Other"]\n[Result "*"]\n\n1. d4 *',
            }
        ]
    )

    view = HistoryView()
    qtbot.addWidget(view)
    view.history_manager = manager
    view.filter_bar.search_input.setText("alice")
    csv_path = tmp_path / "games.csv"
    pgn_path = tmp_path / "history-export.pgn"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda _parent, title, *_args: (
            (str(csv_path), "CSV Files (*.csv)")
            if title == "Export Games"
            else (str(pgn_path.with_suffix("")), "PGN Files (*.pgn)")
        ),
    )
    monkeypatch.setattr(ToastManager, "success", lambda *_args: None)
    monkeypatch.setattr(
        ToastManager, "loading", lambda *_args, **_kwargs: _StubToast()
    )

    from src.workers.history.csv_export_worker import CsvExportWorker

    csv_workers = []
    monkeypatch.setattr(CsvExportWorker, "start", lambda w: csv_workers.append(w))
    view.export_csv_action.trigger()
    assert len(csv_workers) == 1
    csv_workers[0].run()
    csv_workers[0].finished.emit()

    with csv_path.open(encoding="utf-8", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        assert reader.fieldnames == [*GAME_CSV_COLUMNS, "tags"]
        assert [row["id"] for row in reader] == ["history-export"]

    workers = []
    monkeypatch.setattr(AnnotatedPGNExportWorker, "start", lambda worker: workers.append(worker))
    view.export_pgn_action.trigger()
    assert len(workers) == 1
    worker = workers[0]
    assert not view.btn_export.isEnabled()
    assert not view.btn_cancel_export.isHidden()

    worker.run()
    worker.finished.emit()

    assert view.btn_export.isEnabled()
    assert view.btn_cancel_export.isHidden()
    exported = pgn_path.read_text(encoding="utf-8")
    parsed = chess.pgn.read_game(io.StringIO(exported))
    assert parsed is not None
    assert parsed.headers["White"] == "Alice"
    assert parsed.variation(0).nags == {3}
    assert "[%eval +0.25]" in parsed.variation(0).comment
    assert view._current_query().search == "alice"
    assert view.btn_export.text() == "Export"
    assert view.export_pgn_action.text() == "Export Annotated PGN"


def test_annotated_pgn_export_skips_corrupt_games_and_preserves_raw_pgn(tmp_path):
    class _Rows:
        def count_games(self, _query):
            return 2

        def iter_games_for_export(self, _query, _batch_size):
            yield {
                "id": "raw",
                "pgn": '[Event "Raw"]\n[Result "*"]\n\n1. e4 *',
                "moves_json": "[]",
                "move_count": 1,
            }
            yield {
                "id": "corrupt",
                "pgn": "not a PGN",
                "moves_json": "[]",
                "move_count": None,
            }

    output = tmp_path / "filtered.pgn"
    worker = AnnotatedPGNExportWorker(_Rows(), str(output), GameQuery(search="raw"))
    exported = []
    progress = []
    worker.exported.connect(lambda count, skipped: exported.append((count, skipped)))
    worker.progress.connect(lambda done, total: progress.append((done, total)))

    worker.run()

    assert exported == [(1, 1)]
    assert progress[-1] == (2, 2)
    assert output.read_text(encoding="utf-8") == (
        '[Event "Raw"]\n[Result "*"]\n\n1. e4 *\n'
    )
    assert not list(tmp_path.glob("*.tmp"))


def test_annotated_pgn_export_cancellation_removes_temporary_output(
    tmp_path, monkeypatch
):
    class _Rows:
        def count_games(self, _query):
            return 2

        def iter_games_for_export(self, _query, _batch_size):
            for game_id in ("first", "second"):
                yield {
                    "id": game_id,
                    "pgn": '[Event "Raw"]\n[Result "*"]\n\n1. e4 *',
                    "moves_json": "[]",
                    "move_count": 1,
                }

    output = tmp_path / "cancelled.pgn"
    worker = AnnotatedPGNExportWorker(_Rows(), str(output))
    cancelled = []
    worker.cancelled.connect(lambda count, skipped: cancelled.append((count, skipped)))
    monkeypatch.setattr(AnnotatedPGNExportWorker, "_YIELD_EVERY", 1)
    monkeypatch.setattr(
        "src.workers.history.annotated_pgn_export_worker.time.sleep",
        lambda _seconds: worker.request_cancel(),
    )

    worker.run()

    assert cancelled == [(1, 0)]
    assert not output.exists()
    assert not list(tmp_path.glob(".*.tmp"))


class _StubToast:
    def update(self, *_args, **_kwargs):
        pass

    def set_progress(self, _value):
        pass


def test_game_import_worker_execution(tmp_path, qtbot):
    """Test that CsvImportWorker parses CSV in background and bulk saves without error."""
    db_path = str(tmp_path / "test_import.db")
    manager = GameHistoryManager(db_path)

    # Pre-insert one game to test duplicate skipping
    meta_pre = GameMetadata(
        white="Pre", black="Existing", result="1-0", date="2024.01.01", event="Pre", headers={}
    )
    manager.save_game(
        GameAnalysis(game_id="pre_1", metadata=meta_pre, moves=[], pgn_content="pre"), "pre"
    )

    # Create CSV file with 3 rows: 1 duplicate, 2 new
    csv_file = tmp_path / "games_to_import.csv"
    fieldnames = GAME_CSV_COLUMNS
    rows = [
        {
            "id": "pre_1",
            "white": "Pre",
            "black": "Existing",
            "result": "1-0",
            "date": "2024.01.01",
            "event": "Pre",
            "speed_category": "Rapid",
            "pgn": "pre",
            "timestamp": "100.0",
        },
        {
            "id": "new_1",
            "white": "Magnus",
            "black": "Nakamura",
            "result": "1-0",
            "date": "2024.02.01",
            "event": "Speed",
            "speed_category": "Blitz",
            "pgn": "1. e4 e5 1-0",
            "timestamp": "200.0",
        },
        {
            "id": "new_2",
            "white": "Gukesh",
            "black": "Ding",
            "result": "1/2-1/2",
            "date": "2024.03.01",
            "event": "Candidates",
            "speed_category": "Classical",
            "pgn": "1. d4 d5 1/2-1/2",
            "timestamp": "300.0",
        },
    ]

    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow(r)

    worker = CsvImportWorker(manager, str(csv_file))

    with qtbot.waitSignal(worker.imported, timeout=5000) as blocker:
        worker.start()

    imported_cnt, skipped_cnt = blocker.args
    assert imported_cnt == 2
    assert skipped_cnt == 1

    # Verify both games exist in DB with preserved timestamps
    assert manager.game_exists("new_1")
    assert manager.game_exists("new_2")
    g1 = manager.get_game("new_1")
    assert g1["timestamp"] == 200.0
    assert g1["speed_category"] == "Blitz"


def test_csv_import_streams_bounded_chunks(tmp_path):
    class _Manager:
        def __init__(self):
            self.chunks = []

        def save_game_rows_bulk(self, rows):
            self.chunks.append(len(rows))
            return len(rows)

    csv_file = tmp_path / "many_games.csv"
    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=GAME_CSV_COLUMNS)
        writer.writeheader()
        for index in range(450):
            writer.writerow(
                {
                    "id": f"game-{index}",
                    "white": "A",
                    "black": "B",
                    "result": "*",
                    "pgn": "1. e4 e5 *",
                }
            )

    manager = _Manager()
    worker = CsvImportWorker(manager, str(csv_file))
    result = []
    worker.imported.connect(lambda imported, skipped: result.append((imported, skipped)))

    worker.run()

    assert manager.chunks == [200, 200, 50]
    assert result == [(450, 0)]


def test_history_view_applies_configured_default_layout(qapp, qtbot):
    view = HistoryView(make_config({"history_view_mode": "detailed"}))
    qtbot.addWidget(view)

    assert view.game_list.view_mode == "detailed"
    assert view.btn_export.text() == "Export"
    assert view.export_pgn_action.text() == "Export Annotated PGN"

    view.game_list.set_view_mode("compact")
    view.apply_default_view_mode()
    assert view.game_list.view_mode == "detailed"


def test_history_view_load_history_fast_path(tmp_path, qtbot, qapp):
    """Test HistoryView load_history utilizes cached speed_category and termination_mode."""
    db_path = str(tmp_path / "test_load.db")
    manager = GameHistoryManager(db_path)

    row = {
        "id": "cached_meta_game",
        "white": "Player1",
        "black": "Player2",
        "result": "1-0",
        "date": "2024.04.01",
        "event": "Rapid Cup",
        "speed_category": "Rapid",
        "termination": "White won by resignation",
        "termination_mode": "resignation",
        "pgn": "1. e4 e5 1-0",
        "timestamp": 12345.0,
    }
    manager.save_games_bulk([row])

    view = HistoryView()
    qtbot.addWidget(view)
    view.history_manager = manager
    view.load_history()
    _wait_idle(view, qtbot)

    assert len(view.games) == 1
    assert view.games[0].metadata.speed_category == "Rapid"
    assert view.games[0].metadata.termination_mode == "resignation"
    assert view.games[0].metadata.termination_description == "Player1 won by resignation"


def test_custom_start_position_is_not_mislabeled_as_chess960(qtbot):
    meta = GameMetadata(
        white="A",
        black="B",
        result="1-0",
        date="2023.08.25",
        event="Live Chess",
        starting_fen=(
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/2BQKBNR w Kkq - 0 1"
        ),
        headers={},
    )
    game = GameAnalysis(game_id="custom", metadata=meta, moves=[])

    widget = GameListItemWidget(game, usernames=[], view_mode="detailed")
    qtbot.addWidget(widget)
    assert not any(
        label.text() == "Chess960" for label in widget.findChildren(QLabel)
    )

    meta.chess960 = True
    widget = GameListItemWidget(game, usernames=[], view_mode="detailed")
    qtbot.addWidget(widget)
    assert any(label.text() == "Chess960" for label in widget.findChildren(QLabel))


@pytest.mark.parametrize(
    "status,expected_badge,expected_action",
    [
        ("completed", "Analyzed", "reanalyze"),
        ("paused", "Paused", "resume"),
        ("not_started", "Unanalyzed", "analyze"),
    ],
)
def test_game_list_item_action_and_badge(qtbot, status, expected_badge, expected_action):
    """Test GameListItemWidget displays appropriate badge and emits action_requested for all statuses."""
    meta = GameMetadata(
        white="Magnus", black="Hikaru", result="1-0", date="2024.01.01", event="Speed", headers={}
    )
    moves = (
        [
            MoveAnalysis(
                move_number=1,
                ply=1,
                san="e4",
                uci="e2e4",
                fen_before="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            )
        ]
        if status != "not_started"
        else []
    )
    if status == "completed":
        moves[0].eval_after_cp = 30
        summary = {"analysis_status": "completed"}
    elif status == "paused":
        summary = {"analysis_status": "paused"}
    else:
        summary = {}

    game = GameAnalysis(
        game_id="g1", metadata=meta, moves=moves, summary=summary, pgn_content="1. e4"
    )

    for mode in ("detailed", "compact"):
        widget = GameListItemWidget(game, usernames=["Magnus"], view_mode=mode)
        qtbot.addWidget(widget)

        # Verify badge text
        badges = [w.text() for w in widget.findChildren(QLabel) if expected_badge in w.text()]
        assert len(badges) >= 1

        mini_board = widget.findChild(MiniBoardWidget)
        if mode == "detailed":
            # Magnus is White here, so the card board follows the user's side.
            assert mini_board is not None
            assert mini_board.config.orientation == chess.WHITE
        else:
            assert mini_board is None

        # Verify action button tooltip and signal emission
        action_buttons = [
            btn
            for btn in widget.findChildren(QPushButton)
            if expected_action.capitalize() in btn.toolTip()
        ]
        assert len(action_buttons) == 1
        with qtbot.waitSignal(widget.action_requested, timeout=1000) as blocker:
            action_buttons[0].click()
        assert blocker.args == [game, expected_action]


def test_history_view_game_action_propagation(tmp_path, qtbot):
    """Test clicking action button on a card in HistoryView propagates game_action_requested."""
    db_path = str(tmp_path / "test_action_prop.db")
    manager = GameHistoryManager(db_path)
    meta = GameMetadata(
        white="P1", black="P2", result="1-0", date="2024.01.01", event="Test", headers={}
    )
    manager.save_game(
        GameAnalysis(
            game_id="g_paused",
            metadata=meta,
            moves=[
                MoveAnalysis(
                    move_number=1,
                    ply=1,
                    san="e4",
                    uci="e2e4",
                    fen_before="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                    eval_after_cp=20,
                )
            ],
            summary={"analysis_status": "paused"},
            pgn_content="1. e4",
        ),
        "1. e4",
    )

    view = HistoryView()
    qtbot.addWidget(view)
    view.history_manager = manager
    view.load_history()
    _wait_idle(view, qtbot)

    card = view.game_list.list_widget.itemWidget(view.game_list.list_widget.item(0))
    resume_btn = next(btn for btn in card.findChildren(QPushButton) if "Resume" in btn.toolTip())

    with qtbot.waitSignal(view.game_action_requested, timeout=1000) as blocker:
        resume_btn.click()

    emitted_game, action = blocker.args
    assert emitted_game.game_id == "g_paused"
    assert action == "resume"


def test_history_view_analyzing_status_and_action(tmp_path, qtbot):
    """Test that a game currently being analyzed shows 'Analyzing...' badge and emits view_analysis."""
    db_path = str(tmp_path / "test_analyzing.db")
    manager = GameHistoryManager(db_path)
    meta = GameMetadata(
        white="P1", black="P2", result="1-0", date="2024.01.01", event="Test", headers={}
    )
    manager.save_game(
        GameAnalysis(
            game_id="g_analyzing",
            metadata=meta,
            moves=[],
            summary={"analysis_status": "unanalyzed"},
            pgn_content="1. e4",
        ),
        "1. e4",
    )

    view = HistoryView()
    qtbot.addWidget(view)
    view.history_manager = manager
    view.set_analyzing_game_id("g_analyzing")
    view.load_history()
    _wait_idle(view, qtbot)

    card = view.game_list.list_widget.itemWidget(view.game_list.list_widget.item(0))
    badges = [lbl.text() for lbl in card.findChildren(QLabel)]
    assert "Analyzing..." in badges

    view_btn = next(
        btn for btn in card.findChildren(QPushButton) if "View ongoing analysis" in btn.toolTip()
    )
    assert view_btn is not None

    with qtbot.waitSignal(view.game_action_requested, timeout=1000) as blocker:
        view_btn.click()

    emitted_game, action = blocker.args
    assert emitted_game.game_id == "g_analyzing"
    assert action == "view_analysis"


def _seed_games(manager, count: int):
    manager.save_games_bulk(
        [
            {
                "id": f"page_g{i}",
                "white": "PlayerA",
                "black": f"Rival{i}",
                "result": "1-0",
                "date": "2026.10.01",
                "event": "Ranked",
                "time_control": "300+3",
                "speed_category": "Blitz",
                "source": "chesscom",
                "pgn": "1. e4 e5 2. Nf3 Nc6 1-0",
                "timestamp": 1_700_000_000 + i,
            }
            for i in range(count)
        ]
    )


def test_history_view_pages_rows_instead_of_loading_everything(tmp_path, qtbot):
    """The list renders one page, grows on demand, and export still sees the table."""
    manager = GameHistoryManager(str(tmp_path / "paged.db"))
    _seed_games(manager, 60)

    view = HistoryView()
    qtbot.addWidget(view)
    view.history_manager = manager
    view.load_history()
    _wait_idle(view, qtbot)

    assert view.btn_clear.text() == "Delete all games"
    assert view.game_list.total_count == 60
    # A single page is loaded, not the whole archive.
    assert 0 < len(view.game_list.games) <= view._page_size()
    assert view.game_list.title_lbl.text() == "60 games"
    assert view._page_size() == view._COMPACT_PAGE_SIZE

    view.game_list.set_view_mode("detailed")
    assert view._page_size() == view._DETAILED_PAGE_SIZE

    loaded = len(view.game_list.games)
    view._load_more()
    qtbot.waitUntil(
        lambda expected=loaded: len(view.game_list.games) > expected,
        timeout=5000,
    )

    assert len(view.game_list.games) > loaded
    assert len({game.game_id for game in view.game_list.games}) == len(
        view.game_list.games
    )
    # Export is independent of paging and filtering.
    assert len(manager.get_all_games(limit=None)) == 60


def test_history_view_filter_resets_to_the_first_page(tmp_path, qtbot):
    manager = GameHistoryManager(str(tmp_path / "filtered.db"))
    _seed_games(manager, 12)

    view = HistoryView()
    qtbot.addWidget(view)
    view.history_manager = manager
    view.load_history()
    _wait_idle(view, qtbot)

    view.result_filter.set_current_index(3)  # Draws — no seeded game is a draw
    _wait_idle(view, qtbot)

    assert view.game_list.total_count == 0
    assert view.game_list.games == []
    assert (
        view.game_list.content_stack.currentWidget()
        is view.game_list.empty_widget
    )
    assert view.game_list.empty_button.text() == "Clear filters"

    view.game_list.empty_button.click()
    _wait_idle(view, qtbot)

    assert view.game_list.total_count == 12
    assert (
        view.game_list.content_stack.currentWidget()
        is view.game_list.list_widget
    )


def test_history_view_filters_analysis_status_and_ownership(tmp_path, qtbot):
    manager = GameHistoryManager(str(tmp_path / "status.db"))
    manager.save_games_bulk(
        [
            {
                "id": "completed-mine",
                "white": "PlayerA",
                "black": "X",
                "result": "1-0",
                "date": "2026.10.01",
                "summary_json": '{"analysis_status": "completed"}',
                "timestamp": 1_700_000_001,
            },
            {
                "id": "new-mine",
                "white": "PlayerA",
                "black": "Y",
                "result": "1-0",
                "date": "2026.10.02",
                "summary_json": '{"analysis_status": "not_started"}',
                "timestamp": 1_700_000_002,
            },
            {
                "id": "paused-rival",
                "white": "Rival",
                "black": "Z",
                "result": "0-1",
                "date": "2026.10.03",
                "summary_json": '{"analysis_status": "paused"}',
                "timestamp": 1_700_000_003,
            },
            {
                "id": "completed-rival",
                "white": "Neutral",
                "black": "Rival",
                "result": "0-1",
                "date": "2026.10.04",
                "summary_json": '{"analysis_status": "completed"}',
                "timestamp": 1_700_000_004,
            },
        ]
    )

    class _Prefs:
        chesscom_username = "PlayerA"
        lichess_username = ""

        @property
        def history_view_mode(self):
            return "compact"

    view = HistoryView(config_manager=_Prefs())
    qtbot.addWidget(view)
    view.history_manager = manager
    view.load_history()
    _wait_idle(view, qtbot)

    assert view.game_list.total_count == 4

    view.analysis_filter.set_value(ANALYSIS_ANALYZED, emit=True)
    _wait_idle(view, qtbot)
    assert view.game_list.total_count == 2

    view.analysis_filter.set_value(ANALYSIS_UNANALYZED, emit=True)
    _wait_idle(view, qtbot)
    assert view.game_list.total_count == 1
    assert view.game_list.games[0].game_id == "new-mine"

    view.analysis_filter.set_value(ANALYSIS_PAUSED, emit=True)
    _wait_idle(view, qtbot)
    assert view.game_list.total_count == 1

    view.analysis_filter.set_value("", emit=True)
    view.ownership_filter.set_value(OWNERSHIP_MINE, emit=True)
    _wait_idle(view, qtbot)
    assert view.game_list.total_count == 2

    view.ownership_filter.set_value(OWNERSHIP_OTHER, emit=True)
    _wait_idle(view, qtbot)
    assert view.game_list.total_count == 2

    view.ownership_filter.set_value("", emit=True)
    view.analysis_filter.set_value(ANALYSIS_UNANALYZED, emit=True)
    view.ownership_filter.set_value(OWNERSHIP_MINE, emit=True)
    _wait_idle(view, qtbot)
    assert view.game_list.total_count == 1


def test_history_row_click_hydrates_the_full_game(tmp_path, qtbot):
    """List rows are light; opening one must fetch moves and pgn for that id."""
    manager = GameHistoryManager(str(tmp_path / "hydrate.db"))
    start = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    moves = [
        MoveAnalysis(move_number=1, ply=0, san="e4", uci="e2e4", fen_before=start),
        MoveAnalysis(
            move_number=1,
            ply=1,
            san="e5",
            uci="e7e5",
            fen_before="rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1",
        ),
    ]
    manager.save_game(
        GameAnalysis(
            game_id="full",
            metadata=GameMetadata(white="A", black="B", result="1-0"),
            moves=moves,
            summary={"analysis_status": "completed"},
            pgn_content="1. e4 e5 1-0",
        ),
        "1. e4 e5 1-0",
        force_overwrite=True,
    )

    view = HistoryView()
    qtbot.addWidget(view)
    view.history_manager = manager
    view.load_history()
    _wait_idle(view, qtbot)

    row = view.game_list.games[0]
    assert row.moves == [] and not row.pgn_content  # light list projection

    with qtbot.waitSignal(view.game_selected, timeout=1000) as blocker:
        view.on_game_selected(row)

    opened = blocker.args[0]
    assert opened.game_id == "full"
    assert len(opened.moves) == 2
    assert opened.pgn_content


def test_history_view_loads_cursor_pages_without_duplicates(tmp_path, qtbot):
    """Cursor pages append cleanly while keeping the first page visible."""
    manager = GameHistoryManager(str(tmp_path / "prefetch.db"))
    _seed_games(manager, 60)

    view = HistoryView()
    qtbot.addWidget(view)
    view.history_manager = manager
    view.load_history()
    _wait_idle(view, qtbot)

    first_page = view._page_size()
    assert len(view.game_list.games) == first_page
    assert view._next_cursor is not None

    view._load_more()
    qtbot.waitUntil(
        lambda: len(view.game_list.games) == first_page * 2,
        timeout=5000,
    )
    assert len({game.game_id for game in view.game_list.games}) == len(
        view.game_list.games
    )


def test_history_view_refresh_if_needed_skips_when_clean(tmp_path, qtbot, monkeypatch):
    manager = GameHistoryManager(str(tmp_path / "dirty.db"))
    _seed_games(manager, 3)

    view = HistoryView()
    qtbot.addWidget(view)
    view.history_manager = manager
    view.load_history()
    _wait_idle(view, qtbot)
    assert not view.needs_refresh

    reloads = []
    monkeypatch.setattr(view, "load_history", lambda: reloads.append(True))

    view.refresh_if_needed()
    assert reloads == []

    view.mark_dirty()
    assert view.needs_refresh
    view.refresh_if_needed()
    assert reloads == [True]


def test_batch_selection_bar_stays_compact_and_lazy_rows_materialize_on_scroll(
    qtbot,
):
    view = HistoryView()
    qtbot.addWidget(view)
    view.resize(1000, 700)
    view.show()

    games_45 = [
        GameAnalysis(
            game_id=f"lazy-{i}",
            metadata=GameMetadata(white="Alice", black="Bob", result="1-0"),
        )
        for i in range(45)
    ]
    view.game_list.set_games(games_45)

    # Entering bulk selection keeps BatchSelectionBar compact instead of stealing list height.
    view.batch_selection_bar.setVisible(True)
    view.game_list.set_selection_mode(True)
    view.content_widget.layout().activate()
    assert view.batch_selection_bar.height() <= 70
    assert view.game_list.height() > view.batch_selection_bar.height() * 4

    # Large lists materialize visible rows eagerly and create offscreen widgets when scrolled.
    lw = view.game_list.list_widget
    last_idx = lw.count() - 1
    assert last_idx == 44
    assert lw.itemWidget(lw.item(0)) is not None
    assert lw.itemWidget(lw.item(last_idx)) is None
    view.game_list.set_view_mode("detailed")
    assert lw.itemWidget(lw.item(0)) is not None
    view.game_list.scroll_to_game(view.game_list.games[last_idx].game_id)
    assert lw.itemWidget(lw.item(last_idx)) is not None


def test_inline_filter_and_batch_progress_do_not_resize_layout_per_move(qtbot):
    from src.backend.models.analysis_batch import (
        BATCH_RUNNING,
        AnalysisBatch,
        AnalysisBatchItem,
    )

    view = HistoryView()
    qtbot.addWidget(view)
    view.resize(1100, 900)
    view.show()

    games = [
        GameAnalysis(
            game_id=f"batch-{i}",
            metadata=GameMetadata(white="Alice", black=f"Bob{i}", result="1-0"),
        )
        for i in range(12)
    ]
    view.game_list.set_games(games)
    items = [AnalysisBatchItem(f"batch-{i}", i + 1) for i in range(3)]
    batch = AnalysisBatch(state=BATCH_RUNNING, items=items)
    view.on_batch_started(batch)
    view.set_batch_active(
        "batch-0", "Alice vs Bob0", 1, 3, {"batch-1", "batch-2"}, batch=batch
    )
    view.filter_bar.set_panel_open(True)
    view.content_widget.layout().activate()

    assert view.filter_bar.panel.isVisible()
    assert view.filter_bar.panel.parentWidget() is view.filter_bar
    assert view.batch_queue_card.maximumWidth() == 760
    assert view.minimumSizeHint().height() < 900
    assert view.game_list.height() >= 340

    initial_batch_h = view.batch_queue_card.height()
    initial_list_h = view.game_list.height()
    for move in range(1, 15):
        view.update_batch_move_progress(move, 60, 12.0, float(move))
        view.set_batch_timing(float(move), 30.0)
    view.content_widget.layout().activate()

    assert view.batch_queue_card.height() == initial_batch_h
    assert view.game_list.height() == initial_list_h


def test_paging_beyond_three_hundred_rows_keeps_every_game(tmp_path, qtbot):
    manager = GameHistoryManager(str(tmp_path / "large.db"))
    _seed_games(manager, 320)

    view = HistoryView()
    qtbot.addWidget(view)
    view.history_manager = manager
    view.load_history()
    _wait_idle(view, qtbot)
    first_page_ids = [game.game_id for game in view.game_list.games]
    assert len(first_page_ids) == view._page_size()

    while len(view.game_list.games) < 320:
        loaded = len(view.game_list.games)
        view._load_more()
        qtbot.waitUntil(
            lambda expected=loaded: len(view.game_list.games) > expected,
            timeout=5000,
        )

    ids = [game.game_id for game in view.game_list.games]
    assert len(ids) == len(set(ids)) == 320
    assert ids[: len(first_page_ids)] == first_page_ids
    assert view.game_list.list_widget.count() == 320
    assert view.game_list.total_count == 320


def test_load_failure_clears_pending_and_retries_without_sticking(
    tmp_path, qtbot, monkeypatch
):
    manager = GameHistoryManager(str(tmp_path / "retry.db"))
    _seed_games(manager, 40)
    original = manager.fetch_history_page
    state = {"initial_failed": False, "older_failed": False}

    def flaky(*args, **kwargs):
        if not state["initial_failed"]:
            state["initial_failed"] = True
            raise RuntimeError("database busy")
        if kwargs.get("mode") == "after" and not state["older_failed"]:
            state["older_failed"] = True
            raise RuntimeError("disk hiccup")
        return original(*args, **kwargs)

    monkeypatch.setattr(manager, "fetch_history_page", flaky)
    view = HistoryView()
    qtbot.addWidget(view)
    view.history_manager = manager
    view.load_history()
    _wait_idle(view, qtbot)
    assert view.game_list.games == []
    assert view.needs_refresh is True

    view.load_history()
    _wait_idle(view, qtbot)
    assert len(view.game_list.games) == view._page_size()

    view.game_list._request_pending = True
    view._load_more()
    _wait_idle(view, qtbot)
    assert view.game_list._request_pending is False

    loaded = len(view.game_list.games)
    view.game_list.load_more_requested.emit()
    qtbot.waitUntil(
        lambda expected=loaded: len(view.game_list.games) > expected,
        timeout=5000,
    )


def test_deep_refresh_preserves_anchor_and_can_load_newer(tmp_path, qtbot):
    manager = GameHistoryManager(str(tmp_path / "anchor.db"))
    _seed_games(manager, 90)
    view = HistoryView()
    qtbot.addWidget(view)
    view.resize(1000, 700)
    view.show()
    view.history_manager = manager
    view.load_history()
    _wait_idle(view, qtbot)
    while len(view.game_list.games) < 60:
        loaded = len(view.game_list.games)
        view._load_more()
        qtbot.waitUntil(
            lambda expected=loaded: len(view.game_list.games) > expected,
            timeout=5000,
        )

    target = view.game_list.games[45].game_id
    view.game_list.scroll_to_game(target)
    bar = view.game_list.list_widget.verticalScrollBar()
    bar.setValue(bar.value() + 20)
    anchor = view.game_list.top_anchor()
    assert anchor is not None
    assert anchor[0] == target

    view.load_history()
    _wait_idle(view, qtbot)
    restored = view.game_list.top_anchor()
    assert restored is not None
    assert restored[0] == target
    assert abs(restored[1] - anchor[1]) <= 2
    assert target in [game.game_id for game in view.game_list.games]
    assert view._has_newer is True

    before = [game.game_id for game in view.game_list.games]
    bar.setValue(0)
    qtbot.waitUntil(
        lambda: view.game_list.games[0].game_id != before[0],
        timeout=5000,
    )
    ids = [game.game_id for game in view.game_list.games]
    assert len(ids) == len(set(ids))
    assert target in ids


def test_page_loads_run_off_the_gui_thread(tmp_path, qtbot, monkeypatch):
    manager = GameHistoryManager(str(tmp_path / "async.db"))
    _seed_games(manager, 3)
    gate = threading.Event()
    original = manager.fetch_history_page

    def blocked(*args, **kwargs):
        gate.wait(timeout=3)
        return original(*args, **kwargs)

    monkeypatch.setattr(manager, "fetch_history_page", blocked)
    view = HistoryView()
    qtbot.addWidget(view)
    view.history_manager = manager
    try:
        view.load_history()
        assert view.is_loading is True
        assert view.game_list.games == []
    finally:
        gate.set()
    _wait_idle(view, qtbot)
    assert len(view.game_list.games) == 3


def test_rapid_filter_change_discards_stale_response(tmp_path, qtbot):
    manager = GameHistoryManager(str(tmp_path / "stale.db"))
    rows = []
    for index in range(12):
        rows.append(
            {
                "id": f"stale-{index}",
                "white": "PlayerA",
                "black": f"Rival{index}",
                "result": "1/2-1/2" if index % 2 == 0 else "1-0",
                "date": "2026.10.01",
                "pgn": "1. e4 e5 1/2-1/2",
                "timestamp": 1_700_000_000 + index,
            }
        )
    manager.save_games_bulk(rows)
    view = HistoryView()
    qtbot.addWidget(view)
    view.history_manager = manager

    view.load_history()
    view.result_filter.set_current_index(3)
    _wait_idle(view, qtbot)

    assert view.game_list.total_count == 6
    assert len(view.game_list.games) == 6
    assert all(game.metadata.result == "1/2-1/2" for game in view.game_list.games)


def test_offscreen_row_widgets_are_recycled_without_dropping_rows(qtbot):
    view = HistoryView()
    qtbot.addWidget(view)
    view.resize(1000, 700)
    view.show()
    games = [
        GameAnalysis(
            game_id=f"recycle-{index}",
            metadata=GameMetadata(
                white="Alice",
                black="Bob",
                result="1-0",
                date="2026.10.01",
            ),
        )
        for index in range(60)
    ]
    view.game_list.set_games(games)
    lw = view.game_list.list_widget
    assert lw.count() == 60
    assert lw.itemWidget(lw.item(0)) is not None
    assert lw.itemWidget(lw.item(59)) is None

    view.game_list.scroll_to_game(games[-1].game_id)
    assert lw.itemWidget(lw.item(0)) is None
    assert lw.itemWidget(lw.item(59)) is not None
    assert lw.count() == 60


@pytest.mark.parametrize("mode", ["compact", "detailed"])
def test_game_list_item_favorite_button_toggles(qtbot, mode):
    game = GameAnalysis(
        game_id="favorite-card",
        metadata=GameMetadata(white="Alice", black="Bob", result="1-0"),
    )
    widget = GameListItemWidget(game, view_mode=mode)
    qtbot.addWidget(widget)
    emitted = []
    widget.favorite_toggled.connect(lambda gid, value: emitted.append((gid, value)))

    assert widget._favorite_button is not None
    assert widget._favorite_button.toolTip() == "Add to favorites"

    widget._favorite_button.click()

    assert emitted == [("favorite-card", True)]
    assert widget._favorite_button.toolTip() == "Remove from favorites"
    widget.set_favorite(False)
    assert widget._favorite_button.toolTip() == "Add to favorites"


def test_tag_picker_comma_creation_and_inline_delete(qtbot):
    panel = TagPickerPanel(
        [
            {"name": "winner", "usage_count": 2},
            {"name": "unused", "usage_count": 0},
        ],
        [],
    )
    qtbot.addWidget(panel)
    changes = []
    deleted = []
    created = []
    limits = []
    panel.tags_changed.connect(changes.append)
    panel.delete_requested.connect(deleted.append)
    panel.tag_create_requested.connect(created.append)
    panel.limit_reached.connect(limits.append)

    def _panel_chip(tag: str) -> ChipLabel:
        return next(
            chip
            for chip in panel.findChildren(ChipLabel)
            if f"#{tag}" in chip.text()
        )

    def _click_body(chip: ChipLabel) -> None:
        qtbot.mouseClick(
            chip,
            Qt.MouseButton.LeftButton,
            pos=QPoint(6, chip.height() // 2),
        )

    def _click_close(chip: ChipLabel) -> None:
        qtbot.mouseClick(
            chip,
            Qt.MouseButton.LeftButton,
            pos=QPoint(chip.width() - 4, chip.height() // 2),
        )

    panel.input.setText("alpha, beta,")
    assert panel.input.text() == ""
    assert changes[-1] == ("alpha", "beta")
    panel.input.setText("gamma")
    panel.flush_pending()
    assert panel.selected_tags() == ("alpha", "beta", "gamma")
    assert panel.limit_label is not None
    assert not panel.limit_label.isHidden()

    panel.input.setText("delta, epsilon,")
    assert panel.selected_tags() == ("alpha", "beta", "gamma")
    assert created == ["delta", "epsilon"]
    assert not panel.status_label.isHidden()
    assert "delta" in panel.status_label.text()
    assert "epsilon" in panel.status_label.text()
    assert limits == ["delta"]

    limits.clear()
    _click_body(_panel_chip("delta"))
    assert panel.selected_tags() == ("alpha", "beta", "gamma")
    assert limits == ["delta"]
    assert "delta" in panel.status_label.text()
    assert "3" in panel.status_label.text()

    _click_close(_panel_chip("winner"))
    assert deleted == []
    delete_btn = next(
        button
        for button in panel.findChildren(QPushButton)
        if button.text() == "Delete"
    )
    delete_btn.click()
    assert deleted == ["winner"]

    _click_close(_panel_chip("unused"))
    assert deleted == ["winner", "unused"]


def test_history_card_tag_chip_filters_and_opens_minimal_overlay(tmp_path, qtbot):
    manager = GameHistoryManager(str(tmp_path / "tag-card.db"))
    _seed_games(manager, 4)
    first_id = manager.fetch_history_page(GameQuery(limit=10)).rows[0]["id"]
    manager.set_game_tags(first_id, ["winner", "champion"])
    view = HistoryView()
    qtbot.addWidget(view)
    view.resize(1000, 700)
    view.show()
    view.history_manager = manager
    view.load_history()
    _wait_idle(view, qtbot)

    assert set(view.game_list.games[0].tags) == {"winner", "champion"}
    card = view.game_list.list_widget.itemWidget(
        view.game_list.list_widget.item(0)
    )
    assert card is not None
    assert card._tag_button.toolTip() == "Edit tags"
    chips = [
        chip
        for chip in card.findChildren(ChipLabel)
        if chip.text() in {"champion", "winner"}
    ]
    assert [chip.text() for chip in chips] == ["champion", "winner"]
    visible_tag = chips[0].text().lstrip("#")
    selected_games = []
    view.game_selected.connect(selected_games.append)

    qtbot.mouseClick(chips[0], Qt.MouseButton.LeftButton)
    qtbot.waitUntil(
        lambda: view.filter_bar.tag_names() == (visible_tag,), timeout=2000
    )
    _wait_idle(view, qtbot)
    assert selected_games == []
    assert view.game_list.total_count == 1
    assert [game.game_id for game in view.game_list.games] == [first_id]

    card = view.game_list.list_widget.itemWidget(
        view.game_list.list_widget.item(0)
    )
    card._tag_button.click()
    overlay = OverlayManager.for_window(view)
    qtbot.waitUntil(lambda: overlay.top_card is not None, timeout=2000)
    overlay_card = overlay.top_card
    assert overlay_card is not None
    assert overlay_card.footer.isHidden()
    assert isinstance(overlay_card.content, TagPickerPanel)
    overlay.close_top()


def test_history_tags_autosave_and_delete_updates_rows_and_filter(
    tmp_path, qtbot
):
    manager = GameHistoryManager(str(tmp_path / "tag-edit.db"))
    _seed_games(manager, 4)
    game_id = manager.fetch_history_page(GameQuery(limit=10)).rows[0]["id"]
    view = HistoryView()
    qtbot.addWidget(view)
    view.history_manager = manager
    view.load_history()
    _wait_idle(view, qtbot)

    panel = TagPickerPanel(view._tag_entries(), [])
    view._save_game_tags(game_id, panel, ("winner", "champion"))
    assert set(manager.get_game(game_id)["tags"]) == {"winner", "champion"}
    assert set(view.game_list.games[0].tags) == {"winner", "champion"}

    view.filter_bar.set_tag_filter(("winner",), "all", emit=True)
    _wait_idle(view, qtbot)
    assert view.game_list.total_count == 1

    panel.set_state(view._tag_entries(), view.filter_bar.tag_names())
    view._delete_tag("winner", panel)
    _wait_idle(view, qtbot)

    assert manager.get_game(game_id)["tags"] == ("champion",)
    assert view.filter_bar.tag_names() == ()
    assert view.game_list.total_count == 4
    current = next(game for game in view.game_list.games if game.game_id == game_id)
    assert current.tags == ("champion",)
    assert panel.selected_tags() == ()


def test_history_card_favorite_toggle_and_filter(tmp_path, qtbot):
    manager = GameHistoryManager(str(tmp_path / "favorites.db"))
    _seed_games(manager, 4)
    view = HistoryView()
    qtbot.addWidget(view)
    view.history_manager = manager
    view.load_history()
    _wait_idle(view, qtbot)

    favorite_id = view.game_list.games[0].game_id
    card = view.game_list.list_widget.itemWidget(
        view.game_list.list_widget.item(0)
    )
    assert card is not None
    assert card._favorite_button.toolTip() == "Add to favorites"

    with qtbot.waitSignal(view.game_list.favorite_toggled, timeout=1000) as blocker:
        card._favorite_button.click()
    assert blocker.args == [favorite_id, True]
    assert manager.get_game(favorite_id)["is_favorite"] == 1
    assert card._favorite_button.toolTip() == "Remove from favorites"

    view.favorite_filter.set_value(FAVORITE_ONLY, emit=True)
    _wait_idle(view, qtbot)
    assert view.game_list.total_count == 1
    assert [game.game_id for game in view.game_list.games] == [favorite_id]

    filtered_card = view.game_list.list_widget.itemWidget(
        view.game_list.list_widget.item(0)
    )
    assert filtered_card._favorite_button.toolTip() == "Remove from favorites"
    with qtbot.waitSignal(view.game_list.favorite_toggled, timeout=1000):
        filtered_card._favorite_button.click()
    assert manager.get_game(favorite_id)["is_favorite"] == 0
    assert view.game_list.total_count == 0
    assert view.game_list.games == []


def test_loading_next_page_keeps_scroll_position_while_reading(tmp_path, qtbot):
    manager = GameHistoryManager(str(tmp_path / "scroll-preserve.db"))
    _seed_games(manager, 90)
    view = HistoryView()
    qtbot.addWidget(view)
    view.resize(1000, 700)
    view.show()
    view.history_manager = manager
    view.load_history()
    _wait_idle(view, qtbot)
    lw = view.game_list.list_widget
    bar = lw.verticalScrollBar()
    assert view._page_size() == 30
    assert lw.count() == 30
    assert bar.maximum() > 0

    bar.setValue(bar.maximum())
    value = bar.value()
    loaded = len(view.game_list.games)
    qtbot.waitUntil(
        lambda expected=loaded: len(view.game_list.games) > expected,
        timeout=5000,
    )
    assert lw.count() == 60
    assert bar.value() == value
    assert view.game_list.top_anchor() is not None
