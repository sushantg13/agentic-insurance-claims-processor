"""Screen one prechecked claim for prompt injection.

The claimant's free text is checked by code for hidden tricks, then cleaned
and sent to Claude for a verdict. Either one finding something flags the
claim: it becomes FLAGGED and waits for a person. No AI stage reads it.

The result moves the claim from PRECHECKED to SCREENED or FLAGGED in one
conditional write. Only SCREENED claims go on to the assessment. If the model cannot be reached the error is raised, SQS retries, and
after the last attempt the claim waits in the dead-letter queue. It never
reaches the assessment unscreened.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable

from botocore.exceptions import ClientError

from screen.checks import code_findings, free_text
from shared.evidence import load_claim
from shared.log import log
from shared.text import clean

STATUS_PRECHECKED = "PRECHECKED"
STATUS_SCREENED = "SCREENED"
STATUS_FLAGGED = "FLAGGED"


class RunOutcome(str, Enum):
    DONE = "DONE"
    ALREADY_DONE = "ALREADY_DONE"
    NOT_FOUND = "NOT_FOUND"


@dataclass
class ScreenDeps:
    """Everything the screen touches, passed in so tests can supply fakes."""

    s3: Any
    claims: Any
    ask_model: Callable[[str], dict]
    now: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    usage: Callable[[], dict | None] = field(default=lambda: None)  # tokens this claim's model calls used


def screen_claim(claim_id: str, deps: ScreenDeps) -> RunOutcome:
    item = deps.claims.get_item(Key={"claim_id": claim_id}, ConsistentRead=True).get("Item")
    if item is None:
        log("screen.claim_not_found", claim_id=claim_id)
        return RunOutcome.NOT_FOUND
    if item.get("status") != STATUS_PRECHECKED:
        log("screen.already_done", claim_id=claim_id, status=item.get("status"))
        return RunOutcome.ALREADY_DONE

    text = free_text(load_claim(deps.s3, item))
    findings = code_findings(text)
    verdict = deps.ask_model(clean(text))
    flagged = bool(findings) or verdict["malicious"]

    record = {
        "flagged": flagged,
        "code_findings": findings,
        "model_verdict": verdict,
        "screened_at": deps.now().isoformat(),
    }
    if usage := deps.usage():
        record["usage"] = usage
    try:
        deps.claims.update_item(
            Key={"claim_id": claim_id},
            UpdateExpression="SET #status = :next, screen = :screen, updated_at = :ts",
            ConditionExpression="#status = :prechecked",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":next": STATUS_FLAGGED if flagged else STATUS_SCREENED,
                ":screen": record,
                ":prechecked": STATUS_PRECHECKED,
                ":ts": record["screened_at"],
            },
        )
    except ClientError as err:
        if err.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        log("screen.already_done", claim_id=claim_id)
        return RunOutcome.ALREADY_DONE

    log("screen.flagged" if flagged else "screen.clear", claim_id=claim_id, code_findings=findings)
    return RunOutcome.DONE

