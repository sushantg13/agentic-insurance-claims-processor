"""Cognito pre sign-up trigger: only addresses on the allowed domain may have a portal account.

Cognito calls this before it creates any user, whether the person signs up themselves or an admin
creates them. Raising refuses the sign-up, and Cognito shows the message to the caller. The domain is
checked again on every API call (src/ui/claims_ui/auth.py), so this is the first of two checks.

The user is not confirmed here: Cognito emails a one-time code, and only someone who can read that
inbox can confirm the account and sign in.
"""

from __future__ import annotations

import os
from typing import Any

from shared.log import log


def email_allowed(email: str, domain: str) -> bool:
    """True when the address is exactly on the domain: not a subdomain, not a lookalike."""
    local, at, host = email.strip().rpartition("@")
    return bool(at and local) and host.lower() == domain.lower()


def handler(event: dict, context: Any) -> dict:
    domain = os.environ["ALLOWED_EMAIL_DOMAIN"]
    email = event.get("request", {}).get("userAttributes", {}).get("email", "")
    if not email_allowed(email, domain):
        log("portal_signup.refused", trigger=event.get("triggerSource"), domain=email.rpartition("@")[2])
        raise ValueError(f"Only @{domain} email addresses can use the Claurich claims portal")
    log("portal_signup.allowed", trigger=event.get("triggerSource"))
    return event
