"""Run the coverage agent from this machine against the real gateway and knowledge bucket.

Nothing is written to AWS. Pick a hardcoded fact set by name, or pass a fact
sheet saved by try_fact_extractor.py --out:

    python scripts/try_coverage.py fire
    python scripts/try_coverage.py all
    python scripts/try_coverage.py --facts-file /tmp/sheets/home-fire.json

Each run prints every step the agent took (its reasoning and the files it read),
then its answer next to the cover the answer key expects.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "lambdas"))

from coverage.agent import NoAnswer, build_message, find_cover  # noqa: E402
from coverage.knowledge import Knowledge  # noqa: E402
from shared.gateway import gateway_client  # noqa: E402

HOME_POLICY = {"policy_id": "POL-HOME-101540", "product": "home", "cover": "building_and_contents", "pds_id": "CLA-HOME-2024"}

# Fact sets taken from the fact extractor's output on the sample claims. Edit freely.
CASES = {
    "burglary": {
        "expected": "4.3",
        "facts": [
            "The claimant came home to find the rear door forced.",
            "A television was taken.",
            "A laptop was taken.",
            "Police attended and gave event number SAPOL-2026-018842.",
            "A photo shows the forced rear door lock and damaged frame.",
        ],
    },
    "fire": {
        "expected": "4.1",
        "facts": [
            "The claimant was cooking dinner when a pan of oil on the stovetop caught fire.",
            "The flames spread to the cabinetry above the cooktop.",
            "The flames spread up the wall to the ceiling.",
            "The fire brigade put out the fire.",
            "The claimant says the damage is to the building.",
            "The kitchen cabinetry is burnt.",
            "The wall behind the cooktop is burnt.",
            "The ceiling above the cooktop is burnt.",
            "The fire brigade gave the claimant an attendance report.",
            "The attendance report confirms the fire started as a stovetop oil fire.",
            "The house is still safe to live in.",
            "No emergency make-safe work was needed.",
            "Repairs are quoted at about $38,000.",
            "The claimant gives the location as the kitchen of the insured home in Adelaide SA.",
            "A photo shows fire-damaged kitchen cabinetry.",
            "A photo shows a scorched wall and ceiling.",
            "A fire brigade attendance report confirms a stovetop oil fire.",
        ],
    },
    "cigarette": {
        "expected": "4.1 (then excluded by 4.1.2)",
        "facts": [
            "The claimant dropped a lit cigarette on the living room carpet.",
            "It left a burn mark about the size of a coin.",
            "Nothing caught alight.",
            "There was no flame and no fire, just a scorch mark on the pile.",
            "Replacing the carpet is quoted at about $1,200.",
        ],
    },
    "storm": {
        "expected": "4.6",
        "facts": [
            "On Boxing Day afternoon there was a violent storm with thunder and lightning.",
            "The rain was the heaviest the claimant has seen there and lasted hours.",
            "Run-off poured down the slope from the back fence toward the house.",
            "By that evening the ground along the eastern side of the house had washed out.",
            "There was an open void under the edge of the footing where the soil used to be.",
            "Since then the eastern end of the house has dropped, with stair-step cracks in the brickwork.",
            "According to the first engineer, the rainfall washed the founding material out from under the footing.",
            "According to the second engineer, a raised water table and seasonal clay movement moved the footing.",
            "A survey found no evidence of water entering the building through the roof, walls or openings.",
        ],
    },
}


def run(name: str, facts: list[str], expected: str, client, model: str, s3, bucket: str) -> None:
    print(f"\n=== {name} (expected {expected})")
    knowledge = Knowledge(s3=s3, bucket=bucket, pds_id=HOME_POLICY["pds_id"])
    try:
        result = find_cover(client, model, knowledge, build_message(facts, HOME_POLICY))
    except NoAnswer as err:
        print(f"NO ANSWER: {err}")
        print(f"  files read: {[r.path for r in knowledge.reads]}")
        return

    for step in result.steps:
        print(f"[{step.turn}] {step.reasoning or '(no reasoning text)'}")
        print(f"    {step.tool}: {step.detail}")
    answer = result.answer
    print(f"\nANSWER: {answer['clause']} {answer['title']}")
    print(f"  {answer['reason']}")
    for citation in answer["citations"]:
        print(f"  cite {citation['path']}: {citation['snippet']!r}")
    for warning in result.warnings:
        print(f"  WARNING: {warning}")
    print(f"  files read: {len(knowledge.reads)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("case", nargs="?", help=f"one of {', '.join(CASES)}, or all")
    parser.add_argument("--facts-file", type=Path, help="a fact sheet saved by try_fact_extractor.py --out")
    parser.add_argument("--secret", default="insurance-claims-workflow-dev/anthropic-gateway")
    parser.add_argument("--model", default="au.anthropic.claude-sonnet-5")
    parser.add_argument("--bucket", default="insurance-claims-workflow-dev-knowledge-829408050963")
    args = parser.parse_args()

    os.environ.setdefault("ANTHROPIC_SECRET_ARN", args.secret)
    client, s3 = gateway_client(), boto3.client("s3")

    if args.facts_file:
        sheet = json.loads(args.facts_file.read_text())
        facts = [f["fact"] for f in sheet["facts"]]
        run(args.facts_file.stem, facts, "see expected.json", client, args.model, s3, args.bucket)
    elif args.case == "all":
        for name, case in CASES.items():
            run(name, case["facts"], case["expected"], client, args.model, s3, args.bucket)
    elif args.case in CASES:
        case = CASES[args.case]
        run(args.case, case["facts"], case["expected"], client, args.model, s3, args.bucket)
    else:
        parser.error(f"choose a case ({', '.join(CASES)}, all) or --facts-file")


if __name__ == "__main__":
    main()
