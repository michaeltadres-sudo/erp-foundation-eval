#!/usr/bin/env bash
# OWNER LAB: ONE command returns the lab to its clean fake state (D-072).
#     bash lab/reset.sh
# Everything done in the lab since it was set up (sales, returns, users, settings, a registered passkey) is thrown away; the passwords in
# DEMO_LOGIN.txt stay valid. The app code and the protections are checked again afterwards.
set -uo pipefail
cd "$(dirname "$0")/.."
say() { echo "[$(date +%H:%M:%S)] $*"; }
exec 9>/tmp/erp_trial_setup.lock
flock -n 9 || { say "The lab is being set up or reset right now; try again in a few minutes."; exit 1; }
[ -f .demo_ready ] && grep -q '^lab@' .demo_ready || { say "The lab is not set up yet (wait for READY in demo.log)."; exit 1; }
say "RESET: returning the Owner Lab to its clean fake state (about 2-4 minutes)"
bash lab/snapshot.sh restore || { say "RESET FAILED (restore); see the lines above"; exit 1; }
g=0; bash scripts/app_runtime.sh --guards paris_erp > lab_state/reset_guards.log 2>&1 || g=1
now=$(bash lab/snapshot.sh fingerprint); clean=$(cat lab_state/clean_fingerprint.json 2>/dev/null)
if [ "$g" = 0 ] && [ -n "$now" ] && [ "$now" = "$clean" ]; then
  say "RESET OK: the lab is back to the clean fake state ($now)"
  exit 0
fi
say "RESET FAILED: guards_ok=$([ $g = 0 ] && echo yes || echo no) fingerprint now=$now clean=$clean"
grep "=FAIL" lab_state/reset_guards.log | cut -c1-200
exit 1
