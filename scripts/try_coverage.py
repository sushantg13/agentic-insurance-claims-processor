"""Run the coverage agent from this machine against the real gateway and knowledge bucket.

Nothing is written to AWS. Pick a claim's saved fact sheet from fact-sheets/ by
name, or pass any sheet saved by try_fact_extractor.py --out. From the repo root:

    .venv/bin/python scripts/try_coverage.py home-fire
    .venv/bin/python scripts/try_coverage.py all
    .venv/bin/python scripts/try_coverage.py --facts-file /tmp/sheets/home-fire.json

To refresh the saved fact sheets first (one model call per claim):

    .venv/bin/python scripts/try_fact_extractor.py claims/home-*/claim-*.json --out fact-sheets

Each run prints the facts, then every step the agent took (its reasoning, the
chain it wrote and the files it read), then its cause chain and its answer next
to the cover the answer key expects.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "lambdas"))

from coverage.agent import NoAnswer, find_cover  # noqa: E402
from coverage.citations import plain  # noqa: E402
from coverage.knowledge import Knowledge  # noqa: E402
from shared.gateway import gateway_client  # noqa: E402

HOME_POLICY = {"policy_id": "POL-HOME-101540", "product": "home", "cover": "building_and_contents", "pds_id": "CLA-HOME-2024"}

# Fact sheets saved by: python scripts/try_fact_extractor.py claims/home-*/claim-*.json --out fact-sheets
SHEETS = Path(__file__).resolve().parents[1] / "fact-sheets"

# The cover each claim should fall under, from its expected.json.
EXPECTED = {
    "home-burglary": "4.3",
    "home-fire": "4.1",
    "home-cigarette-scorch": "4.1 (then excluded by 4.1.2)",
    "home-storm-subsidence": "4.6",
}


def load_facts(path: Path) -> list[str]:
    return [f["fact"] for f in json.loads(path.read_text())["facts"]]


def run(name: str, facts: list[str], expected: str, client, model: str, s3, bucket: str) -> None:
    print(f"\n=== {name} (expected {expected})")
    knowledge = Knowledge(s3=s3, bucket=bucket, pds_id=HOME_POLICY["pds_id"])
    try:
        result = find_cover(client, model, knowledge, facts, HOME_POLICY)
    except NoAnswer as err:
        print(f"NO ANSWER: {err}")
        print(f"  files read: {[r.path for r in knowledge.reads]}")
        return

    for n, fact in enumerate(facts, start=1):
        print(f"  F{n}. {fact}")
    for step in result.steps:
        print(f"[{step.turn}] {step.reasoning or '(no reasoning text)'}")
        detail = "recorded" if step.tool == "chain" and isinstance(step.detail, dict) else step.detail
        print(f"    {step.tool}: {detail}")
    print_chain(result.chain)
    answer = result.answer
    print(f"\nANSWER: {answer['clause']} {answer['title']}")
    print(f"  {answer['reason']}")
    for citation in result.citations:
        print(f"  cite {citation.path} lines {citation.lines}: {plain(citation.text)!r}")
    names = [item["item"] for item in result.chain["items"]]
    for entry in result.items:
        name = names[entry.item - 1] + ("" if entry.claimed else " (not claimed)")
        if not entry.insured:
            print(f"  item {entry.item} {name}: not insured ({entry.why})")
            continue
        cited = entry.citation
        print(f"  item {entry.item} {name}: {entry.words!r} in {cited.path} lines {cited.lines}: {plain(cited.text)!r}")
    for warning in result.warnings:
        print(f"  WARNING: {warning}")
    print(f"  files read: {len(knowledge.reads)}")


def print_chain(chain: dict | None) -> None:
    if not chain:
        return
    print("\nCHAIN:")
    for n, link in enumerate(chain["links"], start=1):
        linked = f", linked by {link['linked_by']}" if link.get("linked_by") else ""
        print(f"  {n}. {link['says']}  [{', '.join(link['fact_ids'])}{linked}]")
    for other in chain.get("other_causes", []):
        print(f"  other cause: {other['says']}  [{', '.join(other['fact_ids'])}]")
    for item in chain.get("items", []):
        print(f"  item: {item['item']}, where: {item['where']}  [{', '.join(item['fact_ids'])}]")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("case", nargs="?", help=f"one of {', '.join(EXPECTED)}, or all")
    parser.add_argument("--facts-file", type=Path, help="a fact sheet saved by try_fact_extractor.py --out")
    parser.add_argument("--secret", default="insurance-claims-workflow-dev/anthropic-gateway")
    parser.add_argument("--model", default="au.anthropic.claude-sonnet-5")
    parser.add_argument("--bucket", default="insurance-claims-workflow-dev-knowledge-829408050963")
    args = parser.parse_args()

    os.environ.setdefault("ANTHROPIC_SECRET_ARN", args.secret)
    client, s3 = gateway_client(), boto3.client("s3")

    if args.facts_file:
        name = args.facts_file.stem
        run(name, load_facts(args.facts_file), EXPECTED.get(name, "unknown"), client, args.model, s3, args.bucket)
    elif args.case == "all":
        for name, expected in EXPECTED.items():
            run(name, load_facts(SHEETS / f"{name}.json"), expected, client, args.model, s3, args.bucket)
    elif args.case in EXPECTED:
        facts = load_facts(SHEETS / f"{args.case}.json")
        run(args.case, facts, EXPECTED[args.case], client, args.model, s3, args.bucket)
    else:
        parser.error(f"choose a claim ({', '.join(EXPECTED)}, all) or --facts-file")

if __name__ == "__main__":
    main()
