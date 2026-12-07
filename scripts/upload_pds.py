"""Upload one PDS's OKF bundle to the knowledge bucket. A published file is never replaced.

The bundle goes into a folder named by its pds_id, the id the policies table
binds each policy to:

    python scripts/upload_pds.py --bucket "$(terraform -chdir=src/infra/tenants/sushant/dev output -raw knowledge_bucket)" \\
        --pds-id CLA-HOME-2024 pds-corpus/CLA-HOME-2024

Before anything is sent, the bundle is checked:
- every file with frontmatter names this pds_id, so a bundle cannot be filed under the wrong PDS;
- every relative link points to a file inside the bundle, so following a link never leaves it.

The exclusion catalogue (exclusion_catalogue.py) is built from the bundle and uploaded with it, as
<pds_id>/derived/exclusions.json, so the exclusions stage never has to parse the PDS.

Each file is uploaded with "only if no file has this name yet". Running the
script again is safe: a file already there with the same content is skipped,
and a file already there with different content stops the script.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

from exclusion_catalogue import build

# pds_ids look like CLA-HOME-2024: capitals, digits and hyphens only.
PDS_ID = re.compile(r"^[A-Z0-9][A-Z0-9-]*$")
FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)
PDS_ID_FIELD = re.compile(r'^x-claurich-pds-id:\s*"?([^"\n]+?)"?\s*$', re.M)
# Markdown links: [text](target). The target is what we check.
LINK = re.compile(r"\]\(([^)\s]+)\)")
MARKDOWN = "text/markdown; charset=utf-8"
CATALOGUE = "derived/exclusions.json"


class UploadStopped(Exception):
    """A file in the bucket differs from the bundle. Nothing about it was changed."""


def bundle_files(folder: Path) -> list[Path]:
    return sorted(folder.rglob("*.md"))


def check_bundle(folder: Path, pds_id: str) -> list[str]:
    """Return every problem found. An empty list means the bundle may be uploaded."""
    files = bundle_files(folder)
    if not files:
        return [f"no .md files in {folder}"]

    root = folder.resolve()
    problems = []
    for path in files:
        name = path.relative_to(folder).as_posix()
        text = path.read_text(encoding="utf-8")

        # Index pages have no frontmatter; every concept file does, and must name this PDS.
        frontmatter = FRONTMATTER.match(text)
        if frontmatter:
            found = PDS_ID_FIELD.search(frontmatter.group(1))
            if found is None or found.group(1) != pds_id:
                problems.append(f"{name}: frontmatter does not name {pds_id}")

        for link in LINK.findall(text):
            target = link.split("#", 1)[0]  # "theft.md#definition" points to theft.md
            if not target or "://" in target or target.startswith("mailto:"):
                continue  # a link within the same page, or to the web
            resolved = (path.parent / target).resolve()
            if not resolved.is_relative_to(root) or not resolved.is_file():
                problems.append(f"{name}: link {link} does not point to a file in the bundle")
    return problems


def catalogue_body(folder: Path) -> bytes:
    """The exclusion catalogue as it is uploaded. Built the same way every time, so a rerun matches."""
    return json.dumps(build(folder), indent=2).encode("utf-8")


def upload(s3, bucket: str, pds_id: str, folder: Path, catalogue: bytes) -> tuple[int, int]:
    """Upload every file, and the catalogue, under <pds_id>/. Returns (uploaded, already there)."""
    files = [(path.relative_to(folder).as_posix(), path.read_bytes(), MARKDOWN) for path in bundle_files(folder)]
    files.append((CATALOGUE, catalogue, "application/json"))
    uploaded = skipped = 0
    for name, body, content_type in files:
        key = f"{pds_id}/{name}"
        try:
            s3.put_object(
                Bucket=bucket,
                Key=key,
                Body=body,
                ContentType=content_type,
                IfNoneMatch="*",  # only if no file has this name yet; S3 refuses otherwise
            )
            uploaded += 1
        except ClientError as err:
            if err.response["Error"]["Code"] != "PreconditionFailed":
                raise
            # The file is already there. Same content means an earlier run uploaded it.
            # S3's ETag for a single upload is the MD5 fingerprint of the content.
            etag = s3.head_object(Bucket=bucket, Key=key)["ETag"].strip('"')
            if etag != hashlib.md5(body).hexdigest():
                raise UploadStopped(f"{key} is already in the bucket with different content") from None
            skipped += 1
    return uploaded, skipped


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="the PDS's OKF bundle folder")
    parser.add_argument("--bucket", required=True, help="the knowledge bucket")
    parser.add_argument("--pds-id", required=True, help="the id policies use for this PDS, such as CLA-HOME-2024")
    args = parser.parse_args()

    if not PDS_ID.match(args.pds_id):
        sys.exit(f"pds id {args.pds_id!r} should look like CLA-HOME-2024")
    problems = check_bundle(args.folder, args.pds_id)
    if problems:
        sys.exit("Nothing uploaded. Fix these first:\n" + "\n".join(f"  {p}" for p in problems))

    catalogue = catalogue_body(args.folder)
    built = json.loads(catalogue)
    print(f"catalogue: {len(built['exclusions'])} exclusions, {len(built['waiting_periods'])} waiting periods")
    if built["covers_without_exclusions"]:
        # Some covers have none; a PDS whose headings differ shows up here too.
        print(f"  no exclusions heading under: {', '.join(built['covers_without_exclusions'])}")
    try:
        uploaded, skipped = upload(boto3.client("s3"), args.bucket, args.pds_id, args.folder, catalogue)
    except UploadStopped as err:
        sys.exit(f"Stopped: {err}. A published PDS is never changed; give a new version its own pds id.")
    print(f"{args.pds_id}: {uploaded} files uploaded, {skipped} already there")


if __name__ == "__main__":
    main()
