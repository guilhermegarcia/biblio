"""Settings, file lookup, the settings screen and the OS helpers: nothing here depends
on the author's machine."""

import asyncio
from pathlib import Path

import pytest

from biblio import config, system
from biblio.bibfile import Library
from biblio.cli import bib_paths
from biblio.config import Config, ConfigError
from biblio.tui.app import BiblioApp
from biblio.tui.menu import MenuScreen, ThemeScreen
from biblio.tui.settings import PathSuggester, SettingsScreen


def write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "config.toml"
    p.write_text(text, encoding="utf-8")
    return p


def test_defaults_without_a_file(tmp_path):
    assert config.load(tmp_path / "none.toml") == Config()


def test_reads_files_and_cite(tmp_path):
    cfg = config.load(write(tmp_path, "files = ['~/a.bib', '/b.bib']\ncite = '\\cite{{key}}'\n"))
    assert cfg.files == (Path.home() / "a.bib", Path("/b.bib"))
    assert cfg.citation("Hayes2009") == r"\cite{Hayes2009}"
    assert Config().citation("Hayes2009") == "@Hayes2009"
    assert Config(cite="[@{key}]").citation("X") == "[@X]"
    assert config.load(write(tmp_path, "file = '/one.bib'")).files == (Path("/one.bib"),)


@pytest.mark.parametrize("text", ["fil = 'x'", "cite = 'no key'", "files = 3", "files = [", "split = 'diagonal'",
                                  "file = 'a'\nfiles = ['b']"])
def test_bad_config_is_reported(tmp_path, text):
    with pytest.raises(ConfigError):
        config.load(write(tmp_path, text))


@pytest.mark.parametrize("cite", list(config.CITE_STYLES.values()) + ['a "quoted" \\ {key}'])
def test_save_round_trips(tmp_path, cite):
    cfg = Config(files=(Path.home() / "x y.bib", tmp_path / "ü.bib"), cite=cite)
    path = config.save(cfg, tmp_path / "sub" / "config.toml")
    assert config.load(path) == cfg
    assert '"~/x y.bib"' in path.read_text()  # home paths are written with ~


def test_xdg_config_home(monkeypatch, tmp_path):
    monkeypatch.setattr(config.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert config.config_path() == tmp_path / "biblio" / "config.toml"


def test_file_lookup_order(monkeypatch, tmp_path):
    monkeypatch.delenv("BIBLIO_FILE", raising=False)
    cfg = Config(files=(tmp_path / "configured.bib",))
    assert bib_paths(["a.bib", "b.bib"], cfg) == ([Path("a.bib"), Path("b.bib")], False)
    monkeypatch.setenv("BIBLIO_FILE", f"{tmp_path}/e1.bib:{tmp_path}/e2.bib")
    assert bib_paths(None, cfg) == ([tmp_path / "e1.bib", tmp_path / "e2.bib"], False)
    monkeypatch.delenv("BIBLIO_FILE")
    assert bib_paths(None, cfg) == ([tmp_path / "configured.bib"], True)
    # Nothing set: the only .bib in the folder, and none if there are several.
    assert bib_paths(None, Config(), cwd=tmp_path) == ([], False)
    (tmp_path / "one.bib").touch()
    assert bib_paths(None, Config(), cwd=tmp_path) == ([tmp_path / "one.bib"], False)
    (tmp_path / "two.bib").touch()
    assert bib_paths(None, Config(), cwd=tmp_path) == ([], False)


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


def test_path_suggester(tmp_path):
    (tmp_path / "papers").mkdir()
    (tmp_path / "papers" / "refs.bib").touch()
    (tmp_path / "papers" / "notes.txt").touch()
    s = PathSuggester()
    run = lambda v: asyncio.run(s.get_suggestion(v))  # noqa: E731
    assert run(f"{tmp_path}/pap") == f"{tmp_path}/papers/"
    assert run(f"{tmp_path}/papers/") == f"{tmp_path}/papers/refs.bib"  # not notes.txt
    assert run(f"{tmp_path}/papers/n") is None


def test_settings_screen_adds_files_and_style(bibpath, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(config.sys, "platform", "linux")
    other = tmp_path / "other.bib"
    other.write_text("@book{Other2020,\n\ttitle = {Other},\n\tyear = {2020}\n}\n", encoding="utf-8")

    async def go():
        app = BiblioApp(Library.open(bibpath), config=Config(files=(bibpath,), theme="nord"),
                        files_from_config=True)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("escape", "comma")
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, SettingsScreen)
            # LaTeX: the second style (the cursor starts on the pressed one)
            await pilot.press("down", "enter")
            await pilot.press("tab", "down", "enter")  # layout: Horizontal
            await pilot.press("tab", "tab")           # the file list, then the path box
            assert app.focused.id == "add-file"
            await pilot.press(*str(other)[:-4], "tab", "enter")   # Tab completes .bib; Enter adds
            await pilot.press("enter")                # empty: nothing (no longer saves)
            assert isinstance(app.screen, SettingsScreen)
            await pilot.press("S")                    # in the path box: a letter
            assert screen.query_one("#add-file").value == "S"
            await pilot.press("backspace", "shift+tab", "S")   # in the list: save and close
            await pilot.pause()
            assert app.query_one("#body").has_class("stacked")  # applied at once
        assert app.config.cite == r"\cite{{key}}"
        assert app.config.files == (bibpath, other)
        assert "Other2020" in app.lib.keys() and "Hayes2009" in app.lib.keys()
        assert config.load().files == (bibpath, other)
        assert config.load().theme == "nord"  # saving settings keeps the theme
        assert app.config.split == "horizontal" and config.load().split == "horizontal"
    asyncio.run(go())


def test_ctrl_p_is_a_plain_menu(bibpath):
    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.press("escape", "ctrl+p")
            await pilot.pause()
            assert isinstance(app.screen, MenuScreen)
            assert [i.label for i in app.screen.items] == ["Settings", "Check the library for problems", "Link PDFs",
                                                           "Theme", "Reload", "Help", "Quit"]
            await pilot.press("j", "j", "j", "j", "j", "enter")   # Help
            await pilot.pause()
            assert type(app.screen).__name__ == "HelpScreen"
            await pilot.press("escape", "ctrl+p", "c")        # a letter the menu doesn't use: nothing
            await pilot.pause()
            assert isinstance(app.screen, MenuScreen)
            await pilot.press("escape")
            assert app.screen is app.screen_stack[0]
    asyncio.run(go())


def test_theme_menu_previews_saves_and_restores(bibpath, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(config.sys, "platform", "linux")

    async def go():
        app = BiblioApp(Library.open(bibpath), config=Config(files=(bibpath,)))
        async with app.run_test(size=(100, 40)) as pilot:
            assert app.theme == config.DEFAULT_THEME
            await pilot.press("escape", "ctrl+p", "j", "j", "j", "enter")   # Theme
            await pilot.pause()
            assert isinstance(app.screen, ThemeScreen)
            await pilot.press("k")
            await pilot.pause()
            assert app.theme != config.DEFAULT_THEME                          # previewed
            await pilot.press("escape")                                # back: restored
            await pilot.pause()
            assert app.theme == config.DEFAULT_THEME and not config.config_path().exists()
            await pilot.press("ctrl+p", "j", "j", "j", "enter", "k", "enter")
            await pilot.pause()
            picked = app.theme
        assert picked != config.DEFAULT_THEME
        assert config.load().theme == picked and config.load().files == (bibpath,)
        app = BiblioApp(Library.open(bibpath), config=config.load())
        async with app.run_test(size=(100, 30)):
            assert app.theme == picked
    asyncio.run(go())


def test_settings_persist_across_sessions(bibpath, tmp_path, monkeypatch):
    """What the settings screen saves is what the next start uses."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(config.sys, "platform", "linux")
    config.save(Config(files=(bibpath,), cite="[@{key}]", theme="nord", split="horizontal"))

    async def go():
        app = BiblioApp(Library.open(bibpath), config=config.load())
        copied = []
        app._to_clipboard = copied.append
        async with app.run_test(size=(100, 30)) as pilot:
            assert app.theme == "nord"
            assert app.query_one("#body").has_class("stacked")
            await pilot.press("escape", "enter")
            await pilot.pause()
        assert copied and copied[0].startswith("[@") and copied[0].endswith("]")
    asyncio.run(go())
