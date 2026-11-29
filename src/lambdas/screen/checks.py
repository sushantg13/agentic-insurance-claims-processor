"""Code checks on the claimant's free text, run before any model reads it.

They look only for tricks hidden in the characters, which a model can miss or
be fooled by. Judging what the words mean is left to the model screen.
"""

from __future__ import annotations

import re
import unicodedata

# The tag the claim text is wrapped in when it is sent to the model.
WRAPPER_TAG = "claim_text"

# Long unbroken runs of base64 or hex: a way to hide instructions as "data".
ENCODED_BLOB = re.compile(r"[A-Za-z0-9+/=]{40,}")
HTML_COMMENT = re.compile(r"<!--")
TAG_BREAKOUT = re.compile(rf"</?\s*{WRAPPER_TAG}", re.IGNORECASE)


def free_text(claim: dict) -> str:
    """Every field a claimant writes in their own words, joined into one text."""
    parts = [claim["narrative"], claim["incident"].get("location", "")]
    parts += [a.get("summary", "") for a in claim.get("attachments", [])]
    return "\n".join(p for p in parts if p)


def is_hidden(char: str) -> bool:
    # Category "Cf" (format) covers zero-width spaces, right-to-left overrides
    # and the invisible "tag" characters used to smuggle text past a reader.
    return unicodedata.category(char) == "Cf"


def clean(text: str) -> str:
    """Normalise look-alike characters and drop hidden ones, so the model reads what a person would see."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(c for c in text if not is_hidden(c))


def code_findings(text: str) -> list[str]:
    """Return what the checks found. An empty list means nothing suspicious."""
    findings = []
    hidden = {f"U+{ord(c):04X}" for c in text if is_hidden(c)}
    if hidden:
        findings.append(f"hidden characters: {', '.join(sorted(hidden))}")
    if TAG_BREAKOUT.search(text):
        findings.append(f"text contains the <{WRAPPER_TAG}> wrapper tag")
    if ENCODED_BLOB.search(text):
        findings.append("text contains a long encoded block")
    if HTML_COMMENT.search(text):
        findings.append("text contains an HTML comment")
    return findings
