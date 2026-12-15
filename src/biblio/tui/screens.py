"""Modal screens: quit, yes/no, add, issues, help."""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from pathlib import Path

from rich import box
from rich.console import Console, Group
from rich.measure import Measurement
from rich.table import Table
from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static, TextArea
from textual.widgets.option_list import Option

from .. import AUTHOR, NAME, WEBSITE, __version__
from ..checks import ERROR, INFO, WARNING, Issue
from ..pdfs import dropped_paths

SEVERITY_STYLE = {ERROR: "bold #f38ba8", WARNING: "#f9e2af", INFO: "#89dceb"}
LABEL = {ERROR: "err", WARNING: "warn", INFO: "info"}


class QuitScreen(ModalScreen[bool]):
    """Asked by q. y / Enter / q again quits; n / Esc stays."""

    BINDINGS = [
        Binding("y,enter,q", "answer(True)", "Quit"),
        Binding("n,escape", "answer(False)", "Stay"),
    ]

    def compose(self) -> ComposeResult:
        yield Static(f"Quit {NAME}?\n\n[b]y[/b] / [b]q[/b] / [b]Enter[/b] quit · [b]n[/b] / [b]Esc[/b] stay",
                     classes="dialog")

    def action_answer(self, quit_: bool) -> None:
        self.dismiss(quit_)


class ConfirmScreen(ModalScreen[str]):
    """A question with one-letter answers. Dismisses with the letter, or "" on Esc."""

    def __init__(self, title: str, body: Text | str = "", choices: str = "yn",
                 labels: dict[str, str] | None = None):
        super().__init__()
        self.title_ = title
        self.body = body
        self.choices = choices
        self.labels = labels or {"y": "yes", "n": "no"}

    def compose(self) -> ComposeResult:
        keys = " · ".join(f"[b]{c}[/b] {self.labels.get(c, c)}" for c in self.choices)
        with Vertical(classes="dialog wide"):
            yield Static(f"[b]{self.title_}[/b]")
            if self.body:
                with VerticalScroll(classes="dialog-body"):
                    yield Static(self.body)
            yield Static(keys + " · [b]Esc[/b] cancel", classes="dialog-keys")

    def on_key(self, event) -> None:
        event.stop()
        if event.key == "escape":
            self.dismiss("")
        elif event.character and event.character in self.choices:
            self.dismiss(event.character)
        elif event.key == "enter" and "y" in self.choices:
            self.dismiss("y")


BIBTEX_START = re.compile(r"@\s*[A-Za-z]+\s*[{(]")
PASTED = "\0bibtex"  # AddScreen's answer for a pasted entry: PASTED + the text
PDFS = "\0pdfs"  # AddScreen's answer for PDF files dropped on it: PDFS + one path per line


class AddInput(Input):
    """The add box. A pasted BibTeX entry is taken whole (Input keeps only a paste's first
    line, which would leave `@article{Key,`)."""

    def _on_paste(self, event: events.Paste) -> None:
        # Textual runs every class's _on_paste in turn: no super() call, or a DOI is
        # pasted twice; prevent_default() keeps Input's own handler from running.
        if self.screen.allow_pdfs and (paths := dropped_paths(event.text or "")):
            event.prevent_default()
            event.stop()
            self.screen.dismiss(PDFS + "\n".join(map(str, paths)))
        elif BIBTEX_START.search(event.text or ""):
            event.prevent_default()
            event.stop()
            self.screen.edit_pasted(event.text)


class AddScreen(ModalScreen[str]):
    """a: a DOI (or a doi.org link), or a pasted BibTeX entry. Empty + Enter: BibTeX from the clipboard.

    A pasted entry opens in an editable box first (user's call): fix it there, then Ctrl-s
    goes on to the usual "Add X?" (formatted, fresh key). Nothing is checked before.
    """

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("ctrl+s", "use_pasted", "Add", priority=True),
    ]

    def __init__(self, value: str = "", title: str = "Add an entry", allow_pdfs: bool = True):
        super().__init__()
        self.value = value
        self.title_ = title
        self.allow_pdfs = allow_pdfs  # PDF files dropped here: answered as PDFS + paths

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Static(Text(self.title_, style="bold"))  # a file name may hold [ ]
            yield AddInput(self.value, placeholder="a DOI or doi.org link, or paste a BibTeX entry"
                           + (", or drop PDFs here" if self.allow_pdfs else ""), id="doi")
            yield Static("[b]Enter[/b] fetch the DOI from doi.org · paste BibTeX: you can edit it first\n"
                         + ("drop PDF files on the window: their entries are found or added, and linked\n"
                            if self.allow_pdfs else "")
                         + "empty [b]Enter[/b]: BibTeX from the clipboard · [b]Esc[/b] cancel",
                         classes="dialog-keys", id="add-keys")

    def on_mount(self) -> None:
        self.query_one("#doi", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip() or "\0clipboard")

    def edit_pasted(self, text: str) -> None:
        """Swap the one-line box for an editable one holding the pasted entry."""
        box = self.query_one("#doi", Input)
        area = TextArea(text.strip("\n"), id="bibtex", soft_wrap=True, show_line_numbers=False)
        box.parent.mount(area, before=box)
        box.remove()
        self.query_one("#add-keys", Static).update(
            "Edit the entry if needed · [b]Ctrl-s[/b] next (shows it as it will be added) · [b]Esc[/b] cancel")
        area.focus()

    def action_use_pasted(self) -> None:
        areas = self.query("#bibtex")
        if areas:
            self.dismiss(PASTED + areas.first(TextArea).text)

    def action_cancel(self) -> None:
        self.dismiss("")


class IssuesScreen(ModalScreen[str]):
    """!: the check report.

    j/k move · Enter edits the entry (back here, refreshed, after :wq) · g goes to it in
    the list · e errors only · w warnings only · a all · i adds info notes.
    """

    BINDINGS = [
        Binding("j,down", "move(1)", "Down", show=False),
        Binding("k,up", "move(-1)", "Up", show=False),
        Binding("enter", "edit", "Edit"),
        Binding("g", "pick", "Go"),
        Binding("e", "only('error')", "Errors"),
        Binding("w", "only('warning')", "Warnings"),
        Binding("a", "only('all')", "All"),
        Binding("i", "toggle_info", "Info"),
        Binding("x", "accept", "Accept"),
        Binding("d", "delete", "Delete"),
        Binding("A", "toggle_accepted", "Show accepted"),
        Binding("escape,q,exclamation_mark", "close", "Close"),
    ]

    def __init__(self, recheck: Callable[[], tuple[list[Issue], int]], edit: Callable[[Issue], None],
                 toggle_accept: Callable[[Issue], str] | None = None,
                 delete: Callable[[Issue], None] | None = None):
        super().__init__()
        self.recheck = recheck
        self.edit = edit
        self.toggle_accept = toggle_accept
        self.delete = delete  # dd: asks first (the app's dialog), then the panel is re-checked
        self.show_accepted = False
        self.all_issues: list[Issue] = []
        self.total = 0
        self.only = "all"  # all · error · warning
        self.show_info = False
        self.shown: list[Issue] = []

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog issues"):
            yield Static(id="issues-head")
            yield OptionList(id="issues")
            yield Static("[b]j/k[/b] move · [b]Enter[/b] edit · [b]dd[/b] delete · [b]g[/b] go to entry · "
                         "[b]e[/b] errors · [b]w[/b] warnings · [b]a[/b] all · [b]i[/b] info · "
                         "[b]x[/b] accept · [b]A[/b] show accepted · [b]Esc[/b] close", classes="dialog-keys")

    def on_mount(self) -> None:
        self.reload()
        self.query_one("#issues").focus()

    def on_screen_resume(self) -> None:
        self.reload(keep=True)  # back from a dialog (e.g. an entry that didn't parse)

    def reload(self, keep: bool = False) -> None:
        self.all_issues, self.total = self.recheck()
        self._fill(keep)

    def _visible(self, i: Issue) -> bool:
        if i.accepted and not self.show_accepted:
            return False
        if self.only != "all":
            return i.severity == self.only
        return self.show_info or i.severity != INFO

    def _fill(self, keep: bool = False) -> None:
        ol = self.query_one("#issues", OptionList)
        where = ol.highlighted if keep else None
        self.shown = [i for i in self.all_issues if self._visible(i)]
        self.several = len({i.file for i in self.all_issues}) > 1
        live = [i for i in self.all_issues if not i.accepted]
        counts = {s: sum(1 for i in live if i.severity == s) for s in (ERROR, WARNING, INFO)}
        n_accepted = len(self.all_issues) - len(live)
        mark = {ERROR: "", WARNING: "", INFO: ""}
        if self.only != "all":
            mark[self.only] = " ◂"
        hidden = " [dim](hidden)[/dim]" if self.only == "all" and not self.show_info else ""
        self.query_one("#issues-head", Static).update(
            f"[b]Problems in the library[/b] · {self.total} entries · [#f38ba8]{counts[ERROR]} errors{mark[ERROR]}[/] · "
            f"[#f9e2af]{counts[WARNING]} warnings{mark[WARNING]}[/] · [#89dceb]{counts[INFO]} info[/]{hidden}"
            + (f" · [dim]{n_accepted} accepted" + (" (shown)" if self.show_accepted else "") + "[/dim]"
               if n_accepted else "")
            + ("" if self.only == "all" else f" · [b]showing {self.only}s only[/b]"))
        options = []
        for i in self.shown:
            t = Text(no_wrap=True, overflow="ellipsis", style="dim" if i.accepted else "")
            t.append(f"{'✓' if i.accepted else LABEL[i.severity]:<5}",
                     style="dim" if i.accepted else SEVERITY_STYLE[i.severity])
            t.append(f"{i.key or '(file)':<24} ", style="bold")
            t.append(i.message + (" (accepted)" if i.accepted else ""))
            t.append(f"  {Path(i.file).name + ':' if self.several else 'l.'}{i.line}", style="dim")
            options.append(Option(t))
        ol.set_options(options)
        if options:
            # after a fix, the fixed issue is gone: stay at the same row (the next issue)
            ol.highlighted = min(where, len(options) - 1) if where is not None else 0

    def _current(self) -> Issue | None:
        i = self.query_one("#issues", OptionList).highlighted
        return self.shown[i] if i is not None and i < len(self.shown) else None

    def action_move(self, delta: int) -> None:
        ol = self.query_one("#issues", OptionList)
        (ol.action_cursor_down if delta > 0 else ol.action_cursor_up)()

    def action_only(self, severity: str) -> None:
        self.only = severity
        self._fill()

    def action_toggle_info(self) -> None:
        self.only = "all"
        self.show_info = not self.show_info
        self._fill()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        self.action_edit()

    def action_edit(self) -> None:
        issue = self._current()
        if issue is None or not issue.key:
            self.notify("nothing to edit here (a file-level note)", timeout=1.5)
            return
        self.edit(issue)
        self.reload(keep=True)

    def action_delete(self) -> None:
        """dd: delete the entry this issue is about (the app asks first; u undoes it later)."""
        if self.delete is None or not self.app._second_of("d"):
            return
        issue = self._current()
        if issue is None or not issue.key:
            self.notify("nothing to delete here (a file-level note)", timeout=1.5)
            return
        self.delete(issue)

    def action_accept(self) -> None:
        """x: accept this warning (it's fine), or take an accepted one back."""
        issue = self._current()
        if issue is None or self.toggle_accept is None:
            return
        self.notify(self.toggle_accept(issue), timeout=2)
        self.reload(keep=True)

    def action_toggle_accepted(self) -> None:
        self.show_accepted = not self.show_accepted
        self._fill()

    def action_pick(self) -> None:
        issue = self._current()
        if issue and issue.key:
            self.dismiss(issue.key)

    def action_close(self) -> None:
        self.dismiss("")


BORDER = "#6c7086"
KEY = "bold #f9e2af"
GROUP = "#89b4fa"


def _table(title: str, head: tuple[str, ...], groups: list[tuple[str, list[tuple[str, str]]]]) -> Table:
    """A bordered table; each group's rows end with a line. An empty group name: no group column."""
    grouped = any(name for name, _ in groups)
    t = Table(title=f"[b]{title}[/b]", title_justify="left", box=box.ROUNDED, border_style=BORDER,
              header_style="dim", show_header=bool(head), expand=False, padding=(0, 1))
    if grouped:
        t.add_column(style=GROUP, no_wrap=True)
    for n, h in enumerate(head):
        t.add_column(h, style=KEY if n == 0 else "", no_wrap=n == 0)
    for name, rows in groups:
        for i, row in enumerate(rows):
            t.add_row(*((name if i == 0 else "",) if grouped else ()), *row)
        t.add_section()
    return t


MENU_STYLE = "bold #fab387"  # the one key worth remembering: highlighted, on top
KEYS = _table("Keys", (), [
    (Text("Menu", MENU_STYLE), [(Text("Ctrl-p", MENU_STYLE), Text("menu: theme, settings…", "bold"))]),
    ("Move", [("j k  ↓ ↑", "down / up"), ("gg  G", "top / bottom"), ("^d ^u  } {", "half a screen")]),
    ("Search", [("/", "search box"), ("Esc", "leave it")]),
    ("Copy", [("Enter", "the citation (style: ,)"), ("y", "the key"), ("Y", "the whole entry")]),
    ("Change", [("e", "edit in $EDITOR"), ("a", "add (DOI or BibTeX)"),
                ("dd", "delete (asks first)"), ("u  ^r", "undo / redo")]),
    ("More", [("!", "library problems (below)"), ("o", "open the PDF (else DOI / URL)"),
              ("O", "open the DOI / URL"), ("L", "link a PDF to this entry"),
              ("P", "PDFs to link (below)"), ("R", "reload from disk"),
              (", (comma)", "settings (style, layout…)"), ("?", "this help"),
              ("q  ^q", "quit (asks / at once)")]),
])
SEARCH = _table("Search", (), [("", [
    ("hayes metrical", "fuzzy, all terms"),
    ("a: t: y:", "author, title, year"),
    ("j: k:", "journal, key"),
    ("'exact", "exact substring"),
    ("^Hay", "key starts with"),
    ("@Hayes2009", "that key"),
    ("@Hayes", "no such key: as ^Hayes"),
    ("+pdf  -pdf", "has a PDF / has none"),
])])
CHECK = _table("Problems in the library (!)", (), [("", [
    ("Enter", "edit, then come back"),
    ("dd", "delete the entry (asks)"),
    ("g", "go to it in the list"),
    ("e  w  a", "errors · warnings · all"),
    ("i", "add info notes"),
    ("x", "accept a warning (again: undo)"),
    ("A", "show accepted ones"),
])])
PDF_KEYS = _table("PDFs to link (P)", (), [("", [
    ("y  Enter", "link to the suggestion"),
    ("/", "link to another entry"),
    ("a", "add a new entry, link it"),
    ("s", "search Crossref, add, link"),
    ("o  r", "open the PDF · read its DOI"),
    ("x  X", "ignore it · its whole folder"),
    ("L", "link every sure match"),
    ("f  A", "filter (copies too) · ignored"),
    ("g", "go to the entry"),
    ("drop files", "on the window: found or added"),
])])
MARKS = _table("Marks in the list", (), [("", [
    (Text("●", SEVERITY_STYLE[ERROR]), "error: required field missing"),
    (Text("·", SEVERITY_STYLE[WARNING]), "warning: typo, odd type, duplicate…"),
    (Text("▪", "#89dceb"), "has a PDF (o opens it)"),
])])


def help_view(wide: bool) -> Group:
    head = Text.from_markup(
        f"[bold #fab387]{NAME}[/] [dim]{__version__}[/dim] · a vim-keyed manager for BibTeX files\n"
        f"[dim]by {AUTHOR} • {WEBSITE}[/dim]\n")
    foot = Text("\nEvery change is written at once; only that entry's lines change. If a file changed\n"
                "on disk (Neovim, git), Biblio refuses to write and offers a reload.", "dim")
    right = Group(SEARCH, CHECK, PDF_KEYS, MARKS)
    if wide:
        grid = Table.grid(padding=(0, 2))
        grid.add_row(KEYS, right)
        return Group(head, grid, foot)
    return Group(head, KEYS, right, foot)


class HelpScreen(ModalScreen[None]):
    BINDINGS = [
        Binding("escape,q,question_mark", "close", "Close"),
        Binding("j,down", "scroll(1)", "Down", show=False),
        Binding("k,up", "scroll(-1)", "Up", show=False),
    ]

    def compose(self) -> ComposeResult:
        # A scroll container can't size itself to its content: measure the tables with Rich.
        screen_w, screen_h = self.app.size
        console = Console(width=max(40, screen_w - 10), color_system=None, file=io.StringIO())
        view = help_view(wide=True)  # side by side if it fits, else one under the other
        width = Measurement.get(console, console.options, view).maximum
        if width + 10 > screen_w:
            view = help_view(wide=False)
            width = Measurement.get(console, console.options, view).maximum
        height = len(console.render_lines(view, console.options.update_width(width), pad=False))
        box_ = VerticalScroll(classes="dialog help")
        box_.styles.width = min(width + 8, screen_w - 2)  # padding 3 + border 1, each side
        box_.styles.height = min(height + 4, screen_h - 2)
        with box_:
            yield Static(view)

    def action_scroll(self, rows: int) -> None:
        self.query_one(VerticalScroll).scroll_relative(y=rows, animate=False)

    def action_close(self) -> None:
        self.dismiss(None)
