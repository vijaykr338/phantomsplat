"""Canonical label keys, so "dining plates", "Dining Plate" and "dining_plate" all name the same catalog label."""
from __future__ import annotations

import re
from collections.abc import Iterable

_SEPARATORS = re.compile(r"[\s_\-]+")


def _singular(word: str) -> str:
    if len(word) > 3 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith(("ses", "xes", "zes", "ches", "shes")):
        return word[:-2]
    if len(word) > 2 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def canonical_key(label: str) -> str:
    """Lower-case, separators folded to single spaces, last word singular. Applied to both the catalog label and
    the requested label, so a plural, a different case or an underscore never prevents a match."""
    words = _SEPARATORS.sub(" ", label.strip().lower()).strip().split(" ")
    if not words or words == [""]:
        return ""
    words[-1] = _singular(words[-1])
    return " ".join(words)


def known_label_forms(labels: Iterable[str]) -> list[str]:
    """Catalog labels as space-separated lower-case phrases, longest first, for matching inside free text."""
    forms = {_SEPARATORS.sub(" ", label.strip().lower()).strip() for label in labels}
    forms.discard("")
    return sorted(forms, key=lambda form: (-len(form), form))
