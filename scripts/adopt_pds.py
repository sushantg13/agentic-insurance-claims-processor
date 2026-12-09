"""Register a PDS that was published before PDS ingestion existed, so the pipeline treats it as ingested.

Such a PDS has its OKF bundle in the knowledge bucket, with its exclusion catalogue and reviewed
conditions under <pds_id>/derived/ beside it. This copies both to the derived bucket, where the
ingestion Lambdas would have put them, and records the PDS as READY in the pds table. Nothing is
sent to a model. From the repo root:

    .venv/bin/python scripts/adopt_pds.py CLA-HOME-2024 home --conditions derived/conditions/v1.json

Every copy is write-once, and the pds item is written only if the PDS has none yet, so running it
again changes nothing.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "lambdas"))

from pds_bundler.publish import put_once  # noqa: E402

TERRAFORM = Path(__file__).resolve().parents[1] / "src" / "infra" / "tenants" / "sushant" / "dev"


def output(name: str) -> str:
    return subprocess.run(["terraform", f"-chdir={TERRAFORM}", "output", "-raw", name],
                          check=True, capture_output=True, text=True).stdout


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pds_id", help="such as CLA-HOME-2024")
    parser.add_argument("product", choices=["home", "motor"])
    parser.add_argument("--catalogue", default="derived/exclusions.json", help="key under <pds_id>/ in the knowledge bucket")
    parser.add_argument("--conditions", required=True, help="key under <pds_id>/ in the knowledge bucket")
    args = parser.parse_args()

    knowledge, derived, table = output("knowledge_bucket"), output("derived_bucket"), output("pds_table")
    s3 = boto3.client("s3")

    def copy(source: str, target: str) -> dict:
        body = s3.get_object(Bucket=knowledge, Key=f"{args.pds_id}/{source}")["Body"].read()
        put_once(s3, derived, f"{args.pds_id}/{target}", body, "application/json")
        return json.loads(body)

    catalogue = copy(args.catalogue, "exclusions.json")
    conditions = copy(args.conditions, "conditions.json")
    missing = [e["id"] for e in catalogue["exclusions"] if e["id"] not in conditions]
    if missing:
        sys.exit(f"Not registered: no conditions for {', '.join(missing)}")

    files = sum(1 for page in s3.get_paginator("list_objects_v2").paginate(Bucket=knowledge, Prefix=f"{args.pds_id}/")
                for found in page.get("Contents", []) if found["Key"].endswith(".md"))
    try:
        boto3.resource("dynamodb").Table(table).put_item(
            Item={
                "pds_id": args.pds_id,
                "product": args.product,
                "status": "READY",
                "adopted": {
                    "from": f"s3://{knowledge}/{args.pds_id}/",
                    "catalogue": f"{args.pds_id}/{args.catalogue}",
                    "conditions": f"{args.pds_id}/{args.conditions}",
                    "at": datetime.now(timezone.utc).isoformat(),
                },
                "bundle": {"files": files, "exclusions": len(catalogue["exclusions"]),
                           "catalogue": f"{args.pds_id}/exclusions.json"},
                "conditions": {"key": f"{args.pds_id}/conditions.json", "exclusions": len(conditions)},
            },
            ConditionExpression="attribute_not_exists(pds_id)",
        )
    except boto3.client("dynamodb").exceptions.ConditionalCheckFailedException:
        print(f"{args.pds_id} already has a pds item; left as it is")
        return
    print(f"{args.pds_id}: READY, {files} bundle files, {len(catalogue['exclusions'])} exclusions with conditions")


if __name__ == "__main__":
    main()
