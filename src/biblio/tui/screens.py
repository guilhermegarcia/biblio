"""Modal screens: quit, yes/no, add, issues, help."""

from __future__ import annotations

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
    """!: the check report. j/k move, Enter jumps to the entry, i shows info notes too."""

    BINDINGS = [
        Binding("j,down", "move(1)", "Down", show=False),
        Binding("k,up", "move(-1)", "Up", show=False),
        Binding("enter", "pick", "Go"),
        Binding("i", "toggle_info", "Info"),
        Binding("escape,q,exclamation_mark", "close", "Close"),
    ]

    def __init__(self, issues: list[Issue], total: int):
        super().__init__()
        self.all_issues = issues
        self.total = total
        self.show_info = False
        self.shown: list[Issue] = []

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog issues"):
            yield Static(id="issues-head")
            yield OptionList(id="issues")
            yield Static("[b]j/k[/b] move · [b]Enter[/b] go to entry · [b]i[/b] info notes · "
                         "[b]Esc[/b] close", classes="dialog-keys")

    def on_mount(self) -> None:
        self._fill()
        self.query_one("#issues").focus()

    def _fill(self) -> None:
        self.shown = [i for i in self.all_issues if self.show_info or i.severity != INFO]
        counts = {s: sum(1 for i in self.all_issues if i.severity == s) for s in (ERROR, WARNING, INFO)}
        self.query_one("#issues-head", Static).update(
            f"[b]Check[/b] · {self.total} entries · [#f7768e]{counts[ERROR]} errors[/] · "
            f"[#e0af68]{counts[WARNING]} warnings[/] · [#7dcfff]{counts[INFO]} info[/]"
            + ("" if self.show_info else " [dim](hidden)[/dim]"))
        options = []
        for i in self.shown:
            t = Text(no_wrap=True, overflow="ellipsis")
            t.append(f"{LABEL[i.severity]:<5}", style=SEVERITY_STYLE[i.severity])
            t.append(f"{i.key or '(file)':<24} ", style="bold")
            t.append(i.message)
            t.append(f"  l.{i.line}", style="dim")
            options.append(Option(t))
        ol = self.query_one("#issues", OptionList)
        ol.set_options(options)
        if options:
            ol.highlighted = 0

    def action_move(self, delta: int) -> None:
        ol = self.query_one("#issues", OptionList)
        (ol.action_cursor_down if delta > 0 else ol.action_cursor_up)()

    def action_toggle_info(self) -> None:
        self.show_info = not self.show_info
        self._fill()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.action_pick()

    def action_pick(self) -> None:
        i = self.query_one("#issues", OptionList).highlighted
        if i is not None and i < len(self.shown) and self.shown[i].key:
            self.dismiss(self.shown[i].key)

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
  Enter        copy @key (for Typst)        y  Y               copy key / whole entry
  e            edit in $EDITOR (nvim)       a                  add by DOI or clipboard
  dd           delete (asks first)          u  ^r              undo / redo
  !            check: missing fields, typos, duplicates
  o            open the DOI / URL           R                  reload from disk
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
