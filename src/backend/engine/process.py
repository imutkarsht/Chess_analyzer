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


__all__ = ["hidden_console_kwargs"]
