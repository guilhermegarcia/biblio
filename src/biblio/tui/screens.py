"""Modal screens: quit, yes/no, add, issues, help."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from .. import AUTHOR, NAME, WEBSITE, __version__
from ..checks import ERROR, INFO, WARNING, Issue

SEVERITY_STYLE = {ERROR: "bold #f7768e", WARNING: "#e0af68", INFO: "#7dcfff"}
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


class AddScreen(ModalScreen[str]):
    """a: ask for a DOI (or a doi.org link). Empty + Enter: BibTeX from the clipboard."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Static("[b]Add an entry[/b]")
            yield Input(placeholder="DOI or doi.org link", id="doi")
            yield Static("[b]Enter[/b] fetch from doi.org · empty [b]Enter[/b]: BibTeX from the clipboard"
                         " · [b]Esc[/b] cancel", classes="dialog-keys")

    def on_mount(self) -> None:
        self.query_one("#doi", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip() or "\0clipboard")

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
        Binding("A", "toggle_accepted", "Show accepted"),
        Binding("escape,q,exclamation_mark", "close", "Close"),
    ]

    def __init__(self, recheck: Callable[[], tuple[list[Issue], int]], edit: Callable[[Issue], None],
                 toggle_accept: Callable[[Issue], str] | None = None):
        super().__init__()
        self.recheck = recheck
        self.edit = edit
        self.toggle_accept = toggle_accept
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
            yield Static("[b]j/k[/b] move · [b]Enter[/b] edit · [b]g[/b] go to entry · "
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
            f"[b]Check[/b] · {self.total} entries · [#f7768e]{counts[ERROR]} errors{mark[ERROR]}[/] · "
            f"[#e0af68]{counts[WARNING]} warnings{mark[WARNING]}[/] · [#7dcfff]{counts[INFO]} info[/]{hidden}"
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


HELP = f"""\
[b $accent]{NAME}[/] [dim]{__version__}[/dim] · a vim-keyed manager for one BibTeX file
[dim]by {AUTHOR} • {WEBSITE} • Built with Claude Code[/dim]

[b]Search[/b] (terms are ANDed, like fzf)
  hayes metrical   fuzzy, over key, authors, title, year, journal
  a:  t:  y:  j:  k:   author · title · year · journal/booktitle · key
  'exact   exact substring      ^Hay   key starts with      @Hayes2009   that key

[b]Keys[/b]
  /  Esc       search box / leave it        j k  gg G          move
                                            ^d ^u  }}  {{        half a screen down / up
  Enter        copy the citation (@key)     y  Y               copy key / whole entry
  e            edit in $EDITOR              a                  add by DOI or clipboard
  dd           delete (asks first)          u  ^r              undo / redo
  !            check: missing fields, typos, duplicates
               (there: Enter edit · g go to · e errors · w warnings · a all · i info
                x accept a warning as fine (or take it back) · A show accepted)
  o            open the DOI / URL           R                  reload from disk
  ,            settings: citation style, .bib files
  ?            this help                    q  ^q              quit (ask / at once)

[b]Marks in the list[/b]
  [bold #f7768e]●[/]  error: a required field is missing (or the entry can't be read)
  [#e0af68]·[/]  warning: a likely typo in a field name, a non-standard type, an odd year, a probable duplicate
     no mark: nothing to fix ([b]![/b] lists everything; [b]i[/b] there adds info notes like "no DOI")

Every change is written to the file at once (only that entry's lines change).
If the file changed on disk (Neovim, git), Biblio refuses to write and offers a reload.
"""


class HelpScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape,q,question_mark", "close", "Close")]

    def compose(self) -> ComposeResult:
        yield Static(HELP, classes="dialog")

    def action_close(self) -> None:
        self.dismiss(None)
