#!/usr/bin/env bash
# Start the claims portal locally: the read API on 127.0.0.1:8765 and the page on
# http://127.0.0.1:5174. It reads the deployed dev stack with your own AWS credentials; its only
# writes are the uploads and reviews you make from the page. The names of the tables, buckets, log groups and
# queues come from Terraform.
# There is no sign-in locally: the API treats every request as PORTAL_LOCAL_USER, and it
# listens on 127.0.0.1 only. The deployed portal needs a Cognito sign-in (see README).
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
export PDS_TABLE="$($tf -raw pds_table)"
export PDS_SOURCES_BUCKET="$($tf -raw pds_sources_bucket)"
export INBOX_BUCKET="$($tf -raw inbox_bucket)"
export INTAKE_LOG_TABLE="$($tf -raw intake_log_table)"
export AUDIT_TABLE="$($tf -raw audit_table)"
export LOG_GROUPS="$($tf -json log_groups)"
export DLQ_URLS="$($tf -json dead_letter_queue_urls)"
export PIPE_PREFIX="${CLAIMS_TABLE%-claims}-"
export RESOURCE_PREFIX="${CLAIMS_TABLE%-claims}"
export PROJECT="${RESOURCE_PREFIX%-*}" ENV="${RESOURCE_PREFIX##*-}"
queue_url="$($tf -raw screen_queue_url)"
region="${queue_url#https://sqs.}"
export AWS_REGION="${AWS_REGION:-${region%%.*}}"
origin="$(git -C "$root" remote get-url origin 2>/dev/null || true)"
origin="${origin%.git}"
export REPO_URL="${REPO_URL:-$(echo "$origin" | sed -E 's#^git@([^:]+):#https://\1/#')}"
export PORTAL_LOCAL_USER="${PORTAL_LOCAL_USER:-local@v2.ai}"
export EXPECTED_DIR="${EXPECTED_DIR:-$root/../blackbelt-202611-gupta-sushant/case-studies/claurich-insurance-claim-processing/sample-data/claims}"
[ -d "$EXPECTED_DIR" ] || unset EXPECTED_DIR

[ -d "$root/src/ui/web/node_modules" ] || npm --prefix "$root/src/ui/web" install --no-audit --no-fund

PYTHONPATH="$root/src/ui" "$root/.venv/bin/uvicorn" claims_ui.app:app --factory --host 127.0.0.1 --port 8765 &
api=$!
trap 'kill $api 2>/dev/null' EXIT

echo "Claims portal: http://127.0.0.1:5174"
npm --prefix "$root/src/ui/web" run dev
