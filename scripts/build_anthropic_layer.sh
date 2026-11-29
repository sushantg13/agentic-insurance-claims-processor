#!/usr/bin/env bash
# Build the Lambda layer holding the anthropic SDK, for Terraform to zip and upload.
# Run once before terraform plan, and again after changing the pinned version.
# It downloads wheels built for Lambda (Linux arm64, Python 3.12), not for this machine.
set -euo pipefail

ANTHROPIC_VERSION="2.14.0"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="$REPO_ROOT/src/infra/.build/anthropic-layer/python"

rm -rf "$TARGET"
mkdir -p "$TARGET"
python3 -m pip install \
  --quiet \
  --platform manylinux2014_aarch64 \
  --implementation cp \
  --python-version 3.12 \
  --only-binary=:all: \
  --target "$TARGET" \
  "anthropic==$ANTHROPIC_VERSION"

echo "Layer built in $TARGET"
