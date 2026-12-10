"""Token counts for one claim's model calls, so the portal can show what each stage used and cost.

`Meter` stands in for the Claude client: stages call `meter.messages.create(...)` exactly as they
would the client, and the meter adds up `usage` from every reply. The handler resets it before each
claim and the stage stores `meter.take()` with its result.
"""

from __future__ import annotations

from typing import Any

FIELDS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


class Meter:
    def __init__(self, client: Any):
        self._client = client
        self.messages = self  # meter.messages.create, like the client
        self.reset()

    def create(self, **kwargs: Any) -> Any:
        response = self._client.messages.create(**kwargs)
        self._model = kwargs.get("model", self._model)
        self._calls += 1
        usage = getattr(response, "usage", None)
        for name in FIELDS:
            self._totals[name] += getattr(usage, name, None) or 0
        return response

    def reset(self) -> None:
        self._model: str | None = None
        self._calls = 0
        self._totals = dict.fromkeys(FIELDS, 0)

    def take(self) -> dict | None:
        """The totals since the last reset, or None when no call was made."""
        if not self._calls:
            return None
        return {"model": self._model, "calls": self._calls, **self._totals}
