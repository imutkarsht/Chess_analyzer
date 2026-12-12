# SPDX-License-Identifier: GPL-3.0-only
"""Build Polyglot opening books from PGN games."""

from __future__ import annotations

import os
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path

import chess
import chess.pgn
import chess.polyglot


@dataclass(frozen=True)
class BookBuildOptions:
    """User-selected filters and weighting for a generated book."""

    side: str = "both"
    max_ply: int = 40
    min_games: int = 1
    weight_mode: str = "frequency"


@dataclass(frozen=True)
class BookBuildResult:
    games: int
    records: int
    output_path: str


_ENTRY = struct.Struct(">QHHI")


def encode_polyglot_move(board: chess.Board, move: chess.Move) -> int:
    """Encode a move using standard Polyglot move bits."""
    from_square = move.from_square
    to_square = move.to_square
    if board.is_castling(move):
        rank = chess.square_rank(from_square)
        if chess.square_file(to_square) == 6:
            to_square = chess.square(7, rank)
        elif chess.square_file(to_square) == 2:
            to_square = chess.square(0, rank)

    promotion = (move.promotion - 1) if move.promotion else 0
    return (
        chess.square_file(to_square)
        | (chess.square_rank(to_square) << 3)
        | (chess.square_file(from_square) << 6)
        | (chess.square_rank(from_square) << 9)
        | (promotion << 12)
    )


def build_book_process_entry(
    pgn_path: str,
    output_path: str,
    options: BookBuildOptions,
    progress_queue,
    cancel_event,
) -> None:
    """Child-process entry point for the GUI build worker."""
    def report(current: int, total: int, games: int) -> None:
        try:
            progress_queue.put_nowait(
                ("progress", current, total, games)
            )
        except Exception:
            pass

    try:
        result = build_book_from_pgn(
            pgn_path,
            output_path,
            options,
            progress=report,
            cancelled=cancel_event.is_set,
        )
        progress_queue.put(("done", result), timeout=2.0)
    except RuntimeError:
        try:
            progress_queue.put(("cancelled",), timeout=2.0)
        except Exception:
            pass
    except Exception as exc:
        try:
            progress_queue.put(("error", str(exc)), timeout=2.0)
        except Exception:
            pass


def _result_points(result: str, turn: chess.Color) -> int:
    if result == "1-0":
        return 2 if turn == chess.WHITE else 0
    if result == "0-1":
        return 2 if turn == chess.BLACK else 0
    if result == "1/2-1/2":
        return 1
    return 0


def build_book_from_pgn(
    pgn_path: str,
    output_path: str,
    options: BookBuildOptions,
    *,
    progress=None,
    cancelled=None,
) -> BookBuildResult:
    """Compile a PGN file into a sorted, validated Polyglot book."""
    source = Path(pgn_path)
    total_bytes = max(1, source.stat().st_size)
    counts: dict[tuple[int, int], int] = {}
    weights: dict[tuple[int, int], int] = {}
    games = 0
    skipped_chess960 = 0

    with source.open(encoding="utf-8", errors="replace") as handle:
        while True:
            if cancelled is not None and cancelled():
                raise RuntimeError("cancelled")
            game = chess.pgn.read_game(handle)
            if game is None:
                break
            games += 1
            if progress is not None:
                progress(min(total_bytes, handle.tell()), total_bytes, games)
            board = game.board()
            if board.chess960:
                skipped_chess960 += 1
                continue
            result = game.headers.get("Result", "*")
            for move in game.mainline_moves():
                if board.ply() >= options.max_ply:
                    break
                if not board.is_legal(move):
                    break
                color = board.turn
                include = (
                    options.side == "both"
                    or (options.side == "white" and color == chess.WHITE)
                    or (options.side == "black" and color == chess.BLACK)
                )
                if include:
                    key = chess.polyglot.zobrist_hash(board)
                    raw_move = encode_polyglot_move(board, move)
                    bucket = (key, raw_move)
                    counts[bucket] = counts.get(bucket, 0) + 1
                    if options.weight_mode == "score":
                        weights[bucket] = weights.get(bucket, 0) + max(
                            1, _result_points(result, color)
                        )
                    else:
                        weights[bucket] = counts[bucket]
                board.push(move)

    records = []
    for index, ((key, raw_move), count) in enumerate(counts.items()):
        if index and index % 10000 == 0 and cancelled is not None and cancelled():
            raise RuntimeError("cancelled")
        if count >= options.min_games:
            records.append(
                (
                    key,
                    raw_move,
                    min(65535, max(1, weights[(key, raw_move)])),
                    0,
                )
            )
    if cancelled is not None and cancelled():
        raise RuntimeError("cancelled")
    records.sort(key=lambda entry: (entry[0], entry[1]))

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f"{output.stem}-", suffix=".tmp", dir=output.parent
    )
    try:
        with os.fdopen(fd, "wb") as temp:
            for index, record in enumerate(records):
                if (
                    index
                    and index % 10000 == 0
                    and cancelled is not None
                    and cancelled()
                ):
                    raise RuntimeError("cancelled")
                temp.write(_ENTRY.pack(*record))
        with chess.polyglot.open_reader(temp_name) as reader:
            if len(reader) != len(records):
                raise ValueError("generated book failed validation")
        os.replace(temp_name, output)
    except Exception:
        try:
            Path(temp_name).unlink(missing_ok=True)
        except OSError:
            pass
        raise

    return BookBuildResult(
        games=games - skipped_chess960,
        records=len(records),
        output_path=str(output),
    )
