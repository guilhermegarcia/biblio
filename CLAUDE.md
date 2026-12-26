# biblio: notes for Claude

**Biblio** (command `biblio`, import package and repo `biblio`, PyPI distribution `biblio-tui`),
by Guilherme D. Garcia: a Textual TUI plus a `-p`/`-j`/`--check` CLI for BibTeX files (one or several, searched together).
The user's file is `~/Repos/typst/references.bib`, set in `~/.config/biblio/config.toml`. It is a sibling of conj and lexis
(`~/Repos/conj`, `~/Repos/lexis`): same app skeleton (`QuitScreen`, `check_action` +
`TYPING_ACTIONS`, `_second_of` chords, catppuccin-mocha with live theme preview, OSC 2 window
title, compact footer within 80 columns, `tui/layout.py` copied as is). Keep them in step.
`tui/footer.py` (`KeyFooter`, same file in all the sibling apps) replaces Textual's
`Footer`, which keeps every key it ever showed: a leak at each `refresh_bindings` or focus change (tested). It also empties a Textual cache that keeps
the drawn lines of the last 1024 widgets, gone or not (30 MB in conj).
`tui/lean.py` (same file in all the sibling apps; user, 2026-12-25): the TUI starts itself
again, once, with `MallocSpaceEfficient=1`, which macOS's malloc reads only as a program starts. After some use
it takes 62 MB, not 75, for about 35 ms at start. Hence no heavy import at the top of `cli.py`, and a lazy
`__version__` (`__init__.py`); both tested. Measure with the physical footprint, not RSS.
User-facing docs: README.md. This file records decisions and pitfalls.

## Decisions (user, 2026-12-07; don't relitigate)

- **Built because** cobib (own YAML database) and bibtui (no vim keys, not remappable)
  didn't fit a hand-curated, git-tracked `.bib` the user also edits in Neovim (`<leader>T`).
- **Surgical writes.** Untouched entries keep their exact bytes; git diffs show only the
  entry changed. The real file mixes BibDesk style (majority) and bibtex-tidy style (~700 lines):
  never normalize the file as a whole.
- **Edited entries are saved as typed** in `$EDITOR`. Only *new* entries (DOI,
  clipboard) are formatted (`format.py`): tab, field padded to 12, ` = `, braces, no comma
  after the last field, canonical field order, keys `SurnameYEAR` + b, c… (the file's majority: 4283 of 6090).
  Exception (user's call, 2026-12-08): a *pasted* entry keeps its own key if usable and free
  (`prepare(keep_key=True)`; the user may have typed it in the edit box); a DOI's always gets
  `SurnameYEAR`. A taken key falls back to `SurnameYEAR`, with a note in the Add dialog.
- **Saving is immediate** (atomic temp file + `os.replace`, mode kept). `u`/`Ctrl-r` undo
  through whole-text snapshots in `Library` (exact bytes). Before every write the file's
  sha256 is compared with the loaded one; a mismatch raises `ExternalChange` and the
  TUI offers a reload. Never write over an outside change.
- **Search is in-app** (rapidfuzz), fzf-like: terms ANDed; `a: t: y: j: k:`, `'exact`,
  `^keyprefix`, `@key` (exact key; if none, keys starting with it, as `^`: user's call, 2026-12-08). Terms ≤ 5 letters match exactly (`pater` fuzzy hit 892 entries);
  longer ones use `partial_ratio` ≥ 85 (≤ 8 letters) or 80. Ranking bonus: first
  author's surname > key prefix > any author. Empty query: newest (end of file) first.
- **Name:** `biblio`. PyPI `biblio` and `bibtui` are taken: the distribution is `biblio-tui`
  (user's call, 2026-12-07); `version("biblio-tui")` in `__init__.py` must match it.
- **Public and generic (user's call, 2026-12-07).** Nothing may depend on the author's machine:
  no personal default path. The file is `-f` > `$BIBLIO_FILE` > `file` in `config.toml`
  (`config.py`, XDG) > the only `.bib` in the cwd > an error that says how to set it.
  `cite` in the config is the template Enter copies (`{key}`, filled with `str.replace`, not
  `format`: LaTeX braces); default `@{key}`. OS differences (clipboard, opening links, editor
  fallback) live in `system.py`: pbcopy / wl-copy / xclip / xsel / clip.exe, then OSC 52.
- **Several files, merged view (user's call, 2026-12-07).** `shelf.py`: `Shelf` holds one
  `Library` per file and offers the app the same interface. `Library` stays single-file
  (surgical writes, sha256 guard, sidecar, its own undo). Entries carry `source` (their path);
  writes take it, because a key may exist in two files (that is a `duplicate-key` error).
  New entries go to the first file. One undo history across files (`Shelf._history`).
  `Issue.file` is the full path; the sidecar mark goes to the entry's file.
- **Settings screen (user's call, 2026-12-07):** `,` (`tui/settings.py`): citation style
  (Typst / LaTeX / Pandoc presets; a hand-written template shows as Custom) and the file list
  (`PathInput`: Tab completes folders and .bib files; `d` removes, `K`/`J` reorder).
  `S` saves and closes (user's call, 2026-12-08; Enter on an empty path no longer saves);
  in the path box `S` is a letter (Textual skips printable bindings in an Input), so Ctrl-s too.
  `biblio --settings` opens it alone (the user couldn't find `,`). It also runs alone on first run (`SetupApp`) when nothing names a file and stdin/stdout are
  a terminal. Config key `files` (list); `file` (one) still read. `config.save` writes TOML by
  hand (json.dumps strings are valid TOML), paths with `~`. The screen binds its own
  Tab: the app's `check_action` refuses app actions (`app.focus_next`) under a dialog.

- **PDFs (user's call, 2026-12-11):** `pdfs.py` (core) + `tui/pdfscreen.py` (`P`, `EntryPicker`,
  `MoveScreen`). Public and off by default: nothing happens without `pdf_dir` in the config
  (the user's is `~/Dropbox/Academia/Books`, ~1,440 PDFs, nearly all Dropbox online-only).
  - **Links live in the sidecar**, not the entry (user chose this over a `file` field): `[pdfs]`
    key = path relative to `pdf_dir`; `[ignored-pdfs] paths` (a trailing `/` = a folder) in the
    main file's sidecar. The `.bib` never changes. `Library.replace` moves a link to a new key;
    delete keeps it (undo restores it); links don't go through undo. An *orphan* (a key that no
    longer exists) makes its PDF show up in `P` again; linking it there drops the orphan.
  - **`L` (user's call, 2026-12-14):** on an entry, `PdfPicker` (pdfscreen.py) searches every PDF
    in the folder (`pdfs.find_files`: fzf-like over the path, folder included; `'exact`; ≤ 5 letters
    exact). Matcher hits for the entry come first (sure, then maybe), typed or not; empty query:
    the rest by `token_sort_ratio` to "surname year title". Enter replaces the entry's link; a
    PDF linked elsewhere is shown (`← key`) and allowed (notice names the other key). Scans on
    each open (≈40 ms for the user's 1,700 PDFs; search ≈25–50 ms a keystroke).
  - **`o`** = the PDF, else DOI/URL; **`O`** = DOI/URL always. List mark `▪`; `+pdf`/`-pdf` search.
  - **Names only**: scanning and matching never read a file. `online_only` = macOS
    `st_flags & SF_DATALESS` (Dropbox, iCloud…); reading one downloads it, so `r` asks first.
    DOIs are read (pypdf, metadata then the first 2 pages) only from dropped files and on `r`.
  - **Matching** (`Matcher`): the user's convention `Surname [and X | et al.] (Year) - Title (note).pdf`
    and Zotero's `A - Year - T`, `A_Year_T`, `A - T`, key-named. Titles are compared strictly
    (`_title_score`): equal, or one a prefix of the other (a missing subtitle) = 95; otherwise
    `max(ratio, token_sort_ratio)`; never `token_set_ratio` (a few shared words scored 100:
    *The Phonological Mind* matched a paper). Numbers in both titles must agree (vol. 2 ≠ 3).
    Sure = first author + year + title ≥ 85 (or no year + title ≥ 92, or DOI, or key); maybe =
    same year + title ≥ 60, or year off ≤ 30 + title ≥ 85, or title-only ≥ 95 (≥ 4 words).
    `_one_pdf_per_entry` keeps sure ones unambiguous for `Y` (link all sure in `P`; was `L` until 2026-12-14, moved so it can't be hit out of habit from the main list's `L`). On the user's folder: 173 sure, 114 maybe.
    Then (user, 2026-12-11: "the maybes are clearly sure"): first author + title == 100 with the
    year off ≤ 30 is sure ("another edition?"); never a prefix (95): Labov *Principles… Volume 3*
    would match the 1994 vol. 1. `Suggestion.base` keeps the level before the one-per-entry rule.
    An entry of the file's own year beats another edition and doesn't count as a rival
    (Goldsmith 2011 → `goldsmith2011handbook`, not `Goldsmith1995`); two entries of the same
    year do (often bib duplicates). **Ambiguity is named, not hinted (user, 2026-12-11: "a bit
    cryptic"):** rival keys are `Suggestion.others`, the other PDF of the same entry `twin` (its
    path when the names are equal); `P` shows each on its own line with what to do, `--pdfs`
    through `pdfs.ambiguity`. The header's linked/ignored counts are live (`Review.counts_now`).
  - **Copies (user's call, 2026-12-11):** one PDF per entry. A sure match (`base`) for an entry
    that already has a PDF (that exists) is a *copy* (`Item.copy`; recomputed in `_open_items`
    on every refresh, so a twin turns into a copy the moment one is linked): hidden in `P`,
    counted in the header, `f` → copies shows them. **`y` on a copy replaces the link without
    asking** (user's call: they don't remember which copy is linked; don't add a confirmation).
    Copies aren't counted as new in the start notice or `--pdfs`. A linked row is hidden because
    the shelf links its path, not by a session flag (`Item.done` is only for dropped files set aside).
  - **Drops**: a terminal pastes dropped files' paths. `SearchInput`, `AddInput` and
    `App.on_paste` (the list) catch them via `pdfs.dropped_paths` (shlex, file:// too).
    Pilot: post `events.Paste` to the *app* (as the driver does); posted to a widget it
    doesn't bubble back as a real paste would. A file outside `pdf_dir` is moved in when linked
    (`MoveScreen`: folder relative to `pdf_dir`, name from `pdf_name`, default
    `{authors} ({year}) - {title}`, i.e. the user's convention; `and` for two authors, as in their folder).
  - Start: `_scan_pdfs` (worker thread, after the first screen, which it would hold up). **The notice counts only PDFs added since the last
    session** (user's call, 2026-12-11: "it doesn't make sense to keep seeing things I've already
    okayed"): every scan writes the folder's PDF list to `config.state_dir()`
    (`~/.local/state/biblio/pdfs-seen-<hash of pdf_dir>.txt`, machine-local, not the sidecar);
    the session's first scan reads the previous one (`app._seen`). **Other machines (2026-12-11):**
    `Review.foreign` (≥ 10 broken and more broken than linked: a sidecar from another library,
    e.g. a coauthor's clone) → said once (first scan of that folder here), broken rows only under
    `f` → gone. `scan` follows linked folders (`followlinks`, real paths visited once: loops stop).
    Windows (untested, user: "ok if it doesn't work"): drops split with `shlex` non-POSIX (keeps
    `C:\`), `online_only` also reads `st_file_attributes` (offline, recall on open/data access). Those are `Item.fresh`: first
    in `P`, marked *new*, announced once. No list yet (first run): "N PDFs not linked yet".
    Broken links are announced every start. Tests: conftest points `XDG_STATE_HOME` at tmp.
    `review()` copies the shelf's dicts (it runs while the app writes). `biblio --pdfs` prints
    the same list and writes no state.

## Architecture

- `bibfile.py`: own parser, not bibtexparser (spans needed). `parse()` → blocks
  (`Entry` | raw `str`); `render()` joins them. Unbalanced entries end at the next line
  starting with `@`, flagged `error`, kept verbatim. Braces are counted regardless of `\`
  (as BibTeX does); `\"` doesn't close a quoted value. `Library` = file + undo/redo.
  Delete drops one blank separator (last entry: keeps the file's ending).
- `checks.py`: `check_entry`, `check_library` (+ duplicate keys, same DOI, same
  year + title ratio ≥ 95 between sorted neighbours, stray text on line 1).
- `search.py`: `index()` once per load/write (~80 ms for 6k), `search()` 1–6 ms.
- `pdfs.py`: see *PDFs* above. Dependencies: rapidfuzz, textual, pypdf (pure Python).
- **Crossref search (user's call, 2026-12-11):** `s` in `P` (`CrossrefPicker`) asks
  `api.crossref.org/works?query.bibliographic=` with the file name's surnames, year and title
  (`pdfs.crossref_query`; editable, Enter searches again). Hits re-ranked locally
  (`pdfs.rank_hits`: title, then year, then first author; Crossref put a handbook's chapters
  above the handbook); ✓ = `hit_fits` (as a sure match). The pick goes through `_add_from(doi, item)`:
  fetched from doi.org, proposed (y/e/n), PDF linked; a DOI already in the library just links.
  Only the query is sent; User-Agent `biblio/<version>`, no mailto (no personal data).
  Second thing that goes online, after adding by DOI (README *Network*).
- `doi.py`: `https://doi.org/<doi>` with `Accept: application/x-bibtex`; `format.prepare`
  drops `month`, `issn`, a `url` that is only the DOI, abstract and similar crossref noise.
- `tui/view.py` (user's call, 2026-12-07): the right panel is never the raw BibTeX. It is a
  two-column table, field name | readable value, present non-empty fields only, in
  `format.ORDER`. Authors one per line, title bold, DOI/URL as terminal links. Values go
  through `text.clean`, which turns LaTeX accents into Unicode (Berm{\'u}dez → Bermúdez);
  `text.plain`/`fold` strip them again (and ø ł ß æ…) for search and keys.
- `tui/app.py`: search Input / OptionList (at most 400 shown) / field view + this
  entry's issues. Writes go through `_write` (error handling); undoable ones
  through `_change`, which records the entry's key so `u` puts the cursor back on it.
  `e` runs `$VISUAL`/`$EDITOR`/nvim under `App.suspend()` on a temp file holding the one entry.
- **No Neovim float (user's call, 2026-12-07).** A floating nvim window over a dimmed picture
  of Biblio was built and then dropped by the user: it looked nice but blinked on the way in
  (suspend leaves the alternate screen; LazyVim's bars load late), and plain full-screen nvim
  is better anyway. Don't re-add it. A true popup would need a terminal emulator inside
  Textual (pty + pyte), also rejected.

- **Check panel keys (user's call, 2026-12-07):** `e` errors only, `w` warnings only, `a` all,
  `i` info notes; `x` accepts / un-accepts, `A` shows accepted; `Enter` edits the highlighted entry (`IssuesScreen` gets `recheck` and
  `edit` callables from the app) and stays in the panel, re-checked, cursor on the same row
  (now the next issue); `g` goes to the entry in the list (what Enter did before).
  `on_screen_resume` re-checks too (after the "doesn't parse" dialog).

- **Accepting warnings (user's call, 2026-12-07):** every `Issue` has a stable `check` id
  (`type`, `year`, `no-doi`, `bibdesk`, `file-header`, `duplicate`, `field-typo:<field>`,
  `field-case:<field>`; errors: `missing`, `unparseable`, `duplicate-key`,
  `field-twice:<field>`). The sidecar `<bib>.biblio` (TOML, `Library._load_sidecar` /
  `_save_sidecar`) holds `[[distinct]] keys = [a, b]` (duplicate pairs) and
  `[[accepted]] key, check`. Accepted issues are still returned (`accepted=True`), not
  dropped: the panel hides them unless `A`, and `x` toggles. Errors are never accepted
  (`check_entry` ignores such marks). Automatic `different_works` rules still drop pairs
  outright. The sidecar is deleted when it would be empty.

## Testing

- `uv run pytest -q`: core tests (round-trip of a *copy* of the real file, found through
  `$BIBLIO_TEST_FILE` or the config's `file`, skipped if neither; surgical
  diffs, undo bytes, external-change guard) and Pilot tests on the fixture in `conftest.py`.
  Tests never touch the real file.
- Pilot: `/` selects the query, so send `backspace` to clear it, never `ctrl+a`
  (in an Input it moves the cursor). Stub `app._editor` and `doi.fetch`.
- Screenshots for the README: CleanShot captures the user takes in Ghostty; ask for them. They live
  in `docs/` (screenshot.png, help.png; `oxipng -o 4 --strip safe`, lossless), linked by absolute
  raw.githubusercontent.com URLs as in conj, so PyPI shows them too (at the next release).

## Environment

- Python only via uv (`uv run`, `uv add`), never pip.
- The user's shell prints a harmless `_uv_dropbox_guard: command not found`; filter it out.
- `ls`/`rm` are aliased in the user's zsh: use `command ls` / `command rm`.
- Install: `uv tool install -e ~/Repos/biblio` (editable, like geoterm).
- CI: `.github/workflows/tests.yml` (ubuntu + macos, 3.12/3.13). Release: bump with
  `uv version --bump`, tag `vX.Y.Z`, push the tag: `publish.yml` uploads through PyPI trusted
  publishing (environment `pypi`).
- **Minimal footer (user's call, 2026-12-08):** only `/ Search`, `j/k/gg/G Move`, `^p Menu`, `? Help`;
  every other binding is `show=False` and listed in `?`. Differs from conj/lexis on purpose.
- **Three copy keys stay (user's call, 2026-12-08):** `Enter` the citation in the configured
  style, `y` the bare key, `Y` the whole entry (a paper's own .bib, a coauthor). Don't trim.
- **Help screen (user's call, 2026-12-08):** bordered Rich tables (`screens.help_view`): Keys
  grouped Move/Search/Copy/Change/More, then Search, Check panel, Marks. Side by side when the
  measured width fits (about 105 columns; the user's terminal is about 118), else stacked and
  scrollable (j/k). The dialog size is measured with Rich in `HelpScreen.compose`, because a
  VerticalScroll with `auto` size collapses to nothing.
- **Ctrl-p is a plain menu (user's call, 2026-12-08):** no searchable command palette
  (`ENABLE_COMMAND_PALETTE = False`). `tui/menu.py` (copied as is in conj and lexis: keep in
  step): `MenuScreen` (j/k, Enter, Esc; each item shows its own key) with Settings, "Check the library for problems" (user wanted more than "Check"),
  Theme, Reload, Help, Quit; `ThemeScreen` previews the highlighted theme, Enter keeps, Esc
  restores. Biblio saves the chosen theme to the config (`theme`), restored on start;
  `SettingsScreen` saves with `dataclasses.replace` so it keeps the theme.
- **Help, Menu group on top (user's call, 2026-12-08):** `Ctrl-p` is its own highlighted group
  above Move (not under More), in all three apps (conj/lexis: first line, accent colour). No
  "Built with Claude Code" in any help screen (it's in the README).
- **Split setting (user's call, 2026-12-08):** `split = "vertical"` (default: entry on the right)
  or `"horizontal"` (entry below the list), a radio group in the settings screen; `_apply_split`
  toggles `#body.stacked` at start and after saving. Biblio only (conj/lexis have no such choice).
  Every setting persists in `config.toml` (tested across a restart).
- **Paste BibTeX into the add box (user's call, 2026-12-08):** `a` takes a DOI or a pasted entry
  (for works without a DOI). `AddInput._on_paste` sees the whole bracketed paste (Input would
  keep only its first line) and swaps the box for an editable `TextArea` (#bibtex) holding it:
  nothing is checked until Ctrl-s (user's call: fix it before it's assessed), which answers
  `PASTED + text`. TextArea keeps its default Tab (with `tab_behavior="indent"` Esc moves
  focus and couldn't cancel). `format.prepare` ignores a bad or empty key (R's `citation()`
  writes `@Manual{,`): the key is replaced anyway; `_propose_pasted` wants exactly one
  entry (several: refused, "one at a time"), then the usual `_propose` (format, fresh key, y/e/n).
  Textual runs each class's `_on_paste` in turn: never call `super()._on_paste` (a DOI was
  pasted twice); use `prevent_default()` to skip Input's handler. Empty Enter: the clipboard.
- **Check panel: dd deletes, and its title (user's call, 2026-12-08):** `dd` in the panel asks
  like `dd` in the list (`IssuesScreen.delete` → `app._delete_issue` → `_confirm_delete`), is
  undoable with `u` from the main list, and the panel re-checks on resume. The panel is titled
  "Problems in the library", matching the menu's "Check the library for problems".
