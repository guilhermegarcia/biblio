"""Command-line entry point."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import AUTHOR, NAME, __version__
from .bibfile import Library
from .checks import ERROR, INFO, check_library
from .search import index, search
from .text import clean, first_author

DEFAULT_FILE = "~/Repos/typst/references.bib"


def bib_path(arg: str | None) -> Path:
    return Path(arg or os.environ.get("BIBLIO_FILE") or DEFAULT_FILE).expanduser()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="biblio",
        description=f"{NAME}: a vim-keyed manager for one BibTeX file. "
                    "Without -p, -j or --check, opens the TUI.",
        epilog="File: -f, else $BIBLIO_FILE, else ~/Repos/typst/references.bib. "
               "Examples: biblio · biblio hayes · biblio -p 'a:hayes y:2009' · biblio --check",
    )
    ap.add_argument("query", nargs="*", help="search to start with (same syntax as in the TUI)")
    ap.add_argument("-f", "--file", help="the .bib file")
    ap.add_argument("-p", "--plain", action="store_true", help="print matches instead of opening the TUI")
    ap.add_argument("-j", "--json", action="store_true", help="print matches as JSON (for editor plugins)")
    ap.add_argument("-n", "--limit", type=int, default=50, help="with -p/-j: at most N matches (default 50)")
    ap.add_argument("--check", action="store_true", help="report missing/suspect fields and duplicates")
    ap.add_argument("--all", action="store_true", help="with --check: include info-level notes")
    ap.add_argument("-V", "--version", action="version", version=f"{NAME} {__version__} by {AUTHOR}")
    args = ap.parse_args(argv)

    path = bib_path(args.file)
    if not path.exists():
        sys.exit(f"biblio: no such file: {path}")
    lib = Library.open(path)
    query = " ".join(args.query)

    if args.check:
        sys.exit(print_check(lib, show_info=args.all))
    if args.json or args.plain:
        hits = search(index(lib.entries), query, limit=args.limit)
        if args.json:
            json.dump([as_dict(e) for e in hits], sys.stdout, ensure_ascii=False)
            sys.stdout.write("\n")
        else:
            for e in hits:
                print(f"{e.key}\t{e.get('year') or ''}\t{first_author(e)}\t{clean(e.get('title') or '')}")
        return

    from .tui.app import BiblioApp
    BiblioApp(lib, query=query).run()


def as_dict(e) -> dict:
    return {"key": e.key, "type": e.type, "year": (e.get("year") or "").strip("{}"),
            "author": first_author(e), "title": clean(e.get("title") or ""),
            "journal": clean(e.get("journal") or e.get("booktitle") or ""),
            "doi": e.get("doi") or "", "line": e.line}


def print_check(lib: Library, show_info: bool = False) -> int:
    every = check_library(lib)
    issues = [i for i in every if not i.accepted]
    shown = [i for i in issues if show_info or i.severity != INFO]
    for i in shown:
        print(f"{lib.path.name}:{i.line}\t{i.severity}\t{i.key}\t{i.message}")
    sys.stdout.flush()  # the summary (stderr) comes last
    counts = {s: sum(1 for i in issues if i.severity == s) for s in ("error", "warning", "info")}
    note = "" if show_info else " (--all to list info)"
    accepted = len(every) - len(issues)
    print(f"{len(lib.entries)} entries: {counts['error']} errors, {counts['warning']} warnings, "
          f"{counts['info']} info{note}" + (f", {accepted} accepted (sidecar)" if accepted else ""), file=sys.stderr)
    return 1 if counts[ERROR] else 0
