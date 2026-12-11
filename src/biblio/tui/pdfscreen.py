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

from .. import pdfs
from ..bibfile import Entry
from ..config import tilde
from ..search import search
from ..text import clean, first_author
from .screens import ConfirmScreen

LABEL = {pdfs.CONFIDENT: ("sure ", "#9ece6a"), pdfs.MAYBE: ("maybe", "#e0af68"), None: ("  –  ", "dim")}
FILTERS = ["all", "sure", "maybe", "no match", "gone"]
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
                         "[b]o[/b] open the PDF · [b]x[/b] ignore · [b]X[/b] ignore its folder · "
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
            out.append(item)
        return out

    def _visible(self, item: pdfs.Item) -> bool:
        if self.filter == "all":
            return True
        if self.filter == "gone":
            return item.kind == "broken"
        return item.kind == "new" and item.level == LEVEL_OF[self.filter]

    def _fill(self, keep: bool = False) -> None:
        ol = self.query_one("#pdf-list", OptionList)
        where = ol.highlighted if keep else None
        items = self._open_items()
        rules = sorted(self.app.lib.ignored_pdfs) if self.show_rules else []
        self.shown = [*rules, *(i for i in items if self._visible(i))]
        new = [i for i in items if i.kind == "new"]
        counts = {lv: sum(1 for i in new if i.level == lv) for lv in LABEL}
        gone = sum(1 for i in items if i.kind == "broken")
        r = self.review
        root = self.app.config.pdf_dir
        head = (f"[b]PDFs to link[/b] · [#9ece6a]{counts[pdfs.CONFIDENT]} sure[/] · "
                f"[#e0af68]{counts[pdfs.MAYBE]} maybe[/] · {counts[None]} no match"
                + (f" · [#f7768e]{gone} gone[/]" if gone else ""))
        if r:
            head += (f"  [dim]{r.total} PDFs in {tilde(root)}: {r.linked} linked, "
                     f"{r.ignored} ignored{' (shown)' if self.show_rules else ''}[/dim]")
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
            t.append("gone  ", "#f7768e")
            t.append(x.folder, "dim")
            t.append(x.name)
            t.append(f"\n      ← {describe(x.entry)}\n      ", "#7aa2f7")
            t.append(f"found at {x.found}: y links it" if x.found
                     else "no PDF of that name in the folder: x drops the link", "dim")
            return Option(t)
        label, style = LABEL[x.level]
        t.append(label + " ", style)
        t.append(x.folder, "dim")
        t.append(x.name)
        s = x.suggestion
        if s:
            t.append(f"\n      → {describe(s.entry)}", "#7aa2f7")
            t.append(f"\n      {s.reason}", "dim")
        else:
            t.append("\n      no match: / picks an entry, a adds one (DOI or BibTeX), x ignores it", "dim")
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

    def action_open(self) -> None:
        x = self._current()
        if not isinstance(x, pdfs.Item):
            return
        path = self.app.config.pdf_dir / x.found if x.kind == "broken" and x.found else x.path
        if not path.is_file():
            self.notify("the PDF isn't there", timeout=1.5)
            return
        self.app.open_pdf(path)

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
            body.append(entry.key, "bold #e0af68")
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
            yield Static("type to search · [b]↓[/b] or [b]Enter[/b] to the list · [b]Enter[/b] picks · "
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
