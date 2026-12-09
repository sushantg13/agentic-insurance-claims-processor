#!/usr/bin/env bash
# Start the claims inspector locally: the read API on 127.0.0.1:8765 and the page on
# http://127.0.0.1:5174. It reads the deployed dev stack with your own AWS credentials and
# never writes. The names of the table, buckets, log groups and queues come from Terraform.
#
#   scripts/ui.sh
#
# Set EXPECTED_DIR to a sample-data claims folder to show each sample's answer key.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
tf="terraform -chdir=$root/src/infra/tenants/sushant/dev output"

export CLAIMS_TABLE="$($tf -raw claims_table)"
export EVIDENCE_BUCKET="$($tf -raw evidence_bucket)"
export KNOWLEDGE_BUCKET="$($tf -raw knowledge_bucket)"
export LOG_GROUPS="$($tf -json log_groups)"
export DLQ_URLS="$($tf -json dead_letter_queue_urls)"
export PIPE_PREFIX="${CLAIMS_TABLE%-claims}-"
export EXPECTED_DIR="${EXPECTED_DIR:-$root/../blackbelt-202611-gupta-sushant/case-studies/claurich-insurance-claim-processing/sample-data/claims}"
[ -d "$EXPECTED_DIR" ] || unset EXPECTED_DIR

[ -d "$root/src/ui/web/node_modules" ] || npm --prefix "$root/src/ui/web" install --no-audit --no-fund

PYTHONPATH="$root/src/ui" "$root/.venv/bin/uvicorn" claims_ui.app:app --factory --host 127.0.0.1 --port 8765 &
api=$!
trap 'kill $api 2>/dev/null' EXIT

echo "Claims inspector: http://127.0.0.1:5174"
npm --prefix "$root/src/ui/web" run dev
