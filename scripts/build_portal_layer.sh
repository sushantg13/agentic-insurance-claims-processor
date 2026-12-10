#!/usr/bin/env bash
# Build the Lambda layer holding FastAPI, Mangum, ReportLab and markdown-it-py for the portal API, for Terraform to zip and upload.
# Run once before terraform plan, and again after changing a pinned version.
# It downloads wheels built for Lambda (Linux arm64, Python 3.12), not for this machine. Lambda's
# Python 3.12 runs on Amazon Linux 2023 (glibc 2.34), so manylinux_2_28 wheels (Pillow's) work there.
set -euo pipefail

FASTAPI_VERSION="0.165.2"
MANGUM_VERSION="0.22.0"
REPORTLAB_VERSION="5.1.3"
MARKDOWN_IT_VERSION="4.3.0"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="$REPO_ROOT/src/infra/.build/portal-layer/python"

rm -rf "$TARGET"
mkdir -p "$TARGET"
python3 -m pip install \
  --quiet \
  --platform manylinux2014_aarch64 \
  --platform manylinux_2_28_aarch64 \
  --implementation cp \
  --python-version 3.12 \
  --only-binary=:all: \
  --target "$TARGET" \
  "fastapi==$FASTAPI_VERSION" \
  "mangum==$MANGUM_VERSION" \
  "reportlab==$REPORTLAB_VERSION" \
  "markdown-it-py==$MARKDOWN_IT_VERSION"

echo "Layer built in $TARGET"
