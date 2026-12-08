"""Biblio: a vim-keyed terminal manager for one BibTeX file.

The command is `biblio`.
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("biblio-tui")  # the distribution name (PyPI); the one source is pyproject.toml (uv version --bump)
except PackageNotFoundError:  # running from a source tree that was never installed
    __version__ = "0+unknown"
NAME = "Biblio"
AUTHOR = "Guilherme D. Garcia"
WEBSITE = "gdgarcia.ca"
