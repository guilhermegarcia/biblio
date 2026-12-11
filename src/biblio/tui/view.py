"""An entry as a two-column table: field names on the left, readable values on the right."""

from __future__ import annotations

from rich.console import Group
from rich.table import Table
from rich.text import Text

from ..bibfile import Entry
from ..format import ORDER
from ..pdfs import Located
from ..text import authors, clean

NAME_STYLE = "#7aa2f7"
VALUE_STYLE = "#c0caf5"
PEOPLE = {"author", "editor", "translator"}
LINKS = {"doi": "https://doi.org/{}", "url": "{}"}


def _value(name: str, raw: str) -> Text:
    if name in PEOPLE:
        return Text("\n".join(clean(a) for a in authors(raw)), style=VALUE_STYLE)
    text = clean(raw)
    if name in LINKS and text:
        target = LINKS[name].format(text.removeprefix("https://doi.org/"))
        # A span, not the Text's base style: Rich paints a base style across the cell's
        # padding too, which drew the underline far past the link.
        return Text.assemble((text, f"underline {VALUE_STYLE} link {target}"))
    if name == "title":
        return Text(text, style=f"bold {VALUE_STYLE}")
    return Text(text, style=VALUE_STYLE)


def _pdf(pdf: Located) -> Text:
    """The linked PDF: its path in the folder, a link when the file is there."""
    if not pdf.exists:
        return Text.assemble((pdf.rel, VALUE_STYLE), ("  not found (P)", "#f7768e"))
    t = Text.assemble((pdf.rel, f"underline {VALUE_STYLE} link {pdf.path.as_uri()}"))
    t.append("  o opens it" + (" (online only: downloads first)" if pdf.online_only else ""), "dim")
    return t


def entry_view(e: Entry, pdf: Located | None = None) -> Group:
    head = Text()
    head.append(e.key, "bold #e0af68")
    head.append(f"  @{e.type}", "#bb9af7")

    fields: dict[str, str] = {}
    for f in e.fields:
        name = f.name.lower()
        if name not in fields and f.value.strip():
            fields[name] = f.value
    ranked = sorted(fields, key=lambda n: (ORDER.index(n) if n in ORDER else len(ORDER), n))

    table = Table.grid(padding=(0, 2))
    table.add_column(style=NAME_STYLE, no_wrap=True)
    table.add_column(overflow="fold")
    for name in ranked:
        table.add_row(name, _value(name, fields[name]))
    if pdf is not None:
        table.add_row("pdf", _pdf(pdf))
    return Group(head, Text(""), table)
