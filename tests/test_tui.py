"""Pilot tests (App.run_test), on the fixture file only."""

import asyncio

import pytest

from biblio import doi
from biblio.bibfile import Library
from biblio.tui.app import BiblioApp
from biblio.tui.screens import ConfirmScreen, IssuesScreen

from conftest import SAMPLE

CROSSREF = ("@article{Nelson_Heinz_2025, title={The blueprint model of production}, volume={42}, "
            "DOI={10.1017/S0952675725100055}, journal={Phonology}, "
            "author={Nelson, Scott and Heinz, Jeffrey}, year={2025}, pages={e12}}")


def keys(app):
    return [e.key for e in app.hits]


def run(coro):
    asyncio.run(coro)


def test_search_and_move(bibpath):
    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(120, 30)) as pilot:
            assert keys(app) == ["Berm2001", "zsiga2013sounds", "Hayes2009"]
            await pilot.press(*"phonotactics")
            await pilot.pause(0.2)
            assert keys(app) == ["Hayes2009"]
            await pilot.press("escape", "slash", "backspace")  # / selects the query
            await pilot.pause(0.2)
            await pilot.press("escape")
            await pilot.pause()
            assert app.current.key == "Berm2001"
            await pilot.press("j")
            assert app.current.key == "zsiga2013sounds"
            await pilot.press("G")
            assert app.current.key == "Hayes2009"
            await pilot.press("g", "g")
            assert app.current.key == "Berm2001"
            await pilot.press("right_curly_bracket")  # } : half a screen down (clamped)
            assert app.current.key == "Hayes2009"
            await pilot.press("left_curly_bracket")
            assert app.current.key == "Berm2001"
    run(go())


def test_letters_are_typed_in_search(bibpath):
    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.press("d", "d", "q", "e", "a")  # commands outside the box; text inside
            await pilot.pause(0.2)
            assert app.query_one("#search").value == "ddqea"
            assert bibpath.read_text(encoding="utf-8") == SAMPLE
    run(go())


def test_delete_then_undo(bibpath):
    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.press("escape", "j")  # zsiga2013sounds
            await pilot.press("d", "d")
            await pilot.pause()
            assert isinstance(app.screen, ConfirmScreen)
            await pilot.press("y")
            await pilot.pause()
            assert "zsiga2013sounds" not in bibpath.read_text(encoding="utf-8")
            assert keys(app) == ["Berm2001", "Hayes2009"]
            await pilot.press("u")
            await pilot.pause()
            assert bibpath.read_text(encoding="utf-8") == SAMPLE
            assert app.current.key == "zsiga2013sounds"
    run(go())


def test_delete_cancel(bibpath):
    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.press("escape", "d", "d")
            await pilot.pause()
            await pilot.press("n")
            await pilot.pause()
            assert bibpath.read_text(encoding="utf-8") == SAMPLE
    run(go())


def test_edit(bibpath, monkeypatch):
    async def go():
        app = BiblioApp(Library.open(bibpath))
        monkeypatch.setattr(app, "_editor", lambda text, name: text.replace("{2001}", "{2002}"))
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.press("escape", "e")
            await pilot.pause(0.2)
            text = bibpath.read_text(encoding="utf-8")
            assert "year         = {2002}" in text and "Berm2001" in text
            assert text.replace("{2002}", "{2001}") == SAMPLE
    run(go())


def test_add_by_doi(bibpath, monkeypatch):
    monkeypatch.setattr(doi, "fetch", lambda d, timeout=15: CROSSREF)

    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.press("escape", "a")
            await pilot.pause()
            await pilot.press(*"10.1017/S0952675725100055", "enter")
            await pilot.pause(0.3)
            assert isinstance(app.screen, ConfirmScreen)
            await pilot.press("y")
            await pilot.pause()
            text = bibpath.read_text(encoding="utf-8")
            assert text.startswith(SAMPLE.rstrip()) and "@article{Nelson2025," in text
            assert app.current.key == "Nelson2025"
    run(go())


def test_add_existing_doi_jumps(bibpath, monkeypatch):
    monkeypatch.setattr(doi, "fetch", lambda d, timeout=15: pytest.fail("should not fetch"))

    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.press("escape", "a")
            await pilot.pause()
            await pilot.press(*"https://doi.org/10.1162/ling.2008.39.3.379", "enter")
            await pilot.pause(0.2)
            assert keys(app) == ["Hayes2009"]
    run(go())


def test_external_change_asks_to_reload(bibpath):
    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(120, 30)) as pilot:
            bibpath.write_text(SAMPLE + "\n% from nvim\n", encoding="utf-8")
            await pilot.press("escape", "d", "d")
            await pilot.pause()
            await pilot.press("y")  # confirm the delete…
            await pilot.pause()
            assert isinstance(app.screen, ConfirmScreen)  # …refused: reload?
            await pilot.press("y")
            await pilot.pause()
            assert "% from nvim" in bibpath.read_text(encoding="utf-8")
            assert len(app.lib.entries) == 3
    run(go())


def test_issues_panel_go(bibpath):
    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.press("escape", "exclamation_mark")
            await pilot.pause()
            assert isinstance(app.screen, IssuesScreen)
            first = app.screen.shown[0]
            await pilot.press("g")
            await pilot.pause()
            assert keys(app) == [first.key]
    run(go())


def test_issues_panel_filters(bibpath):
    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.press("escape", "exclamation_mark")
            await pilot.pause()
            panel = app.screen
            await pilot.press("e")
            assert panel.shown and {i.severity for i in panel.shown} == {"error"}
            await pilot.press("w")
            assert {i.severity for i in panel.shown} <= {"warning"}
            await pilot.press("a")
            assert panel.only == "all" and len(panel.shown) == len(
                [i for i in panel.all_issues if i.severity != "info"])
            await pilot.press("i")
            assert panel.show_info and len(panel.shown) == len(panel.all_issues)
    run(go())


def test_issues_panel_edit_fixes_and_stays(bibpath, monkeypatch):
    async def go():
        app = BiblioApp(Library.open(bibpath))
        fixed = ("@incollection{Berm2001,\n\tauthor       = {Berm{\\'u}dez-Otero, Ricardo},\n"
                 "\ttitle        = {Underlyingly nonmoraic coda consonants},\n"
                 "\tbooktitle    = {Segmental phonology},\n\tpublisher    = {Oxford University Press},\n"
                 "\tyear         = {2001},\n\tpages        = {65--106}\n}")
        monkeypatch.setattr(app, "_editor", lambda text, name: fixed if name == "Berm2001" else None)
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.press("escape", "exclamation_mark")
            await pilot.pause()
            panel = app.screen
            await pilot.press("e")  # errors only: Berm2001 lacks booktitle and publisher
            assert [i.key for i in panel.shown] == ["Berm2001"]
            await pilot.press("enter")
            await pilot.pause()
            assert app.screen is panel  # still in the panel
            assert panel.shown == []  # the error is gone
            assert "Segmental phonology" in bibpath.read_text(encoding="utf-8")
    run(go())


def test_footer_fits_80_columns(bibpath):
    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("escape")
            await pilot.pause()
            from textual.widgets._footer import FooterKey
            right = max(k.region.right for k in app.query(FooterKey))
            assert right <= 80
    run(go())



def test_issues_panel_accept_and_take_back(tmp_path):
    p = tmp_path / "w.bib"
    p.write_text("@other{k1,\n\tauthor       = {A, B},\n\ttitle        = {T},\n\tyear         = {2000}\n}\n",
                 encoding="utf-8")

    async def go():
        app = BiblioApp(Library.open(p))
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.press("escape", "exclamation_mark")
            await pilot.pause()
            panel = app.screen
            assert [i.check for i in panel.shown] == ["type"]
            await pilot.press("x")
            await pilot.pause()
            assert panel.shown == []  # accepted: hidden
            assert app.lib.accepted == {("k1", "type")}
            await pilot.press("A")  # show accepted
            assert [i.accepted for i in panel.shown] == [True]
            await pilot.press("x")  # take it back
            await pilot.pause()
            assert app.lib.accepted == set() and not panel.shown[0].accepted
    run(go())


def test_issues_panel_x_refuses_errors(bibpath):
    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.press("escape", "exclamation_mark")
            await pilot.pause()
            await pilot.press("e", "x")  # errors only, then try to accept
            await pilot.pause()
            assert app.lib.accepted == set() and app.screen.shown
    run(go())


@pytest.mark.parametrize("size", [(80, 24), (118, 46), (160, 50)])
def test_help_fits_the_screen(bibpath, size):
    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=size) as pilot:
            await pilot.press("escape", "question_mark")
            await pilot.pause()
            box = app.screen.query_one(".help")
            assert 0 < box.region.width <= size[0] and 0 < box.region.height <= size[1]
            await pilot.press("j", "escape")
            assert app.screen is app.screen_stack[0]
    run(go())


def test_link_underline_stops_at_the_text():
    import io
    from rich.console import Console
    from biblio.bibfile import parse_entry
    from biblio.tui.view import entry_view
    e = parse_entry("@misc{K,\n\ttitle = {A rather long title so the value column is wide},\n"
                    "\tdoi = {10.1/x},\n\tyear = {2020}\n}")
    console = Console(width=100, file=io.StringIO(), force_terminal=True, color_system="truecolor")
    lines = console.render_lines(entry_view(e), console.options, pad=False)
    doi = next(line for line in lines if "10.1/x" in "".join(s.text for s in line))
    underlined = "".join(s.text for s in doi if s.style and s.style.underline)
    assert underlined == "10.1/x"


NO_DOI = """@unpublished{whatever,
  author = {Doe, Jane},
  title = {A talk with no DOI},
  note = {Handout},
  year = {2025}
}"""


@pytest.mark.parametrize("pasted, added", [
    (NO_DOI, True),                              # a whole entry, several lines: kept whole
    ("10.1162/ling.2008.39.3.379", False),       # a DOI: typed into the box as usual
    (NO_DOI + "\n\n" + NO_DOI.replace("whatever", "other"), False),  # two entries: refused
])
def test_paste_bibtex_into_the_add_box(bibpath, pasted, added):
    from textual import events

    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("escape", "a")
            await pilot.pause()
            box = app.screen.query_one("#doi")
            box.post_message(events.Paste(pasted))
            await pilot.pause()
            if not added:
                if "\n" not in pasted:
                    assert box.value == pasted   # a DOI stays in the box
                else:
                    await pilot.press("ctrl+s")              # two entries: refused at Ctrl-s
                    await pilot.pause()
                    assert app.screen is app.screen_stack[0]  # back, with a warning
                return
            area = app.screen.query_one("#bibtex")       # an editable box first, nothing checked
            assert area.text == pasted and app.focused is area
            area.load_text(area.text.replace("Handout", "Handout, revised"))  # an edit
            await pilot.press("ctrl+s")
            await pilot.pause()
            assert isinstance(app.screen, ConfirmScreen)  # "Add Doe2025?" like a DOI
            await pilot.press("y")
            await pilot.pause()
        text = bibpath.read_text(encoding="utf-8")
        assert "A talk with no DOI" in text and "@unpublished{whatever," in text  # its own key kept
        assert "Handout, revised" in text
    run(go())



def test_pasted_entry_esc_cancels(bibpath):
    from textual import events

    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("escape", "a")
            await pilot.pause()
            app.screen.query_one("#doi").post_message(events.Paste(NO_DOI))
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()
            assert app.screen is app.screen_stack[0]
        assert "A talk with no DOI" not in bibpath.read_text(encoding="utf-8")
    run(go())


def test_dd_in_the_check_panel_deletes_after_asking(bibpath):
    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("escape", "exclamation_mark")
            await pilot.pause()
            panel = app.screen
            await pilot.press("e")                 # errors only: Berm2001
            assert [i.key for i in panel.shown] == ["Berm2001"]
            await pilot.press("d", "d")
            await pilot.pause()
            assert isinstance(app.screen, ConfirmScreen)
            await pilot.press("n")                 # not this time
            await pilot.pause()
            assert app.screen is panel and "Berm2001" in bibpath.read_text(encoding="utf-8")
            await pilot.press("d", "d", "y")
            await pilot.pause()
            assert app.screen is panel and panel.shown == []   # back, re-checked
            assert "Berm2001" not in bibpath.read_text(encoding="utf-8")
            await pilot.press("escape", "u")         # undo, from the main list
            await pilot.pause()
            assert bibpath.read_text(encoding="utf-8") == SAMPLE
    run(go())


def test_highlighted_row_keeps_the_text_colour(bibpath):
    """Textual's focused cursor turns text dark, unreadable on our translucent background."""
    async def go():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test(size=(120, 30)) as pilot:
            results = app.query_one("#results")
            for focus in (app.query_one("#search"), results):
                focus.focus()
                await pilot.pause()
                row = results.get_visual_style("option-list--option-highlighted")
                assert row.foreground == results.styles.color
    run(go())


def test_footer_lets_go_of_its_old_keys(bibpath):
    """Textual's own Footer keeps every key it ever showed (tui/footer.py)."""
    import gc

    def alive():
        gc.collect()
        return sum(type(o).__name__ == "FooterKey" for o in gc.get_objects())

    async def run():
        app = BiblioApp(Library.open(bibpath))
        async with app.run_test() as pilot:
            await pilot.pause(0.3)
            await pilot.press("escape")
            await pilot.pause()
            before = alive()
            for _ in range(20):
                app.refresh_bindings()
                await pilot.pause(0.05)
            assert 0 < alive() <= before + len(app.query("FooterKey"))

    asyncio.run(run())
