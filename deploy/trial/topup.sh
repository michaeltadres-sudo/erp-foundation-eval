#!/usr/bin/env bash
# TRIAL (24 Dec): fake sales from the last fake day up to YESTERDAY on the trial copy (or the Owner Lab), so the comparison with last week and the
# daily report of past days have data. Run as ubuntu in the repository folder:  bash deploy/trial/topup.sh
# lab/lab_seed.py topup: the same shape and tag as the fake history, never twice for one day, never for today (review of f2c11d2 L1: his own sales
# today as the BR1 cashier are not mixed with made-up ones), refused on any other site, nothing removed (sales entered by hand stay).
# One top-up at a time (a lock, L2) and its own temp names per run. Holds no secret; prints only the counts.
set -uo pipefail
cd "$(dirname "$0")/../.."
mkdir -p lab_state
exec 7>>"${PARIS_TOPUP_LOCK:-lab_state/topup.lock}" || { echo "FAILED: no lock file"; exit 1; }
flock -n 7 || { echo "FAILED: another top-up is running; nothing was made"; exit 1; }
C="docker compose -f frappe_docker/pwd.yml exec -T backend"
T=/tmp/lab_seed_topup_$$.py
J=/tmp/lab_none_$$.json
$C bash -c "cat > $T" < lab/lab_seed.py || { echo "FAILED: the program is not running"; exit 1; }
out=$(docker compose -f frappe_docker/pwd.yml exec -T -e LAB_TOPUP_FROM_DAYS_AGO="${LAB_TOPUP_FROM_DAYS_AGO:-}" backend bash -c "echo '{}' > $J; cd /home/frappe/frappe-bench/sites && ../env/bin/python $T $J topup; rc=\$?; rm -f $T $J; exit \$rc" 2>&1)
rc=$?
line=$(printf '%s\n' "$out" | grep -E '^(LAB_TOPUP|REFUSED)' | tail -1)
[ $rc -eq 0 ] && [ "${line%% *}" = LAB_TOPUP ] && { echo "DONE: $line"; exit 0; }
echo "FAILED: ${line:-$(printf '%s\n' "$out" | tail -3 | cut -c1-200)}"; exit 1
