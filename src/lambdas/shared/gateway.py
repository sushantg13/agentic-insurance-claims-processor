"""The Claude client, for Lambdas that call the model through the gateway.

Only Lambdas that have the anthropic layer import this module.
"""

from __future__ import annotations

import json
import os

import anthropic
import boto3


def gateway_client() -> anthropic.Anthropic:
    # The secret holds {"api_key": ..., "base_url": ...} for the gateway that
    # forwards to Claude on Bedrock. Callers read it once per cold start; it is never logged.
    secret = boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["ANTHROPIC_SECRET_ARN"])
    gateway = json.loads(secret["SecretString"])
    return anthropic.Anthropic(api_key=gateway["api_key"], base_url=gateway["base_url"])
