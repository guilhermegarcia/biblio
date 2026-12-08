# Biblio

[![tests](https://github.com/guilhermegarcia/biblio/actions/workflows/tests.yml/badge.svg)](https://github.com/guilhermegarcia/biblio/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/biblio-tui)](https://pypi.org/project/biblio-tui/)

A vim-keyed terminal manager for BibTeX files. It searches as you type, copies
a citation (`@key` for Typst, `\cite{key}` for LaTeX, anything you like), adds entries
by DOI, edits them in your `$EDITOR`, deletes with undo, and checks the file for
missing fields, typos and duplicates.

Biblio works on the `.bib` file directly: no database, no import, no export. A change
rewrites only the entry it touches, so `git diff` shows exactly that entry. It suits a
hand-curated, git-tracked `.bib` that you also edit by hand.

By [Guilherme D. Garcia](https://gdgarcia.ca).

![Biblio: the list of matches above, the highlighted entry below](https://raw.githubusercontent.com/guilhermegarcia/biblio/main/docs/screenshot.png)

![Biblio's help screen with the keys and the search syntax](https://raw.githubusercontent.com/guilhermegarcia/biblio/main/docs/help.png)

## Install

Python 3.12+. With [uv](https://docs.astral.sh/uv/) (recommended) or pipx:

```sh
uv tool install biblio-tui      # or: pipx install biblio-tui
```

The package is `biblio-tui` (the name `biblio` is taken on PyPI); the command is `biblio`.
Update with `uv tool upgrade biblio-tui`. The latest code from GitHub:

```sh
uv tool install git+https://github.com/guilhermegarcia/biblio
```

## Getting started

Run `biblio`. The first time, it asks for three things:

- **the citation style**: what `Enter` copies (Typst `@key`, LaTeX `\cite{key}`, or
  Pandoc/Quarto `[@key]`)
- **the layout**: the entry on the right of the list (vertical split, the default) or below it
- **your `.bib` files**: type a path (`Tab` completes folders and `.bib` files) and press `Enter`.
  Add as many as you like. A path that doesn't exist yet becomes a new, empty file.

Press `S` to save and close (`Ctrl-s` while you're in the path box). To change them later,
press `,` in Biblio or run `biblio --settings`. `?` lists every key.

### Several files

Several `.bib` files are searched and checked together as one library. Each change
goes to the file the entry lives in, and only that entry's lines change. New entries
(DOI, pasted BibTeX) go to the first file in the list. A key used in two files is
reported as an error, because a document citing both files would see the clash. Undo
follows your actions across files.

### Which files are opened

1. `-f FILE` (repeatable: `-f a.bib -f b.bib`)
2. `$BIBLIO_FILE` (several: separated by `:`)
3. `files` in the config (what the settings screen saves)
4. the only `.bib` in the current folder

## Usage

```sh
biblio                      # the TUI on your library
biblio hayes metrical       # start with a search
biblio -f other.bib         # other files (-f again for several, or set $BIBLIO_FILE)
biblio -p 'a:hayes y:2009'  # print matches: key, year, author, title (-n N: at most N)
biblio -j hayes             # the same as JSON (for editor plugins)
biblio --check              # errors and warnings; --all adds info notes
biblio --settings           # citation style, layout and .bib files (also , in the TUI)
biblio -V                   # version
```

`--check` exits with 1 when there are errors, so it can guard a commit (a git
pre-commit hook, CI).

The list shows matches (key, year, first author, title); next to it (or below it: see
*Configuration*) the highlighted entry appears as fields and readable values (LaTeX accents shown as letters,
authors one per line, DOI and URL clickable), followed by its issues.

## Search

Terms are ANDed, like fzf. Accents and LaTeX escapes are ignored (`bermudez` finds
`Berm{\'u}dez`).

| Query | Matches |
|---|---|
| `hayes metrical` | fuzzy, over key, authors, title, year, journal |
| `a:` `t:` `y:` `j:` `k:` | author · title · year · journal or booktitle · key |
| `'exact` | exact substring, no fuzzy matching |
| `^Hay` | keys starting with Hay |
| `@Hayes2009` | exactly that key, as you cite it in Typst; if there is no such key, the keys starting with it (`@Hayes`) |

Terms of 5 letters or fewer match exactly. Longer ones forgive about one typo.

## Keys

| Key | Action |
|---|---|
| `/` `Esc` | search box / leave it |
| `j` `k` `gg` `G` | move |
| `Ctrl-d` `Ctrl-u` `}` `{` | half a screen down / up |
| `Enter` | copy the citation (`@key` unless configured) |
| `y` `Y` | copy the key / the whole entry |
| `e` | edit the entry in `$VISUAL` / `$EDITOR` (else nvim, vim, vi or nano) |
| `a` | add: type a DOI or doi.org link, or paste a BibTeX entry (for works without a DOI: it opens in an editable box; `Ctrl-s` goes on); empty `Enter` takes BibTeX from the clipboard |
| `dd` | delete (asks first) |
| `u` `Ctrl-r` | undo / redo |
| `!` | problems in the library (below) |
| `o` | open the DOI or URL |
| `R` | reload the files from disk |
| `,` | settings: citation style, layout, `.bib` files |
| `Ctrl-p` | menu (`j`/`k`, `Enter`): settings, check the library for problems, theme (previewed as you move; your choice is saved), reload, help, quit |
| `?` | help |
| `q` `Ctrl-q` | quit (asks / at once) |

In the list, a red `●` marks an entry with an error (a required field missing), a
yellow `·` one with a warning. `?` explains the marks too.

## How it writes

- **At once.** Every add, edit or delete is saved immediately, through an atomic write.
  `u` undoes within the session; git is the long-term safety net.
- **Surgically.** Untouched entries keep their exact bytes. An entry you edit is saved as you typed it.
  New entries (DOI, pasted BibTeX) use the file's majority style: tab indent, `=` aligned,
  every value braced, `SurnameYEAR` keys (`Nelson2025`, then `Nelson2025b`). A pasted
  entry keeps its own key if it has one that is free (type one in the edit box).
- **Never over someone else's change.** If the file changed on disk since Biblio
  loaded it (Neovim, `git checkout`), Biblio refuses to write and offers a reload.

## Checks

- **Errors:**
  - required fields missing for the entry type (BibTeX's rules)
  - duplicate keys
  - fields given twice
  - unparseable entries
- **Warnings:**
  - non-standard types (`@other`)
  - field-name typos (`addresss`, `notes`)
  - upper-case field names
  - odd years
  - probable duplicates: same DOI, or same year and title
- **Info:**
  - articles without a DOI
  - BibDesk leftovers (`owner`, `date-added`)

### Problems in the library (`!`)

| Key | Action |
|---|---|
| `j` `k` | move |
| `Enter` | edit the entry; after `:wq` you're back, re-checked, on the next issue |
| `dd` | delete the entry (asks first; `u` in the main list undoes it) |
| `g` | go to the entry in the main list |
| `e` `w` `a` | errors only · warnings only · all |
| `i` | add info notes |
| `x` | accept a warning as fine, or take an accepted one back (below) |
| `A` | show accepted items |
| `Esc` | close |

## Duplicates

Two entries are flagged as probable duplicates when they share a DOI, or the same year
and (almost) the same title. Look-alikes that are evidently different works are not
flagged:

- no author in common (a book and a chapter about it with the same title)
- different DOIs
- years more than 2 apart (an original and its reprint)
- different part numbers (Part I, Part II)
- a thesis and the book or article made from it
- a manuscript (Ms., ROA, LingBuzz, "under revision") and its published version
- the same paper in two volumes, with different pages

Anything else that is intentionally separate (e.g. a copy with an abbreviated journal
name for one style) can be accepted with `x`.

## Accepting a warning

Not every warning is a mistake: two entries can look alike on purpose, or a
non-standard type can be what you want. In the check panel, `x` on a warning or
info note marks it as fine; it leaves the list and the counts. The mark is kept in a
small file next to the entry's `.bib`, e.g. `references.bib.biblio` (plain TOML), so the `.bib`
stays pure BibTeX; keep it in git with the `.bib`. An accepted mark covers one check
on one entry: a new problem on the same entry is still flagged. `A` shows accepted
items again, and `x` on one takes the mark back. Errors (missing required fields)
can't be accepted: fix them.

## Network

Only adding by DOI goes online (to doi.org, which answers with BibTeX). Search,
checks and writes are all local.

## Configuration

The settings screen (`,`) writes `~/.config/biblio/config.toml` (or
`$XDG_CONFIG_HOME/biblio/config.toml`; on Windows `%APPDATA%\biblio\config.toml`).
It is plain TOML, so you can also edit it by hand or keep it in your dotfiles:

```toml
files = ["~/papers/references.bib", "~/papers/extra.bib"]
cite = "\\cite{{key}}"
theme = "tokyo-night"
split = "vertical"   # or "horizontal": the entry below the list
```

`cite` is any template containing `{key}`: `"@{key}"` (Typst, the default),
`"\\cite{{key}}"` (LaTeX), `"[@{key}]"` (Pandoc, Quarto), or something else like
`"\\citep{{key}}"`. A template written by hand shows up in the settings screen as *Custom*.
`theme` is saved when you pick one in `Ctrl-p` → Theme.

## Platforms

macOS and Linux. Windows is untested.

| | macOS | Linux |
|---|---|---|
| clipboard (`Enter`, `y`, `Y`, add from clipboard) | `pbcopy` / `pbpaste` | `wl-copy` / `wl-paste` (Wayland), `xclip` or `xsel` (X11) |
| `o` (open the DOI or URL) | `open` | `xdg-open` |

Without a clipboard tool, copying goes through the terminal (OSC 52, supported by
most modern terminals); adding from the clipboard then needs one of the tools above.

## Editor integration

`biblio -j QUERY` prints matches as JSON (`key`, `type`, `year`, `author`, `title`,
`journal`, `doi`, `file`, `line`), so an editor plugin can offer citations from the same file.

## Performance

Tested on a 6,000-entry file: loading and indexing take about 80 ms, a search
1 to 6 ms. The list shows the first 400 matches and the count of all of them.

## Development

```sh
git clone https://github.com/guilhermegarcia/biblio && cd biblio
uv run pytest -q          # tests never touch your library
uv run biblio -f some.bib
uv tool install -e .      # the `biblio` command, from this clone
```

`BIBLIO_TEST_FILE=path/to/big.bib uv run pytest` adds a byte-exact round-trip of a
copy of a real file (by default, the first of your configured `files`).

## How it was made

Designed by Guilherme D. Garcia and built with [Claude Code](https://claude.com/claude-code),
with [Textual](https://textual.textualize.io/) and [RapidFuzz](https://github.com/rapidfuzz/RapidFuzz).

## License

MIT.
