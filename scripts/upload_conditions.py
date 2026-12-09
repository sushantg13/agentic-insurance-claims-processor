"""Upload one PDS's exclusion conditions to the knowledge bucket, as <pds_id>/derived/conditions/vN.json.

exclusion_conditions.py saves the split of each exclusion to a file a person reviews. Reruns of
some exclusions can be saved to further files; they are layered in the order given, a later file
replacing an earlier one's split of the same exclusion. From the repo root:

    .venv/bin/python scripts/upload_conditions.py pds-corpus/CLA-HOME-2024 --pds-id CLA-HOME-2024 \\
        --bucket "$(terraform -chdir=src/infra/tenants/sushant/dev output -raw knowledge_bucket)" \\
        pds-corpus/CLA-HOME-2024.conditions.json pds-corpus/CLA-HOME-2024.conditions-rerun.json

Nothing is uploaded unless every exclusion in the catalogue has a split and no split has a problem.
Each upload is the next version, v1, v2 and so on, and the exclusions agent reads the highest. Like the
bundle, a version is written only if no file has its name yet, so a published version never changes.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

from exclusion_catalogue import build

CONDITIONS = "derived/conditions/"
VERSION = re.compile(r"v(\d+)\.json")


def layered(paths: list[Path]) -> dict:
    splits = {}
    for path in paths:
        splits.update(json.loads(path.read_text()))
    return splits


def next_version(names: list[str]) -> str:
    """The name after the highest version already published: v1.json when there is none."""
    published = [int(match.group(1)) for name in names if (match := VERSION.fullmatch(name))]
    return f"v{max(published, default=0) + 1}.json"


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
    s3 = boto3.client("s3")
    prefix = f"{args.pds_id}/{CONDITIONS}"
    names = [
        found["Key"].removeprefix(prefix)
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=args.bucket, Prefix=prefix)
        for found in page.get("Contents", [])
    ]
    key = prefix + next_version(names)
    try:
        s3.put_object(
            Bucket=args.bucket,
            Key=key,
            Body=json.dumps(body, indent=2).encode("utf-8"),
            ContentType="application/json",
            IfNoneMatch="*",  # only if no file has this name yet; S3 refuses otherwise
        )
    except ClientError as err:
        if err.response["Error"]["Code"] != "PreconditionFailed":
            raise
        sys.exit(f"Stopped: {key} appeared while uploading. Run it again to publish the next version.")
    print(f"{key}: {len(body)} exclusions' conditions uploaded")


if __name__ == "__main__":
    main()
