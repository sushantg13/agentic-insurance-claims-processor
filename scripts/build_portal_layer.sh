#!/usr/bin/env bash
# Build the Lambda layer holding FastAPI and Mangum for the portal API, for Terraform to zip and upload.
# Run once before terraform plan, and again after changing a pinned version.
# It downloads wheels built for Lambda (Linux arm64, Python 3.12), not for this machine.
set -euo pipefail

FASTAPI_VERSION="0.165.2"
MANGUM_VERSION="0.22.0"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="$REPO_ROOT/src/infra/.build/portal-layer/python"

rm -rf "$TARGET"
mkdir -p "$TARGET"
python3 -m pip install \
  --quiet \
  --platform manylinux2014_aarch64 \
  --implementation cp \
  --python-version 3.12 \
  --only-binary=:all: \
  --target "$TARGET" \
  "fastapi==$FASTAPI_VERSION" \
  "mangum==$MANGUM_VERSION"

echo "Layer built in $TARGET"
