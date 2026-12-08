"""User settings, from an optional TOML file, edited in the TUI with `,`.

    ~/.config/biblio/config.toml   ($XDG_CONFIG_HOME/biblio/config.toml; on Windows %APPDATA%\\biblio)

    files = ["~/papers/references.bib", "~/papers/extra.bib"]   # searched together; new entries go to the first
    cite = '\\cite{{key}}'   # what Enter copies; {key} is the entry's key (default @{key})
    theme = "tokyo-night"    # chosen with Ctrl-p → Theme; saved automatically
    split = "vertical"       # the entry on the right; "horizontal": below the list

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
DEFAULT_THEME = "tokyo-night"  # Textual's port of tokyonight
SPLITS = {"vertical": "entry on the right", "horizontal": "entry below the list"}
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

    def citation(self, key: str) -> str:
        # str.replace, not str.format: LaTeX templates are full of braces.
        return self.cite.replace("{key}", key)


def config_path() -> Path:
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        base = Path(os.environ["APPDATA"])
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "biblio" / "config.toml"


def load(path: Path | None = None) -> Config:
    """The settings in `path` (default: config_path()); defaults if there is no such file."""
    path = path or config_path()
    if not path.exists():
        return Config()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as err:
        raise ConfigError(f"{path}: {err}") from err
    unknown = set(data) - {"file", "files", "cite", "theme", "split"}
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
    return Config(files=tuple(Path(f).expanduser() for f in files), cite=cite, theme=theme, split=split)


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
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
