#!/usr/bin/env python3
"""Build or check one PDS's OKF bundle locally, from a full config (scripts/pds-config/, not committed).

The converter itself is src/lambdas/pds_bundler/okf.py, the code the pds_bundler Lambda runs. A
local config holds the whole layout plus every description, so a rebuild reproduces a published
bundle exactly:

    .venv/bin/python scripts/pds_to_okf.py build --config scripts/pds-config/CLA-HOME-2024.yaml \\
        --bundle okf-bundles --generated-at 2026-11-23T06:40:29Z
    .venv/bin/python scripts/pds_to_okf.py check --config scripts/pds-config/CLA-HOME-2024.yaml --bundle okf-bundles

Output goes to <bundle>/<pds-id>/, the layout the knowledge bucket holds.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "lambdas"))

from pds_bundler import okf  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


def load(config: str) -> tuple[dict, bytes]:
    cfg = yaml.safe_load(Path(config).read_text(encoding="utf-8"))
    return cfg, (REPO / cfg["source_path"]).read_bytes()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("build", "check"):
        p = sub.add_parser(name)
        p.add_argument("--config", required=True)
        p.add_argument("--bundle", required=True)
        if name == "build":
            p.add_argument("--force", action="store_true", help="delete and rebuild the PDS directory")
            p.add_argument("--generated-at", help="RFC 3339 timestamp for generated.at (default: now)")
    args = parser.parse_args()

    cfg, raw = load(args.config)
    root = Path(args.bundle) / cfg["pds_id"]
    if args.command == "check":
        problems = okf.check(raw, root)
        for problem in problems:
            print(problem)
        print(f"checked {root}: {len(problems)} problem(s)")
        return 1 if problems else 0

    if root.exists():
        if not args.force:
            print(f"{root} exists; pass --force to rebuild it", file=sys.stderr)
            return 1
        shutil.rmtree(root)
    generated_at = args.generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    unresolved = okf.build(raw, cfg, root, generated_at)
    print(f"wrote {sum(1 for _ in root.rglob('*.md'))} files under {root}")
    print(f"numbering gaps: {', '.join(okf.numbering_gaps_of(raw, cfg)) or 'none'}")
    if unresolved:
        print(f"UNRESOLVED clause references: {', '.join(unresolved)}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
