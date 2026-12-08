"""User settings, from an optional TOML file.

    ~/.config/biblio/config.toml   ($XDG_CONFIG_HOME/biblio/config.toml; on Windows %APPDATA%\\biblio)

    file = "~/papers/references.bib"   # the library opened when no -f or $BIBLIO_FILE is given
    cite = '\\cite{{key}}'              # what Enter copies; {key} is the entry's key (default @{key})
"""

from __future__ import annotations

import os
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CITE = "@{key}"  # Typst; '\cite{{key}}' for LaTeX, '[@{key}]' for Pandoc


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    file: Path | None = None
    cite: str = DEFAULT_CITE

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
    unknown = set(data) - {"file", "cite"}
    if unknown:
        raise ConfigError(f"{path}: unknown setting(s): {', '.join(sorted(unknown))}")
    file, cite = data.get("file"), data.get("cite", DEFAULT_CITE)
    if file is not None and not isinstance(file, str):
        raise ConfigError(f"{path}: file must be a string (a path)")
    if not isinstance(cite, str) or "{key}" not in cite:
        raise ConfigError(f"{path}: cite must be a string containing {{key}}")
    return Config(file=Path(file).expanduser() if file else None, cite=cite)
