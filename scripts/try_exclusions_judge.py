"""Run the condition judge (step 2 of the exclusions agent) on claims already screened by Jev.

Nothing is written to AWS. For each claim the script reads its facts and Jev's screen from the
claims table, takes the exclusions Jev flagged LIKELY or UNSURE, and judges their conditions from
the split files that exclusion_conditions.py saved. A later split file overrides an earlier one
for the same exclusion, so reruns can be layered on the full file. From the repo root:

    .venv/bin/python scripts/try_exclusions_judge.py CLM-2026-000103
    .venv/bin/python scripts/try_exclusions_judge.py all --conditions \\
        pds-corpus/CLA-HOME-2024.conditions.json pds-corpus/CLA-HOME-2024.conditions-rerun.json

Each exclusion prints its groups, every condition's label with the facts it cites, and the
exceptions the next step would judge.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "lambdas"))

from exclusion_catalogue import build  # noqa: E402
from exclusions_agent.judge import ask_claude, fact_ids, judge_exclusion  # noqa: E402
from shared.gateway import gateway_client  # noqa: E402


def load_splits(paths: list[Path]) -> dict:
    splits = {}
    for path in paths:
        splits.update(json.loads(path.read_text()))
    return splits


def run_claim(item: dict, ask, splits: dict, catalogue: dict) -> dict:
    facts = fact_ids(item["facts"]["facts"])
    flagged = [r for r in item["exclusions"]["screen"]["results"] if r["band"] != "DISMISSED"]
    entries = {entry["id"]: entry for entry in catalogue["exclusions"]}
    print(f"\n=== {item['claim_id']}  cover {item['coverage']['clause']}  {len(facts)} facts")
    for fid, fact in facts.items():
        print(f"  {fid}: {'(unsure) ' if fact.get('hedged') else ''}{fact['fact']}")

    cache, judged = {}, {}
    for screened in flagged:
        exclusion_id = screened["id"]
        print(f"\n  {exclusion_id}  (Jev {screened['band']} {screened['noul']})")
        if exclusion_id not in splits:
            print("    no conditions for this exclusion; skipped")
            continue
        definitions = {term: catalogue["definitions"][term] for term in entries[exclusion_id]["terms"]}
        judged[exclusion_id] = result = judge_exclusion(ask, facts, splits[exclusion_id], definitions, cache)
        print(f"    conditions: {result['result'].upper()}")
        for g, group in enumerate(result["groups"], start=1):
            print(f"    group {g} (combine {group['combine']}): {group['result']}")
            for condition in group["conditions"]:
                cites = ""
                if condition["label"] != "not_asked":
                    cites = f"  supports {condition['supports']} opposes {condition['opposes']}"
                print(f"      {condition['label']:<9} {condition['says']}{cites}")
                if condition.get("reason"):
                    print(f"                {condition['reason']}")
            for exception in group["exceptions"]:
                print(f"      exception (next step) {exception['says']}")
    print(f"\n  {len(cache)} judge calls")
    return judged


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("claims", nargs="+", help="claim ids, or 'all'")
    parser.add_argument("--conditions", nargs="+", type=Path, default=[ROOT / "pds-corpus" / "CLA-HOME-2024.conditions.json"])
    parser.add_argument("--table", default="insurance-claims-workflow-dev-claims")
    parser.add_argument("--out", type=Path, help="save every judgment here as JSON")
    parser.add_argument("--secret", default="insurance-claims-workflow-dev/anthropic-gateway")
    parser.add_argument("--model", default="au.anthropic.claude-sonnet-5")
    args = parser.parse_args()

    table = boto3.resource("dynamodb").Table(args.table)
    if args.claims == ["all"]:
        items = [item for item in table.scan()["Items"] if item.get("exclusions")]
    else:
        items = [table.get_item(Key={"claim_id": claim_id})["Item"] for claim_id in args.claims]

    os.environ.setdefault("ANTHROPIC_SECRET_ARN", args.secret)
    client = gateway_client()
    splits = load_splits(args.conditions)
    results = {}
    for item in sorted(items, key=lambda item: item["claim_id"]):
        catalogue = build(ROOT / "pds-corpus" / item["coverage"]["pds_id"])
        results[item["claim_id"]] = run_claim(item, lambda m: ask_claude(client, args.model, m), splits, catalogue)
    if args.out:
        args.out.write_text(json.dumps(results, indent=2, default=str))
        print(f"\nsaved to {args.out}")


if __name__ == "__main__":
    main()
