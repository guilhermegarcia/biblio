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


# ---------------------------------------------------------------- names and matching

@pytest.mark.parametrize("name, surnames, year, title", [
    ("Hayes and Wilson (2008) - A Maximum Entropy Model of Phonotactics.pdf", ("hayes", "wilson"), "2008",
     "a maximum entropy model of phonotactics"),
    ("Nasukawa et al. (2009) - Strength Relations in Phonology.pdf", ("nasukawa",), "2009",
     "strength relations in phonology"),
    ("de Lacy (2006) - Markedness - Reduction and Preservation (2nd ed.).pdf", ("de lacy",), "2006",
     "markedness reduction and preservation"),
    ("Hayes and Moore-Cantwell (2026).pdf", ("hayes", "moore cantwell"), "2026", None),
    ("Ding (2023) Stats.pdf", ("ding",), "2023", "stats"),
    ("Hayes - 2008 - A Maximum Entropy Model.pdf", ("hayes",), "2008", "a maximum entropy model"),
    ("Clauset_2021_FacultyHiringAndChangingRepresentation.pdf", ("clauset",), "2021",
     "faculty hiring and changing representation"),
    ("Zuraw - Lexical vs. Free Variation (slides).pdf", ("zuraw",), None, "lexical vs free variation"),
    ("D'Imperio et al. - Main Stress in Italian.pdf", ("d imperio",), None, "main stress in italian"),
    ("Hayes2009.pdf", (), None, None),
])
def test_parse_name(name, surnames, year, title):
    info = pdfs.parse_name(name)
    assert (info.surnames, info.year, info.title) == (surnames, year, title)


def test_title_score_is_strict():
    s = pdfs._title_score
    assert s("good work if you can get it", "good work if you can get it how to succeed") == 95  # no subtitle
    assert s("the phonological mind", "do phonological representations specify the mind") < 85
    assert s("accents of english 3 beyond the british isles", "accents of english vol 2 the british isles") <= 70
    assert s("phonetically based phonology", "phonetically based phonology") == 100


MORE = SAMPLE + """
@book{deLacy2006,
	author       = {de Lacy, Paul},
	title        = {Markedness: Reduction and Preservation in Phonology},
	year         = {2006}
}

@book{Wells1982b,
	author       = {Wells, John C.},
	title        = {Accents of English, vol. 2: The British Isles},
	year         = {1982}
}
"""


@pytest.fixture
def more(tmp_path) -> Shelf:
    p = tmp_path / "more.bib"
    p.write_text(MORE, encoding="utf-8")
    return Shelf.open([p])


@pytest.mark.parametrize("name, key, level", [
    ("Hayes and Wilson (2008) - A Maximum Entropy Model of Phonotactics.pdf", "Hayes2009", "confident"),
    ("Hayes et al. (2008) - A Maximum Entropy Model of Phonotactics.pdf", "Hayes2009", "confident"),
    ("de Lacy (2006) - Markedness - Reduction and Preservation in Phonology.pdf", "deLacy2006", "confident"),
    ("Bermúdez-Otero (2001) - Underlyingly Nonmoraic Coda Consonants.pdf", "Berm2001", "confident"),
    ("Zsiga (2013) - The Sounds of Language - An Introduction to Phonetics and Phonology.pdf",
     "zsiga2013sounds", "confident"),  # the entry says 2024: the same title, another edition
    ("Zsiga (2013) - The Sounds of Language.pdf", "zsiga2013sounds", "maybe"),  # year off, title only a prefix
    ("Zsiga - The Sounds of Language - An Introduction to Phonetics and Phonology.pdf",
     "zsiga2013sounds", "confident"),
    ("zsiga2013sounds.pdf", "zsiga2013sounds", "confident"),
    ("Wells (1982) - Accents of English 3 - Beyond the British Isles.pdf", "Wells1982b", "maybe"),  # vol. 2
    ("Hayes (2008) - Phonology.pdf", None, None),  # one word inside a long title: no
    ("DK Eyewitness - Sardinia (travel guide).pdf", None, None),
])
def test_matcher(more, name, key, level):
    s = pdfs.Matcher(more.entries).suggest(name)
    assert (s.entry.key if s else None, s.level if s else None) == (key, level)


def touch(root: Path, rel: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_bytes(b"%PDF-1.4\n")


def test_review(more, tmp_path):
    root = tmp_path / "pdfs"
    for rel in [HAYES, "Favorites/" + HAYES.split("/")[1], "Chess/Kasparov (2003) - My Great Predecessors.pdf",
                "Travel/x.pdf", "Moved/Bermúdez-Otero (2001) - Underlyingly Nonmoraic Coda Consonants.pdf",
                "deLacy2006.pdf"]:
        touch(root, rel)
    more.ignore_pdf("Travel/")
    more.link_pdf("Berm2001", "Old/Bermúdez-Otero (2001) - Underlyingly Nonmoraic Coda Consonants.pdf")
    more.link_pdf("deLacy2006", "deLacy2006.pdf")
    more.main.pdfs["Gone2000"] = "Chess/Kasparov (2003) - My Great Predecessors.pdf"  # an orphan
    found = pdfs.review(more, root)
    assert (found.total, found.linked, found.ignored) == (6, 1, 1)
    by_rel = {i.rel: i for i in found.items}
    broken = found.items[0]
    assert broken.kind == "broken" and broken.entry.key == "Berm2001"
    assert broken.found == "Moved/Bermúdez-Otero (2001) - Underlyingly Nonmoraic Coda Consonants.pdf"
    moved = by_rel[broken.found]  # the moved file: still the entry's best match, and confident
    assert moved.suggestion.entry.key == "Berm2001" and moved.level == "confident"
    two = [by_rel[HAYES], by_rel["Favorites/" + HAYES.split("/")[1]]]
    assert sorted(i.level for i in two) == ["confident", "maybe"]  # one PDF per entry in bulk
    chess = by_rel["Chess/Kasparov (2003) - My Great Predecessors.pdf"]
    assert chess.orphan_of == "Gone2000" and chess.suggestion is None
    assert found.count("confident") == 2 and found.broken == 1


def test_target_name(more):
    e = more.find("Hayes2009")
    assert pdfs.target_name(e, config.DEFAULT_PDF_NAME) == \
        "Hayes and Wilson (2008) - A Maximum Entropy Model of Phonotactics.pdf"
    assert pdfs.target_name(more.find("deLacy2006"), config.DEFAULT_PDF_NAME) == \
        "de Lacy (2006) - Markedness - Reduction and Preservation in Phonology.pdf"
    assert pdfs.target_name(more.find("Berm2001"), "{key} {title}") == \
        "Berm2001 Underlyingly nonmoraic coda consonants.pdf"


def test_move_into(tmp_path):
    root = tmp_path / "pdfs"
    root.mkdir()
    for n in range(2):
        src = tmp_path / f"download{n}.pdf"
        src.write_bytes(b"%PDF")
        rel = pdfs.move_into(src, root, "Phonology/New", "Hayes (2009) - T.pdf")
        assert not src.exists()
    assert rel == "Phonology/New/Hayes (2009) - T (2).pdf" and (root / rel).exists()
    with pytest.raises(ValueError):
        pdfs.move_into(tmp_path / "x.pdf", root, "../outside", "x.pdf")


# ---------------------------------------------------------------- P: the review screen

from biblio.tui.pdfscreen import CrossrefPicker, EntryPicker, PdfScreen  # noqa: E402

KASPAROV = "Chess/Kasparov (2003) - My Great Predecessors.pdf"
ZSIGA = "Phonology/Zsiga - The Sounds of Language - An Introduction to Phonetics and Phonology.pdf"


def review_folder(tmp_path: Path) -> Path:
    root = tmp_path / "Books"
    for rel in [HAYES, KASPAROV, "Chess/Polgar (2008) - Chess.pdf", ZSIGA, "Berm.pdf"]:
        touch(root, rel)
    return root


async def open_review(app, pilot):
    await app.workers.wait_for_complete()
    await pilot.pause()
    await pilot.press("escape", "P")
    await pilot.pause()
    await app.workers.wait_for_complete()
    await pilot.pause()
    assert isinstance(app.screen, PdfScreen)
    return app.screen


def test_start_notice_and_review_links(bibpath, tmp_path):
    root = review_folder(tmp_path)

    async def go():
        app = BiblioApp(Library.open(bibpath), config=Config(pdf_dir=root))
        async with app.run_test(size=(140, 40)) as pilot:
            screen = await open_review(app, pilot)
            assert app.pdf_review.new == 5 and app.pdf_review.count("confident") == 2
            first = screen.shown[0]
            assert first.rel in (HAYES, ZSIGA) and first.level == "confident"
            await pilot.press("y")  # link the first sure one
            await pilot.pause()
            assert first.rel not in [i.rel for i in screen.shown]
            await pilot.press("L", "y")  # and every other sure one
            await pilot.pause()
            assert all(i.level != "confident" for i in screen.shown)
    run(go())
    links = Library.open(bibpath).pdfs
    assert links == {"Hayes2009": HAYES, "zsiga2013sounds": ZSIGA}
    assert bibpath.read_text(encoding="utf-8") == SAMPLE


def test_review_ignore_pick_and_go(bibpath, tmp_path):
    root = review_folder(tmp_path)

    async def go():
        app = BiblioApp(Library.open(bibpath), config=Config(pdf_dir=root))
        async with app.run_test(size=(140, 40)) as pilot:
            screen = await open_review(app, pilot)
            rels = [i.rel for i in screen.shown]
            # Berm.pdf has no match: / picks the entry by searching
            screen.query_one("#pdf-list").highlighted = rels.index("Berm.pdf")
            await pilot.press("slash")
            await pilot.pause()
            assert isinstance(app.screen, EntryPicker)
            await pilot.press(*"bermudez", "enter")  # one hit: picked at once
            await pilot.pause()
            assert app.screen is screen
            assert app.lib.pdf_of(app.lib.find("Berm2001")) == "Berm.pdf"
            # X ignores the whole Chess/ folder (asks first)
            rels = [i.rel for i in screen.shown]
            screen.query_one("#pdf-list").highlighted = rels.index(KASPAROV)
            await pilot.press("X", "y")
            await pilot.pause()
            assert not any(i.rel.startswith("Chess/") for i in screen.shown)
            # A shows the rule; x on it offers the folder again
            await pilot.press("A")
            await pilot.pause()
            assert screen.shown[0] == "Chess/"
            screen.query_one("#pdf-list").highlighted = 0
            await pilot.press("x")
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert any(isinstance(i, pdfs.Item) and i.rel == KASPAROV for i in screen.shown)
            # g goes to the suggested entry in the list
            screen.query_one("#pdf-list").highlighted = next(
                n for n, i in enumerate(screen.shown) if isinstance(i, pdfs.Item) and i.rel == HAYES)
            await pilot.press("g")
            await pilot.pause()
            assert app.screen is app.screen_stack[0] and app.current.key == "Hayes2009"
    run(go())
    assert Library.open(bibpath).ignored_pdfs == set()


def test_broken_link_found_elsewhere(bibpath, tmp_path):
    root = review_folder(tmp_path)
    lib = Library.open(bibpath)
    lib.link_pdf("Hayes2009", "Old/" + HAYES.split("/")[1])

    async def go():
        app = BiblioApp(lib, config=Config(pdf_dir=root))
        async with app.run_test(size=(140, 40)) as pilot:
            screen = await open_review(app, pilot)
            gone = screen.shown[0]
            assert gone.kind == "broken" and gone.found == HAYES
            await pilot.press("y")
            await pilot.pause()
            assert app.lib.pdf_of(app.lib.find("Hayes2009")) == HAYES
    run(go())


def test_menu_unlinks_the_current_pdf(bibpath, pdf_dir):
    lib = Library.open(bibpath)
    lib.link_pdf("Hayes2009", HAYES)

    async def go():
        app = BiblioApp(lib, query="@Hayes2009", config=Config(pdf_dir=pdf_dir))
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+p")
            await pilot.pause()
            labels = [i.label for i in app.screen.items]
            assert "Unlink the PDF of Hayes2009" in labels
            for _ in range(labels.index("Unlink the PDF of Hayes2009")):
                await pilot.press("j")
            await pilot.press("enter")
            await pilot.pause()
    run(go())
    assert Library.open(bibpath).pdfs == {}


def test_p_without_a_folder_says_so(bibpath):
    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.press("escape", "P")
            await pilot.pause()
            assert app.screen is app.screen_stack[0]
    run(go())


# ---------------------------------------------------------------- DOIs in PDFs, dropped files

from textual import events  # noqa: E402
from textual.widgets import Input, OptionList  # noqa: E402

from biblio import doi  # noqa: E402
from biblio.tui.pdfscreen import MoveScreen  # noqa: E402
from biblio.tui.screens import ConfirmScreen  # noqa: E402


def make_pdf(path: Path, subject: str = "") -> Path:
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    if subject:
        w.add_metadata({"/Subject": subject})
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        w.write(f)
    return path


def test_doi_in_pdf(tmp_path):
    assert pdfs.doi_in_pdf(make_pdf(tmp_path / "a.pdf", "Phonology, doi:10.1017/S0952675725100055.")) \
        == "10.1017/S0952675725100055"
    assert pdfs.doi_in_pdf(make_pdf(tmp_path / "b.pdf")) is None
    (tmp_path / "c.pdf").write_bytes(b"not a pdf at all")
    assert pdfs.doi_in_pdf(tmp_path / "c.pdf") is None


def test_dropped_paths(tmp_path):
    a = make_pdf(tmp_path / "My Papers" / "Hayes 2009.pdf")
    b = make_pdf(tmp_path / "b.pdf")
    escaped = str(a).replace(" ", "\\ ")
    assert pdfs.dropped_paths(f"{escaped} {b}") == [a, b]
    assert pdfs.dropped_paths(f"'{a}'\n") == [a]
    assert pdfs.dropped_paths(a.as_uri()) == [a]
    assert pdfs.dropped_paths("10.1162/ling.2008.39.3.379") is None  # a DOI, not a file
    assert pdfs.dropped_paths(f"{b} {tmp_path / 'missing.pdf'}") is None
    assert pdfs.dropped_paths("@article{x, title = {it's}}") is None


def test_items_for(more, tmp_path):
    root = tmp_path / "Books"
    inside = make_pdf(root / "Phonology" / "x.pdf", "doi:10.1162/ling.2008.39.3.379")
    outside = make_pdf(tmp_path / "Downloads" / "paper.pdf")
    items = pdfs.items_for([inside, outside], more, root)
    assert [(i.rel, i.outside) for i in items] == [("Phonology/x.pdf", False), (str(outside), True)]
    assert items[0].suggestion.entry.key == "Hayes2009" and items[0].suggestion.reason == "its DOI"
    more.link_pdf("Hayes2009", "Phonology/x.pdf")
    assert [i.rel for i in pdfs.items_for([inside], more, root)] == []  # already linked


def test_drop_a_pdf_with_a_new_doi_adds_moves_and_links(bibpath, tmp_path, monkeypatch):
    from test_tui import CROSSREF
    root = tmp_path / "Books"
    root.mkdir()
    download = make_pdf(tmp_path / "Downloads" / "S0952675725100055.pdf", "doi:10.1017/S0952675725100055")
    monkeypatch.setattr(doi, "fetch", lambda d: CROSSREF)

    async def go():
        app = BiblioApp(Library.open(bibpath), config=Config(pdf_dir=root))
        async with app.run_test(size=(120, 40)) as pilot:
            await app.workers.wait_for_complete()
            # dropped while the search box has the focus: the terminal pastes the path
            app.post_message(events.Paste(str(download)))  # as the terminal sends it
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert isinstance(app.screen, ConfirmScreen)  # "Add Nelson2025?"
            await pilot.press("y")
            await pilot.pause()
            assert isinstance(app.screen, MoveScreen)
            app.screen.query_one("#move-folder").value = "Phonology"
            await pilot.press("enter")
            await pilot.pause()
            assert app.query_one("#search").value == ""  # nothing typed into the query
    run(go())
    name = "Phonology/Nelson and Heinz (2025) - The blueprint model of production.pdf"
    assert (root / name).exists() and not download.exists()
    assert Library.open(bibpath).pdfs == {"Nelson2025": name}


def test_drop_pdfs_in_the_add_box_and_on_the_list(bibpath, tmp_path, monkeypatch):
    root = tmp_path / "Books"
    root.mkdir()
    known = make_pdf(tmp_path / "Downloads" / "hw.pdf", "doi:10.1162/ling.2008.39.3.379")
    other = make_pdf(tmp_path / "Downloads" / "Zsiga - The Sounds of Language.pdf")
    plain = make_pdf(tmp_path / "Downloads" / "scan.pdf")

    async def go():
        app = BiblioApp(Library.open(bibpath), config=Config(pdf_dir=root))
        async with app.run_test(size=(140, 40)) as pilot:
            await app.workers.wait_for_complete()
            # one PDF whose DOI is in the library, dropped in the add box: moved and linked
            await pilot.press("escape", "a")
            await pilot.pause()
            app.post_message(events.Paste(str(known)))
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert isinstance(app.screen, MoveScreen)
            await pilot.press("enter")  # the top of the folder, the proposed name
            await pilot.pause()
            assert app.lib.pdf_of(app.lib.find("Hayes2009")) == \
                "Hayes and Wilson (2008) - A Maximum Entropy Model of Phonotactics.pdf"
            # two more, dropped on the list: the review screen, with them on top
            app.query_one("#results").focus()
            app.post_message(events.Paste(f"'{other}' {plain}"))
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert isinstance(app.screen, PdfScreen)
            queued = [i for i in app.screen.shown if isinstance(i, pdfs.Item) and i.outside]
            assert {i.name for i in queued} == {other.name, plain.name}
            # y on the Zsiga one: its suggestion; the move dialog, then linked
            app.screen.query_one("#pdf-list").highlighted = app.screen.shown.index(
                next(i for i in queued if i.name == other.name))
            await pilot.press("y")
            await pilot.pause()
            assert isinstance(app.screen, MoveScreen)
            await pilot.press("enter")
            await pilot.pause()
            assert isinstance(app.screen, PdfScreen)
            assert other.name not in [i.name for i in app.screen.shown if isinstance(i, pdfs.Item)]
    run(go())
    assert Library.open(bibpath).pdfs["zsiga2013sounds"].startswith("Zsiga (2024) - The sounds of language")


def test_r_reads_the_doi(bibpath, tmp_path, monkeypatch):
    root = tmp_path / "Books"
    make_pdf(root / "scan.pdf", "doi:10.1162/ling.2008.39.3.379")

    async def go():
        app = BiblioApp(Library.open(bibpath), config=Config(pdf_dir=root))
        async with app.run_test(size=(140, 40)) as pilot:
            screen = await open_review(app, pilot)
            assert screen.shown[0].suggestion is None
            await pilot.press("r")
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert screen.shown[0].suggestion.entry.key == "Hayes2009"
            await pilot.press("y")
            await pilot.pause()
    run(go())
    assert Library.open(bibpath).pdfs == {"Hayes2009": "scan.pdf"}


def test_json_gives_the_pdf(bibpath, pdf_dir):
    from biblio.cli import as_dict
    shelf = Shelf.open([bibpath])
    shelf.link_pdf("Hayes2009", HAYES)
    e = shelf.find("Hayes2009")
    assert as_dict(e, shelf, pdf_dir)["pdf"] == str(pdf_dir / HAYES)
    assert as_dict(e, shelf, None)["pdf"] == "" and as_dict(shelf.find("Berm2001"), shelf, pdf_dir)["pdf"] == ""


def test_copies_of_linked_works(more, tmp_path):
    root = tmp_path / "pdfs"
    favorite = "Favorite readings/" + HAYES.split("/")[1]
    for rel in [HAYES, favorite]:
        touch(root, rel)
    more.link_pdf("Hayes2009", HAYES)
    found = pdfs.review(more, root)
    (item,) = found.items
    assert item.rel == favorite and item.copy and item.suggestion.entry.key == "Hayes2009"
    assert (found.new, found.copies, found.count("maybe")) == (0, 1, 0)  # not new work


def test_review_hides_copies_and_y_switches_the_link(bibpath, tmp_path):
    root = review_folder(tmp_path)
    favorite = "Favorite readings/" + HAYES.split("/")[1]
    touch(root, favorite)

    async def go():
        app = BiblioApp(Library.open(bibpath), config=Config(pdf_dir=root))
        async with app.run_test(size=(140, 40)) as pilot:
            screen = await open_review(app, pilot)
            hayes = [i for i in screen.shown if isinstance(i, pdfs.Item) and "Hayes" in i.rel]
            assert sorted(i.level for i in hayes) == ["confident", "maybe"]  # two copies, none linked
            screen.query_one("#pdf-list").highlighted = screen.shown.index(
                next(i for i in hayes if i.level == "confident"))
            await pilot.press("y")
            await pilot.pause()
            assert not any("Hayes" in i.rel for i in screen.shown if isinstance(i, pdfs.Item))  # the twin: a copy
            while screen.filter != "copies":
                await pilot.press("f")
            await pilot.pause()
            (copy,) = screen.shown
            assert copy.copy and copy.rel != app.lib.pdf_of(app.lib.find("Hayes2009"))
            await pilot.press("y")  # this copy instead: the link switches, no question asked
            await pilot.pause()
            assert len(screen.shown) == 1 and screen.shown[0].rel != copy.rel  # the other one is the copy now
            linked = app.lib.pdf_of(app.lib.find("Hayes2009"))
            assert linked == copy.rel
    run(go())


# ---------------------------------------------------------------- new since last time

def test_seen_list_round_trip(tmp_path):
    path = pdfs.seen_file(tmp_path / "state", tmp_path / "Books")
    assert pdfs.load_seen(path) is None  # never scanned
    pdfs.save_seen(path, ["b.pdf", "Phonology/é.pdf"])
    assert pdfs.load_seen(path) == {"b.pdf", "Phonology/é.pdf"}
    assert pdfs.seen_file(tmp_path / "state", tmp_path / "Other") != path  # one list per folder


def test_fresh_pdfs_come_first(more, tmp_path):
    root = tmp_path / "pdfs"
    for rel in [HAYES, KASPAROV, "Chess/New (2026) - Opening.pdf"]:
        touch(root, rel)
    found = pdfs.review(more, root, seen={HAYES, KASPAROV})
    assert found.items[0].rel == "Chess/New (2026) - Opening.pdf" and found.items[0].fresh
    assert [i.rel for i in found.fresh] == ["Chess/New (2026) - Opening.pdf"]
    assert not any(i.fresh for i in pdfs.review(more, root).items)  # nothing known: nothing fresh


def test_start_notice_counts_only_pdfs_added_since_last_time(bibpath, tmp_path):
    root = review_folder(tmp_path)

    async def start() -> list[str]:
        said = []
        app = BiblioApp(Library.open(bibpath), config=Config(pdf_dir=root))
        app.notify = lambda message, **kw: said.append(str(message))
        async with app.run_test(size=(120, 30)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
        return said

    assert asyncio.run(start()) == ["5 PDFs not linked yet · P to review"]  # the first time ever
    assert asyncio.run(start()) == []  # nothing added since: quiet
    touch(root, "Phonology/Bermúdez-Otero (2001) - Underlyingly Nonmoraic Coda Consonants.pdf")
    assert asyncio.run(start()) == ["1 new PDF (1 with a sure match) · P to review"]
    assert asyncio.run(start()) == []  # said once; it stays in P until linked or ignored


EDITIONS = """
@book{Goldsmith1995,
	author       = {Goldsmith, John},
	title        = {The Handbook of Phonological Theory},
	year         = {1995}
}

@book{goldsmith2011handbook,
	author       = {Goldsmith, John and Riggle, Jason and Yu, Alan},
	title        = {The Handbook of Phonological Theory},
	year         = {2011}
}

@book{kager99,
	author       = {Kager, René},
	title        = {Optimality Theory},
	year         = {1999}
}

@book{kager1999optimality,
	author       = {Kager, René},
	title        = {Optimality Theory},
	year         = {1999}
}
"""


def test_the_edition_of_the_files_year_wins_and_ties_are_named(tmp_path):
    p = tmp_path / "ed.bib"
    p.write_text(EDITIONS, encoding="utf-8")
    m = pdfs.Matcher(Shelf.open([p]).entries)
    s = m.suggest("Goldsmith et al. (2011) - The Handbook of Phonological Theory.pdf")
    assert (s.entry.key, s.level, s.others) == ("goldsmith2011handbook", "confident", [])  # not 1995's
    s = m.suggest("Kager (1999) - Optimality Theory.pdf")  # two entries, same year: duplicates?
    assert s.level == "maybe" and {s.entry.key, *s.others} == {"kager99", "kager1999optimality"}
    assert "also fits" in pdfs.ambiguity(s)


def test_twins_name_each_other_and_counts_follow_links(more, tmp_path):
    root = tmp_path / "pdfs"
    favorite = "Favorites/" + HAYES.split("/")[1]
    for rel in [HAYES, favorite]:
        touch(root, rel)
    found = pdfs.review(more, root)
    loser = next(i for i in found.items if i.level == "maybe")
    winner = next(i for i in found.items if i.level == "confident")
    assert loser.suggestion.twin == winner.rel  # same name, other folder: the path tells them apart
    assert found.counts_now(more.links, more.ignored_pdfs) == (0, 0)
    more.link_pdf("Hayes2009", winner.rel)
    more.ignore_pdf(loser.rel)
    assert found.counts_now(more.links, more.ignored_pdfs) == (1, 1)  # as of now, not of the scan
    assert (found.linked, found.ignored) == (0, 0)


# ---------------------------------------------------------------- Crossref (s in P)

GOLDSMITH = "Goldsmith et al. (2011) - The Handbook of Phonological Theory (2nd ed.).pdf"
HANDBOOK = doi.Hit("10.1002/9781444343069", "The Handbook of Phonological Theory",
                   ["Goldsmith", "Riggle", "Yu"], "2011", "", "edited-book")
CHAPTER = doi.Hit("10.1002/9781444343069.ch6", "The Syllable", ["Goldsmith"], "2011",
                  "The Handbook of Phonological Theory", "book-chapter")


def test_crossref_query_and_ranking():
    assert pdfs.crossref_query(GOLDSMITH) == "goldsmith 2011 the handbook of phonological theory"
    assert pdfs.crossref_query("scan0042.pdf") == "scan0042"
    assert pdfs.rank_hits(GOLDSMITH, [CHAPTER, HANDBOOK]) == [HANDBOOK, CHAPTER]  # the book, not a chapter
    assert pdfs.hit_fits(GOLDSMITH, HANDBOOK) and not pdfs.hit_fits(GOLDSMITH, CHAPTER)


def test_crossref_search_reads_the_answer(monkeypatch):
    import json as json_
    sent = {}
    answer = {"message": {"items": [
        {"DOI": "10.1002/9781444343069", "title": ["The Handbook of  Phonological Theory"],
         "editor": [{"family": "Goldsmith"}, {"family": "Riggle"}], "issued": {"date-parts": [[2011, 4]]},
         "type": "edited-book"},
        {"title": ["no DOI: skipped"]},
        {"DOI": "10.1/x", "title": ["Words"], "subtitle": ["A study"], "author": [{"name": "Some Group"}],
         "issued": {"date-parts": [[None]]}, "container-title": ["J"], "type": "journal-article"},
    ]}}

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake(req, timeout):
        sent["url"] = req.full_url
        return Resp(json_.dumps(answer).encode())
    monkeypatch.setattr(doi.urllib.request, "urlopen", fake)
    hits = doi.search("goldsmith 2011 handbook")
    assert "query.bibliographic=goldsmith+2011+handbook" in sent["url"]
    assert hits == [doi.Hit("10.1002/9781444343069", "The Handbook of Phonological Theory",
                            ["Goldsmith", "Riggle"], "2011", "", "edited-book"),
                    doi.Hit("10.1/x", "Words: A study", ["Some Group"], "", "J", "journal-article")]


def test_s_in_review_searches_crossref_adds_and_links(bibpath, tmp_path, monkeypatch):
    from test_tui import CROSSREF  # Nelson2025's BibTeX, as doi.org gives it
    root = review_folder(tmp_path)
    asked = []
    hit = doi.Hit("10.1017/S0952675725100055", "My Great Predecessors", ["Kasparov"], "2003", "", "book")
    monkeypatch.setattr(doi, "search", lambda q: asked.append(q) or [hit])
    monkeypatch.setattr(doi, "fetch", lambda d: CROSSREF)

    async def go():
        app = BiblioApp(Library.open(bibpath), config=Config(pdf_dir=root))
        async with app.run_test(size=(140, 40)) as pilot:
            screen = await open_review(app, pilot)
            rels = [i.rel for i in screen.shown]
            screen.query_one("#pdf-list").highlighted = rels.index(KASPAROV)
            await pilot.press("s")
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert isinstance(app.screen, CrossrefPicker) and asked == ["kasparov 2003 my great predecessors"]
            picker = app.screen
            assert isinstance(picker.focused, OptionList)  # the hit fits the name: the list has the focus
            await pilot.press("up")  # on the first row: back to the search box
            assert isinstance(picker.focused, Input)
            await pilot.press(*" chess", "enter")  # edit the search, ask again
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert asked[-1] == "kasparov 2003 my great predecessors chess"
            await pilot.press("down", "slash")  # / also goes back
            assert isinstance(picker.focused, Input)
            await pilot.press("down", "enter")
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert isinstance(app.screen, ConfirmScreen)  # "Add Nelson2025?"
            await pilot.press("y")
            await pilot.pause()
            assert app.lib.pdf_of(app.lib.find("Nelson2025")) == KASPAROV
    run(go())
    assert Library.open(bibpath).pdfs == {"Nelson2025": KASPAROV}


# ---------------------------------------------------------------- other machines

def test_windows_drops_keep_backslashes(tmp_path, monkeypatch):
    odd = tmp_path / "a\\b.pdf"  # a backslash survives only if the text isn't split POSIX-style
    odd.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(pdfs.sys, "platform", "win32")
    assert pdfs.dropped_paths(f'"{odd}"') == [odd]
    monkeypatch.setattr(pdfs.sys, "platform", "linux")
    assert pdfs.dropped_paths(str(odd)) is None  # unquoted, POSIX splitting eats it (as before, elsewhere)


def test_windows_cloud_files_are_online_only(tmp_path, monkeypatch):
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF-1.4\n")

    class St:
        st_flags = 0
        st_file_attributes = 0x400000  # FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
    monkeypatch.setattr(pdfs.os, "stat", lambda path: St())
    assert pdfs.online_only(p)
    St.st_file_attributes = 0x20  # archive: a local file
    assert not pdfs.online_only(p)


def test_scan_follows_linked_folders_once(tmp_path):
    root = tmp_path / "Books"
    touch(root, HAYES)
    elsewhere = tmp_path / "Papers"
    touch(elsewhere, "Zsiga (2013) - The Sounds of Language.pdf")
    (root / "Linked").symlink_to(elsewhere, target_is_directory=True)
    (elsewhere / "loop").symlink_to(root, target_is_directory=True)  # a loop back to the top
    rels = [f.rel for f in pdfs.scan(root)]
    assert sorted(rels) == sorted([HAYES, "Linked/Zsiga (2013) - The Sounds of Language.pdf"])


def test_links_from_another_library_are_not_listed(tmp_path):
    p = tmp_path / "many.bib"
    p.write_text("\n".join(f"@book{{K{n},\n\tauthor = {{A{n}, B}},\n\ttitle = {{T{n}}},\n\tyear = {{2000}}\n}}\n"
                           for n in range(14)), encoding="utf-8")
    root = tmp_path / "Books"
    touch(root, "mine.pdf")
    shelf = Shelf.open([p])
    shelf.link_pdf("K0", "mine.pdf")
    shelf.link_pdf("K1", "Their folder/1.pdf")
    found = pdfs.review(shelf, root)
    assert found.broken == 1 and not found.foreign  # an ordinary broken link
    for n in range(2, 14):
        shelf.link_pdf(f"K{n}", f"Their folder/{n}.pdf")
    found = pdfs.review(shelf, root)
    assert (found.broken, found.linked, found.foreign) == (13, 1, True)

    async def go():
        app = BiblioApp(shelf, config=Config(pdf_dir=root))
        async with app.run_test(size=(140, 40)) as pilot:
            screen = await open_review(app, pilot)
            assert not any(isinstance(i, pdfs.Item) and i.kind == "broken" for i in screen.shown)
            screen.filter = "gone"
            screen._fill()
            assert sum(1 for i in screen.shown if i.kind == "broken") == 13  # still there, under f
    run(go())


# ---------------------------------------------------------------- L: pick a PDF for an entry

def test_find_files_puts_the_entry_s_pdf_first(tmp_path):
    root = tmp_path / "Books"
    for rel in ["Stress/Ryan (2016) - Phonological Weight.pdf", HAYES,
                "Syntax/Adger (2003) - Core Syntax.pdf"]:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(b"%PDF-1.4\n")
    files = pdfs.scan(root)
    hayes = Shelf([Library.open(_sample(tmp_path))]).find("Hayes2009")
    picks = pdfs.find_files(files, "", hayes)
    assert picks[0].file.rel == HAYES and picks[0].level == pdfs.CONFIDENT
    assert [p.file.rel for p in pdfs.find_files(files, "ryan weight", hayes)] == [
        "Stress/Ryan (2016) - Phonological Weight.pdf"]
    assert [p.file.rel for p in pdfs.find_files(files, "syntax", hayes)] == ["Syntax/Adger (2003) - Core Syntax.pdf"]
    assert "Stress/Ryan (2016) - Phonological Weight.pdf" in [
        p.file.rel for p in pdfs.find_files(files, "phonologcal", hayes)]  # a typo in a long term: fuzzy
    assert pdfs.find_files(files, "'zzz", hayes) == []


def _sample(tmp_path):
    p = tmp_path / "sample.bib"
    p.write_text(SAMPLE, encoding="utf-8")
    return p


def test_L_links_a_searched_pdf_replacing_the_old_one(bibpath, pdf_dir):
    ryan = "Stress/Ryan (2016) - Phonological Weight.pdf"
    (pdf_dir / "Stress").mkdir()
    (pdf_dir / ryan).write_bytes(b"%PDF-1.4\n")
    lib = Library.open(bibpath)
    lib.link_pdf("Hayes2009", ryan)  # the wrong one

    async def go():
        app = BiblioApp(lib, query="@Hayes2009", config=Config(pdf_dir=pdf_dir))
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.pause()
            await pilot.press("L")
            await pilot.pause()
            assert type(app.screen).__name__ == "PdfPicker"
            await pilot.press(*"maximum", "enter")  # one hit: Enter links it
            await pilot.pause()
            assert type(app.screen).__name__ != "PdfPicker"
    run(go())
    assert Library.open(bibpath).pdfs == {"Hayes2009": HAYES}
