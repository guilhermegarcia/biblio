"""Settings, file lookup and the OS helpers: nothing here depends on the author's machine."""

import asyncio
from pathlib import Path

import pytest

from biblio import config, system
from biblio.bibfile import Library
from biblio.cli import bib_path
from biblio.config import Config, ConfigError
from biblio.tui.app import BiblioApp


def write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "config.toml"
    p.write_text(text, encoding="utf-8")
    return p


def test_defaults_without_a_file(tmp_path):
    assert config.load(tmp_path / "none.toml") == Config()


def test_reads_file_and_cite(tmp_path):
    cfg = config.load(write(tmp_path, "file = '~/refs.bib'\ncite = '\\cite{{key}}'\n"))
    assert cfg.file == Path.home() / "refs.bib"
    assert cfg.citation("Hayes2009") == r"\cite{Hayes2009}"
    assert Config().citation("Hayes2009") == "@Hayes2009"
    assert Config(cite="[@{key}]").citation("X") == "[@X]"


@pytest.mark.parametrize("text", ["fil = 'x'", "cite = 'no key'", "file = 3", "file = ["])
def test_bad_config_is_reported(tmp_path, text):
    with pytest.raises(ConfigError):
        config.load(write(tmp_path, text))


def test_xdg_config_home(monkeypatch, tmp_path):
    monkeypatch.setattr(config.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert config.config_path() == tmp_path / "biblio" / "config.toml"


def test_file_lookup_order(monkeypatch, tmp_path):
    monkeypatch.delenv("BIBLIO_FILE", raising=False)
    cfg = Config(file=tmp_path / "configured.bib")
    assert bib_path("a.bib", cfg) == Path("a.bib")
    monkeypatch.setenv("BIBLIO_FILE", str(tmp_path / "env.bib"))
    assert bib_path(None, cfg) == tmp_path / "env.bib"
    monkeypatch.delenv("BIBLIO_FILE")
    assert bib_path(None, cfg) == tmp_path / "configured.bib"
    # Nothing set: the only .bib in the folder, and none if there are several.
    assert bib_path(None, Config(), cwd=tmp_path) is None
    (tmp_path / "one.bib").touch()
    assert bib_path(None, Config(), cwd=tmp_path) == tmp_path / "one.bib"
    (tmp_path / "two.bib").touch()
    assert bib_path(None, Config(), cwd=tmp_path) is None


def test_editor_fallback(monkeypatch):
    monkeypatch.setenv("VISUAL", "code --wait")
    assert system.editor() == ["code", "--wait"]
    monkeypatch.delenv("VISUAL")
    monkeypatch.delenv("EDITOR", raising=False)
    monkeypatch.setattr(system.shutil, "which", lambda name: name if name == "vim" else None)
    assert system.editor() == ["vim"]


def test_clipboard_absent_falls_back(monkeypatch):
    monkeypatch.setattr(system.shutil, "which", lambda name: None)
    assert system.copy("x") is False
    assert system.paste() is None


def test_enter_copies_the_configured_citation(bibpath):
    async def go():
        app = BiblioApp(Library.open(bibpath), config=Config(cite=r"\cite{{key}}"))
        copied = []
        app._to_clipboard = copied.append
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.press("escape", "G", "enter")
            await pilot.pause()
        assert copied == [r"\cite{" + app.current.key + "}"]
    asyncio.run(go())
