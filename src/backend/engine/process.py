# SPDX-License-Identifier: GPL-3.0-only
"""Shared subprocess launch options for Stockfish/engine processes."""

from __future__ import annotations

import subprocess
import sys

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def hidden_console_kwargs() -> dict[str, int]:
    """Popen/subprocess kwargs that suppress the console window on Windows."""
    if sys.platform == "win32":
        return {"creationflags": _CREATE_NO_WINDOW}
    return {}


def force_stop_engine_process(engine: object | None) -> None:
    """Terminate an underlying UCI engine subprocess without killing Python threads.

    Used only when a cooperative ``engine.quit()`` stalls or times out so the
    worker thread can unblock and run its ``finally`` cleanup cleanly.
    """
    if engine is None:
        return
    transport = getattr(engine, "transport", None)
    if transport is not None:
        kill_transport = getattr(transport, "kill", None)
        if callable(kill_transport):
            try:
                kill_transport()
            except Exception:
                pass
        close_transport = getattr(transport, "close", None)
        if callable(close_transport):
            try:
                close_transport()
            except Exception:
                pass
    process = getattr(engine, "process", None)
    if process is not None:
        kill_process = getattr(process, "kill", None)
        if callable(kill_process):
            try:
                kill_process()
            except Exception:
                pass


__all__ = ["force_stop_engine_process", "hidden_console_kwargs"]
