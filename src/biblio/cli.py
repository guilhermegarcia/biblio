"""Command-line entry point."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import AUTHOR, NAME
from . import config
from .shelf import Shelf
from .checks import ERROR, INFO, check_library
from .search import index, search
from .text import clean, first_author
from .tui import lean

NO_FILE = """\
biblio: which .bib file? Run `biblio` to choose in the settings screen, pass -f FILE,
set $BIBLIO_FILE, or put this line in {config}:

    files = ["~/path/to/references.bib"]
"""


def bib_paths(args: list[str] | None, cfg: config.Config,
              cwd: Path | None = None) -> tuple[list[Path], bool]:
    """The files to open, and whether they come from the config.

    -f (repeatable), else $BIBLIO_FILE (several: separated by os.pathsep, `:`), else the
    config's files, else the only .bib in the current folder."""
    if args:
        return [Path(a).expanduser() for a in args], False
    if env := os.environ.get("BIBLIO_FILE"):
        return [Path(p).expanduser() for p in env.split(os.pathsep) if p], False
    if cfg.files:
        return list(cfg.files), True
    here = sorted((cwd or Path.cwd()).glob("*.bib"))
    return (here, False) if len(here) == 1 else ([], False)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="biblio",
        description=f"{NAME}: a vim-keyed manager for BibTeX files. "
                    "Without -p, -j or --check, opens the TUI.",
        epilog=f"Files: -f (repeatable), else $BIBLIO_FILE, else `files` in {config.config_path()} "
               "(set with , in the TUI), else the only .bib in this folder. Examples: biblio · biblio hayes · biblio -p 'a:hayes y:2009' · biblio --check",
    )
    ap.add_argument("query", nargs="*", help="search to start with (same syntax as in the TUI)")
    ap.add_argument("-f", "--file", action="append", metavar="FILE",
                    help="a .bib file (repeat for several, searched together)")
    ap.add_argument("-p", "--plain", action="store_true", help="print matches instead of opening the TUI")
    ap.add_argument("-j", "--json", action="store_true", help="print matches as JSON (for editor plugins)")
    ap.add_argument("-n", "--limit", type=int, default=50, help="with -p/-j: at most N matches (default 50)")
    ap.add_argument("--check", action="store_true", help="report missing/suspect fields and duplicates")
    ap.add_argument("--all", action="store_true", help="with --check: include info-level notes")
    ap.add_argument("--pdfs", action="store_true",
                    help="list the PDFs in pdf_dir not yet linked, with the entry each seems to be (P in the TUI)")
    ap.add_argument("--settings", action="store_true",
                    help="choose the citation style (Typst, LaTeX…), the layout and the .bib files (also , in the TUI)")
    ap.add_argument("-V", "--version", action="store_true", help="show the version and exit")
    args = ap.parse_args(argv)
    if args.version:
        from . import __version__  # not at the top: see __init__.py

        print(f"{NAME} {__version__} by {AUTHOR}")
        return
    tui = not (args.check or args.json or args.plain or args.pdfs)
    if argv is None and tui:
        lean.relaunch()

    try:
        cfg = config.load()
    except config.ConfigError as err:
        sys.exit(f"biblio: {err}")
    if args.settings:
        run_settings(cfg, first_run=False)
        return
    paths, from_config = bib_paths(args.file, cfg)
    if not paths and tui and sys.stdin.isatty() and sys.stdout.isatty():
        cfg = run_settings(cfg, first_run=True)
        paths, from_config = list(cfg.files), True
    if not paths:
        sys.exit(NO_FILE.format(config=config.config_path()))
    if missing := [str(p) for p in paths if not p.exists()]:
        sys.exit(f"biblio: no such file: {', '.join(missing)}")
    try:
        lib = Shelf.open(paths)
    except UnicodeDecodeError as err:
        sys.exit(f"biblio: not UTF-8 text: {err}")
    query = " ".join(args.query)

    if args.check:
        sys.exit(print_check(lib, show_info=args.all))
    if args.pdfs:
        if cfg.pdf_dir is None or not cfg.pdf_dir.is_dir():
            sys.exit(f"biblio: no PDF folder: set pdf_dir in {config.config_path()} (or with , in the TUI)")
        sys.exit(print_pdfs(lib, cfg.pdf_dir))
    if args.json or args.plain:
        hits = search(index(lib.entries), query, limit=args.limit)
        if args.json:
            json.dump([as_dict(e, lib, cfg.pdf_dir) for e in hits], sys.stdout, ensure_ascii=False)
            sys.stdout.write("\n")
        else:
            for e in hits:
                print(f"{e.key}\t{e.get('year') or ''}\t{first_author(e)}\t{clean(e.get('title') or '')}")
        return

    from .tui.app import BiblioApp
    BiblioApp(lib, query=query, config=cfg, files_from_config=from_config).run()


def run_settings(cfg: config.Config, first_run: bool) -> config.Config:
    """The settings screen alone (first run, or --settings). Saves and returns the choice."""
    from .tui.settings import SetupApp
    chosen = SetupApp(cfg, first_run=first_run).run()
    if chosen is None:
        if first_run:
            sys.exit("biblio: no file chosen")
        print("biblio: settings unchanged", file=sys.stderr)
        return cfg
    where = config.save(chosen)
    print(f"biblio: settings saved in {where}", file=sys.stderr)
    return chosen


def as_dict(e, lib: Shelf | None = None, pdf_dir: Path | None = None) -> dict:
    rel = lib.pdf_of(e) if lib is not None and pdf_dir is not None else None
    return {"key": e.key, "type": e.type, "year": (e.get("year") or "").strip("{}"),
            "author": first_author(e), "title": clean(e.get("title") or ""),
            "journal": clean(e.get("journal") or e.get("booktitle") or ""),
            "doi": e.get("doi") or "", "file": str(e.source or ""), "line": e.line,
            "pdf": str(pdf_dir / rel) if rel else ""}


def print_check(lib: Shelf, show_info: bool = False) -> int:
    every = check_library(lib)
    issues = [i for i in every if not i.accepted]
    shown = [i for i in issues if show_info or i.severity != INFO]
    for i in shown:
        print(f"{Path(i.file).name if i.file else lib.path.name}:{i.line}\t{i.severity}\t{i.key}\t{i.message}")
    sys.stdout.flush()  # the summary (stderr) comes last
    counts = {s: sum(1 for i in issues if i.severity == s) for s in ("error", "warning", "info")}
    note = "" if show_info else " (--all to list info)"
    accepted = len(every) - len(issues)
    print(f"{len(lib.entries)} entries: {counts['error']} errors, {counts['warning']} warnings, "
          f"{counts['info']} info{note}" + (f", {accepted} accepted (sidecar)" if accepted else ""), file=sys.stderr)
    return 1 if counts[ERROR] else 0


def print_pdfs(lib: Shelf, pdf_dir: Path) -> int:
    """--pdfs: what P would show, as text. Names only: no PDF is opened or downloaded."""
    from . import pdfs
    found = pdfs.review(lib, pdf_dir)
    for item in found.items:
        s = item.suggestion
        if item.kind == "broken":
            print(f"broken\t{item.rel}\t{item.entry.key}\t" + (f"found at {item.found}" if item.found else ""))
        else:
            level = "copy" if item.copy else s.level if s else "none"
            print(f"{level}\t{item.rel}\t{s.entry.key if s else ''}\t"
                  + (f"{s.score}\t" + "; ".join(filter(None, (s.reason, pdfs.ambiguity(s)))) if s else ""))
    sys.stdout.flush()
    print(f"{found.total} PDFs in {config.tilde(pdf_dir)}: {found.linked} linked, {found.ignored} ignored, "
          f"{found.new} to link ({found.count(pdfs.CONFIDENT)} confident, {found.count(pdfs.MAYBE)} maybe, "
          f"{found.count(None)} without a match), {found.copies} copies of linked works, "
          f"{found.broken} broken links"
          + (" (most links point to PDFs this folder doesn't have: another library's sidecar?)"
             if found.foreign else ""), file=sys.stderr)
    return 0
