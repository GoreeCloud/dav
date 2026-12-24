# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared validation for opaque synthetic DAV identifiers."""
import unicodedata

MAX_IDENTIFIER_LENGTH = 1024
_BIDI_CONTROLS = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")

def validate_identifier(value: str) -> str:
    """Preserve exact identity; reject malformed Unicode and control characters.

    This is not URL/path validation, normalization, or a confusable detector.
    """
    if (type(value) is not str or not value.strip()
            or len(value) > MAX_IDENTIFIER_LENGTH
            or any(unicodedata.category(c) in ("Cc", "Cs") or c in _BIDI_CONTROLS
                   for c in value)):
        raise ValueError("invalid identifier")
    return value
