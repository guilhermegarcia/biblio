"""Ctrl-p: a plain menu (j/k or arrows, Enter, Esc) in place of Textual's command palette,
which makes you search for a command (user's call, 2026-12-08). Theme is a sub-menu that
previews each theme as the cursor moves; Esc puts the old one back.

Copied as is in biblio, conj and lexis (like layout.py): keep the three in step.
The app sets ENABLE_COMMAND_PALETTE = False, binds ctrl+p to push MenuScreen, and lets
no app key through while one of MENU_SCREENS is up (check_action).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option


@dataclass(frozen=True)
class MenuItem:
    label: str
    key: str  # the key that does the same outside the menu ("" if none)
    run: Callable[[], object]


class _ListScreen(ModalScreen[None]):
    WIDTH = 64  # the window's columns; roomy on purpose (user's call)
    DEFAULT_CSS = """
    _ListScreen {
        align: center middle;
        background: $background 60%;
    }
    _ListScreen > #menu-box {
        width: 64;  /* = WIDTH */
        max-width: 95%;
        height: auto;
        max-height: 90%;
        padding: 1 4;
        border: round $accent;
        background: $surface;
    }
    _ListScreen #menu-title {
        padding: 0 2 1 2;
        text-style: bold;
    }
    _ListScreen OptionList, _ListScreen OptionList:focus {
        width: 100%;
        height: auto;
        max-height: 30;
        border: none;
        padding: 0;
        background: transparent;
    }
    _ListScreen OptionList > .option-list--option {
        padding: 0 2;
    }
    _ListScreen OptionList > .option-list--option-highlighted {
        background: $accent 35%;
        text-style: none;
    }
    _ListScreen #menu-keys {
        padding: 1 2 0 2;
        color: $text-muted;
    }
    """
    BINDINGS = [
        Binding("j,down", "move(1)", "Down", show=False),
        Binding("k,up", "move(-1)", "Up", show=False),
        Binding("escape,q,ctrl+p", "close", "Close", show=False),
    ]
    TITLE_TEXT = ""
    KEYS_TEXT = "[b]j k[/b] move · [b]Enter[/b] choose · [b]Esc[/b] close"

    def options(self) -> list[Option]:
        raise NotImplementedError

    def compose(self) -> ComposeResult:
        with Vertical(id="menu-box"):
            yield Static(self.TITLE_TEXT, id="menu-title")
            yield OptionList(*self.options())
            yield Static(self.KEYS_TEXT, id="menu-keys")

    def on_mount(self) -> None:
        self.query_one(OptionList).focus()

    def action_move(self, delta: int) -> None:
        ol = self.query_one(OptionList)
        (ol.action_cursor_down if delta > 0 else ol.action_cursor_up)()

    def action_close(self) -> None:
        self.dismiss(None)


class MenuScreen(_ListScreen):
    TITLE_TEXT = "Menu"

    def __init__(self, items: list[MenuItem]):
        super().__init__()
        self.items = items

    def options(self) -> list[Option]:
        inner = self.WIDTH - 2 - 8 - 4  # border, window padding, row padding
        out = []
        for i in self.items:
            t = Text(i.label.ljust(inner - len(i.key)))
            t.append(i.key, "dim")
            out.append(Option(t))
        return out

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        item = self.items[event.option_index]
        self.dismiss(None)
        self.app.call_later(item.run)  # once the menu is gone: the item may open a screen


class ThemeScreen(_ListScreen):
    """The themes; the highlighted one is applied at once. Enter keeps it, Esc goes back."""

    TITLE_TEXT = "Theme"
    KEYS_TEXT = "[b]j k[/b] preview · [b]Enter[/b] keep · [b]Esc[/b] back"

    def __init__(self, on_pick: Callable[[str], object] | None = None):
        super().__init__()
        self.on_pick = on_pick
        self.before = ""
        self.names: list[str] = []

    def options(self) -> list[Option]:
        self.before = self.app.theme
        self.names = sorted(n for n in self.app.available_themes if n != "textual-ansi")
        return [Option(n) for n in self.names]

    def on_mount(self) -> None:
        ol = self.query_one(OptionList)
        if self.before in self.names:
            ol.highlighted = self.names.index(self.before)
        ol.focus()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        name = self.names[event.option_index]
        if name != self.app.theme:
            self.app.theme = name

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        name = self.names[event.option_index]
        self.app.theme = name
        self.dismiss(None)
        if self.on_pick and name != self.before:
            self.on_pick(name)

    def action_close(self) -> None:
        self.app.theme = self.before
        self.dismiss(None)


MENU_SCREENS = (MenuScreen, ThemeScreen)
