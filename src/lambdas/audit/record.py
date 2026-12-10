"""The audit record: what the system saw, decided and communicated about a claim, at one event.

It follows the case study's minimum fields (claim, policy and policyholder ids, when, the system
version, the input documents, the agent's determination, its reasoning and citations, the tool
calls, the routing decision, the assessor's review and the communication), plus the event it
records and the final determination.

A claim gets one record per event, built from the claim item as it stands:
- decided: the agent path; the agent's determination is final and its letter is due to be sent;
- routed: the assessor path; the determination waits for review and its letter is held;
- reviewed: an assessor agreed or overrode; the review and the final determination are added.

Pure: reads the item, writes nothing. writer.py stores the records.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Any

DECIDED, ROUTED, REVIEWED = "decided", "routed", "reviewed"
SCHEMA_VERSION = 1


def digest(value: Any) -> str:
    """A short, stable fingerprint of a value: the first 16 hex characters of its JSON's SHA-256."""
    text = json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def events(item: dict) -> list[tuple[str, str]]:
    """The audit events the claim has reached, as (event, at), oldest first."""
    found = []
    decision = item.get("decision")
    if decision:
        path = decision.get("routing_decision", {}).get("path")
        found.append((DECIDED if path == "agent" else ROUTED, decision["decided_at"]))
    review = item.get("review")
    if review:
        found.append((REVIEWED, review["reviewed_at"]))
    return found


def build(item: dict, event: str, at: str, versions: dict) -> dict:
    """The audit record for one event. `versions` is the system version the stage ran with."""
    decision = item["decision"]
    review = item.get("review") if event == REVIEWED else None
    return {
        "schema_version": SCHEMA_VERSION,
        "event": event,
        "event_at": at,
        "claim_id": item["claim_id"],
        "policy_id": item.get("policy_id"),
        "policyholder_id": item.get("policyholder_id"),
        "submitted_at": item.get("submitted_at"),
        "assessed_at": decision.get("decided_at"),
        "system_version": versions,
        "input_documents": [
            {key: doc.get(key) for key in ("name", "kind", "sha256", "stored_at", "version_id") if doc.get(key)}
            for doc in item.get("evidence", [])
        ],
        "agent_determination": {
            "outcome": decision["outcome"],
            "confidence": decision["confidence"],
            "summary": decision.get("summary", ""),
        },
        "final_determination": _final(item, event),
        "reasoning": {
            "cover": _cover(item.get("coverage", {})),
            "cited_clauses": decision.get("cited_clauses", []),
            "exclusions_considered": decision.get("exclusions_considered", []),
            "warnings": decision.get("warnings", []),
            "trace": [t for t in (item.get(stage, {}).get("trace") for stage in ("coverage", "exclusions", "exclusion_verdicts")) if t],
        },
        "tool_calls": tool_calls(item),
        "routing_decision": decision.get("routing_decision", {}),
        "assessor_review": review,
        "communication": _communication(item, event),
    }


def _final(item: dict, event: str) -> dict | None:
    if event == DECIDED:
        decision = item["decision"]
        return {"outcome": decision["outcome"], "decided_by": "agent", "finalised_at": decision["decided_at"]}
    if event == REVIEWED:
        return item.get("final_determination")
    return None  # routed: nothing is final until an assessor reviews it


def _communication(item: dict, event: str) -> dict:
    """The letter's state at this event. Sending letters is not built yet, so none has a sent_at."""
    if event == ROUTED:
        return {"channel": "email", "status": "held_for_review", "dispatched_by": None, "sent_at": None, "content_hash": None}
    if event == DECIDED:
        return {"channel": "email", "status": "pending", "dispatched_by": "agent", "sent_at": None, "content_hash": None}
    letter = item.get("communication") or {}
    content = letter.get("content")
    return {
        "channel": "email",
        "status": letter.get("status", "pending"),
        "dispatched_by": letter.get("dispatched_by"),
        "sent_at": None,
        "content_hash": hashlib.sha256(content.encode()).hexdigest() if content else None,
    }


def _cover(coverage: dict) -> dict | None:
    if not coverage.get("clause"):
        return None
    return {"pds_id": coverage.get("pds_id"), "clause": coverage["clause"], "title": coverage.get("title")}


def tool_calls(item: dict) -> list[dict]:
    """Each lookup and model call the stages made, with its arguments and a fingerprint of what came back.

    The full requests and responses are in the traces the reasoning section points to.
    """
    calls = []
    precheck = item.get("precheck")
    if precheck:
        calls.append({"tool": "lookup_policy", "stage": "precheck", "args": {"policy_id": item.get("policy_id")},
                      "result_digest": digest(precheck.get("policy_as_seen"))})
    screen = item.get("screen")
    if screen:
        calls.append({"tool": "injection_screen", "stage": "screen", "args": {"fields": "narrative and documents"},
                      "result_digest": digest(screen.get("model_verdict"))})
    facts = item.get("facts")
    if facts:
        calls.append({"tool": "extract_facts", "stage": "fact_extractor", "args": {"claim_id": item["claim_id"]},
                      "result_digest": digest(facts.get("facts"))})
    coverage = item.get("coverage")
    if coverage:
        reads = sorted({c.get("path") for c in coverage.get("citations", []) + [i.get("citation", {}) for i in coverage.get("items", [])] if c.get("path")})
        calls.append({"tool": "coverage_agent", "stage": "coverage",
                      "args": {"pds_id": coverage.get("pds_id"), "pds_files_cited": reads},
                      "result_digest": digest({k: coverage.get(k) for k in ("clause", "title", "reason")}), "trace": coverage.get("trace")})
    exclusions = item.get("exclusions")
    if exclusions:
        screen_result = exclusions.get("screen", {})
        calls.append({"tool": "jev_exclusion_screen", "stage": "exclusions",
                      "args": {"pds_id": exclusions.get("pds_id"), "questions": len(screen_result.get("results", [])),
                               "model": screen_result.get("model")},
                      "result_digest": digest(screen_result.get("results")), "trace": exclusions.get("trace")})
    verdicts = item.get("exclusion_verdicts")
    if verdicts:
        calls.append({"tool": "exclusion_judge", "stage": "exclusions_agent",
                      "args": {"exclusions": [v["id"] for v in verdicts.get("verdicts", [])], "calls": verdicts.get("calls")},
                      "result_digest": digest([(v["id"], v["verdict"]) for v in verdicts.get("verdicts", [])]),
                      "trace": verdicts.get("trace")})
    return calls


def to_json(record: dict) -> bytes:
    """The record as the JSON stored in the evidence bucket."""
    def number(value: Any) -> Any:
        if isinstance(value, Decimal):
            return int(value) if value == value.to_integral_value() else float(value)
        raise TypeError(type(value).__name__)

    return json.dumps(record, sort_keys=True, indent=1, default=number).encode()
