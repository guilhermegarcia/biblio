"""Plain-text views of BibTeX values: for search, display and checks."""

from __future__ import annotations

import re
import unicodedata

# LaTeX letters that are commands, not accents (\o, \ss, \i…).
LETTERS = {"i": "ı", "j": "ȷ", "o": "ø", "O": "Ø", "l": "ł", "L": "Ł", "ss": "ß",
           "ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ", "aa": "å", "AA": "Å"}
# accent command → combining mark
MARKS = {"'": "\u0301", "`": "\u0300", "^": "\u0302", '"': "\u0308", "~": "\u0303",
         "=": "\u0304", ".": "\u0307", "c": "\u0327", "v": "\u030c", "u": "\u0306",
         "H": "\u030b", "k": "\u0328", "r": "\u030a", "d": "\u0323"}
# \'e  \'{e}  {\'e}  \'\i  \c{c}  \c c  \v{s}
ACCENT = re.compile(r"\\(?:([`'^\"~=.])|([cvuHkrd])(?=[\s{]))\s*\{?\s*(\\[ij]\b|[A-Za-z])\s*\}?")
COMMAND = re.compile(r"\\([A-Za-z]+)\s*")  # \url, \textit, \o, \ss
ESCAPED = re.compile(r"\\([&%$#_{}])")
SPACES = re.compile(r"\s+")


def _accent(m: re.Match) -> str:
    mark = MARKS[m.group(1) or m.group(2)]
    base = m.group(3)
    base = {"\\i": "i", "\\j": "j"}.get(base, base)
    return unicodedata.normalize("NFC", base + mark)


def _command(m: re.Match) -> str:
    return LETTERS.get(m.group(1), "")


def clean(value: str) -> str:
    """LaTeX value → readable text: Berm{\\'u}dez → Bermúdez, \\& → &, braces and commands gone."""
    s = value
    if "\\" in s:  # most values have no command: this runs on every field of the library at start
        s = ACCENT.sub(_accent, s)
        s = ESCAPED.sub(lambda m: {"{": "\0lb", "}": "\0rb"}.get(m.group(1), m.group(1)), s)
        s = COMMAND.sub(_command, s)
    s = s.replace("{", "").replace("}", "").replace("~", " ").replace("---", "—").replace("--", "–")
    s = s.replace("\0lb", "{").replace("\0rb", "}")
    return SPACES.sub(" ", s).strip()


# letters NFD doesn't take apart
ASCII = str.maketrans({"ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "ß": "ss", "æ": "ae", "Æ": "AE",
                       "œ": "oe", "Œ": "OE", "ı": "i", "ȷ": "j", "đ": "d", "Đ": "D", "þ": "th"})


def plain(value: str) -> str:
    """clean, then accents stripped: Bermúdez → Bermudez, Søren → Soren (case kept)."""
    s = clean(value)
    if s.isascii():  # nothing below would change it
        return s
    s = unicodedata.normalize("NFD", s.translate(ASCII))
    return "".join(c for c in s if not unicodedata.combining(c))


def fold(value: str) -> str:
    """For matching: plain, lower case."""
    return plain(value).lower()


def authors(value: str | None) -> list[str]:
    if not value:
        return []
    return [a.strip() for a in re.split(r"\s+and\s+", value) if a.strip()]


def surname(name: str) -> str:
    """'Garcia, Guilherme D.' → Garcia; 'Guilherme D. Garcia' → Garcia; '{SIL International}' kept."""
    name = name.strip()
    if name.startswith("{") and name.endswith("}"):
        return clean(name)
    if "," in name:
        return clean(name.split(",", 1)[0])
    parts = clean(name).split()
    return parts[-1] if parts else ""


def first_author(entry) -> str:
    names = authors(entry.get("author")) or authors(entry.get("editor"))
    if not names:
        return ""
    more = " et al." if len(names) > 2 else (f" & {surname(names[1])}" if len(names) == 2 else "")
    return surname(names[0]) + more
