"""Turn one uploaded PDS into its OKF bundle, publish it, and record it in the pds table.

A sensei uploads the PDS's Markdown to the PDS sources bucket as <product>/<pds_id>.md, such as
home/CLA-HOME-2027.md. This stage then:

1. refuses a key that is not <product>/<pds_id>.md, or a product with no builder yet (motor);
2. records the PDS in the pds table as RECEIVED, unless it is already BUNDLED or READY;
3. checks the Markdown is laid out the way the product's template expects;
4. asks the model for one description per concept (descriptions.py), once: the descriptions and the
   build time are saved on the pds item, so a retry rebuilds the same bytes;
5. builds the bundle with okf.py and checks it is the PDS's text, verbatim, with every link working;
6. uploads it to the knowledge bucket under <pds_id>/, and the exclusion catalogue to the derived
   bucket as <pds_id>/exclusions.json, both write-once;
7. marks the PDS BUNDLED. The conditions stage takes it from there and marks it READY.

A PDS that cannot be built (bad layout, text that does not check, an id already published by other
means) is marked FAILED with its problems; uploading a fixed file to the same key starts again.
Errors that a retry may fix, such as the model or S3 failing, are raised.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from pds_bundler import okf, products
from pds_bundler.catalogue import build as build_catalogue
from pds_bundler.descriptions import describe
from pds_bundler.publish import PDS_ID, UploadStopped, check_bundle, put_once, upload_bundle
from shared.log import log

RECEIVED, BUNDLED, READY, FAILED = "RECEIVED", "BUNDLED", "READY", "FAILED"
KEY = re.compile(r"^([a-z]+)/([^/]+)\.md$")
CATALOGUE = "exclusions.json"
BUNDLER = "pds-bundler"


class RunOutcome(str, Enum):
    BUNDLED = "BUNDLED"
    ALREADY_DONE = "ALREADY_DONE"
    FAILED = "FAILED"
    IGNORED = "IGNORED"


@dataclass
class BundlerDeps:
    s3: Any
    pds: Any  # the pds table
    knowledge_bucket: str
    derived_bucket: str
    # (product, message) -> the model's reply; the product picks the system prompt.
    ask: Callable[[str, str], dict]
    model: str
    workdir: Path = Path("/tmp/bundles")
    now: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))


class PdsProblem(Exception):
    """The PDS cannot be built as uploaded. Retrying will not help; a fixed upload will."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def bundle_pds(bucket: str, key: str, deps: BundlerDeps) -> RunOutcome:
    found = KEY.match(key)
    if not found or not PDS_ID.match(found.group(2)) or found.group(1) not in products.KNOWN:
        log("pds_bundler.ignored", bucket=bucket, key=key, reason="not <home|motor>/<PDS-ID>.md")
        return RunOutcome.IGNORED
    product, pds_id = found.groups()

    item = deps.pds.get_item(Key={"pds_id": pds_id}, ConsistentRead=True).get("Item")
    if item and item["status"] in (BUNDLED, READY):
        log("pds_bundler.already_done", pds_id=pds_id, status=item["status"])
        return RunOutcome.ALREADY_DONE

    obj = deps.s3.get_object(Bucket=bucket, Key=key)
    raw = obj["Body"].read()
    sha256 = hashlib.sha256(raw).hexdigest()
    # A retry of this same file keeps what the first attempt saved; a new upload starts afresh.
    if not item or item.get("source_sha256") != sha256:
        item = {
            "pds_id": pds_id,
            "product": product,
            "status": RECEIVED,
            # uploaded-by is set by the portal's upload link: who sent this file.
            "source": {"bucket": bucket, "key": key, "version_id": obj.get("VersionId"),
                       "uploaded_by": obj.get("Metadata", {}).get("uploaded-by")},
            "source_sha256": sha256,
            "received_at": deps.now().isoformat(),
        }
        deps.pds.put_item(Item=item)

    try:
        files, exclusions = _build_and_publish(product, pds_id, key, raw, item, deps)
    except PdsProblem as err:
        deps.pds.update_item(
            Key={"pds_id": pds_id},
            UpdateExpression="SET #s = :failed, problems = :problems, failed_at = :at",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":failed": FAILED, ":problems": err.problems[:50], ":at": deps.now().isoformat()},
        )
        log("pds_bundler.failed", pds_id=pds_id, problems=err.problems[:20])
        return RunOutcome.FAILED

    deps.pds.update_item(
        Key={"pds_id": pds_id},
        UpdateExpression="SET #s = :bundled, bundle = :bundle, bundled_at = :at REMOVE problems",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={
            ":bundled": BUNDLED,
            ":bundle": {"files": files, "exclusions": exclusions, "catalogue": f"{pds_id}/{CATALOGUE}"},
            ":at": deps.now().isoformat(),
        },
    )
    log("pds_bundler.bundled", pds_id=pds_id, files=files, exclusions=exclusions)
    return RunOutcome.BUNDLED


def _build_and_publish(product: str, pds_id: str, key: str, raw: bytes, item: dict, deps: BundlerDeps) -> tuple[int, int]:
    if product not in products.SUPPORTED:
        raise PdsProblem([f"{product} PDSs cannot be built yet"])
    try:
        lines = okf.source_lines(raw)
    except UnicodeDecodeError as err:
        raise PdsProblem([f"the file is not UTF-8 text ({err})"]) from None
    tmpl = products.template(product)
    problems = products.layout_problems(lines, tmpl)
    if problems:
        raise PdsProblem(problems)

    # A PDS is never changed. One already in the knowledge bucket that this stage did not start
    # (it has no saved descriptions) was published another way, and is left alone.
    if "descriptions" not in item and _published(deps, pds_id):
        raise PdsProblem([f"{pds_id} is already in the knowledge bucket; give a new version its own pds id"])

    cfg = {**tmpl, **products.settings(lines, pds_id), "source_path": key,
           "generated_by": f"{BUNDLER} + {deps.model}"}
    if "descriptions" not in item:
        descriptions, usage = describe(lambda message: deps.ask(product, message), lines, okf.description_keys(lines, cfg))
        item["descriptions"], item["generated_at"] = descriptions, deps.now().strftime("%Y-%m-%dT%H:%M:%SZ")
        deps.pds.update_item(
            Key={"pds_id": pds_id},
            UpdateExpression="SET descriptions = :d, generated_at = :at, descriptions_by = :by",
            ExpressionAttributeValues={
                ":d": descriptions,
                ":at": item["generated_at"],
                ":by": {"model": deps.model, **usage},
            },
        )
    cfg["descriptions"] = item["descriptions"]

    root = deps.workdir / pds_id
    shutil.rmtree(root, ignore_errors=True)
    unresolved = okf.build(raw, cfg, root, item["generated_at"])
    problems = [f"clause {number} is referred to but is in no concept" for number in unresolved]
    problems += okf.check(raw, root) + check_bundle(root, pds_id)
    if problems:
        raise PdsProblem(problems)

    catalogue = build_catalogue(root)
    try:
        uploaded, skipped = upload_bundle(deps.s3, deps.knowledge_bucket, pds_id, root)
        put_once(deps.s3, deps.derived_bucket, f"{pds_id}/{CATALOGUE}",
                 json.dumps(catalogue, indent=2).encode("utf-8"), "application/json")
    except UploadStopped as err:
        raise PdsProblem([str(err)]) from None
    return uploaded + skipped, len(catalogue["exclusions"])


def _published(deps: BundlerDeps, pds_id: str) -> bool:
    found = deps.s3.list_objects_v2(Bucket=deps.knowledge_bucket, Prefix=f"{pds_id}/", MaxKeys=1)
    return found.get("KeyCount", 0) > 0
