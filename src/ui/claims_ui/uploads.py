"""Upload links for the portal: a PDS into the PDS sources bucket, a claim into the inbox.

The portal never receives the files itself. It checks what the browser wants to send, then signs a
short-lived S3 presigned POST for each file: that exact key, at most that size, tagged with who
uploaded it. The browser sends the file straight to S3, and the upload starts the pipeline as any
other upload would (a PDS's Markdown starts ingestion; a claim's JSON starts intake).

These are the only writes the portal can make, and only to these keys (see the portal's IAM role).
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

PRODUCTS = ("home", "motor")
# The PDS bundler's rule for an id: capitals, digits and hyphens.
PDS_ID = re.compile(r"^[A-Z0-9]+(?:-[A-Z0-9]+)*$")
# Intake's rule for a claim id.
CLAIM_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
# An attachment's path inside the claim folder, as the claim JSON lists it.
FILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._()-]*(?:/[A-Za-z0-9][A-Za-z0-9 ._()-]*)*$")

MAX_PDS_BYTES = 10 * 1024 * 1024
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 25
LINK_SECONDS = 300
# A PDS in one of these has been, or is being, ingested: its id is taken.
TAKEN = ("RECEIVED", "BUNDLED", "READY")
CLAIMS_FOLDER = "portal"


class Refused(Exception):
    """The upload is not allowed; the message says why, in words a person can act on."""


@dataclass(frozen=True)
class Upload:
    name: str
    key: str
    url: str
    fields: dict[str, str]

    def as_dict(self) -> dict:
        return {"name": self.name, "key": self.key, "url": self.url, "fields": self.fields}


class Uploader:
    def __init__(self, s3: Any, pds_table: Any, pds_bucket: str, inbox_bucket: str, now=lambda: datetime.now(timezone.utc)):
        self.s3 = s3
        self.pds_table = pds_table
        self.pds_bucket = pds_bucket
        self.inbox_bucket = inbox_bucket
        self.now = now

    def _link(self, bucket: str, key: str, user: str, max_bytes: int, content_type: str | None = None) -> Upload:
        fields = {"x-amz-meta-uploaded-by": user}
        conditions: list[Any] = [{"x-amz-meta-uploaded-by": user}, ["content-length-range", 1, max_bytes]]
        if content_type:
            fields["Content-Type"] = content_type
            conditions.append({"Content-Type": content_type})
        post = self.s3.generate_presigned_post(Bucket=bucket, Key=key, Fields=fields, Conditions=conditions,
                                               ExpiresIn=LINK_SECONDS)
        return Upload(posixpath.basename(key), key, post["url"], post["fields"])

    # --- PDS ---

    def pds(self, product: str, pds_id: str, size: int, user: str) -> Upload:
        """A link for one PDS's Markdown, at the key that starts ingestion: <product>/<pds_id>.md."""
        product = (product or "").strip().lower()
        pds_id = (pds_id or "").strip()
        if product not in PRODUCTS:
            raise Refused("Choose Home or Motor.")
        if not PDS_ID.match(pds_id) or len(pds_id) > 40:
            raise Refused("A PDS id uses capital letters, digits and hyphens, for example CLA-HOME-2027.")
        if not 0 < size <= MAX_PDS_BYTES:
            raise Refused(f"The file must be between 1 byte and {MAX_PDS_BYTES // (1024 * 1024)} MB.")
        existing = self.pds_table.get_item(Key={"pds_id": pds_id}).get("Item")
        if existing and existing.get("status") in TAKEN:
            if existing["status"] == "RECEIVED":
                raise Refused(f"{pds_id} is being ingested now. Wait for it to finish or fail.")
            raise Refused(f"{pds_id} is already ingested and can't be changed. A new version needs a new id.")
        if existing and existing.get("product") not in (None, product):
            raise Refused(f"{pds_id} was uploaded before as a {existing['product']} PDS. Use the same product.")
        return self._link(self.pds_bucket, f"{product}/{pds_id}.md", user, MAX_PDS_BYTES, "text/markdown")

    # --- claim ---

    def claim(self, claim_id: str, files: list[dict], user: str) -> dict:
        """Links for one claim's files in a new inbox folder: attachments first, the claim JSON last.

        The claim JSON is what starts intake, so the browser must send it after the others, as the
        returned order says. Intake then checks the claim itself and records why if it refuses it.
        """
        claim_id = (claim_id or "").strip()
        if not CLAIM_ID.match(claim_id):
            raise Refused("The claim JSON needs a claim_id of letters, digits, hyphens and underscores.")
        if not files:
            raise Refused("Choose the claim JSON and its attachments.")
        if len(files) > MAX_FILES:
            raise Refused(f"A claim can have at most {MAX_FILES} files.")
        claim_file = f"claim-{claim_id}.json"
        names = [str(f.get("name", "")) for f in files]
        if names.count(claim_file) != 1:
            raise Refused(f"Include the claim file itself, named {claim_file}.")
        if len(set(names)) != len(names):
            raise Refused("Two files have the same name.")
        for f, name in zip(files, names):
            if not FILE_NAME.match(name) or ".." in name.split("/") or len(name) > 200:
                raise Refused(f"{name or 'A file'} has a name that can't be used.")
            if not 0 < int(f.get("size", 0)) <= MAX_FILE_BYTES:
                raise Refused(f"{name} must be between 1 byte and {MAX_FILE_BYTES // (1024 * 1024)} MB.")
            if name != claim_file and name.startswith("claim-") and name.endswith(".json"):
                raise Refused(f"{name} looks like a second claim. Upload one claim at a time.")

        folder = f"{CLAIMS_FOLDER}/{self.now().strftime('%Y%m%dT%H%M%SZ')}-{claim_id}"
        ordered = [n for n in names if n != claim_file] + [claim_file]
        links = [
            self._link(self.inbox_bucket, f"{folder}/{name}", user, MAX_FILE_BYTES,
                       "application/json" if name == claim_file else None)
            for name in ordered
        ]
        return {"folder": folder, "uploads": [link.as_dict() | {"name": name} for link, name in zip(links, ordered)]}
