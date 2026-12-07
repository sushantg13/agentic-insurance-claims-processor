"""The Jev client, for Lambdas that screen with TypeSafe's System One.

Plain urllib, so no layer is needed. The key comes from Secrets Manager, read once per cold
start, and is never logged.
"""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Callable

import boto3

URL = "https://api.typesafe.ai/v1/systemone"
TIMEOUT_SECONDS = 60


def ask_jev(api_key: str, body: dict) -> dict:
    """Send one request; an HTTP error is raised, so the queue retries the claim."""
    request = urllib.request.Request(
        URL,
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return json.load(response)


def jev_client() -> Callable[[dict], dict]:
    # The secret is JSON; the key is the value of its JEV_SECRET_FIELD field.
    secret = boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["JEV_SECRET_ARN"])
    api_key = json.loads(secret["SecretString"])[os.environ["JEV_SECRET_FIELD"]]
    return lambda body: ask_jev(api_key, body)
