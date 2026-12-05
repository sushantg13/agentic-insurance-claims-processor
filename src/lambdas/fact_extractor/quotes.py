"""The quote check: a fact stands only if its quote is really in the claim text.

This is what stops a made-up fact reaching the assessment. The model is told to
copy quotes exactly; code checks that it did.
"""

from __future__ import annotations

import re

from shared.text import clean, reference_numbers


def sources(claim: dict) -> dict[str, str]:
    """Each piece of free text the claimant wrote, cleaned, keyed by the name the model cites."""
    texts = {"narrative": claim["narrative"], "incident_location": claim["incident"].get("location", "")}
    texts["reference_numbers"] = reference_numbers(claim)
    for n, attachment in enumerate(claim.get("attachments", []), start=1):
        texts[f"attachment {n}"] = attachment.get("summary", "")
    return {name: clean(text) for name, text in texts.items() if text}


def check_quotes(entries: list[dict], texts: dict[str, str]) -> tuple[list[dict], list[dict]]:
    """Split entries into those whose quote is found in the source they name, and those that are not."""
    found, not_found = [], []
    for entry in entries:
        text = texts.get(entry["source"], "")
        quote = _squash(entry["quote"])
        (found if quote and quote in _squash(text) else not_found).append(entry)
    return found, not_found


def _squash(text: str) -> str:
    # Line breaks and double spaces are the one difference allowed: the model
    # may copy a quote across a line break as a single space.
    return re.sub(r"\s+", " ", text).strip()
