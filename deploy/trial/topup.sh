#!/usr/bin/env bash
# TRIAL (24 Dec): fake sales from the last fake day up to today on the trial copy (or the Owner Lab), so today's figures, the comparison with
# last week and the daily report have data. Run as ubuntu in the repository folder:  bash deploy/trial/topup.sh
# lab/lab_seed.py topup: the same shape and tag as the fake history, never twice for one day, refused on any other site, nothing removed
# (sales entered by hand stay). Holds no secret; prints only the counts.
set -uo pipefail
cd "$(dirname "$0")/../.."
C="docker compose -f frappe_docker/pwd.yml exec -T backend"
$C bash -c 'cat > /tmp/lab_seed_topup.py' < lab/lab_seed.py || { echo "FAILED: the program is not running"; exit 1; }
out=$(docker compose -f frappe_docker/pwd.yml exec -T -e LAB_TOPUP_FROM_DAYS_AGO="${LAB_TOPUP_FROM_DAYS_AGO:-}" backend bash -c 'echo "{}" > /tmp/lab_none.json; cd /home/frappe/frappe-bench/sites && ../env/bin/python /tmp/lab_seed_topup.py /tmp/lab_none.json topup; rc=$?; rm -f /tmp/lab_seed_topup.py; exit $rc' 2>&1)
rc=$?
line=$(printf '%s\n' "$out" | grep -E '^(LAB_TOPUP|REFUSED)' | tail -1)
[ $rc -eq 0 ] && [ "${line%% *}" = LAB_TOPUP ] && { echo "DONE: $line"; exit 0; }
echo "FAILED: ${line:-$(printf '%s\n' "$out" | tail -3 | cut -c1-200)}"; exit 1
