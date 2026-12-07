"""Vérification des tags contre la whitelist danbooru (SPEC_CHECK_TAGS.md).

La whitelist (pré-normalisée) est chargée une seule fois en mémoire dans un `set`.
`normalize_tag` doit rester identique à celle de l'éval finetune (sinon faux invalides).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

WHITELIST_PATH = Path("data/whitelist.txt")

_SEPARATORS = re.compile(r"[ _'-]+")
_SPECIAL_CHARS = re.compile(r"[^a-z0-9 _'-]")


def normalize_tag(tag: str) -> str:
    """Minuscules + séparateurs (espace/tiret/underscore/apostrophe) → `_` + trim.

    Les tags « spéciaux » (émotes `:3`, `!`, `^_^`, suffixes `_(x)`…) contenant un
    caractère hors [a-z0-9 _'-] sont conservés tels quels (minuscules), pour ne pas
    les écraser (ex. `:3` ne doit pas devenir `3`).
    """
    tag = tag.strip().lower()
    if _SPECIAL_CHARS.search(tag):
        return tag
    return _SEPARATORS.sub("_", tag).strip("_")


class TagChecker:
    """Whitelist en mémoire (set), chargée une seule fois."""

    def __init__(self, path: Path = WHITELIST_PATH) -> None:
        self.path = Path(path)
        self._tags: set[str] | None = None

    def load(self) -> set[str]:
        if self._tags is None:
            self._tags = set()
            if self.path.exists():
                self._tags = {
                    line.strip()
                    for line in self.path.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                }
            logger.info("whitelist tags chargée : %d tags depuis %s", len(self._tags), self.path)
        return self._tags

    @property
    def loaded(self) -> bool:
        return self._tags is not None

    def is_valid(self, tag: str) -> bool:
        return normalize_tag(tag) in self.load()


_checker: TagChecker | None = None


def get_tag_checker() -> TagChecker:
    """Singleton du checker (chargé paresseusement, une seule fois)."""
    global _checker
    if _checker is None:
        _checker = TagChecker()
    return _checker
