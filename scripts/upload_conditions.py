"""Upload one PDS's exclusion conditions to the knowledge bucket, as <pds_id>/derived/conditions.json.

exclusion_conditions.py saves the split of each exclusion to a file a person reviews. Reruns of
some exclusions can be saved to further files; they are layered in the order given, a later file
replacing an earlier one's split of the same exclusion. From the repo root:

    .venv/bin/python scripts/upload_conditions.py pds-corpus/CLA-HOME-2024 --pds-id CLA-HOME-2024 \\
        --bucket "$(terraform -chdir=src/infra/tenants/sushant/dev output -raw knowledge_bucket)" \\
        pds-corpus/CLA-HOME-2024.conditions.json pds-corpus/CLA-HOME-2024.conditions-rerun.json

Nothing is uploaded unless every exclusion in the catalogue has a split and no split has a problem.
Like the bundle, the file is uploaded only if none is there yet, so published conditions never change.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

from exclusion_catalogue import build

CONDITIONS = "derived/conditions.json"


def layered(paths: list[Path]) -> dict:
    splits = {}
    for path in paths:
        splits.update(json.loads(path.read_text()))
    return splits


def check(catalogue: dict, splits: dict) -> list[str]:
    """Every reason not to upload. None means every exclusion has a clean split."""
    ids = [entry["id"] for entry in catalogue["exclusions"]]
    problems = [f"{exclusion_id}: no split" for exclusion_id in ids if exclusion_id not in splits]
    problems += [f"{exclusion_id}: not in the catalogue" for exclusion_id in splits if exclusion_id not in ids]
    for exclusion_id, split in splits.items():
        problems += [f"{exclusion_id}: {problem}" for problem in split.get("problems", [])]
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="the PDS's OKF bundle folder")
    parser.add_argument("splits", nargs="+", type=Path, help="split files, later ones layered over earlier")
    parser.add_argument("--bucket", required=True, help="the knowledge bucket")
    parser.add_argument("--pds-id", required=True, help="such as CLA-HOME-2024")
    args = parser.parse_args()

    splits = layered(args.splits)
    problems = check(build(args.folder), splits)
    if problems:
        sys.exit("Nothing uploaded. Fix these first:\n" + "\n".join(f"  {p}" for p in problems))
    body = {exclusion_id: {"groups": split["groups"]} for exclusion_id, split in sorted(splits.items())}
    try:
        boto3.client("s3").put_object(
            Bucket=args.bucket,
            Key=f"{args.pds_id}/{CONDITIONS}",
            Body=json.dumps(body, indent=2).encode("utf-8"),
            ContentType="application/json",
            IfNoneMatch="*",  # only if no file has this name yet; S3 refuses otherwise
        )
    except ClientError as err:
        if err.response["Error"]["Code"] != "PreconditionFailed":
            raise
        sys.exit(f"Stopped: {args.pds_id}/{CONDITIONS} is already in the bucket. Published conditions never change.")
    print(f"{args.pds_id}: {len(body)} exclusions' conditions uploaded")


if __name__ == "__main__":
    main()
