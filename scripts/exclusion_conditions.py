"""Split a PDS's exclusions into conditions from this machine, to try a few or review them.

The splitter itself is src/lambdas/pds_conditions/split.py, the code the pds_conditions Lambda
runs, with its prompt split_prompt.md. From the repo root:

    .venv/bin/python scripts/exclusion_conditions.py pds-corpus/CLA-HOME-2024 --only 8.16,4.6.2-b3
    .venv/bin/python scripts/exclusion_conditions.py pds-corpus/CLA-HOME-2024 --out conditions.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "lambdas"))

from pds_bundler.catalogue import build  # noqa: E402
from pds_conditions.split import (  # noqa: E402, F401
    SCHEMA,
    SYSTEM,
    NoSplit,
    ask_claude,
    build_message,
    check_split,
    split_catalogue,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="the PDS's OKF bundle folder")
    parser.add_argument("--only", help="comma-separated exclusion ids, to try a few")
    parser.add_argument("--out", type=Path, help="save the splits here as JSON")
    parser.add_argument("--secret", default="insurance-claims-workflow-dev/anthropic-gateway")
    parser.add_argument("--model", default="au.anthropic.claude-sonnet-5")
    args = parser.parse_args()

    from shared.gateway import gateway_client

    os.environ.setdefault("ANTHROPIC_SECRET_ARN", args.secret)
    client = gateway_client()
    only = set(args.only.split(",")) if args.only else None
    splits = split_catalogue(lambda message: ask_claude(client, args.model, message), build(args.folder), only)

    for exclusion_id, split in splits.items():
        print(f"\n{exclusion_id}")
        for g, group in enumerate(split["groups"], start=1):
            print(f"  group {g}  (combine {group['combine']})")
            for condition in group["conditions"]:
                absence = "  (absence)" if condition["absence"] else ""
                print(f"    condition [{condition['part']}] {condition['says']}{absence}")
            for exception in group["exceptions"]:
                print(f"    exception  {exception['says']}")
        for problem in split["problems"]:
            print(f"  PROBLEM: {problem}")
    if args.out:
        args.out.write_text(json.dumps(splits, indent=2))
        print(f"\nsaved {len(splits)} splits to {args.out}")


if __name__ == "__main__":
    main()
