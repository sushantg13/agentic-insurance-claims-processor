"""Checks a bundle must pass before it is published, and the write-once upload.

A published file is never replaced. Each file is uploaded with "only if no file has this name yet";
a file already there with the same content is skipped, so an interrupted upload can be finished,
and one with different content stops the upload.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from botocore.exceptions import ClientError

# pds_ids look like CLA-HOME-2024: capitals, digits and hyphens only.
PDS_ID = re.compile(r"^[A-Z0-9][A-Z0-9-]*$")
FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)
PDS_ID_FIELD = re.compile(r'^x-claurich-pds-id:\s*"?([^"\n]+?)"?\s*$', re.M)
# Markdown links: [text](target). The target is what we check.
LINK = re.compile(r"\]\(([^)\s]+)\)")
MARKDOWN = "text/markdown; charset=utf-8"


class UploadStopped(Exception):
    """A file in the bucket differs from the one being published. Nothing about it was changed."""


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


def put_once(s3, bucket: str, key: str, body: bytes, content_type: str) -> bool:
    """Upload unless a file has this name. True if uploaded, False if the same content was already there."""
    try:
        s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=body,
            ContentType=content_type,
            IfNoneMatch="*",  # only if no file has this name yet; S3 refuses otherwise
        )
        return True
    except ClientError as err:
        if err.response["Error"]["Code"] != "PreconditionFailed":
            raise
    # The file is already there. Same content means an earlier run uploaded it.
    # S3's ETag for a single upload is the MD5 fingerprint of the content.
    etag = s3.head_object(Bucket=bucket, Key=key)["ETag"].strip('"')
    if etag != hashlib.md5(body).hexdigest():
        raise UploadStopped(f"{key} is already in the bucket with different content")
    return False


def upload_bundle(s3, bucket: str, pds_id: str, folder: Path) -> tuple[int, int]:
    """Upload every file under <pds_id>/. Returns (uploaded, already there)."""
    uploaded = skipped = 0
    for path in bundle_files(folder):
        key = f"{pds_id}/{path.relative_to(folder).as_posix()}"
        if put_once(s3, bucket, key, path.read_bytes(), MARKDOWN):
            uploaded += 1
        else:
            skipped += 1
    return uploaded, skipped
