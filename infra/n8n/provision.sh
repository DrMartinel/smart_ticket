#!/usr/bin/env bash
# Sets up every flow in infra/n8n/flows/manifest.json on a running stack: its automation account,
# grants, token, webhook subscription and idle timers in core-api, then its credential and the
# flow itself in n8n, active. Safe to run again: tokens rotate, nothing is duplicated.
#
#   infra/n8n/provision.sh <username of a manager>
set -euo pipefail
cd "$(dirname "$0")/../.."

actor=${1:?usage: infra/n8n/provision.sh <username of a manager>}
secret=$(grep '^N8N_SMART_TICKET_WEBHOOK_SECRET=' .env | cut -d= -f2-)
[ -n "$secret" ] || { echo "N8N_SMART_TICKET_WEBHOOK_SECRET is not set in .env" >&2; exit 1; }
compose=(docker compose -p infra)
credentials=$(mktemp)
trap 'rm -f "$credentials"' EXIT

python3 - "$secret" <<'PY' | "${compose[@]}" exec -T core-api python manage.py provision_n8n_flows --actor "$actor" >"$credentials"
import json, sys
manifest = json.load(open("infra/n8n/flows/manifest.json"))
manifest |= {"webhook_secret": sys.argv[1], "n8n_url": "http://n8n:5678"}
print(json.dumps(manifest))
PY

"${compose[@]}" cp "$credentials" n8n:/tmp/smart-ticket-credentials.json
"${compose[@]}" exec -T n8n n8n import:credentials --input=/tmp/smart-ticket-credentials.json
"${compose[@]}" exec -T n8n rm -f /tmp/smart-ticket-credentials.json

for flow in $(python3 -c 'import json; print(" ".join(f["file"] for f in json.load(open("infra/n8n/flows/manifest.json"))["flows"]))'); do
  "${compose[@]}" cp "infra/n8n/flows/$flow" "n8n:/tmp/$flow"
  "${compose[@]}" exec -T n8n n8n import:workflow --input="/tmp/$flow"
done
"${compose[@]}" exec -T n8n n8n update:workflow --all --active=true
"${compose[@]}" restart n8n
echo "provisioned: open http://localhost:5678 to see the flows"
