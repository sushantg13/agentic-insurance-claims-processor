"""Check which Claude models the gateway lets us call.

First asks the gateway for its model list. If the gateway does not offer one,
sends a one-token message to each candidate below and reports which answer:

    python scripts/check_models.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import anthropic

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "lambdas"))

from shared.gateway import gateway_client  # noqa: E402

# Bedrock-style ids, the same shape as au.anthropic.claude-sonnet-5. Edit freely.
CANDIDATES = [
    f"{prefix}.anthropic.claude-{name}"
    for prefix in ("au", "apac", "global")
    for name in ("opus-5-5", "opus-5", "sonnet-5-5", "sonnet-5", "haiku-5-5", "fable-5-1", "haiku-4-5")
]


def main() -> None:
    os.environ.setdefault("ANTHROPIC_SECRET_ARN", "insurance-claims-workflow-dev/anthropic-gateway")
    client = gateway_client()

    try:
        models = [m.id for m in client.models.list()]
        print("The gateway lists these models:")
        print("\n".join(f"  {m}" for m in models))
        return
    except anthropic.APIError as err:
        print(f"No model list from the gateway ({type(err).__name__}); trying each candidate.\n")

    for model in CANDIDATES:
        try:
            client.messages.create(model=model, max_tokens=1, messages=[{"role": "user", "content": "hi"}])
            print(f"  yes  {model}")
        except anthropic.APIStatusError as err:
            print(f"  no   {model}  ({err.status_code})")


if __name__ == "__main__":
    main()
