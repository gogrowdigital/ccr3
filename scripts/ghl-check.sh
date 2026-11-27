#!/usr/bin/env bash
# Read-only check that the HighLevel key reaches the CCR3 Academy sub-account.
# Usage: GHL_LOCATION_ID=<id> scripts/ghl-check.sh   (or set it in .env)
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] && set -a && . ./.env && set +a

: "${GHL_API_BASE:=https://services.leadconnectorhq.com}"
: "${GHL_API_VERSION:=2021-07-28}"
: "${GHL_LOCATION_ID:?Set GHL_LOCATION_ID (see .env.example)}"

auth=()
# In the cloud environment the proxy adds the Authorization header itself.
[ -n "${GHL_TOKEN:-}" ] && auth=(-H "Authorization: Bearer ${GHL_TOKEN}")

curl -sS -f "${auth[@]}" \
  -H "Version: ${GHL_API_VERSION}" -H "Accept: application/json" \
  "${GHL_API_BASE}/locations/${GHL_LOCATION_ID}" |
python3 -c 'import sys,json; l=json.load(sys.stdin).get("location",{}); print("OK:", l.get("name"), "|", l.get("timezone"))'
