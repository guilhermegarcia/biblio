"""Start the app again, once, in macOS's memory-saving mode. Same file in all the sibling apps."""

from __future__ import annotations

import os
import sys

MODE = "MallocSpaceEfficient"  # macOS's malloc reads it, only as a program starts. Apple doesn't document it.


def relaunch() -> None:
    """Call it before anything heavy is loaded: it costs a second start of Python.

    By default malloc keeps freed memory in pools, one for each core: good for a program that works on
    all of them, but here it was from a tenth to almost half of the app. Where the setting doesn't exist,
    the app works the same and takes more memory.
    """
    if sys.platform != "darwin" or hasattr(sys, "ps1"):  # ps1: a Python prompt, which would be lost
        return
    if os.environ.pop(MODE, None) is None:  # if it's there, this is the second start: not for the programs we run
        try:
            os.execve(sys.executable, sys.orig_argv, {**os.environ, MODE: "1"})
        except OSError:
            pass  # heavier, but it works
