"""Run the fact extractor on claim files from this machine, without deploying.

It uses the same code as the Lambda: build the message, call Claude through the
gateway, check every quote. Nothing is written to AWS. The gateway secret is read
with your local AWS credentials. Each claim is one model call.

    python scripts/try_fact_extractor.py claims/home-fire/claim-*.json

Each claim's facts are printed as a list: "-" is a plain fact, "~" a hedged one,
and the source is shown when it is not the narrative. Pass --out to also save
each full fact sheet as JSON.

The product (home or motor) is read from the policy id, as the policy record is
not looked up here.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "lambdas"))

from fact_extractor.llm import ask_claude, build_message  # noqa: E402
from fact_extractor.quotes import check_quotes, sources  # noqa: E402
from shared.gateway import gateway_client  # noqa: E402


def extract(ask, path: Path) -> dict:
    claim = json.loads(path.read_text())
    texts = sources(claim)
    product = "motor" if "MOTOR" in claim["policy_id"] else "home"
    sheet = ask(build_message(claim, product, texts))
    facts, bad_facts = check_quotes(sheet["facts"], texts)
    mismatches, bad_mismatches = check_quotes(sheet["form_mismatches"], texts)
    return {
        "claim": path.parent.name,
        "facts": facts,
        "form_mismatches": mismatches,
        "unsupported": bad_facts + bad_mismatches,
        "contains_instructions": sheet["contains_instructions"],
    }


def show(result: dict) -> None:
    print(f"\n=== {result['claim']} ({len(result['facts'])} facts)")
    for fact in result["facts"]:
        source = "" if fact["source"] == "narrative" else f"  [{fact['source']}]"
        print(f"{'~' if fact['hedged'] else '-'} {fact['fact']}{source}")
    for mismatch in result["form_mismatches"]:
        print(f"! form says {mismatch['form_field']} = {mismatch['form_value']}; text says: {mismatch['text_says']}")
    for entry in result["unsupported"]:
        print(f"x dropped, quote not found: {entry.get('fact') or entry.get('text_says')}  (quote: {entry['quote']!r})")
    if result["contains_instructions"]:
        print("! the text contains instructions addressed to an AI")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("claims", nargs="+", type=Path, help="claim JSON files")
    parser.add_argument("--out", type=Path, help="folder to also save one JSON fact sheet per claim")
    parser.add_argument("--secret", default="insurance-claims-workflow-dev/anthropic-gateway")
    parser.add_argument("--model", default="au.anthropic.claude-sonnet-5")
    args = parser.parse_args()

    os.environ.setdefault("ANTHROPIC_SECRET_ARN", args.secret)
    ask = partial(ask_claude, gateway_client(), args.model)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)

    # Claims run four at a time; results print in the order the files were given.
    with ThreadPoolExecutor(max_workers=4) as pool:
        for result in pool.map(partial(extract, ask), args.claims):
            show(result)
            if args.out:
                (args.out / f"{result['claim']}.json").write_text(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
