#!/usr/bin/env bash
# take_probe.sh <label>: run site_probe.py in the backend container and save $REL/probe_<label>.json (exit 1 if the probe fails)
set -uo pipefail
cd "$(dirname "$0")/../.."
. scripts/release/lib.sh
label=${1:?label}
$COMPOSE exec -T backend bash -c "cd $B/sites && ../env/bin/python - $SITE" < scripts/release/site_probe.py 2>&1 | tr -d '\r' > "$REL/probe_$label.raw"
line=$(grep '^PROBE ' "$REL/probe_$label.raw" | tail -1)
if [ -z "$line" ]; then echo "probe $label failed:"; tail -20 "$REL/probe_$label.raw"; exit 1; fi
echo "${line#PROBE }" > "$REL/probe_$label.json"
info "probe $label: $(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print('items', d['counts']['Item'], 'sle', d['counts']['Stock Ledger Entry'], 'gl', d['counts']['GL Entry'], 'paris tables', len(d['paris']), 'paris patches', len(d['patches']) if isinstance(d['patches'], dict) else d['patches'], 'mode', (d['settings'] or {}).get('mode') if isinstance(d['settings'], dict) else d['settings'])" "$REL/probe_$label.json")"
