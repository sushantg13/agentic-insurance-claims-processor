"""Who is calling the portal API, and whether they may.

In AWS, API Gateway's JWT authorizer checks the Cognito ID token (signature, expiry, audience) before
a request reaches the Lambda, and passes the token's claims along in the event. This module checks
again, in code, that the email is verified and on the allowed domain, so a misconfigured authorizer
cannot let anyone else in.

Locally there is no API Gateway: scripts/ui.sh sets PORTAL_LOCAL_USER, and the API listens on
127.0.0.1 only. Without that variable and without claims, every request is refused.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class Unauthenticated(Exception):
    """No signed-in user: the request carries no identity."""


class Forbidden(Exception):
    """A signed-in user who may not use the portal."""


@dataclass(frozen=True)
class AuthConfig:
    allowed_domain: str = "v2.ai"
    local_user: str | None = None  # set only by scripts/ui.sh


def email_allowed(email: str, domain: str) -> bool:
    """True when the address is exactly on the domain: not a subdomain, not a lookalike."""
    local, at, host = email.strip().rpartition("@")
    return bool(at and local) and host.lower() == domain.lower()


def caller(scope: dict[str, Any], config: AuthConfig) -> str:
    """The signed-in user's email, or Unauthenticated / Forbidden."""
    event = scope.get("aws.event")
    if event is None:
        if config.local_user:
            return config.local_user
        raise Unauthenticated("no identity")

    claims = event.get("requestContext", {}).get("authorizer", {}).get("jwt", {}).get("claims", {})
    email = claims.get("email")
    if not email:
        raise Unauthenticated("no email in the token")
    # API Gateway passes claims on as strings, so a verified email arrives as "true".
    if str(claims.get("email_verified")).lower() != "true":
        raise Forbidden("email not verified")
    if not email_allowed(email, config.allowed_domain):
        raise Forbidden(f"only @{config.allowed_domain} addresses may use the portal")
    return email
