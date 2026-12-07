# Biblio

By **Guilherme D. Garcia**. Built with Claude Code.

A vim-keyed terminal manager for **one** BibTeX file. It searches as you type, copies
`@key` for Typst, adds entries by DOI, edits them in Neovim, deletes with undo, and
checks the file for missing fields, typos and duplicates.

Biblio works on the `.bib` file directly: no database, no import, no export. A change
rewrites only the entry it touches, so `git diff` shows exactly that entry.

```sh
biblio                      # the TUI on ~/Repos/typst/references.bib
biblio hayes metrical       # start with a search
biblio -f other.bib         # another file (or set $BIBLIO_FILE)
biblio -p 'a:hayes y:2009'  # print matches: key, year, author, title
biblio -j hayes             # the same as JSON (for editor plugins)
biblio --check              # errors and warnings; --all adds info notes
```

## Search

Terms are ANDed, like fzf. Accents and LaTeX escapes are ignored (`bermudez` finds
`Berm{\'u}dez`).

| Query | Matches |
|---|---|
| `hayes metrical` | fuzzy, over key, authors, title, year, journal |
| `a:` `t:` `y:` `j:` `k:` | author · title · year · journal or booktitle · key |
| `'exact` | exact substring, no fuzzy matching |
| `^Hay` | keys starting with Hay |
| `@Hayes2009` | exactly that key, as you cite it in Typst |

Terms of 5 letters or fewer match exactly. Longer ones forgive about one typo.

## Keys

| Key | Action |
|---|---|
| `/` `Esc` | search box / leave it |
| `j` `k` `gg` `G` | move |
| `Ctrl-d` `Ctrl-u` `}` `{` | half a screen down / up |
| `Enter` | copy `@key` |
| `y` `Y` | copy the key / the whole entry |
| `e` | edit the entry in `$EDITOR` (Neovim) |
| `a` | add: a DOI or doi.org link, or empty `Enter` for BibTeX on the clipboard |
| `dd` | delete (asks first) |
| `u` `Ctrl-r` | undo / redo |
| `!` | check panel: `Enter` edits the entry and comes back (fix one after another), `g` goes to it in the list; `e` errors only, `w` warnings only, `a` all, `i` adds info notes; `x` accepts a warning as fine (or takes it back), `A` shows accepted ones |
| `o` | open the DOI or URL |
| `R` | reload the file from disk |
| `?` | help |
| `q` `Ctrl-q` | quit (asks / at once) |

In the list, a red `●` marks an entry with an error (a required field missing), a
yellow `·` one with a warning. `?` explains the marks too.

## How it writes

- **At once.** Every add, edit or delete is saved immediately, through an atomic write.
  `u` undoes within the session; git is the long-term safety net.
- **Surgically.** Untouched entries keep their exact bytes. An entry you edit is saved as you typed it.
  New entries (DOI, clipboard) use the file's majority style: tab indent, `=` aligned,
  every value braced, `SurnameYEAR` keys (`Nelson2025`, then `Nelson2025b`).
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

## Accepting a warning

Not every warning is a mistake: two entries can look alike on purpose, or a
non-standard type can be what you want. In the check panel, `x` on a warning or
info note marks it as fine; it leaves the list and the counts. The mark is kept in a
small file next to the library, `references.bib.biblio` (plain TOML), so the `.bib`
stays pure BibTeX; keep it in git with the `.bib`. An accepted mark covers one check
on one entry: a new problem on the same entry is still flagged. `A` shows accepted
items again, and `x` on one takes the mark back. Errors (missing required fields)
can't be accepted: fix them.

## Install

```sh
uv tool install -e ~/Repos/biblio
```

## How it was made

Designed by Guilherme D. Garcia and built with [Claude Code](https://claude.com/claude-code),
as a sibling of Conjugo and Lexis: same Textual skeleton, keys and theme.

## License

MIT.
