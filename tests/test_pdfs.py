"""PDFs linked to entries: the sidecar links, opening, search, settings. Temp folders only."""

import asyncio
import io
import tomllib
from pathlib import Path

import pytest
from rich.console import Console

from biblio import config, pdfs, system
from biblio.bibfile import Library
from biblio.config import Config
from biblio.search import index, search
from biblio.shelf import Shelf
from biblio.tui.app import BiblioApp
from biblio.tui.settings import SettingsScreen
from biblio.tui.view import entry_view

from conftest import SAMPLE

HAYES = "Phonology/Hayes and Wilson (2008) - A Maximum Entropy Model of Phonotactics.pdf"


def run(coro):
    asyncio.run(coro)


@pytest.fixture
def pdf_dir(tmp_path: Path) -> Path:
    root = tmp_path / "Books"
    (root / "Phonology").mkdir(parents=True)
    (root / HAYES).write_bytes(b"%PDF-1.4\n")
    return root


# ---------------------------------------------------------------- the sidecar

def test_links_round_trip_in_the_sidecar(bibpath):
    lib = Library.open(bibpath)
    lib.link_pdfs({"Hayes2009": HAYES, 'odd"key': "a/b \\ c.pdf"})
    lib.ignore_pdf("Chess/")
    data = tomllib.loads(lib.sidecar.read_text(encoding="utf-8"))
    assert data["pdfs"]["Hayes2009"] == HAYES
    assert data["ignored-pdfs"]["paths"] == ["Chess/"]
    back = Library.open(bibpath)
    assert back.pdfs == {"Hayes2009": HAYES, 'odd"key': "a/b \\ c.pdf"}
    assert back.ignored_pdfs == {"Chess/"}
    assert bibpath.read_text(encoding="utf-8") == SAMPLE  # the .bib never changes
    back.unlink_pdf("Hayes2009")
    back.unlink_pdf('odd"key')
    back.unignore_pdf("Chess/")
    assert not back.sidecar.exists()  # nothing left to remember


def test_sidecar_keeps_other_marks_with_links(bibpath):
    lib = Library.open(bibpath)
    lib.accept("Berm2001", "type")
    lib.mark_distinct("Hayes2009", "zsiga2013sounds")
    lib.link_pdf("Hayes2009", HAYES)
    back = Library.open(bibpath)
    assert back.accepted == {("Berm2001", "type")}
    assert back.distinct == {frozenset(("Hayes2009", "zsiga2013sounds"))}
    assert back.pdfs == {"Hayes2009": HAYES}


def test_new_key_takes_its_pdf_along(bibpath):
    lib = Library.open(bibpath)
    lib.link_pdf("Hayes2009", HAYES)
    text = lib.find("Hayes2009").text.replace("Hayes2009", "HayesWilson2008")
    lib.replace("Hayes2009", text)
    assert Library.open(bibpath).pdfs == {"HayesWilson2008": HAYES}


def test_delete_keeps_the_link_so_undo_restores_it(bibpath):
    shelf = Shelf([Library.open(bibpath)])
    shelf.link_pdf("Hayes2009", HAYES)
    shelf.delete("Hayes2009")
    assert shelf.links[HAYES] == (None, "Hayes2009")  # an orphan: its PDF is offered again
    shelf.undo()
    entry, key = shelf.links[HAYES]
    assert key == "Hayes2009" and entry is not None and entry.key == "Hayes2009"
    assert shelf.pdf_of(entry) == HAYES


def test_links_go_to_the_entrys_own_file(tmp_path, bibpath):
    other = tmp_path / "other.bib"
    other.write_text("@book{Other2020,\n\tauthor = {Other, A.},\n\ttitle = {T},\n\tyear = {2020}\n}\n",
                     encoding="utf-8")
    shelf = Shelf.open([bibpath, other])
    shelf.link_pdfs([(shelf.find("Other2020"), "o.pdf"), (shelf.find("Hayes2009"), HAYES)])
    assert Library.open(other).pdfs == {"Other2020": "o.pdf"}
    assert Library.open(bibpath).pdfs == {"Hayes2009": HAYES}
    shelf.ignore_pdf("Chess/")
    assert Library.open(bibpath).ignored_pdfs == {"Chess/"}  # ignores: the main file's sidecar


# ---------------------------------------------------------------- locating, searching

def test_locate(pdf_dir):
    assert pdfs.locate(None, HAYES) is None
    assert pdfs.locate(pdf_dir, None) is None
    found = pdfs.locate(pdf_dir, HAYES)
    assert found.exists and found.path == pdf_dir / HAYES and not found.online_only
    assert not pdfs.locate(pdf_dir, "gone.pdf").exists


def test_online_only_reads_the_dataless_flag(monkeypatch, tmp_path):
    class St:
        st_flags = pdfs.DATALESS | 0x60
    monkeypatch.setattr(pdfs.os, "stat", lambda p: St())
    assert pdfs.online_only(tmp_path / "x.pdf")
    St.st_flags = 0x60
    assert not pdfs.online_only(tmp_path / "x.pdf")


def test_search_pdf_filters(bibpath):
    lib = Library.open(bibpath)
    rows = index(lib.entries, lambda e: e.key == "Hayes2009")
    assert [e.key for e in search(rows, "+pdf")] == ["Hayes2009"]
    assert [e.key for e in search(rows, "-pdf")] == ["Berm2001", "zsiga2013sounds"]
    assert [e.key for e in search(rows, "-pdf zsiga")] == ["zsiga2013sounds"]
    assert search(rows, "+pdf zsiga") == []


# ---------------------------------------------------------------- config

def test_pdf_settings_round_trip(tmp_path):
    cfg = Config(files=(tmp_path / "a.bib",), pdf_dir=Path.home() / "Dropbox" / "Books",
                 pdf_name="{key}")
    path = config.save(cfg, tmp_path / "config.toml")
    assert config.load(path) == cfg
    assert 'pdf_dir = "~/Dropbox/Books"' in path.read_text()
    plain = config.save(Config(files=(tmp_path / "a.bib",)), tmp_path / "c2.toml")
    assert config.load(plain).pdf_dir is None and "# pdf_dir" in plain.read_text()


@pytest.mark.parametrize("text", ["pdf_dir = 3", "pdf_dir = ''", "pdf_name = '{year}'"])
def test_bad_pdf_settings(tmp_path, text):
    p = tmp_path / "config.toml"
    p.write_text(text, encoding="utf-8")
    with pytest.raises(config.ConfigError):
        config.load(p)


# ---------------------------------------------------------------- the TUI

def test_o_opens_the_pdf_else_the_doi(bibpath, pdf_dir, monkeypatch):
    opened = []
    monkeypatch.setattr(system, "open_url", opened.append)
    lib = Library.open(bibpath)
    lib.link_pdf("Hayes2009", HAYES)

    async def go():
        app = BiblioApp(lib, query="@Hayes2009", config=Config(pdf_dir=pdf_dir))
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.pause()
            assert app.current.key == "Hayes2009"
            await pilot.press("o")
            await pilot.press("O")
            await pilot.press("slash", "backspace", *"@Berm2001", "enter")
            await pilot.pause(0.2)
            assert app.current.key == "Berm2001"
            await pilot.press("o")  # no PDF, no DOI, no URL: nothing opens
    run(go())
    assert opened == [str(pdf_dir / HAYES), "https://doi.org/10.1162/ling.2008.39.3.379"]


def test_marks_and_panel_show_the_pdf(bibpath, pdf_dir):
    lib = Library.open(bibpath)
    lib.link_pdf("Hayes2009", HAYES)

    async def go():
        app = BiblioApp(lib, query="@Hayes2009", config=Config(pdf_dir=pdf_dir))
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.pause()
            row = app.query_one("#results").get_option_at_index(0).prompt
            assert "▪" in row.plain
            console = Console(width=200, file=io.StringIO())
            with console.capture() as cap:
                console.print(entry_view(app.current, app._pdf(app.current)))
            assert "A Maximum Entropy Model of Phonotactics.pdf  o opens it" in cap.get()
    run(go())


def test_without_a_pdf_folder_links_are_dormant(bibpath, monkeypatch):
    opened = []
    monkeypatch.setattr(system, "open_url", opened.append)
    lib = Library.open(bibpath)
    lib.link_pdf("Hayes2009", HAYES)

    async def go():
        app = BiblioApp(lib, query="@Hayes2009", config=Config())
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.pause()
            assert "▪" not in app.query_one("#results").get_option_at_index(0).prompt.plain
            await pilot.press("o")
    run(go())
    assert opened == ["https://doi.org/10.1162/ling.2008.39.3.379"]


def test_settings_set_the_pdf_folder(bibpath, pdf_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(config.sys, "platform", "linux")

    async def go():
        app = BiblioApp(Library.open(bibpath), config=Config(files=(bibpath,)), files_from_config=True)
        async with app.run_test(size=(110, 50)) as pilot:
            await pilot.press("escape", "comma")
            await pilot.pause()
            assert isinstance(app.screen, SettingsScreen)
            box = app.screen.query_one("#pdf-dir")
            box.focus()
            box.value = str(tmp_path / "nowhere")
            await pilot.press("ctrl+s")
            await pilot.pause()
            assert isinstance(app.screen, SettingsScreen)  # not a folder: refused
            box.value = str(pdf_dir)
            await pilot.press("ctrl+s")
            await pilot.pause()
            assert app.screen is app.screen_stack[0]
            assert app.config.pdf_dir == pdf_dir
    run(go())
    assert config.load().pdf_dir == pdf_dir
