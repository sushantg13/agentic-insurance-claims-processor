"""The waiting period check: code, not Jev, because it is arithmetic on dates.

Precheck deferred it, since each Insured Event sets its own; coverage has now named the cover.
The policy register holds the start date without a time of day, so cover is taken to start at
midnight on that date, in the incident's own time zone.
"""

from __future__ import annotations

from datetime import date, datetime, time

PASS = "PASS"
WITHIN = "WITHIN"  # the incident falls inside the waiting period; the decision weighs it
NONE = "NONE"  # the cover has no waiting period
UNKNOWN = "UNKNOWN"  # the wording gives no hours to count


def waiting_period(catalogue: dict, cover: str, start_date: str, incident: str) -> dict:
    period = catalogue["waiting_periods"].get(cover)
    if period is None:
        return {"result": NONE, "detail": f"cover {cover} has no waiting period"}
    found = {"id": period["id"], "text": period["text"], "path": period["path"]}
    if period["hours"] is None:
        return {**found, "result": UNKNOWN, "detail": "the waiting period's wording gives no hours"}
    happened = datetime.fromisoformat(incident)
    started = datetime.combine(date.fromisoformat(start_date), time(), happened.tzinfo)
    hours = (happened - started).total_seconds() / 3600
    result = PASS if hours >= period["hours"] else WITHIN
    detail = f"incident {hours:.0f} hours after cover started; waiting period {period['hours']} hours"
    return {**found, "result": result, "detail": detail}
