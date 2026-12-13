"""`,`: settings. The citation style, the layout, the .bib files and the PDF folder; also the
first-run screen."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.suggester import Suggester
from textual.widgets import Input, OptionList, RadioButton, RadioSet, Static
from textual.widgets.option_list import Option

from .. import NAME
from ..config import CITE_STYLES, SPLITS, Config, tilde


class PathSuggester(Suggester):
    """Completes folders and files ending in `suffix` (None: folders only), keeping what was
    typed (~ stays ~)."""

    def __init__(self, suffix: str | None = ".bib", base: Path | None = None) -> None:
        super().__init__(use_cache=False, case_sensitive=True)
        self.suffix = suffix
        self.base = base  # paths typed relative to this folder (the PDF folder, when moving a PDF in)

    async def get_suggestion(self, value: str) -> str | None:
        if not value:
            return None
        typed = self.base / value if self.base else Path(value).expanduser()
        folder, stem = (typed, "") if value.endswith("/") else (typed.parent, typed.name)
        try:
            names = sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return None
        for p in names:
            hidden = p.name.startswith(".") and not stem.startswith(".")
            wanted = p.is_dir() or (self.suffix is not None and p.suffix == self.suffix)
            if p.name.startswith(stem) and p.name != stem and not hidden and wanted:
                return value + p.name[len(stem):] + ("/" if p.is_dir() else "")
        return None


class PathInput(Input):
    """Tab takes the suggestion (then Tab again goes on completing)."""

    async def _on_key(self, event: events.Key) -> None:
        if event.key == "tab" and self._suggestion and self._suggestion != self.value:
            event.stop()
            event.prevent_default()
            self.value = self._suggestion
            self.cursor_position = len(self.value)
            return
        await super()._on_key(event)


class SettingsScreen(ModalScreen[Config | None]):
    """Dismisses with the new Config (S, or Ctrl-s from the path box), None on Esc."""

    BINDINGS = [
        # S saves and closes (user's call); in the path box S is a letter, so Ctrl-s too.
        Binding("S", "save", "Save"),
        Binding("ctrl+s", "save", "Save", priority=True),
        Binding("escape", "cancel", "Cancel"),
        # The screen's own Tab: the app refuses its actions while a dialog is up.
        Binding("tab", "focus_step(1)", "Next", show=False),
        Binding("shift+tab", "focus_step(-1)", "Previous", show=False),
    ]

    def __init__(self, config: Config, first_run: bool = False):
        super().__init__()
        self.config = config
        self.first_run = first_run
        self.files: list[Path] = list(config.files)
        presets = list(CITE_STYLES.values())
        self.cite_styles = dict(CITE_STYLES)
        if config.cite not in presets:  # a template written by hand stays a choice
            self.cite_styles["Custom"] = config.cite

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide", id="settings"):
            head = f"[b]Welcome to {NAME}[/b]: choose your bibliography" if self.first_run else "[b]Settings[/b]"
            yield Static(head)
            yield Static("Citation [dim](what Enter copies)[/dim]", classes="settings-label")
            with RadioSet(id="cite"):
                for name, template in self.cite_styles.items():
                    sample = template.replace("{key}", "Hayes2009")
                    yield RadioButton(f"{name:<16} {sample}", value=template == self.config.cite)
            yield Static("Layout", classes="settings-label")
            with RadioSet(id="split"):
                for name, what in SPLITS.items():
                    yield RadioButton(f"{name.capitalize():<16} {what}", value=name == self.config.split)
            yield Static(".bib files [dim](searched together; new entries go to the first)[/dim]",
                         classes="settings-label")
            yield OptionList(id="files")
            yield PathInput(placeholder="add a .bib file: type a path, Tab completes, Enter adds",
                            suggester=PathSuggester(), id="add-file")
            yield Static("PDF folder [dim](o opens an entry's PDF, P links new ones; empty: none)[/dim]",
                         classes="settings-label")
            yield PathInput(tilde(self.config.pdf_dir) if self.config.pdf_dir else "",
                            placeholder="a folder of PDFs: Tab completes", suggester=PathSuggester(None),
                            id="pdf-dir")
            yield Static("[b]Tab[/b] next · in the list: [b]d[/b] remove, [b]K[/b] [b]J[/b] move up / down\n"
                         "[b]S[/b] save and close (in the path box: [b]Ctrl-s[/b]) · [b]Esc[/b] "
                         + ("quit" if self.first_run else "cancel without saving"), classes="dialog-keys")

    def on_mount(self) -> None:
        self._fill()
        self.query_one("#add-file" if self.first_run or not self.files else "#cite").focus()

    def _fill(self, highlight: int | None = None) -> None:
        ol = self.query_one("#files", OptionList)
        options = []
        for n, f in enumerate(self.files):
            t = Text(f"{n + 1}  {tilde(f)}")
            if not f.exists():
                t.append("  (new: created empty)", "dim")
            if n == 0 and len(self.files) > 1:
                t.append("  ← new entries", "dim")
            options.append(Option(t))
        if not options:
            options = [Option(Text("no file yet: add one below", "dim"), disabled=True)]
        ol.set_options(options)
        if self.files:
            ol.highlighted = min(highlight or 0, len(self.files) - 1)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        if event.input.id == "pdf-dir":
            if self._pdf_dir() is not False:
                self.notify("S (or Ctrl-s) saves", timeout=1.5)
            return
        value = event.value.strip()
        if not value:
            return  # nothing to add (S saves)
        path = Path(value).expanduser().resolve()
        if path.is_dir():
            self.notify("that's a folder: give a .bib file", severity="warning")
            return
        if path.suffix != ".bib":
            self.notify("not a .bib file", severity="warning")
            return
        if not path.exists() and not path.parent.is_dir():
            self.notify(f"no such folder: {tilde(path.parent)}", severity="warning")
            return
        if path in self.files:
            self.notify("already in the list", timeout=1.5)
            return
        self.files.append(path)
        event.input.value = ""
        self._fill(len(self.files) - 1)

    def on_key(self, event: events.Key) -> None:
        ol = self.query_one("#files", OptionList)
        if self.focused is not ol or not self.files or ol.highlighted is None:
            return
        i = ol.highlighted
        if event.character in ("d", "x") or event.key == "delete":
            self.files.pop(i)
            self._fill(i)
        elif event.character in ("K", "J"):
            j = i - 1 if event.character == "K" else i + 1
            if 0 <= j < len(self.files):
                self.files[i], self.files[j] = self.files[j], self.files[i]
                self._fill(j)
        elif event.character == "j":
            ol.action_cursor_down()
        elif event.character == "k":
            ol.action_cursor_up()
        else:
            return
        event.stop()

    def _pdf_dir(self) -> Path | None | bool:
        """The PDF folder typed (None: none), or False (with a warning) if it isn't a folder."""
        value = self.query_one("#pdf-dir", Input).value.strip()
        if not value:
            return None
        path = Path(value).expanduser().absolute()  # not resolved: ~/Dropbox stays ~/Dropbox
        if not path.is_dir():
            self.notify(f"PDF folder: no such folder: {value}", severity="warning")
            return False
        return path

    def action_save(self) -> None:
        pending = self.query_one("#add-file", Input).value.strip()
        if pending:
            self.notify("press Enter to add the path first (or clear it)", severity="warning")
            return
        pdf_dir = self._pdf_dir()
        if pdf_dir is False:
            return
        if not self.files:
            self.notify("add at least one .bib file", severity="warning")
            return
        pressed = self.query_one("#cite", RadioSet).pressed_index
        cite = list(self.cite_styles.values())[pressed] if pressed >= 0 else self.config.cite
        for f in self.files:
            if not f.exists():
                f.write_text("", encoding="utf-8")
        chosen = self.query_one("#split", RadioSet).pressed_index
        split = list(SPLITS)[chosen] if chosen >= 0 else self.config.split
        self.dismiss(replace(self.config, files=tuple(self.files), cite=cite, split=split,
                             pdf_dir=pdf_dir))  # keeps the theme and pdf_name

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_focus_step(self, direction: int) -> None:
        (self.focus_next if direction > 0 else self.focus_previous)()


class SetupApp(App[Config | None]):
    """Only the settings screen (first run, or `biblio --settings`). Returns the Config, or None."""

    CSS_PATH = "app.tcss"
    TITLE = NAME

    def __init__(self, config: Config, first_run: bool = True):
        super().__init__()
        self.config = config
        self.first_run = first_run

    def on_mount(self) -> None:
        self.theme = self.config.theme if self.config.theme in self.available_themes else "catppuccin-mocha"
        self.push_screen(SettingsScreen(self.config, first_run=self.first_run), self.exit)
