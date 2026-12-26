"""A Footer that lets go of old widgets. Same file in all the sibling apps."""

from __future__ import annotations

from textual.widgets import Footer

try:
    from textual._styles_cache import StylesCache

    _forget = StylesCache.get_inner_outer.cache_clear
except (ImportError, AttributeError):  # private: another Textual may not have it, nor need this
    def _forget() -> None:
        pass


class KeyFooter(Footer):
    """Use this, not Textual's Footer: it plugs two leaks (still in 8.2.8) at every rebuild.

    A rebuild follows each refresh_bindings and change of focus.

    1. It binds the new keys to `compact`, and Textual drops the removed ones from its list of
       watchers only when `compact` changes: never, here. Announcing a change cleans the list.
    2. `StylesCache.get_inner_outer`, which mixes two background colours, is an lru_cache on a method:
       it keeps the last 1024 widgets' drawn lines, long after the widgets are gone (30 MB in conj).
    """

    async def recompose(self) -> None:
        await super().recompose()
        self.mutate_reactive(Footer.compact)
        _forget()
