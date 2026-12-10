"""An assessor's review of a routed claim: Agree or Override. Both finalise the claim.

- Agree: the agent's determination stands, whatever it is: agreeing with a rejection still leaves
  the claim rejected. A comment is optional. The agent's letter is then due to be sent.
- Override: the assessor takes over. A reason is required, and the assessor writes the outcome and
  the letter. The agent never runs on the claim again: FINALISED is a status no stage picks up.

Challenge (send the claim back to the agent with instructions) is not built yet.

Each review is one conditional write: only a claim still ROUTED, with the very decision the
assessor was shown, can be finalised. Two assessors acting at once cannot both succeed, and a
review of a decision that has since changed is refused. The reviewer is the signed-in user, never
a name sent by the page. The audit record is written from the claims stream, not here.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable

from botocore.exceptions import ClientError

ROUTED, FINALISED = "ROUTED", "FINALISED"
OUTCOMES = ("approved", "rejected")
MAX_TEXT = 4000
# Sending letters is not built yet: a finalised claim's letter waits with this status.
LETTER_PENDING = "pending"


class ReviewRefused(Exception):
    """The review can't be made; the message says why, for the assessor."""


class Conflict(ReviewRefused):
    """The claim is no longer the one the assessor reviewed."""


def _text(value: str | None, what: str, required: bool) -> str:
    text = (value or "").strip()
    if required and not text:
        raise ReviewRefused(f"{what} is required.")
    if len(text) > MAX_TEXT:
        raise ReviewRefused(f"{what} is too long (at most {MAX_TEXT} characters).")
    return text


class Reviewer:
    def __init__(self, claims: Any, now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.claims = claims
        self.now = now

    def agree(self, claim_id: str, decided_at: str, reviewer: str, comment: str | None = None) -> dict:
        item = self._routed(claim_id, decided_at)
        at = self.now().isoformat()
        review = {
            "action": "agree",
            "reviewer_id": reviewer,
            "reviewed_at": at,
            "comment": _text(comment, "The comment", required=False),
            "agent_outcome": item["decision"]["outcome"],
        }
        final = {"outcome": item["decision"]["outcome"], "decided_by": "agent", "finalised_at": at}
        letter = {"status": LETTER_PENDING, "dispatched_by": "agent", "content": None}
        return self._finalise(claim_id, decided_at, review, final, letter)

    def override(self, claim_id: str, decided_at: str, reviewer: str, outcome: str, reason: str | None,
                 letter_text: str | None) -> dict:
        reason = _text(reason, "A reason for overriding", required=True)
        if outcome not in OUTCOMES:
            raise ReviewRefused("Choose approved or rejected.")
        letter_text = _text(letter_text, "The letter to the policyholder", required=True)
        item = self._routed(claim_id, decided_at)
        at = self.now().isoformat()
        review = {
            "action": "override",
            "reviewer_id": reviewer,
            "reviewed_at": at,
            "reason": reason,
            "agent_outcome": item["decision"]["outcome"],
            "edits": {"outcome": outcome, "communication": letter_text},
        }
        final = {"outcome": outcome, "decided_by": "assessor", "finalised_at": at}
        letter = {"status": LETTER_PENDING, "dispatched_by": "assessor", "content": letter_text}
        return self._finalise(claim_id, decided_at, review, final, letter)

    def _routed(self, claim_id: str, decided_at: str) -> dict:
        item = self.claims.get_item(Key={"claim_id": claim_id}, ConsistentRead=True).get("Item")
        if item is None:
            raise ReviewRefused(f"{claim_id} doesn't exist.")
        if item.get("status") != ROUTED:
            raise Conflict(f"{claim_id} isn't waiting for review (it is {item.get('status')}).")
        if item.get("decision", {}).get("decided_at") != decided_at:
            raise Conflict(f"{claim_id}'s recommendation has changed since you opened it. Reload and review it again.")
        return item

    def _finalise(self, claim_id: str, decided_at: str, review: dict, final: dict, letter: dict) -> dict:
        try:
            self.claims.update_item(
                Key={"claim_id": claim_id},
                UpdateExpression="SET #status = :final, review = :review, final_determination = :decision, "
                                 "communication = :letter, updated_at = :at",
                ConditionExpression="#status = :routed AND decision.decided_at = :seen",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":final": FINALISED,
                    ":review": review,
                    ":decision": final,
                    ":letter": letter,
                    ":at": review["reviewed_at"],
                    ":routed": ROUTED,
                    ":seen": decided_at,
                },
            )
        except ClientError as err:
            if err.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Conflict(f"{claim_id} was reviewed or changed by someone else just now. Reload it.") from None
            raise
        return {"claim_id": claim_id, "status": FINALISED, "review": review, "final_determination": final,
                "communication": letter}
