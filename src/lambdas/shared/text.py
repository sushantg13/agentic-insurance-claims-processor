"""Preparing the claimant's free text before any model reads it."""

from __future__ import annotations

import unicodedata

# The tag the claim text is wrapped in when it is sent to a model.
WRAPPER_TAG = "claim_text"


def is_hidden(char: str) -> bool:
    # Category "Cf" (format) covers zero-width spaces, right-to-left overrides
    # and the invisible "tag" characters used to smuggle text past a reader.
    return unicodedata.category(char) == "Cf"


def clean(text: str) -> str:
    """Normalise look-alike characters and drop hidden ones, so the model reads what a person would see."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(c for c in text if not is_hidden(c))


def reference_numbers(claim: dict) -> str:
    """The reference numbers as typed by the claimant, one "name: value" line each."""
    return "\n".join(f"{name}: {value}" for name, value in claim.get("reference_numbers", {}).items())
