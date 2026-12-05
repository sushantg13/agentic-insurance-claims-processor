"""The read tool: files from one PDS's folder in the knowledge bucket, and nothing else.

The model only ever names a path inside the PDS, such as "glossary/theft.md".
Code adds the PDS folder, taken from the claim's policy, so the model cannot
choose which PDS it reads. Every file read is recorded, so citations can be
checked against what was actually read.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass, field
from typing import Any

from botocore.exceptions import ClientError

# Letters, digits, hyphens, dots, underscores and slashes only: no backslashes,
# no %-encoding, no spaces.
SAFE_PATH = re.compile(r"^[A-Za-z0-9._/-]+$")
MAX_FILES_PER_CALL = 10


class OutsidePds(ValueError):
    """The path is not a Markdown file inside this PDS's folder."""


@dataclass
class Read:
    path: str
    etag: str


@dataclass
class Knowledge:
    s3: Any
    bucket: str
    pds_id: str
    files: dict[str, str] = field(default_factory=dict)  # path -> text, for every file read
    reads: list[Read] = field(default_factory=list)  # in the order they were read

    def read(self, paths: list[str]) -> str:
        """The tool's reply: each requested file's numbered lines, or why it could not be read."""
        if len(paths) > MAX_FILES_PER_CALL:
            return f"ERROR: read at most {MAX_FILES_PER_CALL} files per call."
        return "\n\n".join(self._read_one(path) for path in paths)

    def _read_one(self, requested: str) -> str:
        try:
            path = inside_pds(requested)
        except OutsidePds as err:
            return f"=== {requested} ===\nERROR: {err}"
        if path not in self.files:
            try:
                obj = self.s3.get_object(Bucket=self.bucket, Key=f"{self.pds_id}/{path}")
            except ClientError as err:
                if err.response["Error"]["Code"] != "NoSuchKey":
                    raise
                return f"=== {path} ===\nERROR: no such file in this PDS."
            self.files[path] = obj["Body"].read().decode("utf-8")
            self.reads.append(Read(path=path, etag=obj["ETag"].strip('"')))
        return f"=== {path} ===\n{numbered(self.files[path])}"


def numbered(text: str) -> str:
    """Each line prefixed with its number, like "12| text", so the agent can cite lines by number."""
    return "\n".join(f"{n}| {line}" for n, line in enumerate(text.splitlines(), start=1))


def front_matter_lines(text: str) -> int:
    """How many lines the front matter takes, counting both --- lines; 0 if there is none."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return 0
    for n, line in enumerate(lines[1:], start=2):
        if line.strip() == "---":
            return n
    return 0


def inside_pds(requested: str) -> str:
    """Tidy the path, then refuse it unless it is a Markdown file inside the PDS folder.

    The path is tidied first, so "insured-events/../glossary/theft.md" is allowed
    (it is glossary/theft.md) while "../CLA-MOTOR-2026/index.md" is not.
    """
    if not SAFE_PATH.match(requested):
        raise OutsidePds("use plain paths like glossary/theft.md")
    if requested.startswith("/"):
        raise OutsidePds("paths are relative to the PDS folder; drop the leading /")
    path = posixpath.normpath(requested)
    if path == ".." or path.startswith("../"):
        raise OutsidePds("that path leaves this PDS's folder")
    if not path.endswith(".md"):
        raise OutsidePds("only .md files can be read")
    return path
