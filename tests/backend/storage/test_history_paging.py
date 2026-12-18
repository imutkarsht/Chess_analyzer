# SPDX-License-Identifier: GPL-3.0-only
"""Keyset pagination, anchor windows, and mutation safety for History."""

import pytest

from src.backend.storage.game_history import GameHistoryManager
from src.backend.storage.game_query import GameQuery


def _row(index: int, **overrides) -> dict:
    row = {
        "id": f"g{index}",
        "white": "PlayerA",
        "black": f"Rival{index}",
        "result": "1-0",
        "date": "2026.10.01",
        "event": "Ranked",
        "time_control": "300+3",
        "speed_category": "Blitz",
        "eco": "C60",
        "opening": "Ruy Lopez",
        "source": "chesscom",
        "pgn": "1. e4 e5 1-0",
        "timestamp": 1_700_000_000 + (index // 3),
        "move_count": index % 7,
        "summary_json": '{"analysis_status": "not_started"}',
    }
    row.update(overrides)
    return row


@pytest.fixture()
def manager(tmp_path):
    return GameHistoryManager(str(tmp_path / "paging.db"))


@pytest.mark.parametrize(
    "sort_option",
    ["newest", "oldest", "most_moves", "fewest_moves"],
)
def test_keyset_pages_walk_the_complete_ordered_set(manager, sort_option):
    manager.save_games_bulk([_row(i) for i in range(95)])
    query = GameQuery(sort=sort_option, limit=13)
    expected = [
        row["id"]
        for row in manager.fetch_games_page(
            GameQuery(sort=sort_option, limit=500)
        )
    ]

    collected: list[str] = []
    cursor = None
    first = manager.fetch_history_page(query, include_total=True)
    assert first.total == 95
    while True:
        page = (
            first
            if cursor is None
            else manager.fetch_history_page(query, cursor=cursor, mode="after")
        )
        collected.extend(row["id"] for row in page.rows)
        if not page.has_older:
            break
        cursor = page.next_cursor
        assert cursor is not None

    assert collected == expected
    assert len(collected) == len(set(collected)) == 95


def test_new_rows_above_the_cursor_do_not_duplicate_or_skip_pages(manager):
    manager.save_games_bulk([_row(i) for i in range(40)])
    query = GameQuery(limit=10)
    expected = [row["id"] for row in manager.fetch_games_page(GameQuery(limit=500))]
    first = manager.fetch_history_page(query, include_total=True)
    first_ids = [row["id"] for row in first.rows]

    # A concurrent writer inserts newer games at the top of the ordering.
    manager.save_games_bulk(
        [_row(100 + i, timestamp=2_000_000_000 + i) for i in range(5)]
    )

    collected = first_ids
    cursor = first.next_cursor
    while cursor is not None:
        page = manager.fetch_history_page(query, cursor=cursor, mode="after")
        collected.extend(row["id"] for row in page.rows)
        if not page.has_older:
            break
        cursor = page.next_cursor

    assert collected == expected
    assert len(collected) == len(set(collected))
    refreshed = manager.fetch_history_page(query)
    assert [row["id"] for row in refreshed.rows[:5]] == [
        f"g{100 + i}" for i in range(4, -1, -1)
    ]


def test_deleting_an_unseen_row_between_pages_is_safe(manager):
    manager.save_games_bulk([_row(i) for i in range(30)])
    query = GameQuery(limit=10)
    expected = [
        row["id"]
        for row in manager.fetch_games_page(GameQuery(limit=500))
        if row["id"] != "g15"
    ]
    first = manager.fetch_history_page(query)
    manager.delete_game("g15")

    collected = [row["id"] for row in first.rows]
    cursor = first.next_cursor
    while cursor is not None:
        page = manager.fetch_history_page(query, cursor=cursor, mode="after")
        collected.extend(row["id"] for row in page.rows)
        if not page.has_older:
            break
        cursor = page.next_cursor

    assert collected == expected


def test_around_anchor_builds_a_bidirectional_window(manager):
    rows = [_row(i, summary_json='{"analysis_status": "not_started"}') for i in range(100)]
    rows[45]["summary_json"] = '{"analysis_status": "completed"}'
    manager.save_games_bulk(rows)
    query = GameQuery(limit=10)
    expected = [row["id"] for row in manager.fetch_games_page(GameQuery(limit=500))]

    # g45 is newest index 54 (g99..g0).
    page = manager.fetch_history_page(
        query,
        mode="around",
        anchor_id="g45",
        include_total=True,
        include_aux_total=True,
    )

    ids = [row["id"] for row in page.rows]
    assert page.anchor_found is True
    assert "g45" in ids
    assert ids == expected[44:65]
    assert page.total == 100
    assert page.aux_total == 99
    assert page.has_newer is True
    assert page.has_older is True

    newer = manager.fetch_history_page(
        query, cursor=page.first_cursor, mode="before"
    )
    older = manager.fetch_history_page(
        query, cursor=page.next_cursor, mode="after"
    )
    assert [row["id"] for row in newer.rows] == expected[34:44]
    assert [row["id"] for row in older.rows] == expected[65:75]
    assert newer.has_newer is True
    assert older.has_older is True


def test_around_missing_anchor_falls_back_to_first_page(manager):
    manager.save_games_bulk([_row(i) for i in range(12)])
    expected = [
        row["id"] for row in manager.fetch_games_page(GameQuery(limit=5))
    ]
    page = manager.fetch_history_page(
        GameQuery(limit=5),
        mode="around",
        anchor_id="missing",
        include_total=True,
    )

    assert page.anchor_found is False
    assert [row["id"] for row in page.rows] == expected
    assert page.has_newer is False
    assert page.has_older is True


def test_favorite_filter_and_toggle_round_trip(manager):
    manager.save_games_bulk([_row(i) for i in range(6)])
    assert manager.set_favorite("g4", True) is True
    assert manager.set_favorite("g2", True) is True
    assert manager.set_favorite("missing", True) is False

    page = manager.fetch_history_page(
        GameQuery(favorite_only=True, limit=10),
        include_total=True,
    )
    assert page.total == 2
    assert [row["id"] for row in page.rows] == ["g4", "g2"]
    assert all(row["is_favorite"] == 1 for row in page.rows)
    assert manager.row_to_game_analysis(page.rows[0]).is_favorite is True

    # Re-saving a game must not clear a favorite set through the card.
    api_game = manager.row_to_game_analysis(page.rows[0])
    manager.save_game(api_game, api_game.pgn_content or "1. e4 e5 1-0", force_overwrite=True)
    assert manager.fetch_game_row("g4")["is_favorite"] == 1

    assert manager.set_favorite("g4", False) is True
    remaining = manager.fetch_history_page(
        GameQuery(favorite_only=True, limit=10), include_total=True
    )
    assert remaining.total == 1
    assert [row["id"] for row in remaining.rows] == ["g2"]


def test_favorite_filter_pages_with_cursors(manager):
    manager.save_games_bulk(
        [_row(i, is_favorite=1 if i % 2 == 0 else 0) for i in range(30)]
    )
    query = GameQuery(favorite_only=True, limit=5)
    expected = [
        row["id"]
        for row in manager.fetch_games_page(
            GameQuery(favorite_only=True, limit=100)
        )
    ]
    collected = []
    page = manager.fetch_history_page(query, include_total=True)
    assert page.total == 15
    while True:
        collected.extend(row["id"] for row in page.rows)
        if not page.has_older:
            break
        page = manager.fetch_history_page(
            query, cursor=page.next_cursor, mode="after"
        )
    assert collected == expected
    assert len(collected) == 15


def test_v10_database_migrates_favorite_column(tmp_path):
    import sqlite3

    db_path = str(tmp_path / "v10.db")
    manager = GameHistoryManager(db_path)
    manager.save_games_bulk([_row(1)])
    with sqlite3.connect(db_path) as conn:
        conn.execute("DROP INDEX IF EXISTS idx_games_favorite_timestamp")
        conn.execute("ALTER TABLE games DROP COLUMN is_favorite")
        conn.execute("PRAGMA user_version = 10")
        conn.commit()

    migrated = GameHistoryManager(db_path)
    row = migrated.get_game("g1")
    assert row is not None
    assert row["is_favorite"] == 0
    assert migrated.set_favorite("g1", True) is True
    assert migrated.get_game("g1")["is_favorite"] == 1


def test_null_timestamps_still_paginate_in_every_sort(manager):
    rows = [
        _row(i, timestamp=None if i % 3 == 0 else 100 + i // 2)
        for i in range(25)
    ]
    manager.save_games_bulk(rows)
    for sort_option in ("newest", "oldest", "most_moves", "fewest_moves"):
        query = GameQuery(sort=sort_option, limit=6)
        expected = [
            row["id"]
            for row in manager.fetch_games_page(
                GameQuery(sort=sort_option, limit=100)
            )
        ]
        collected = []
        page = manager.fetch_history_page(query)
        while True:
            collected.extend(row["id"] for row in page.rows)
            if not page.has_older:
                break
            page = manager.fetch_history_page(
                query, cursor=page.next_cursor, mode="after"
            )
        assert collected == expected
