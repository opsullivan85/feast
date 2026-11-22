"""Shared language tooling: a lazily loaded spaCy pipeline and a pint unit registry."""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING

import pint

if TYPE_CHECKING:
    from spacy.language import Language

ureg: pint.UnitRegistry = pint.UnitRegistry()


@lru_cache(maxsize=1)
def pipeline() -> Language:
    import spacy

    return spacy.load("en_core_web_sm", exclude=["ner"])


def lemma_phrase(text: str) -> str:
    """Lowercase, singular form of a noun phrase ("Yukon gold potatoes" -> "yukon gold potato")."""
    doc = pipeline()(text.lower())
    return " ".join(t.lemma_ if t.i == len(doc) - 1 else t.text for t in doc).strip()
