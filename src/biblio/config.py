"""User settings, from an optional TOML file, edited in the TUI with `,`.

    ~/.config/biblio/config.toml   ($XDG_CONFIG_HOME/biblio/config.toml; on Windows %APPDATA%\\biblio)

    files = ["~/papers/references.bib", "~/papers/extra.bib"]   # searched together; new entries go to the first
    cite = '\\cite{{key}}'   # what Enter copies; {key} is the entry's key (default @{key})
    theme = "catppuccin-mocha"    # chosen with Ctrl-p → Theme; saved automatically
    split = "vertical"       # the entry on the right; "horizontal": below the list
    pdf_dir = "~/papers"     # PDFs linked to entries (o opens one, P links new ones)
    pdf_name = "{authors} ({year}) - {title}"   # the name a PDF moved into pdf_dir gets

`file = "…"` (one file) is accepted too.
"""

from __future__ import annotations

import json
import os
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CITE = "@{key}"
DEFAULT_THEME = "catppuccin-mocha"  # Textual's port of Catppuccin (Mocha flavor)
SPLITS = {"vertical": "entry on the right", "horizontal": "entry below the list"}
# {authors}: Hayes · Hayes and Wilson · Nasukawa et al.; also {year}, {title}, {key}.
DEFAULT_PDF_NAME = "{authors} ({year}) - {title}"
# The choices offered in the settings screen; any other template can be written by hand.
CITE_STYLES = {
    "Typst": "@{key}",
    "LaTeX": "\\cite{{key}}",
    "Pandoc / Quarto": "[@{key}]",
}


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    files: tuple[Path, ...] = ()
    cite: str = DEFAULT_CITE
    theme: str = DEFAULT_THEME
    split: str = "vertical"
    pdf_dir: Path | None = None  # no folder: no PDF features
    pdf_name: str = DEFAULT_PDF_NAME

    def citation(self, key: str) -> str:
        # str.replace, not str.format: LaTeX templates are full of braces.
        return self.cite.replace("{key}", key)


def config_path() -> Path:
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        base = Path(os.environ["APPDATA"])
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "biblio" / "config.toml"


def state_dir() -> Path:
    """What Biblio remembers on this machine only (e.g. the PDFs it has already seen):
    $XDG_STATE_HOME/biblio, ~/.local/state/biblio; on Windows %LOCALAPPDATA%\\biblio."""
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "biblio"
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "biblio"


def load(path: Path | None = None) -> Config:
    """The settings in `path` (default: config_path()); defaults if there is no such file."""
    path = path or config_path()
    if not path.exists():
        return Config()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as err:
        raise ConfigError(f"{path}: {err}") from err
    unknown = set(data) - {"file", "files", "cite", "theme", "split", "pdf_dir", "pdf_name"}
    if unknown:
        raise ConfigError(f"{path}: unknown setting(s): {', '.join(sorted(unknown))}")
    if "file" in data and "files" in data:
        raise ConfigError(f"{path}: give file or files, not both")
    files = data.get("files", [data["file"]] if "file" in data else [])
    if not isinstance(files, list) or not all(isinstance(f, str) and f for f in files):
        raise ConfigError(f"{path}: files must be a list of paths")
    cite = data.get("cite", DEFAULT_CITE)
    if not isinstance(cite, str) or "{key}" not in cite:
        raise ConfigError(f"{path}: cite must be a string containing {{key}}")
    theme = data.get("theme", DEFAULT_THEME)
    if not isinstance(theme, str) or not theme:
        raise ConfigError(f"{path}: theme must be a theme's name")
    split = data.get("split", "vertical")
    if split not in SPLITS:
        raise ConfigError(f"{path}: split must be " + " or ".join(f'"{s}"' for s in SPLITS))
    pdf_dir = data.get("pdf_dir")
    if pdf_dir is not None and (not isinstance(pdf_dir, str) or not pdf_dir):
        raise ConfigError(f"{path}: pdf_dir must be a folder's path")
    pdf_name = data.get("pdf_name", DEFAULT_PDF_NAME)
    if not isinstance(pdf_name, str) or ("{title}" not in pdf_name and "{key}" not in pdf_name):
        raise ConfigError(f"{path}: pdf_name must be a string containing {{title}} or {{key}}")
    return Config(files=tuple(Path(f).expanduser() for f in files), cite=cite, theme=theme, split=split,
                  pdf_dir=Path(pdf_dir).expanduser() if pdf_dir else None, pdf_name=pdf_name)


def tilde(path: Path) -> str:
    """~/x for a path under the home folder (a config that also works in a dotfiles repo)."""
    try:
        return "~/" + path.expanduser().relative_to(Path.home()).as_posix()
    except ValueError:
        return str(path)


def save(cfg: Config, path: Path | None = None) -> Path:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # A JSON string is a valid TOML basic string.
    q = lambda s: json.dumps(s, ensure_ascii=False)  # noqa: E731
    lines = [
        "# Biblio settings (https://github.com/guilhermegarcia/biblio). Edit here or with , in Biblio.",
        "# files: searched together; new entries go to the first.",
        "files = [" + ", ".join(q(tilde(f)) for f in cfg.files) + "]",
        "# cite: what Enter copies; {key} is the entry's key.",
        f"cite = {q(cfg.cite)}",
        "# theme: chosen with Ctrl-p → Theme in Biblio.",
        f"theme = {q(cfg.theme)}",
        "# split: vertical (the entry on the right) or horizontal (the entry below the list).",
        f"split = {q(cfg.split)}",
        "# pdf_dir: the folder of PDFs linked to entries (o opens one, P links new ones).",
        f"pdf_dir = {q(tilde(cfg.pdf_dir))}" if cfg.pdf_dir else '# pdf_dir = "~/papers"',
        "# pdf_name: the name a PDF moved into pdf_dir gets ({authors}, {year}, {title}, {key}).",
        f"pdf_name = {q(cfg.pdf_name)}",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
