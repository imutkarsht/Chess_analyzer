"""
Platform-aware in-app updater for Chess Analyzer Pro.

Flow per platform
-----------------
Windows  → Download Setup.exe to %TEMP%
           → Launch with /VERYSILENT /NORESTART /CLOSEAPPLICATIONS
           → Inno Setup closes & replaces the app, then relaunches it
           → We call QApplication.quit()

macOS    → Download .dmg to ~/Downloads  (no silent mount — Gatekeeper)
           → Strip quarantine xattr so the first open isn't blocked
           → Open the DMG in Finder so the user drags to Applications
           → We call QApplication.quit()

Linux    → Download .AppImage to /tmp
           → Write a tiny shell script that waits for our PID to exit,
             moves the new AppImage into the old one's place, and relaunches
           → Launch that script detached
           → We call QApplication.quit()
"""

import os
import shlex
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from src.utils.logger import logger

# ---------------------------------------------------------------------------
# Platform constant
# ---------------------------------------------------------------------------
PLATFORM: str = sys.platform   # "win32" | "darwin" | "linux" | …


# ---------------------------------------------------------------------------
# Destination path helpers
# ---------------------------------------------------------------------------
def _filename_from_url(url: str) -> str:
    """Extract the bare filename from a download URL."""
    return os.path.basename(urlparse(url).path) or "ChessAnalyzerPro-update"


def get_download_destination(url: str) -> str:
    """Return the full local path where the installer should be saved."""
    filename = _filename_from_url(url)
    if PLATFORM == "darwin":
        # Place in ~/Downloads — visible to the user, survives temp cleanup
        dl = Path.home() / "Downloads"
        dl.mkdir(parents=True, exist_ok=True)
        return str(dl / filename)
    else:
        return os.path.join(tempfile.gettempdir(), filename)


# ---------------------------------------------------------------------------
# Install / relaunch
# ---------------------------------------------------------------------------
def install_and_quit(local_path: str, quit_app_fn) -> None:
    """
    Execute the platform-specific install action, then call quit_app_fn().

    Parameters
    ----------
    local_path   : path to the downloaded installer file
    quit_app_fn  : callable that gracefully exits the Qt application
                   (e.g. ``QApplication.instance().quit``)
    """
    try:
        if PLATFORM == "win32":
            _install_windows(local_path)
        elif PLATFORM == "darwin":
            _install_macos(local_path)
        else:
            _install_linux(local_path)
    except Exception as exc:
        logger.error(f"Install step failed: {exc}")
        raise
    finally:
        quit_app_fn()


# ── Windows ─────────────────────────────────────────────────────────────────

def _install_windows(exe_path: str) -> None:
    """
    Launch the Inno Setup installer with silent flags.

    /VERYSILENT        – no wizard UI
    /NORESTART         – suppress the "please restart" prompt
    /CLOSEAPPLICATIONS – installer closes any running instance for us
    /RESTARTAPPLICATIONS – installer relaunches the app after install
    """
    logger.info(f"Windows: launching installer silently: {exe_path}")
    # DETACHED_PROCESS and CREATE_NEW_PROCESS_GROUP are Windows-only subprocess flags.
    _DETACHED   = getattr(subprocess, "DETACHED_PROCESS",        0x00000008)
    _NEW_PG     = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    subprocess.Popen(
        [
            exe_path,
            "/VERYSILENT",
            "/NORESTART",
            "/CLOSEAPPLICATIONS",
            "/RESTARTAPPLICATIONS",
        ],
        # Detach so the installer outlives our process
        creationflags=_DETACHED | _NEW_PG,
        close_fds=True,
    )


# ── macOS ────────────────────────────────────────────────────────────────────

def _install_macos(dmg_path: str) -> None:
    """
    Remove quarantine from the downloaded DMG, then open it.

    Opening a .dmg mounts the disk image and shows the Finder window
    with the drag-to-Applications shortcut — exactly the normal install UX.
    The user drags, ejects, and reopens the app themselves.
    """
    logger.info(f"macOS: stripping quarantine and opening DMG: {dmg_path}")

    # Remove the com.apple.quarantine xattr so Gatekeeper won't block the open
    try:
        subprocess.run(
            ["xattr", "-rd", "com.apple.quarantine", dmg_path],
            check=False,
            capture_output=True,
        )
    except FileNotFoundError:
        pass  # xattr not available — rare, but non-fatal

    # open(1) mounts the DMG and brings up the Finder window
    subprocess.Popen(["open", dmg_path])


# ── Linux ────────────────────────────────────────────────────────────────────

def _install_linux(new_appimage_path: str) -> None:
    """
    Hot-swap the running AppImage with the new one via a detached shell script.

    When running as an AppImage, the $APPIMAGE environment variable is set by
    the AppImage runtime and points to the original .AppImage file on disk.
    We use that as the replacement target.

    If the app is NOT running from an AppImage (e.g. running from source during
    development), we fall back to sys.executable — which replaces the Python
    binary itself, so we skip the relaunch step in that case.
    """
    current = os.environ.get("APPIMAGE")
    running_as_appimage = bool(current)
    if not running_as_appimage:
        current = sys.executable

    logger.info(
        f"Linux: swapping AppImage "
        f"{'(AppImage runtime)' if running_as_appimage else '(bare executable — dev mode)'}"
        f"\n  old: {current}\n  new: {new_appimage_path}"
    )

    # Ensure the new file is executable before we swap
    new_mode = os.stat(new_appimage_path).st_mode
    os.chmod(new_appimage_path, new_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    pid = os.getpid()
    quoted_current = shlex.quote(current)
    quoted_new = shlex.quote(new_appimage_path)

    if running_as_appimage:
        relaunch_cmd = f"exec {quoted_current}"
    else:
        # Dev mode: just log that the swap happened; don't relaunch a raw interpreter
        dev_msg = shlex.quote(
            f"[updater] swap complete; relaunch {current} manually (dev mode)"
        )
        relaunch_cmd = f"echo {dev_msg}"

    script = f"""\
#!/usr/bin/env bash
# Chess Analyzer Pro — AppImage hot-swap script
# Generated at runtime; safe to delete after execution.

set -euo pipefail

TARGET={quoted_current}
NEW_APPIMAGE={quoted_new}
PID={pid}

# Wait for the running app to exit (max 30 s)
WAITED=0
while kill -0 "$PID" 2>/dev/null; do
    sleep 0.5
    WAITED=$((WAITED + 1))
    if [ "$WAITED" -ge 60 ]; then
        echo "[updater] Timed out waiting for PID $PID to exit" >&2
        exit 1
    fi
done

# Atomic swap: move new over old
mv -f "$NEW_APPIMAGE" "$TARGET"
chmod +x "$TARGET"

echo "[updater] AppImage updated successfully."

# Relaunch
{relaunch_cmd}
"""

    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix="chess_analyzer_updater_",
        suffix=".sh",
        delete=False,
    ) as f:
        script_path = f.name
        f.write(script)
    os.chmod(script_path, 0o700)

    subprocess.Popen(
        ["bash", script_path],
        start_new_session=True,   # detach from our process group
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
