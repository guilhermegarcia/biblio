"""P: PDFs to link. The folder's unlinked PDFs (pdfs.review), each with the entry it seems
to be; and links whose PDF is gone.

Built like the check panel (IssuesScreen): the app does the writing (`app.link_item`,
`app.add_for_pdf`…); this screen shows what is still open and is refreshed when it
comes back to the front. A rescan runs in the background each time it opens.
"""

from __future__ import annotations

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from .. import doi, pdfs
from ..bibfile import Entry
from ..config import tilde
from ..search import search
from ..text import clean, first_author
from .screens import ConfirmScreen
from .settings import PathInput, PathSuggester

LABEL = {pdfs.CONFIDENT: ("sure ", "#a6e3a1"), pdfs.MAYBE: ("maybe", "#f9e2af"), None: ("  –  ", "dim")}
FILTERS = ["all", "sure", "maybe", "no match", "gone", "copies"]
LEVEL_OF = {"sure": pdfs.CONFIDENT, "maybe": pdfs.MAYBE, "no match": None}


def describe(e: Entry) -> str:
    year = (e.get("year") or "").strip("{} ")
    return f"{e.key} · {first_author(e)} ({year}) · {clean(e.get('title') or '')}"


class PdfScreen(ModalScreen[str]):
    """Dismisses with an entry's key (g: go to it in the list), or "" (Esc)."""

    BINDINGS = [
        Binding("j,down", "move(1)", "Down", show=False),
        Binding("k,up", "move(-1)", "Up", show=False),
        Binding("y", "link", "Link"),
        Binding("slash", "pick", "Other entry"),
        Binding("a", "add", "New entry"),
        Binding("o", "open", "Open"),
        Binding("r", "read", "Read the DOI"),
        Binding("s", "crossref", "Search Crossref"),
        Binding("x", "ignore", "Ignore"),
        Binding("X", "ignore_folder", "Ignore folder"),
        Binding("L", "link_all", "Link all sure"),
        Binding("f", "filter", "Filter"),
        Binding("A", "toggle_rules", "Show ignored"),
        Binding("g", "go", "Go to entry"),
        Binding("escape,q,P", "close", "Close"),
    ]

    def __init__(self, review: pdfs.Review | None, queued: list[pdfs.Item] | None = None):
        super().__init__()
        self.review = review
        self.queued = queued or []  # PDFs from outside the folder (dropped), first in the list
        self.filter = "all"
        self.show_rules = False
        self.scanning = False
        self.shown: list[pdfs.Item | str] = []  # an item, or an ignore rule (A)

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog issues"):
            yield Static(id="pdf-head")
            yield OptionList(id="pdf-list")
            yield Static("[b]y[/b]/[b]Enter[/b] link · [b]/[/b] another entry · [b]a[/b] new entry (DOI, BibTeX) · "
                         "[b]s[/b] search Crossref · [b]o[/b] open the PDF · [b]r[/b] read its DOI · [b]x[/b] ignore · [b]X[/b] ignore its folder · "
                         "[b]L[/b] link all sure · [b]f[/b] filter · [b]A[/b] ignored · [b]g[/b] go to entry · "
                         "[b]Esc[/b] close", classes="dialog-keys")

    def on_mount(self) -> None:
        self.query_one("#pdf-list").focus()
        self.rescan()

    def on_screen_resume(self) -> None:
        self._fill(keep=True)  # back from a dialog: what was linked or ignored is gone

    # ------------------------------------------------------------ the list
    def rescan(self) -> None:
        self.scanning = True
        self._fill(keep=True)
        self.app._scan_pdfs(notice=False)  # calls scanned() when done

    def scanned(self, review: pdfs.Review) -> None:
        self.review = review
        self.scanning = False
        self._fill(keep=True)

    def _open_items(self) -> list[pdfs.Item]:
        """The items still to do, given what was linked or ignored since the scan."""
        lib = self.app.lib
        root = self.app.config.pdf_dir
        linked = {rel for rel, (e, _) in lib.links.items() if e is not None}
        ignored = lib.ignored_pdfs
        out = []
        for item in self.queued + (self.review.items if self.review else []):
            if item.done:
                continue
            if item.kind == "broken":
                if lib.pdf_of(item.entry) != item.rel:
                    continue
            elif not item.outside and (item.rel in linked or pdfs.is_ignored(item.rel, ignored)):
                continue
            if item.kind == "new" and not item.outside:  # again now: its twin may have been linked
                s = item.suggestion
                has = lib.pdf_of(s.entry) if s and s.base == pdfs.CONFIDENT else None
                item.copy = bool(has and has != item.rel and (root / has).is_file())
            out.append(item)
        return out

    def _visible(self, item: pdfs.Item) -> bool:
        if self.filter == "copies" or item.copy:
            return self.filter == "copies" and item.copy
        if self.filter == "all":  # links from another library: under f → gone only
            return not (item.kind == "broken" and self.review is not None and self.review.foreign)
        if self.filter == "gone":
            return item.kind == "broken"
        return item.kind == "new" and item.level == LEVEL_OF[self.filter]

    def _fill(self, keep: bool = False) -> None:
        ol = self.query_one("#pdf-list", OptionList)
        where = ol.highlighted if keep else None
        items = self._open_items()
        rules = sorted(self.app.lib.ignored_pdfs) if self.show_rules else []
        self.shown = [*rules, *(i for i in items if self._visible(i))]
        new = [i for i in items if i.kind == "new" and not i.copy]
        copies = sum(1 for i in items if i.copy)
        fresh = sum(1 for i in new if i.fresh)
        counts = {lv: sum(1 for i in new if i.level == lv) for lv in LABEL}
        gone = sum(1 for i in items if i.kind == "broken")
        r = self.review
        root = self.app.config.pdf_dir
        head = (f"[b]PDFs to link[/b] · " + (f"[b #89dceb]{fresh} new since last time[/] · " if fresh else "")
                + f"[#a6e3a1]{counts[pdfs.CONFIDENT]} sure[/] · "
                f"[#f9e2af]{counts[pdfs.MAYBE]} maybe[/] · {counts[None]} no match"
                + ((f" · [dim]{gone} links to PDFs not in this folder (f)[/dim]" if r and r.foreign
                    else f" · [#f38ba8]{gone} gone[/]") if gone else "")
                + (f" · [dim]{copies} copies of linked works (f)[/dim]" if copies else ""))
        if r:
            n_linked, n_ignored = r.counts_now(self.app.lib.links, self.app.lib.ignored_pdfs)
            head += (f"  [dim]{r.total} PDFs in {tilde(root)}: {n_linked} linked, "
                     f"{n_ignored} ignored{' (shown)' if self.show_rules else ''}[/dim]")
        if self.scanning:
            head += " · [dim]scanning…[/dim]"
        if self.filter != "all":
            head += f" · [b]showing {self.filter} only[/b]"
        self.query_one("#pdf-head", Static).update(head)
        options = [self._option(x, r) for x in self.shown]
        if not options:
            note = "scanning the folder…" if self.scanning and not r else "nothing to link here"
            options = [Option(Text(note, "dim"), disabled=True)]
        ol.set_options(options)
        if self.shown:
            ol.highlighted = min(where, len(self.shown) - 1) if where is not None else 0

    def _option(self, x: pdfs.Item | str, review: pdfs.Review | None) -> Option:
        t = Text(no_wrap=True, overflow="ellipsis")
        if isinstance(x, str):
            n = review.rules.get(x, 0) if review else 0
            t.append("ignored ", "dim")
            t.append(x + (f"  ({n} PDFs)" if x.endswith("/") else ""))
            t.append("\n        x: offer again", "dim")
            return Option(t)
        if x.kind == "broken":
            t.append("gone  ", "#f38ba8")
            t.append(x.folder, "dim")
            t.append(x.name)
            t.append(f"\n      ← {describe(x.entry)}\n      ", "#89b4fa")
            t.append(f"found at {x.found}: y links it" if x.found
                     else "no PDF of that name in the folder: x drops the link", "dim")
            return Option(t)
        s = x.suggestion
        if x.copy:
            t.append("copy  ", "dim")
            t.append(x.folder, "dim")
            t.append(x.name)
            t.append(f"\n      → {describe(s.entry)}", "#89b4fa")
            t.append(f"\n      already linked to {self.app.lib.pdf_of(s.entry)}: y links this copy instead", "dim")
            return Option(t)
        label, style = LABEL[x.level]
        t.append(label + " ", style)
        if x.fresh:
            t.append("new ", "bold #89dceb")
        t.append(x.folder, "dim")
        t.append(x.name)
        if s:
            t.append(f"\n      → {describe(s.entry)}", "#89b4fa")
            t.append(f"\n      {s.reason}", "dim")
            if s.others:
                more = f" and {len(s.others) - 3} more" if len(s.others) > 3 else ""
                t.append(f"\n      also fits {', '.join(s.others[:3])}{more}: y takes the one above, / picks another",
                         "#f9e2af")
            if s.twin:
                t.append(f"\n      {s.twin} fits this entry too: link one, the other becomes a copy", "#f9e2af")
        elif x.doi:
            t.append(f"\n      DOI {x.doi} in the PDF, not in the library: a adds it", "#89b4fa")
        else:
            t.append("\n      no match: / picks an entry, s searches Crossref, a adds one (DOI or BibTeX), "
                     "r reads the PDF for a DOI, x ignores it", "dim")
        if x.doi and s:
            t.append(f" · DOI {x.doi}", "dim")
        if x.orphan_of:
            t.append(f" · was linked to {x.orphan_of} (no such key now)", "dim")
        if x.outside:
            t.append(" · moves into the PDF folder when linked", "dim")
        return Option(t)

    def _current(self) -> pdfs.Item | str | None:
        i = self.query_one("#pdf-list", OptionList).highlighted
        return self.shown[i] if i is not None and i < len(self.shown) else None

    # ------------------------------------------------------------ keys
    def action_move(self, delta: int) -> None:
        ol = self.query_one("#pdf-list", OptionList)
        (ol.action_cursor_down if delta > 0 else ol.action_cursor_up)()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        self.action_link()

    def action_link(self) -> None:
        """y / Enter: link to the suggestion (no suggestion: pick an entry)."""
        x = self._current()
        if not isinstance(x, pdfs.Item):
            return
        if x.kind == "broken":
            if not x.found:
                self.notify("no PDF of that name in the folder: x drops the link", timeout=2)
                return
            self.app.relink(x)
        elif x.suggestion is None:
            self.action_pick()
            return
        else:
            self.app.link_item(x, x.suggestion.entry)
        self._fill(keep=True)

    def action_pick(self) -> None:
        """/: link this PDF to an entry found by searching."""
        x = self._current()
        if not isinstance(x, pdfs.Item) or x.kind != "new":
            return
        info = pdfs.parse_name(x.name)
        query = " ".join(filter(None, [info.surnames[0].split()[-1] if info.surnames else "", info.year]))

        def picked(entry: Entry | None) -> None:
            if entry is not None:
                self.app.link_item(x, entry)
                self._fill(keep=True)
        self.app.push_screen(EntryPicker(self.app.rows, query, f"Link {x.name} to…"), picked)

    def action_add(self) -> None:
        """a: a new entry for this PDF (DOI or BibTeX), linked once it's added."""
        x = self._current()
        if isinstance(x, pdfs.Item) and x.kind == "new":
            self.app.add_for_pdf(x)

    def action_crossref(self) -> None:
        """s: search Crossref for this PDF (authors, year, title from its name); the work
        picked is added from its DOI, as with a, and the PDF linked to it."""
        x = self._current()
        if not isinstance(x, pdfs.Item) or x.kind != "new":
            return

        def picked(found: str | None) -> None:
            if found:
                self.app._add_from(found, x)  # a DOI already in the library: just links it
        self.app.push_screen(CrossrefPicker(x.name), picked)

    def action_open(self) -> None:
        x = self._current()
        if not isinstance(x, pdfs.Item):
            return
        path = self.app.config.pdf_dir / x.found if x.kind == "broken" and x.found else x.path
        if not path.is_file():
            self.notify("the PDF isn't there", timeout=1.5)
            return
        self.app.open_pdf(path)

    def action_read(self) -> None:
        """r: look for a DOI inside the PDF (an online-only file is downloaded: asks)."""
        x = self._current()
        if not isinstance(x, pdfs.Item) or x.kind != "new":
            return
        if pdfs.online_only(x.path):
            self.app.push_screen(
                ConfirmScreen("Download the PDF to read it?",
                              f"{x.name} is online only: reading it downloads it from the cloud."),
                lambda ans: self._read(x) if ans == "y" else None)
        else:
            self._read(x)

    def _read(self, item: pdfs.Item) -> None:
        self.notify(f"reading {item.name}…", timeout=2, markup=False)
        self.run_worker(lambda: self._read_in_thread(item), thread=True, group="read-pdf")

    def _read_in_thread(self, item: pdfs.Item) -> None:
        found = pdfs.doi_in_pdf(item.path)
        self.app.call_from_thread(self._read_done, item, found)

    def _read_done(self, item: pdfs.Item, found: str | None) -> None:
        if not found:
            self.notify(f"no DOI in {item.name}: / picks an entry, a adds one", timeout=3, markup=False)
            return
        item.doi = found
        if (key := self.app._has_doi(found)) is not None:
            entry = self.app.lib.find(key)
            item.suggestion = pdfs.Suggestion(entry, 100, pdfs.CONFIDENT, "its DOI")
            self.notify(f"DOI {found}: {key}, y links it", timeout=3)
        else:
            self.notify(f"DOI {found}: not in the library, a adds it", timeout=3)
        self._fill(keep=True)

    def action_ignore(self) -> None:
        """x: never offer this PDF again; on an ignore rule (A): offer again; on a gone
        link: drop it."""
        x = self._current()
        lib = self.app.lib
        if isinstance(x, str):
            lib.unignore_pdf(x)
            self.notify(f"{x}: offered again (rescanning)", timeout=2)
            self.rescan()
            return
        if x is None:
            return
        if x.kind == "broken":
            lib.unlink_pdf(x.entry.key, x.entry.source)
            self.app._refresh(self.app.current.key if self.app.current else None)
            self.notify(f"{x.entry.key}: link dropped", timeout=2)
        elif x.outside:
            x.done = True  # a dropped file: just leave it where it is
        else:
            lib.ignore_pdf(x.rel)
            self.notify(f"ignored {x.name} (A shows ignored PDFs)", timeout=2)
        self._fill(keep=True)

    def action_ignore_folder(self) -> None:
        x = self._current()
        if not isinstance(x, pdfs.Item) or x.kind != "new" or x.outside:
            return
        if not x.folder:
            self.notify("this PDF isn't in a folder: x ignores it", timeout=2)
            return
        n = sum(1 for i in self._open_items() if i.kind == "new" and i.rel.startswith(x.folder))

        def answer(ans: str) -> None:
            if ans == "y":
                self.app.lib.ignore_pdf(x.folder)
                self.notify(f"ignored {x.folder} (A shows ignored folders)", timeout=2)
                self._fill(keep=True)
        self.app.push_screen(ConfirmScreen(f"Ignore the folder {x.folder}?",
                                           f"Its {n} unlinked PDF{'s' if n != 1 else ''} (and any added later) "
                                           "won't be offered for linking. A shows ignored folders; x there "
                                           "takes it back."), answer)

    def action_link_all(self) -> None:
        """L: link every sure PDF to its entry (asks first)."""
        pairs = [(i, i.suggestion.entry) for i in self._open_items()
                 if i.kind == "new" and not i.outside and i.level == pdfs.CONFIDENT
                 and self.app.lib.pdf_of(i.suggestion.entry) is None]
        if not pairs:
            self.notify("no sure matches left", timeout=1.5)
            return
        body = Text()
        for item, entry in pairs[:30]:
            body.append(entry.key, "bold #f9e2af")
            body.append(f" ← {item.rel}\n")
        if len(pairs) > 30:
            body.append(f"… and {len(pairs) - 30} more", "dim")

        def answer(ans: str) -> None:
            if ans == "y":
                self.app.link_many(pairs)
                self._fill(keep=False)
        self.app.push_screen(ConfirmScreen(f"Link {len(pairs)} PDFs to their entries?", body), answer)

    def action_filter(self) -> None:
        self.filter = FILTERS[(FILTERS.index(self.filter) + 1) % len(FILTERS)]
        self._fill()

    def action_toggle_rules(self) -> None:
        self.show_rules = not self.show_rules
        self._fill()

    def action_go(self) -> None:
        x = self._current()
        if isinstance(x, pdfs.Item):
            entry = x.entry if x.kind == "broken" else (x.suggestion.entry if x.suggestion else None)
            if entry is not None:
                self.dismiss(entry.key)

    def action_close(self) -> None:
        self.dismiss("")


class EntryPicker(ModalScreen[Entry | None]):
    """Search the library and pick an entry: type to search, ↓ or Enter to the list,
    j/k there, Enter picks, Esc cancels."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("j", "move(1)", "Down", show=False),
        Binding("k", "move(-1)", "Up", show=False),
    ]
    SHOWN = 200

    def __init__(self, rows, query: str, title: str):
        super().__init__()
        self.rows = rows
        self.start = query
        self.title_ = title
        self.hits: list[Entry] = []

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide picker"):
            yield Static(Text(self.title_, style="bold"))  # a file name may hold [ ]
            yield Input(self.start, placeholder="search… (same syntax as /)", id="pick-query")
            yield OptionList(id="pick-list")
            yield Static("type to search · [b]↓[/b] or [b]Enter[/b] to the list, [b]↑[/b] or [b]/[/b] back · [b]Enter[/b] picks · "
                         "[b]Esc[/b] cancel", classes="dialog-keys")

    def on_mount(self) -> None:
        self._fill(self.start)
        self.query_one("#pick-query", Input).focus()

    @on(Input.Changed, "#pick-query")
    def _typed(self, event: Input.Changed) -> None:
        self._fill(event.value)

    @on(Input.Submitted, "#pick-query")
    def _submitted(self, event: Input.Submitted) -> None:
        event.stop()
        if len(self.hits) == 1:
            self.dismiss(self.hits[0])
        elif self.hits:
            self.query_one("#pick-list").focus()

    def on_key(self, event) -> None:
        if event.key == "down" and isinstance(self.focused, Input):
            self.query_one("#pick-list").focus()
            event.stop()
        elif isinstance(self.focused, OptionList) and (
                event.key == "slash" or event.key in ("up", "k") and not self.focused.highlighted):
            box = self.query_one("#pick-query", Input)
            box.focus()  # back to the search: ↑ on the first row, or /
            box.call_after_refresh(box.action_end)  # to edit it: focus selects it all
            event.stop()
            event.prevent_default()

    def _fill(self, query: str) -> None:
        self.hits = search(self.rows, query)[:self.SHOWN]
        ol = self.query_one("#pick-list", OptionList)
        ol.set_options(Option(Text(describe(e), no_wrap=True, overflow="ellipsis")) for e in self.hits)
        if self.hits:
            ol.highlighted = 0

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        self.dismiss(self.hits[event.option_index])

    def action_move(self, delta: int) -> None:
        if isinstance(self.focused, OptionList):
            ol = self.query_one("#pick-list", OptionList)
            (ol.action_cursor_down if delta > 0 else ol.action_cursor_up)()

    def action_cancel(self) -> None:
        self.dismiss(None)


class PdfPicker(ModalScreen[str | None]):
    """L: pick a PDF of the folder for an entry. Type to search (fuzzy, folder included),
    ↓ or Enter to the list, j/k there, Enter links, Esc cancels. Dismisses with the PDF's
    path relative to the folder, or None. PDFs whose name fits the entry come first; one
    linked to another entry says so (linking it here doesn't take it from that one)."""

    BINDINGS = EntryPicker.BINDINGS
    SHOWN = 200

    def __init__(self, files: list[pdfs.PdfFile], entry: Entry, current: str | None,
                 linked: dict[str, tuple[Entry | None, str]]):
        super().__init__()
        self.files = files
        self.entry = entry
        self.current = current  # the entry's PDF now, if any
        self.linked = linked  # PDF path → (entry, key), as Shelf.links
        self.hits: list[pdfs.Pick] = []

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide picker"):
            yield Static(Text(f"Link a PDF to {describe(self.entry)}", style="bold", no_wrap=True,
                              overflow="ellipsis"))
            if self.current:
                yield Static(Text.assemble(("now: ", "dim"), self.current), classes="pick-now")
            yield Input(placeholder="search the PDF folder… ('exact)", id="pick-query")
            yield OptionList(id="pick-list")
            yield Static("type to search · [b]↓[/b] or [b]Enter[/b] to the list, [b]↑[/b] or [b]/[/b] back · "
                         "[b]Enter[/b] links (replaces the PDF it has) · [b]Esc[/b] cancel", classes="dialog-keys")

    def on_mount(self) -> None:
        self._fill("")
        self.query_one("#pick-query", Input).focus()

    @on(Input.Changed, "#pick-query")
    def _typed(self, event: Input.Changed) -> None:
        self._fill(event.value)

    @on(Input.Submitted, "#pick-query")
    def _submitted(self, event: Input.Submitted) -> None:
        event.stop()
        if len(self.hits) == 1:
            self.dismiss(self.hits[0].file.rel)
        elif self.hits:
            self.query_one("#pick-list").focus()

    on_key = EntryPicker.on_key
    action_move = EntryPicker.action_move

    def _row(self, pick: pdfs.Pick) -> Text:
        rel = pick.file.rel
        folder, _, name = rel.rpartition("/")
        label, style = LABEL[pick.level]
        t = Text(no_wrap=True, overflow="ellipsis")
        t.append(f"{label} ", style=style if pick.level else "dim")
        if folder:
            t.append(folder + "/", style="dim")
        t.append(name)
        if rel == self.current:
            t.append("  (linked now)", style="#a6e3a1")
        elif (owner := self.linked.get(rel)) and owner[0] is not None:
            t.append(f"  ← {owner[1]}", style="#f9e2af")
        return t

    def _fill(self, query: str) -> None:
        self.hits = pdfs.find_files(self.files, query, self.entry)[:self.SHOWN]
        ol = self.query_one("#pick-list", OptionList)
        ol.set_options(Option(self._row(p)) for p in self.hits)
        if self.hits:
            ol.highlighted = 0

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        self.dismiss(self.hits[event.option_index].file.rel)

    def action_cancel(self) -> None:
        self.dismiss(None)


class CrossrefPicker(ModalScreen[str | None]):
    """Search Crossref for a PDF's work and pick it: dismisses with its DOI, or None (Esc).
    The query starts as the file name gives it (editable: Enter searches again). Hits that
    agree with the name (first author, year, title) are marked ✓ and come first."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("j", "move(1)", "Down", show=False),
        Binding("k", "move(-1)", "Up", show=False),
    ]

    def __init__(self, name: str):
        super().__init__()
        self.pdf_name = name
        self.hits: list[doi.Hit] = []
        self.asked = 0  # the latest search: an older answer arriving late is dropped

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide picker"):
            yield Static(Text(f"Crossref: {self.pdf_name}", style="bold"))
            yield Input(pdfs.crossref_query(self.pdf_name), placeholder="authors, year, title…", id="cr-query")
            yield Static("", id="cr-status", classes="dialog-keys")
            yield OptionList(id="cr-list")
            yield Static("[b]Enter[/b] in the box searches · [b]↓[/b] to the list, [b]↑[/b] or [b]/[/b] back · [b]Enter[/b] adds the work "
                         "and links the PDF · [b]Esc[/b] cancel", classes="dialog-keys")

    def on_mount(self) -> None:
        self.query_one("#cr-query", Input).focus()
        self._search(self.query_one("#cr-query", Input).value)

    @on(Input.Submitted, "#cr-query")
    def _submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._search(event.value)

    def _search(self, query: str) -> None:
        if not query.strip():
            return
        self.asked += 1
        asked = self.asked
        self.query_one("#cr-status", Static).update("searching Crossref…")
        self.run_worker(lambda: self._in_thread(query, asked), thread=True, group="crossref")

    def _in_thread(self, query: str, asked: int) -> None:
        try:
            hits, error = doi.search(query), ""
        except LookupError as e:
            hits, error = [], str(e)
        self.app.call_from_thread(self._show, hits, error, asked)

    def _show(self, hits: list[doi.Hit], error: str, asked: int) -> None:
        if asked != self.asked:
            return
        self.hits = pdfs.rank_hits(self.pdf_name, hits)
        fits = [pdfs.hit_fits(self.pdf_name, h) for h in self.hits]
        status = error or (f"{len(self.hits)} works · ✓ agrees with the file name" if any(fits)
                           else f"{len(self.hits)} works, none clearly this file: edit the search?"
                           if self.hits else "nothing found: edit the search, or Esc and a (BibTeX)")
        self.query_one("#cr-status", Static).update(Text(status))
        ol = self.query_one("#cr-list", OptionList)
        ol.set_options(Option(self._row(h, ok)) for h, ok in zip(self.hits, fits))
        if self.hits:
            ol.highlighted = 0
            if fits[0]:
                ol.focus()

    @staticmethod
    def _row(h: doi.Hit, ok: bool) -> Text:
        t = Text(no_wrap=True, overflow="ellipsis")
        t.append("✓ " if ok else "  ", "#a6e3a1")
        who = (h.authors[0] + (" et al." if len(h.authors) > 2 else f" and {h.authors[1]}"
                               if len(h.authors) == 2 else "")) if h.authors else "?"
        t.append(f"{who} ({h.year or 'n.d.'}) · ")
        t.append(h.title, "bold")
        t.append(f"\n    {' · '.join(filter(None, [h.container, h.kind.replace('-', ' '), h.doi]))}", "dim")
        return t

    def on_key(self, event) -> None:
        if event.key == "down" and isinstance(self.focused, Input) and self.hits:
            self.query_one("#cr-list").focus()
            event.stop()
        elif isinstance(self.focused, OptionList) and (
                event.key == "slash" or event.key in ("up", "k") and not self.focused.highlighted):
            box = self.query_one("#cr-query", Input)
            box.focus()  # back to the search: ↑ on the first row, or /
            box.call_after_refresh(box.action_end)  # to edit it: focus selects it all
            event.stop()
            event.prevent_default()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        self.dismiss(self.hits[event.option_index].doi)

    def action_move(self, delta: int) -> None:
        if isinstance(self.focused, OptionList):
            ol = self.query_one("#cr-list", OptionList)
            (ol.action_cursor_down if delta > 0 else ol.action_cursor_up)()

    def action_cancel(self) -> None:
        self.dismiss(None)


class MoveScreen(ModalScreen[tuple[str, str] | None]):
    """A PDF from outside the PDF folder, about to be linked: where in the folder it goes
    (Tab completes; a new folder is created) and its name (the pdf_name template, editable).
    Dismisses with (folder, name), or None (Esc)."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("ctrl+s", "move", "Move", priority=True),
        Binding("tab", "focus_step(1)", "Next", show=False),
        Binding("shift+tab", "focus_step(-1)", "Previous", show=False),
    ]

    def __init__(self, src, root, folder: str, name: str, key: str):
        super().__init__()
        self.src = src
        self.root = root
        self.folder = folder
        self.name_ = name
        self.key = key

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide", id="move"):
            yield Static(Text(f"Move the PDF into {tilde(self.root)} and link it to {self.key}", style="bold"))
            yield Static(Text(str(self.src), style="dim"))
            yield Static("Folder [dim](in the PDF folder; Tab completes; empty: the top)[/dim]",
                         classes="settings-label")
            yield PathInput(self.folder, suggester=PathSuggester(None, base=self.root), id="move-folder")
            yield Static("Name", classes="settings-label")
            yield Input(self.name_, id="move-name")
            yield Static("[b]Enter[/b] or [b]Ctrl-s[/b] move and link · [b]Tab[/b] next · [b]Esc[/b] cancel",
                         classes="dialog-keys")

    def on_mount(self) -> None:
        self.query_one("#move-folder").focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.action_move()

    def action_move(self) -> None:
        folder = self.query_one("#move-folder", Input).value.strip().strip("/")
        name = self.query_one("#move-name", Input).value.strip()
        if not name or "/" in name:
            self.notify("give a file name (no /)", severity="warning")
            return
        target = (self.root / folder).resolve()
        if not target.is_relative_to(self.root.resolve()):
            self.notify("that folder is outside the PDF folder", severity="warning")
            return
        self.dismiss((folder, name))

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_focus_step(self, direction: int) -> None:
        (self.focus_next if direction > 0 else self.focus_previous)()
