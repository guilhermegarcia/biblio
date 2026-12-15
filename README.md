# Biblio

[![tests](https://github.com/guilhermegarcia/biblio/actions/workflows/tests.yml/badge.svg)](https://github.com/guilhermegarcia/biblio/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/biblio-tui)](https://pypi.org/project/biblio-tui/)

A vim-keyed terminal manager for BibTeX files. It searches as you type, copies
a citation (`@key` for Typst, `\cite{key}` for LaTeX, anything you like), adds entries
by DOI, edits them in your `$EDITOR`, deletes with undo, and checks the file for
missing fields, typos and duplicates. It can also link entries to your PDFs: `o` opens
an entry's PDF, and new PDFs in your folder, or dropped on the window, are matched to
their entries.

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
biblio --pdfs               # PDFs in your PDF folder not linked yet, with the entry each seems to be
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
| `+pdf` `-pdf` | entries with a linked PDF / without one |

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
| `a` | add: type a DOI or doi.org link, or paste a BibTeX entry (for works without a DOI: it opens in an editable box; `Ctrl-s` goes on); empty `Enter` takes BibTeX from the clipboard; PDFs dropped here are added and linked (see *PDFs*) |
| `dd` | delete (asks first) |
| `u` `Ctrl-r` | undo / redo |
| `!` | problems in the library (below) |
| `o` | open the entry's PDF; without one, its DOI or URL |
| `O` | open the DOI or URL |
| `L` | link a PDF to the highlighted entry: search the PDF folder (fuzzy), `Enter` links it (replacing the entry's PDF, if any) |
| `P` | PDFs to link (see *PDFs*) |
| `R` | reload the files from disk |
| `,` | settings: citation style, layout, `.bib` files, PDF folder |
| `Ctrl-p` | menu (`j`/`k`, `Enter`): settings, check the library for problems, link PDFs, unlink the highlighted entry's PDF, theme (previewed as you move; your choice is saved), reload, help, quit |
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

## PDFs

Choose your PDF folder in the settings (`,`). From then on, an entry can be linked to a
PDF in that folder: `o` opens it, the list marks it with `▪`, and the entry shows it as
its last row. Links are kept in the same small file as accepted warnings
(`references.bib.biblio`, section `[pdfs]`), as paths relative to the PDF folder: the
`.bib` doesn't change, and the links work on any machine where the folder is synced
(Dropbox, iCloud Drive…), wherever it is mounted.

**Linking one entry.** On an entry, `L` opens a search over the whole PDF folder (fuzzy,
like `/`; folder names count; `'term` is exact). Files whose name fits the entry come first,
marked *sure* or *maybe*; a PDF already linked to another entry shows its key. `Enter`
links the highlighted PDF, replacing the entry's current one (shown at the top).

**Matching the PDFs you have.** `P` lists the PDFs in the folder that no entry links
to, each with the entry it seems to be, read from its file name. Biblio reads the usual
ways of naming papers: `Hayes and Wilson (2008) - Title.pdf`, `Hayes - 2008 - Title.pdf`
(Zotero), `Hayes_2008_Title.pdf`, `Hayes - Title.pdf`, and a file named after the key
(`Hayes2009.pdf`). A match is *sure* when the first author, the year and the title agree
(or the key, or the DOI), or when the first author and the whole title agree but the year
differs (another edition or a reprint); *maybe* when the title only partly agrees, or the
file matches several entries equally well.

The same work often sits in two folders (a topic folder and a favourites folder). Once one
copy is linked, the others are *copies of linked works*: hidden from the list, counted in
its header, and shown with `f`. `y` on a copy links that one instead.

| Key | Action |
|---|---|
| `j` `k` | move |
| `y` `Enter` | link the PDF to the suggested entry (no suggestion: search for one) |
| `/` | link it to another entry (search) |
| `a` | add a new entry for it (DOI or BibTeX), and link the PDF to it |
| `s` | search Crossref for it (authors, year and title from the file name; editable), pick the work: it's added from its DOI and the PDF linked to it |
| `o` | open the PDF |
| `r` | read the PDF for its DOI (asks first if the file is online only) |
| `x` | ignore this PDF (it won't be offered again) |
| `X` | ignore its whole folder (asks first) |
| `Y` | link every sure match at once (asks first) |
| `f` | filter: all · sure · maybe · no match · gone · copies |
| `A` | show what is ignored; `x` there offers it again |
| `g` | go to the entry in the main list |
| `Esc` | close |

Biblio scans the folder when it starts (names only) and says if PDFs were added since
the last session: "2 new PDFs (1 with a sure match) · P to review". They come first in `P`,
marked *new*. Each PDF is announced once; it stays in `P` until you link or ignore it. (The
list of PDFs already seen is kept on this machine only, in `~/.local/state/biblio/`.) Links whose PDF is gone (moved or renamed outside Biblio)
come first in the list; when a file of the same name is elsewhere in the folder, `y`
relinks it.

**Sharing the `.bib`.** The links live in the sidecar (`references.bib.biblio`), as paths
relative to the PDF folder, so a synced folder (Dropbox, iCloud, Syncthing) works on every
machine that points `pdf_dir` at it, wherever it is mounted. A coauthor whose own PDF folder
is organized differently would find most links pointing nowhere: Biblio then says so once
("… links in the sidecar point to PDFs this folder doesn't have") instead of listing them
as gone at every start; `f` → *gone* in `P` still shows them. A folder inside the PDF folder
may be a link to one elsewhere: it's scanned too.

**Adding papers.** Drop PDF files on Biblio's window: the terminal pastes their paths,
and Biblio takes them (from the list, the search box or the `a` box). A PDF whose DOI is
in the library is linked to that entry; a DOI the library doesn't have is fetched from
doi.org and offered as a new entry (`y`/`e`/`n`), then linked; other files open in `P`.
A PDF from outside the folder (Downloads) is moved into it when it's linked: Biblio asks
for the folder (Tab completes; a new one is created) and proposes a name made from
`pdf_name` (below), e.g. `Hayes and Wilson (2008) - A Maximum Entropy Model of
Phonotactics.pdf`.

**Cloud folders.** In a Dropbox, iCloud or OneDrive folder, many files are online only. Biblio
never reads them to match or scan: names are enough. `o` opens one (the cloud copy
downloads first), and `r` asks before downloading one to read its DOI.

**Renaming and deleting entries.** A key changed in Biblio (`e`) takes its PDF along.
A deleted entry keeps its link, so `u` brings the PDF back with it. A link whose key no
longer exists (deleted, or renamed in another editor) makes its PDF show up in `P` again,
usually with a sure match to the renamed entry.

## Network

Only two things go online: adding by DOI (doi.org, which answers with BibTeX) and `s`
in `P`, which sends the search shown in its box (authors, year and title from the PDF's
file name) to Crossref. Search, checks, PDF matching and writes are all local.

## Configuration

The settings screen (`,`) writes `~/.config/biblio/config.toml` (or
`$XDG_CONFIG_HOME/biblio/config.toml`; on Windows `%APPDATA%\biblio\config.toml`).
It is plain TOML, so you can also edit it by hand or keep it in your dotfiles:

```toml
files = ["~/papers/references.bib", "~/papers/extra.bib"]
cite = "\\cite{{key}}"
theme = "catppuccin-mocha"
split = "vertical"   # or "horizontal": the entry below the list
pdf_dir = "~/Dropbox/Papers"                # PDFs linked to entries (see PDFs)
pdf_name = "{authors} ({year}) - {title}"   # the name a PDF moved into pdf_dir gets
```

`cite` is any template containing `{key}`: `"@{key}"` (Typst, the default),
`"\\cite{{key}}"` (LaTeX), `"[@{key}]"` (Pandoc, Quarto), or something else like
`"\\citep{{key}}"`. A template written by hand shows up in the settings screen as *Custom*.
`theme` is saved when you pick one in `Ctrl-p` → Theme. `pdf_name` takes `{authors}`
(`Hayes`, `Hayes and Wilson`, `Nasukawa et al.`), `{year}`, `{title}` and `{key}`.

## Platforms

macOS and Linux. Windows is untested.

| | macOS | Linux |
|---|---|---|
| clipboard (`Enter`, `y`, `Y`, add from clipboard) | `pbcopy` / `pbpaste` | `wl-copy` / `wl-paste` (Wayland), `xclip` or `xsel` (X11) |
| `o` (open a PDF, the DOI or URL) | `open` | `xdg-open` |
| online-only cloud files (PDFs) | detected (never read unless asked) | not detected (no common mark; Windows' is read, untested) |

Without a clipboard tool, copying goes through the terminal (OSC 52, supported by
most modern terminals); adding from the clipboard then needs one of the tools above.

## Editor integration

`biblio -j QUERY` prints matches as JSON (`key`, `type`, `year`, `author`, `title`,
`journal`, `doi`, `file`, `line`, `pdf`), so an editor plugin can offer citations from the
same file, or open an entry's PDF.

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
