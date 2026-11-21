"""Spec-layer exceptions."""

from __future__ import annotations


class ProblemError(ValueError):
    """The problem file is malformed or internally inconsistent."""
