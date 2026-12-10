"""D2.3: only signed-in @v2.ai users reach the portal.

Two checks guard it, and both are tested here:
- Cognito's pre sign-up trigger refuses to create an account for any other domain;
- the portal API refuses a request with no identity (401) and an identity on another domain or with
  an unverified email (403), even after API Gateway's JWT authorizer let it through.
"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from mangum import Mangum

from claims_ui.app import create_app
from claims_ui.auth import AuthConfig, Forbidden, Unauthenticated, caller, email_allowed
from portal_signup import handler as signup

V2 = AuthConfig(allowed_domain="v2.ai")


class StubReader:
    """Just enough of the Reader for the routes these tests call."""

    def list_claims(self):
        return [{"claim_id": "CLM-2026-000101"}]


# --- the domain rule, shared by both checks ---

@pytest.mark.parametrize("email", ["sushant@v2.ai", "First.Last@V2.AI", "  a@v2.ai "])
def test_d2_3_addresses_on_the_domain_are_allowed(email):
    assert email_allowed(email, "v2.ai")
    assert signup.email_allowed(email, "v2.ai")


@pytest.mark.parametrize(
    "email",
    ["someone@gmail.com", "a@v2.ai.evil.com", "a@evil-v2.ai", "a@sub.v2.ai", "@v2.ai", "v2.ai", "a@v2.ai@evil.com", ""],
)
def test_d2_3_lookalike_and_other_domains_are_refused(email):
    assert not email_allowed(email, "v2.ai")
    assert not signup.email_allowed(email, "v2.ai")


# --- check 1: Cognito's pre sign-up trigger ---

def signup_event(email, trigger="PreSignUp_SignUp"):
    return {"triggerSource": trigger, "request": {"userAttributes": {"email": email}}, "response": {}}


def test_d2_3_sign_up_with_a_v2_address_goes_ahead_unconfirmed(monkeypatch):
    monkeypatch.setenv("ALLOWED_EMAIL_DOMAIN", "v2.ai")
    result = signup.handler(signup_event("new.person@v2.ai"), None)

    # Not auto-confirmed: the emailed code still has to prove the person reads that inbox.
    assert result["response"] == {}


@pytest.mark.parametrize("trigger", ["PreSignUp_SignUp", "PreSignUp_AdminCreateUser"])
def test_d2_3_sign_up_with_another_domain_is_refused(monkeypatch, trigger):
    monkeypatch.setenv("ALLOWED_EMAIL_DOMAIN", "v2.ai")
    with pytest.raises(ValueError, match="Only @v2.ai"):
        signup.handler(signup_event("someone@gmail.com", trigger), None)


# --- check 2: the API, behind API Gateway ---

def gateway_event(path="/api/claims", claims=None):
    """An API Gateway HTTP API (payload 2.0) event, as its JWT authorizer passes it on."""
    context = {
        "http": {"method": "GET", "path": path, "protocol": "HTTP/1.1", "sourceIp": "203.0.113.1", "userAgent": "test"},
        "requestId": "req-1",
        "stage": "$default",
    }
    if claims is not None:
        context["authorizer"] = {"jwt": {"claims": claims, "scopes": None}}
    return {
        "version": "2.0",
        "routeKey": "ANY /api/{proxy+}",
        "rawPath": path,
        "rawQueryString": "",
        "headers": {"host": "portal.example", "x-forwarded-proto": "https", "x-forwarded-port": "443"},
        "requestContext": context,
        "isBase64Encoded": False,
    }


@pytest.fixture
def lambda_api():
    handler = Mangum(create_app(StubReader(), V2), lifespan="off")
    return lambda event: handler(event, SimpleNamespace(aws_request_id="req-1"))


def test_d2_3_a_verified_v2_user_is_let_in(lambda_api):
    response = lambda_api(gateway_event(claims={"email": "sushant@v2.ai", "email_verified": "true"}))

    assert response["statusCode"] == 200
    assert "CLM-2026-000101" in response["body"]


def test_d2_3_the_api_says_who_is_signed_in(lambda_api):
    response = lambda_api(gateway_event("/api/me", claims={"email": "sushant@v2.ai", "email_verified": "true"}))

    assert response["body"] == '{"email":"sushant@v2.ai"}'


def test_d2_3_a_request_with_no_identity_is_rejected(lambda_api):
    assert lambda_api(gateway_event(claims=None))["statusCode"] == 401
    assert lambda_api(gateway_event(claims={"sub": "abc"}))["statusCode"] == 401


def test_d2_3_a_signed_in_user_on_another_domain_is_rejected(lambda_api):
    response = lambda_api(gateway_event(claims={"email": "someone@gmail.com", "email_verified": "true"}))

    assert response["statusCode"] == 403


def test_d2_3_an_unverified_email_is_rejected(lambda_api):
    response = lambda_api(gateway_event(claims={"email": "sushant@v2.ai", "email_verified": "false"}))

    assert response["statusCode"] == 403


def test_d2_3_every_route_needs_a_user():
    """No route may skip the check: called with no identity, each one answers 401."""
    client = TestClient(create_app(StubReader(), V2))
    routes = [route for route in create_app(StubReader(), V2).routes if route.path.startswith("/api")]

    assert routes
    for route in routes:
        url = (route.path.replace("{claim_id}", "CLM-1").replace("{name:path}", "x.json").replace("{pds_id}", "P")
               .replace("{folder:path}", "portal/x"))
        for method in route.methods:
            response = client.request(method, url, params={"path": "x.md"}, json={})
            assert response.status_code == 401, f"{method} {route.path}"


# --- outside Lambda ---

def test_d2_3_locally_only_the_named_local_user_gets_in():
    assert caller({}, AuthConfig(local_user="local@v2.ai")) == "local@v2.ai"
    with pytest.raises(Unauthenticated):
        caller({}, V2)


def test_d2_3_the_claims_are_checked_even_if_the_authorizer_passed_them():
    event = {"requestContext": {"authorizer": {"jwt": {"claims": {"email": "x@v2.ai.evil.com", "email_verified": True}}}}}
    with pytest.raises(Forbidden):
        caller({"aws.event": event}, V2)
