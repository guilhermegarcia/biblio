"""The second start in macOS's memory-saving mode (lean.py), and what must wait for it."""

import os
import subprocess
import sys

import pytest

from biblio import cli
from biblio.tui import lean


@pytest.fixture
def starts(monkeypatch):
    """The programs that lean would have become."""
    calls = []
    monkeypatch.setattr(lean.sys, "platform", "darwin")
    monkeypatch.setattr(lean.os, "execve", lambda *args: calls.append(args))
    monkeypatch.delenv(lean.MODE, raising=False)
    return calls


def test_starts_again_once(starts, monkeypatch):
    lean.relaunch()
    (program, args, env), = starts
    assert (program, args, env[lean.MODE]) == (sys.executable, sys.orig_argv, "1")
    monkeypatch.setenv(lean.MODE, "1")  # what the second start finds
    lean.relaunch()
    assert len(starts) == 1
    assert lean.MODE not in os.environ  # the programs the app runs don't get it


def test_goes_on_where_it_cannot(starts, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(lean.sys, "platform", "linux")
        lean.relaunch()
    with monkeypatch.context() as m:
        m.setattr(sys, "ps1", ">>> ", raising=False)  # called from a Python prompt
        lean.relaunch()
    assert not starts

    def refuse(*_):
        raise OSError
    monkeypatch.setattr(lean.os, "execve", refuse)
    lean.relaunch()


class Relaunched(Exception):
    pass


@pytest.mark.parametrize("args, again", [
    ([], True), (["hayes"], True), (["--settings"], True), (["-V"], False), (["--check", "-f", "none.bib"], False),
])
def test_only_the_tui_starts_again(monkeypatch, args, again):
    def stop():
        raise Relaunched
    monkeypatch.setattr(lean, "relaunch", stop)
    monkeypatch.setattr(sys, "argv", ["biblio", *args])
    try:
        cli.main()
        relaunched = False
    except SystemExit:  # nothing to print, or a missing file
        relaunched = False
    except Relaunched:
        relaunched = True
    assert relaunched is again


def test_little_is_loaded_before_it():
    code = "import sys, biblio.cli; print(*(m for m in ('textual', 'rich', 'importlib.metadata') if m in sys.modules))"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.split() == []
