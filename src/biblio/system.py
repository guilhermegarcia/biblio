"""What differs between operating systems: the clipboard, opening a link, the editor."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import webbrowser

# The first one installed wins. macOS, Wayland, X11, then Windows/WSL.
COPY = (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"], ["clip.exe"])
PASTE = (["pbpaste"], ["wl-paste", "--no-newline"], ["xclip", "-selection", "clipboard", "-o"],
         ["xsel", "--clipboard", "--output"],
         ["powershell.exe", "-NoProfile", "-Command", "Get-Clipboard"])
EDITORS = ("nvim", "vim", "vi", "nano")
QUIET = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}  # never draw over the TUI


def _first(commands: tuple[list[str], ...]) -> list[str] | None:
    return next((c for c in commands if shutil.which(c[0])), None)


def copy(text: str) -> bool:
    """Put `text` on the system clipboard; False if no clipboard tool is installed
    (the caller then falls back to the terminal's clipboard, OSC 52)."""
    cmd = _first(COPY)
    if cmd is None:
        return False
    try:
        subprocess.run(cmd, input=text.encode(), check=False, timeout=5, **QUIET)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return True


def paste() -> str | None:
    """The clipboard's text; None if no clipboard tool is installed."""
    cmd = _first(PASTE)
    if cmd is None:
        return None
    try:
        out = subprocess.run(cmd, capture_output=True, check=False, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.decode("utf-8", errors="replace").replace("\r\n", "\n")


def open_url(url: str) -> None:
    """Open `url` in the default browser, without waiting for it."""
    if sys.platform == "darwin":
        cmd = ["open", url]
    elif sys.platform == "win32":
        os.startfile(url)  # type: ignore[attr-defined]  # Windows only
        return
    elif shutil.which("xdg-open"):
        cmd = ["xdg-open", url]
    else:
        webbrowser.open(url)
        return
    subprocess.Popen(cmd, start_new_session=True, **QUIET)


def editor() -> list[str]:
    """$VISUAL, else $EDITOR, else the first of nvim, vim, vi, nano (notepad on Windows)."""
    chosen = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if chosen:
        return shlex.split(chosen)
    found = next((e for e in EDITORS if shutil.which(e)), None)
    return [found or ("notepad" if sys.platform == "win32" else "vi")]
