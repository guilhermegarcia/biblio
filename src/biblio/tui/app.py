"""Textual TUI: search on top, matches on the left, the entry on the right."""

from __future__ import annotations

import subprocess
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from rich.console import Group
from rich.text import Text
from textual import events, on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.timer import Timer
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from .. import NAME, config as settings, doi, pdfs, system
from ..bibfile import SPECIAL, DuplicateKey, Entry, ExternalChange, Library, parse, parse_entry
from ..config import Config
from ..shelf import Shelf
from ..checks import check_entry, check_library
from ..format import prepare
from ..search import index, search
from ..text import clean, first_author
from .footer import KeyFooter
from .layout import latin
from .view import entry_view
from .screens import PASTED, PDFS, SEVERITY_STYLE, AddScreen, ConfirmScreen, HelpScreen, IssuesScreen, QuitScreen
from .menu import MenuItem, MenuScreen, ThemeScreen
from .pdfscreen import MoveScreen, PdfPicker, PdfScreen
from .settings import SettingsScreen

CHORD_TIMEOUT = 0.8  # seconds allowed between the two keys of gg / dd
THEME = "catppuccin-mocha"  # Textual's built-in port of Catppuccin (the user's terminal and nvim theme)
SHOWN = 400  # matches listed at most (the count says how many there are)
TYPING_ACTIONS = {"focus_search", "leave_search", "menu", "hard_quit"}


class SearchInput(Input):
    """The search box. PDF files dropped on the window while it has the focus (the terminal
    pastes their paths) go to the app, not into the query."""

    def _on_paste(self, event: events.Paste) -> None:
        # No super(): Textual runs each class's _on_paste itself (see AddInput).
        if paths := pdfs.dropped_paths(event.text or ""):
            event.prevent_default()
            event.stop()
            self.app.drop_pdfs(paths)
PDF_STYLE = "#89dceb"  # the list's mark for an entry with a PDF


class BiblioApp(App):
    TITLE = NAME
    CSS_PATH = "app.tcss"
    ENABLE_COMMAND_PALETTE = False  # Ctrl-p is our plain menu (menu.py), not a search box
    # The footer shows only /, moves, ^p and ? (user's call): ? lists every key.
    BINDINGS = [
        Binding("slash", "focus_search", "Search", key_display="/"),
        Binding("escape", "leave_search", "Leave search", show=False),
        Binding("j,down", "move(1)", "Move", key_display="j/k/gg/G"),
        Binding("k,up", "move(-1)", "Up", show=False),
        # Half a screen, as vim's ^d/^u; } and { (paragraph jumps in vim) do the same here.
        Binding("ctrl+d,right_curly_bracket", "half_page(1)", "Half page down", show=False),
        Binding("ctrl+u,left_curly_bracket", "half_page(-1)", "Half page up", show=False),
        Binding("g", "top", "Top", show=False),
        Binding("G", "bottom", "Bottom", show=False),
        Binding("enter", "cite", "Cite", key_display="⏎", show=False),
        Binding("y", "copy_key", "Key", show=False),
        Binding("Y", "copy_entry", "Entry", show=False),
        Binding("e", "edit", "Edit", show=False),
        Binding("a", "add", "Add", show=False),
        Binding("d", "delete", "Delete", key_display="dd", show=False),
        Binding("u", "undo", "Undo", show=False),
        Binding("ctrl+r", "redo", "Redo", show=False),
        Binding("exclamation_mark", "issues", "Check", key_display="!", show=False),
        Binding("o", "open", "Open", show=False),
        Binding("O", "open_web", "Open the DOI / URL", show=False),
        Binding("P", "pdfs", "PDFs to link", show=False),
        Binding("L", "link_pdf", "Link a PDF", show=False),
        Binding("R", "reload", "Reload", show=False),
        Binding("comma", "settings", "Settings", key_display=",", show=False),
        Binding("ctrl+p", "menu", "Menu", key_display="^p"),
        Binding("question_mark", "help", "Help", key_display="?"),
        Binding("q", "ask_quit", "Quit", show=False),
        Binding("ctrl+q", "hard_quit", "Quit", show=False, priority=True),
    ]

    def __init__(self, lib: Library | Shelf, query: str = "", config: Config | None = None,
                 files_from_config: bool = False):
        super().__init__()
        self.lib = lib if isinstance(lib, Shelf) else Shelf([lib])
        self.config = config or Config()
        self.files_from_config = files_from_config  # False: -f or $BIBLIO_FILE chose them
        self.initial_query = query
        self.rows = index(self.lib.entries, self._has_pdf)
        self.hits: list[Entry] = []
        self.current: Entry | None = None
        self._debounce: Timer | None = None
        self._chord: tuple[str, float] | None = None
        self._touched: list[str] = []  # key each undoable change was about (cursor after u)
        self._untouched: list[str] = []  # the same for redo
        self.pdf_review: pdfs.Review | None = None  # the last scan of the PDF folder
        self._pdf_folder = ""  # where the last PDF moved in went (the move dialog's default)
        self._seen: set[str] | None = None  # PDFs seen in the folder by the last session
        self._seen_loaded = False  # read once, at the session's first scan

    # ------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        with Horizontal(id="top"):
            yield Static(NAME, id="brand")
            yield SearchInput(placeholder="search… (a: t: y: j: k:  'exact  ^key  @key)", id="search")
            yield Static(id="count")
        with Horizontal(id="body"):
            yield OptionList(id="results")
            with VerticalScroll(id="side"):
                yield Static(id="preview")
                yield Static(id="entry-issues")
        yield KeyFooter(compact=True, show_command_palette=False)

    def _set_window_title(self) -> None:
        """Name the terminal window after the app (OSC 2), not the shell command."""
        if self._driver is not None and not self.is_headless:
            self._driver.write(f"\x1b]2;{NAME}\x07")

    def on_mount(self) -> None:
        self.theme = self.config.theme if self.config.theme in self.available_themes else THEME
        self._apply_split()
        self._set_window_title()
        box = self.query_one("#search", Input)
        if self.initial_query:
            box.value = self.initial_query
        self.run_search(self.initial_query)
        self.call_after_refresh(self._scan_pdfs)  # it would hold up the first screen
        if self.initial_query:
            self.query_one("#results").focus()
        else:
            box.focus()

    # ------------------------------------------------------------ search
    @on(Input.Changed, "#search")
    def _typed(self, event: Input.Changed) -> None:
        if self._debounce:
            self._debounce.stop()
        self._debounce = self.set_timer(0.08, lambda: self.run_search(event.value))

    @on(Input.Submitted, "#search")
    def _submitted(self, event: Input.Submitted) -> None:
        if self._debounce:
            self._debounce.stop()
        self.run_search(event.value)
        self.query_one("#results").focus()

    def on_key(self, event) -> None:
        if event.key == "down" and self.focused is self.query_one("#search"):
            self.query_one("#results").focus()
            event.stop()

    def run_search(self, text: str, keep: str | None = None) -> None:
        self.show_hits(search(self.rows, text), keep)

    def show_hits(self, hits: list[Entry], keep: str | None = None) -> None:
        self.hits = hits
        try:
            results = self.query_one("#results", OptionList)
        except NoMatches:  # the debounce timer fired while the list isn't there (start, exit)
            return
        results.set_options(self._option(e) for e in hits[:SHOWN])
        total = len(self.lib.entries)
        n = len(hits)
        self.query_one("#count", Static).update(
            f"[dim]{n}/{total}[/dim]" + (f" [dim](first {SHOWN})[/dim]" if n > SHOWN else ""))
        if not hits:
            self.current = None
            self._render()
            return
        idx = 0
        if keep:
            idx = next((i for i, e in enumerate(hits[:SHOWN]) if e.key == keep), 0)
        results.highlighted = idx
        self.show(hits[idx])

    def _option(self, e: Entry) -> Option:
        t = Text(no_wrap=True, overflow="ellipsis")
        severities = {i.severity for i in check_entry(e, self.lib.accepted) if not i.accepted}
        if "error" in severities:
            t.append("● ", style=SEVERITY_STYLE["error"])
        elif "warning" in severities:
            t.append("· ", style=SEVERITY_STYLE["warning"])
        else:
            t.append("  ")
        t.append("▪ " if self._has_pdf(e) else "  ", style=PDF_STYLE)
        t.append(f"{e.key:<24.24}", style="#f9e2af")
        t.append(f" {(e.get('year') or '').strip('{}'):>4.4} ", style="#a6e3a1")
        t.append(f"{first_author(e):<20.20} ", style="#89b4fa")
        t.append(clean(e.get("title") or ""))
        return Option(t)

    @on(OptionList.OptionHighlighted, "#results")
    def _highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if 0 <= event.option_index < len(self.hits):
            self.show(self.hits[event.option_index])

    @on(OptionList.OptionSelected, "#results")
    def _selected(self, event: OptionList.OptionSelected) -> None:
        self.action_cite()

    def show(self, entry: Entry) -> None:
        self.current = entry
        self._render()

    def _render(self) -> None:
        preview = self.query_one("#preview", Static)
        issues_box = self.query_one("#entry-issues", Static)
        e = self.current
        if e is None:
            preview.update("[dim]no match[/dim]")
            issues_box.update("")
            return
        preview.update(entry_view(e, self._pdf(e)))
        issues = check_entry(e, self.lib.accepted)
        t = Text()
        for i in issues:
            if i.accepted:
                t.append(f"✓ {i.message} (accepted)\n", "dim")
                continue
            t.append("● ", SEVERITY_STYLE[i.severity])
            t.append(i.message + "\n")
        where = f"{e.source.name}, line {e.line}" if self.lib.several and e.source else f"line {e.line}"
        t.append(where, "dim")
        issues_box.update(t)
        self.query_one("#side", VerticalScroll).scroll_home(animate=False)

    def _refresh(self, keep: str | None = None) -> None:
        """After a write: re-index, rerun the search, keep the cursor on `keep`."""
        self.rows = index(self.lib.entries, self._has_pdf)
        self.run_search(self.query_one("#search", Input).value, keep=keep)

    # ------------------------------------------------------------ PDFs
    def _has_pdf(self, e: Entry) -> bool:
        return self.config.pdf_dir is not None and self.lib.pdf_of(e) is not None

    def _pdf(self, e: Entry) -> pdfs.Located | None:
        """The entry's linked PDF (None without a PDF folder or a link)."""
        return pdfs.locate(self.config.pdf_dir, self.lib.pdf_of(e))

    @work(thread=True, exclusive=True, group="pdfs")
    def _scan_pdfs(self, notice: bool = True) -> None:
        """Scan the PDF folder (names only) in the background; tell if there's something new."""
        root = self.config.pdf_dir
        if root is None or not root.is_dir():
            return
        seen_file = pdfs.seen_file(settings.state_dir(), root)
        if not self._seen_loaded:  # what the last session saw: the rest is fresh
            self._seen, self._seen_loaded = pdfs.load_seen(seen_file), True
        try:
            files = pdfs.scan(root)
            found = pdfs.review(self.lib, root, files, seen=self._seen)
        except OSError as err:
            self.call_from_thread(self.notify, f"can't scan the PDF folder: {err}", severity="warning")
            return
        try:
            pdfs.save_seen(seen_file, (f.rel for f in files))
        except OSError:
            pass  # only the "new since last time" count suffers
        self.call_from_thread(self._pdfs_scanned, found, notice)

    def _pdfs_scanned(self, found: pdfs.Review, notice: bool) -> None:
        self.pdf_review = found
        screen = next((s for s in self.screen_stack if isinstance(s, PdfScreen)), None)
        if screen is not None:
            screen.scanned(found)
        if notice:
            self._pdf_notice(found)

    def _pdf_notice(self, found: pdfs.Review) -> None:
        """At start: PDFs added since the last session (first time ever: all unlinked ones),
        and links to a missing PDF. Nothing to say: no notice."""
        plural = lambda n, word: f"{n} {word}{'s' if n != 1 else ''}"  # noqa: E731
        parts = []
        if self._seen is None:
            if found.new:
                parts.append(f"{plural(found.new, 'PDF')} not linked yet")
        elif fresh := found.fresh:
            sure = sum(1 for i in fresh if i.level == pdfs.CONFIDENT)
            parts.append(f"{plural(len(fresh), 'new PDF')}" + (f" ({sure} with a sure match)" if sure else ""))
        if found.foreign:  # said once, on the first scan of this folder here: then f → gone in P
            if self._seen is None:
                parts.append(f"{plural(found.broken, 'link')} in the sidecar point to PDFs this folder "
                             "doesn't have (another library?)")
        elif found.broken:
            parts.append(f"{plural(found.broken, 'link')} to a missing PDF")
        if parts:
            self.notify(" · ".join(parts) + " · P to review", timeout=6)

    def action_pdfs(self) -> None:
        """P: the PDFs in the folder that no entry links to yet."""
        root = self.config.pdf_dir
        if root is None:
            self.notify("no PDF folder yet: choose one in the settings (,)", timeout=3)
            return
        if not root.is_dir():
            self.notify(f"PDF folder not found: {settings.tilde(root)}", severity="warning")
            return
        self._open_pdf_screen()

    def action_link_pdf(self) -> None:
        """L: pick a PDF of the folder (fuzzy search) for the highlighted entry."""
        e = self.current
        root = self.config.pdf_dir
        if e is None:
            return
        if root is None:
            self.notify("no PDF folder yet: choose one in the settings (,)", timeout=3)
            return
        if not root.is_dir():
            self.notify(f"PDF folder not found: {settings.tilde(root)}", severity="warning")
            return
        try:
            files = pdfs.scan(root)  # names only: ~40 ms for 1,700 PDFs
        except OSError as err:
            self.notify(f"can't scan the PDF folder: {err}", severity="warning")
            return
        if not files:
            self.notify(f"no PDFs in {settings.tilde(root)}", timeout=3)
            return
        current = self.lib.pdf_of(e)
        self.push_screen(PdfPicker(files, e, current, self.lib.links),
                         lambda rel: self._link_picked(e, rel, current) if rel else None)

    def _link_picked(self, e: Entry, rel: str, current: str | None) -> None:
        if rel == current:
            self.notify(f"{e.key}: already linked to that PDF", timeout=2)
            return
        others = [key for path, (entry, key) in self.lib.links.items()
                  if path == rel and entry is not None and key != e.key]
        self.lib.link_pdf(e.key, rel, e.source)
        self._refresh(e.key)
        note = f" (also linked to {', '.join(others)})" if others else ""
        self.notify(f"linked {e.key} ← {rel.rpartition('/')[2]}{note}", timeout=3, markup=False)

    def open_pdf(self, path: Path) -> None:
        system.open_url(str(path))
        if pdfs.online_only(path):
            self.notify("opening it: the cloud copy downloads first", timeout=3)

    def link_item(self, item: pdfs.Item, entry: Entry) -> bool:
        """Link a PDF of the review list to `entry`. True when done now; False when a file
        from outside the folder waits on the move dialog (linked after it)."""
        if item.outside:
            self._move_in(item, entry)
            return False
        self.lib.link_pdf(entry.key, item.rel, entry.source)
        self._refresh(self.current.key if self.current else None)
        self.notify(f"linked {entry.key} ← {item.name}", timeout=2, markup=False)
        return True

    def _move_in(self, item: pdfs.Item, entry: Entry) -> None:
        """Move a PDF from outside into the folder (the dialog: folder, name), then link it."""
        root = self.config.pdf_dir

        def moved(answer: tuple[str, str] | None) -> None:
            if answer is None:
                return
            folder, name = answer
            try:
                rel = pdfs.move_into(item.path, root, folder, name)
            except (OSError, ValueError) as err:
                self.notify(f"not moved: {err}", severity="error")
                return
            self._pdf_folder = folder
            item.rel, item.path, item.outside = rel, root / rel, False
            self.link_item(item, entry)
        self.push_screen(MoveScreen(item.path, root, self._pdf_folder,
                                    pdfs.target_name(entry, self.config.pdf_name), entry.key), moved)

    def drop_pdfs(self, paths: list[Path]) -> None:
        """PDF files dropped on the window (or in the add box): found or added, and linked."""
        root = self.config.pdf_dir
        if root is None or not root.is_dir():
            self.notify("choose a PDF folder in the settings (,) first: linked PDFs live there",
                        severity="warning", timeout=4)
            return
        n = len(paths)
        self.notify(f"reading {n} PDF{'s' if n != 1 else ''}…", timeout=2)
        self._read_dropped(paths)

    @work(thread=True, exclusive=True, group="drop")
    def _read_dropped(self, paths: list[Path]) -> None:
        items = pdfs.items_for(paths, self.lib, self.config.pdf_dir)
        self.call_from_thread(self._dropped, items, len(paths))

    def _dropped(self, items: list[pdfs.Item], n: int) -> None:
        if not items:
            self.notify("already linked" if n == 1 else "all already linked", timeout=2)
            return
        if len(items) == 1:
            item = items[0]
            s = item.suggestion
            if s and s.reason == "its DOI":  # the PDF's DOI is in the library
                self.link_item(item, s.entry)
                return
            if item.doi and s is None:  # a DOI the library doesn't have: fetch it
                self.notify(f"fetching {item.doi}…", timeout=2)
                self._fetch(item.doi, item)
                return
        self._open_pdf_screen(items)

    def _open_pdf_screen(self, queued: list[pdfs.Item] | None = None) -> None:
        screen = next((s for s in self.screen_stack if isinstance(s, PdfScreen)), None)
        if screen is not None:  # dropped on the open list: add them to it
            screen.queued = (queued or []) + screen.queued
            screen._fill()
            return
        self.push_screen(PdfScreen(self.pdf_review, queued), lambda key: self._jump(key) if key else None)

    def on_paste(self, event: events.Paste) -> None:
        """PDF files dropped while the list (not a text box) has the focus."""
        if self.screen is self.screen_stack[0] and (paths := pdfs.dropped_paths(event.text or "")):
            event.stop()
            self.drop_pdfs(paths)

    def link_many(self, pairs: list[tuple[pdfs.Item, Entry]]) -> None:
        self.lib.link_pdfs([(entry, item.rel) for item, entry in pairs])
        self._refresh(self.current.key if self.current else None)
        self.notify(f"linked {len(pairs)} PDFs", timeout=2)

    def relink(self, item: pdfs.Item) -> None:
        """A link whose PDF is gone, to the file of the same name found elsewhere."""
        self.lib.link_pdf(item.entry.key, item.found, item.entry.source)
        self._refresh(self.current.key if self.current else None)
        self.notify(f"{item.entry.key} → {item.found}", timeout=2, markup=False)

    def add_for_pdf(self, item: pdfs.Item) -> None:
        """a in the PDF list: add an entry (DOI or BibTeX) and link the PDF to it."""
        self.push_screen(AddScreen(item.doi or "", f"Add an entry for {item.name}", allow_pdfs=False),
                         lambda value: self._add_from(value, item))

    def _unlink(self, e: Entry) -> None:
        self.lib.unlink_pdf(e.key, e.source)
        self._refresh(e.key)
        self.notify(f"{e.key}: PDF unlinked (P offers it again)", timeout=2)

    # ------------------------------------------------------------ writing
    def _change(self, action, *args, about: str, keep: str | None = None, done: str = "") -> bool:
        """An undoable change about entry `about` (u puts the cursor back on it)."""
        if self._write(action, *args, keep=keep, done=done):
            self._touched.append(about)
            self._untouched.clear()
            return True
        return False

    def _write(self, action, *args, keep: str | None = None, done: str = "") -> bool:
        try:
            action(*args)
        except ExternalChange as err:
            self.push_screen(
                ConfirmScreen(f"{Path(str(err)).name} changed on disk",
                              "It was edited outside Biblio (Neovim, git…). Nothing was written.\n"
                              "Reload it? (Your last action is lost; redo it after the reload.)",
                              "yn", {"y": "reload", "n": "keep this view"}),
                lambda ans: self.action_reload() if ans == "y" else None)
            return False
        except DuplicateKey as err:
            self.notify(f"key {err} is already in the file", severity="error")
            return False
        except (ValueError, KeyError) as err:
            self.notify(f"not saved: {err}", severity="error")
            return False
        self._refresh(keep)
        if done:
            self.notify(done, timeout=2)
        return True

    def action_delete(self) -> None:
        e = self.current
        if not e or not self._second_of("d"):
            return
        self._confirm_delete(e)

    def _confirm_delete(self, e: Entry) -> None:
        body = Text(f"{first_author(e)} ({(e.get('year') or '').strip('{}')}). {clean(e.get('title') or '')}")
        self.push_screen(ConfirmScreen(f"Delete {e.key}?", body),
                         lambda ans: self._change(self.lib.delete, e.key, e.source, about=e.key,
                                                  done=f"deleted {e.key} (u: undo)")
                         if ans == "y" else None)

    def action_undo(self) -> None:
        if not self.lib.can_undo:
            self.notify("nothing to undo", timeout=1.5)
            return
        key = self._touched[-1] if self._touched else None
        if self._write(self.lib.undo, keep=key, done="undone"):
            if self._touched:
                self._untouched.append(self._touched.pop())

    def action_redo(self) -> None:
        if not self.lib.can_redo:
            self.notify("nothing to redo", timeout=1.5)
            return
        key = self._untouched[-1] if self._untouched else None
        if self._write(self.lib.redo, keep=key, done="redone"):
            if self._untouched:
                self._touched.append(self._untouched.pop())

    def action_reload(self) -> None:
        keep = self.current.key if self.current else None
        self.lib.reload()
        self._touched.clear()
        self._untouched.clear()
        self._refresh(keep)
        names = ", ".join(lib.path.name for lib in self.lib.libraries)
        self.notify(f"reloaded {names}", timeout=2)

    # ------------------------------------------------------------ edit in $EDITOR
    def _editor(self, text: str, name: str) -> str | None:
        """Open `text` in $VISUAL/$EDITOR (else nvim, vim…); return what was saved, None if unchanged."""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / f"{name}.bib"
            path.write_text(text + "\n", encoding="utf-8")
            with self.suspend():
                subprocess.run([*system.editor(), str(path)], check=False)
            self._set_window_title()
            new = path.read_text(encoding="utf-8").strip()
        return None if new == text.strip() else new

    def action_edit(self) -> None:
        if self.current:
            self._edit(self.current.key, self.current.text, self.current.source)

    def _edit(self, key: str, text: str, source: Path | None = None) -> None:
        new = self._editor(text, key)
        if new is None:
            self.notify("no change", timeout=1.5)
            return
        entry = parse_entry(new)
        if entry.error:
            self.push_screen(
                ConfirmScreen("The entry doesn't parse", f"{entry.error}\n\n{new}", "en",
                              {"e": "edit again", "n": "discard"}),
                lambda ans: self._edit(key, new, source) if ans == "e" else None)
            return
        self._change(self.lib.replace, key, new, source, about=entry.key, keep=entry.key,
                     done=f"saved {entry.key}")

    # ------------------------------------------------------------ add
    def action_add(self) -> None:
        self.push_screen(AddScreen(), self._add_from)

    def _add_from(self, value: str, pdf: pdfs.Item | None = None) -> None:
        """What the add box answered. `pdf`: a PDF to link to the entry once it's added."""
        if not value:
            return
        if value.startswith(PASTED):
            self._propose_pasted(value[len(PASTED):], pdf=pdf)
            return
        if value.startswith(PDFS):
            self.drop_pdfs([Path(p) for p in value[len(PDFS):].splitlines() if p])
            return
        if value == "\0clipboard":
            text = system.paste()
            if text is None:
                self.notify("no clipboard tool found (wl-paste, xclip or xsel)", severity="warning")
                return
            self._propose_pasted(text, "on the clipboard", pdf=pdf)
            return
        found = doi.extract(value)
        if not found:
            self.notify("that doesn't look like a DOI (10.xxxx/…)", severity="warning")
            return
        if dup := self._has_doi(found):
            if pdf is not None:
                self.link_item(pdf, self.lib.find(dup))
                return
            self.notify(f"already in the file: {dup}", severity="warning")
            self._jump(dup)
            return
        self.notify(f"fetching {found}…", timeout=2)
        self._fetch(found, pdf)

    @work(thread=True, exclusive=True, group="doi")
    def _fetch(self, found: str, pdf: pdfs.Item | None = None) -> None:
        try:
            text = doi.fetch(found)
        except LookupError as err:
            self.call_from_thread(self.notify, str(err), severity="error")
            return
        self.call_from_thread(self._propose, text, False, pdf)

    def _has_doi(self, value: str) -> str | None:
        value = value.lower()
        for e in self.lib.entries:
            d = (e.get("doi") or "").lower().removeprefix("https://doi.org/")
            if d and d == value:
                return e.key
        return None

    def _propose_pasted(self, text: str, where: str = "in what you pasted", pdf: pdfs.Item | None = None) -> None:
        """Pasted BibTeX: one entry, proposed like a DOI's (formatted, fresh key, y/e/n)."""
        entries = [b for b in parse(text) if isinstance(b, Entry) and b.type not in SPECIAL]
        if not entries:
            self.notify(f"no BibTeX entry {where}", severity="warning")
        elif len(entries) > 1:
            self.notify(f"{len(entries)} entries {where}: add them one at a time", severity="warning")
        else:
            self._propose(entries[0].text, keep_key=True, pdf=pdf)

    def _propose(self, text: str, keep_key: bool = False, pdf: pdfs.Item | None = None) -> None:
        """A new entry, formatted, for y/e/n. `keep_key`: pasted, so its own key if free."""
        try:
            entry_text = prepare(text, self.lib.keys(), keep_key=keep_key)
        except ValueError as err:
            self.notify(f"can't read that BibTeX: {err}", severity="error")
            return
        entry = parse_entry(entry_text)
        notes = [i.message for i in check_entry(entry) if i.severity != "info"]
        wanted = parse_entry(text.strip()).key
        if keep_key and wanted and wanted != entry.key and wanted in self.lib.keys():
            notes.insert(0, f"the key {wanted} is taken: using {entry.key} (e to change it)")
        if dup := self._has_doi(entry.get("doi") or ""):
            notes.insert(0, f"same DOI as {dup}")
        if pdf is not None:
            notes.append(f"the PDF {pdf.name} will be linked to it")
        body = Group(entry_view(entry), Text("\n" + "\n".join("● " + n for n in notes), "#f9e2af")) \
            if notes else entry_view(entry)
        self.push_screen(
            ConfirmScreen(f"Add {entry.key}" + (f" to {self.lib.path.name}?" if self.lib.several else "?"), body, "yen", {"y": "add", "e": "edit first", "n": "cancel"}),
            lambda ans: self._add_answer(ans, entry_text, pdf))

    def _add_answer(self, ans: str, entry_text: str, pdf: pdfs.Item | None = None) -> None:
        if ans == "e":
            new = self._editor(entry_text, parse_entry(entry_text).key) or entry_text
            if parse_entry(new).error:
                self.notify("the edited entry doesn't parse; not added", severity="error")
                return
            entry_text = new
        elif ans != "y":
            return
        key = parse_entry(entry_text).key
        box = self.query_one("#search", Input)
        box.value = ""  # show the new entry at the top (newest first)
        if self._change(self.lib.append, entry_text, about=key, keep=key, done=f"added {key}") and pdf is not None:
            if (entry := self.lib.find(key)) is not None:
                self.link_item(pdf, entry)

    # ------------------------------------------------------------ issues, open, copy
    def action_issues(self) -> None:
        self.push_screen(IssuesScreen(lambda: (check_library(self.lib), len(self.lib.entries)),
                                      self._edit_issue, self._toggle_accept, self._delete_issue),
                         lambda key: self._jump(key) if key else None)

    def _toggle_accept(self, issue) -> str:
        """x in the check panel: accept a warning (or take the mark back). Returns a message."""
        if issue.severity == "error":
            return "errors can't be accepted: fix them (Enter edits the entry)"
        if issue.check == "duplicate":
            if issue.accepted:
                self.lib.unmark_distinct(issue.key, issue.other)
                return f"{issue.key} and {issue.other}: flagged again as possible duplicates"
            self.lib.mark_distinct(issue.key, issue.other, issue.file or None)
            return f"{issue.key} and {issue.other}: kept as distinct"
        if issue.accepted:
            self.lib.unaccept(issue.key, issue.check, issue.file or None)
            return f"{issue.key or 'file'}: flagged again"
        self.lib.accept(issue.key, issue.check, issue.file or None)
        return f"{issue.key or 'file'}: accepted"

    def _delete_issue(self, issue) -> None:
        """dd in the check panel: the entry the issue is about, asked like dd in the list."""
        entry = self.lib.find(issue.key, issue.file or None)
        if entry is not None:
            self._confirm_delete(entry)

    def _edit_issue(self, issue) -> None:
        """Edit the entry an issue is about (from the check panel)."""
        entry = self.lib.find(issue.key, issue.file or None)
        if entry is not None:
            self._edit(entry.key, entry.text, entry.source)

    def _jump(self, key: str) -> None:
        box = self.query_one("#search", Input)
        box.value = f"@{key}"
        if self._debounce:
            self._debounce.stop()
        self.run_search(box.value)
        self.query_one("#results").focus()

    def action_open(self) -> None:
        """o: the entry's PDF; without one, its DOI or URL."""
        e = self.current
        if not e:
            return
        pdf = self._pdf(e)
        if pdf is None:
            self.action_open_web()
        elif not pdf.exists:
            self.notify(f"PDF not found: {pdf.rel} (P to fix the link; O opens the DOI / URL)",
                        severity="warning", markup=False)
        else:
            self.open_pdf(pdf.path)

    def action_open_web(self) -> None:
        """O: the entry's DOI or URL, even when it has a PDF."""
        e = self.current
        if not e:
            return
        d = e.get("doi")
        url = f"https://doi.org/{d.removeprefix('https://doi.org/')}" if d else clean(e.get("url") or "")
        if not url:
            self.notify("no DOI or URL", timeout=1.5)
            return
        system.open_url(url)

    def action_cite(self) -> None:
        if self.current:
            cite = self.config.citation(self.current.key)
            self._to_clipboard(cite)
            self.notify(f"copied {cite}", timeout=1.5, markup=False)

    def action_copy_key(self) -> None:
        if self.current:
            self._to_clipboard(self.current.key)
            self.notify(f"copied {self.current.key}", timeout=1.5)

    def action_copy_entry(self) -> None:
        if self.current:
            self._to_clipboard(self.current.text)
            self.notify(f"copied the {self.current.key} entry", timeout=1.5)

    def _to_clipboard(self, text: str) -> None:
        if not system.copy(text):
            self.copy_to_clipboard(text)  # OSC 52: the terminal's clipboard

    # ------------------------------------------------------------ motions, focus, quit
    def _second_of(self, key: str) -> bool:
        """True when `key` completes a chord (gg, dd); otherwise remember it as the first key."""
        now = time.monotonic()
        if self._chord and self._chord[0] == key and now - self._chord[1] < CHORD_TIMEOUT:
            self._chord = None
            return True
        self._chord = (key, now)
        return False

    def action_half_page(self, direction: int) -> None:
        rows = max(1, self.query_one("#results", OptionList).size.height // 2)
        self.action_move(rows * direction)

    def action_move(self, delta: int) -> None:
        results = self.query_one("#results", OptionList)
        if not results.option_count:
            return
        if abs(delta) == 1:  # wraps around like OptionList's own keys
            (results.action_cursor_down if delta > 0 else results.action_cursor_up)()
            return
        # Repeated cursor_down calls in one tick move a single row: set the target directly.
        current = results.highlighted or 0
        results.highlighted = max(0, min(results.option_count - 1, current + delta))

    def action_top(self) -> None:
        if self._second_of("g"):
            self.query_one("#results", OptionList).action_first()

    def action_bottom(self) -> None:
        self.query_one("#results", OptionList).action_last()

    def action_focus_search(self) -> None:
        box = self.query_one("#search", Input)
        box.focus()
        box.select_all()

    def action_leave_search(self) -> None:
        if isinstance(self.focused, Input):
            self.query_one("#results").focus()

    # ------------------------------------------------------------ menu (Ctrl-p)
    def action_menu(self) -> None:
        self.push_screen(MenuScreen([
            MenuItem("Settings", ",", self.action_settings),
            MenuItem("Check the library for problems", "!", self.action_issues),
            *([MenuItem(f"Link a PDF to {self.current.key}", "L", self.action_link_pdf)]
              if self.current is not None and self.config.pdf_dir is not None else []),
            MenuItem("Link PDFs", "P", self.action_pdfs),
            *([MenuItem(f"Unlink the PDF of {self.current.key}", "", lambda e=self.current: self._unlink(e))]
              if self.current is not None and self._has_pdf(self.current) else []),
            MenuItem("Theme", "", self.action_theme),
            MenuItem("Reload", "R", self.action_reload),
            MenuItem("Help", "?", self.action_help),
            MenuItem("Quit", "q", self.action_ask_quit),
        ]))

    def action_theme(self) -> None:
        self.push_screen(ThemeScreen(on_pick=lambda name: self._save_config(
            replace(self.config, theme=name), f"theme {name} saved")))

    # ------------------------------------------------------------ settings
    def action_settings(self) -> None:
        self.push_screen(SettingsScreen(self.config), self._settings_saved)

    def _save_config(self, new: Config, done: str = "") -> bool:
        try:
            settings.save(new)
        except OSError as err:
            self.notify(f"settings not saved: {err}", severity="error")
            return False
        self.config = new
        if done:
            self.notify(done, timeout=2)
        return True

    def _apply_split(self) -> None:
        self.query_one("#body").set_class(self.config.split == "horizontal", "stacked")

    def _settings_saved(self, new: Config | None) -> None:
        if new is None:
            return
        old = self.config
        if not self._save_config(new):
            return
        self._apply_split()
        if new.files == old.files:
            if new.pdf_dir != old.pdf_dir:
                self.pdf_review = None
                self._seen, self._seen_loaded = None, False  # another folder: its own seen list
                self._refresh(self.current.key if self.current else None)
                self._scan_pdfs()
            self.notify(f"saved {settings.tilde(settings.config_path())}", timeout=2)
            return
        if not self.files_from_config:
            self.notify("saved; this session keeps the files from -f / $BIBLIO_FILE", timeout=4)
            return
        try:
            shelf = Shelf.open(new.files)
        except (OSError, UnicodeDecodeError) as err:
            self.notify(f"saved, but can't open: {err}", severity="error")
            return
        keep = self.current.key if self.current else None
        self.lib = shelf
        self._touched.clear()
        self._untouched.clear()
        self._refresh(keep)
        n = len(new.files)
        self.notify(f"saved · {n} file{'s' if n > 1 else ''}, {len(shelf.entries)} entries", timeout=3)

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    def action_hard_quit(self) -> None:
        self.exit()

    def action_ask_quit(self) -> None:
        self.push_screen(QuitScreen(), lambda quit_: self.exit() if quit_ else None)

    async def on_event(self, event) -> None:
        """Non-Latin keyboard layouts: a command key acts as the Latin key in its place."""
        if isinstance(event, events.Key):
            typing = isinstance(self.focused, Input)
            event = latin(event, plain=not typing) or event
        await super().on_event(event)

    def check_action(self, action: str, parameters: tuple) -> bool | None:
        if self.screen is not self.screen_stack[0]:
            return action == "hard_quit"  # a dialog is up: only its own keys
        if action in {"edit", "delete", "cite", "open", "open_web"} and self.current is None:
            return False
        if isinstance(self.focused, Input) and action not in TYPING_ACTIONS:
            return False
        return True
