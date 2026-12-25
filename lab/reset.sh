#!/usr/bin/env bash
# OWNER LAB: ONE command returns the lab to its clean fake state (D-072).
#     bash lab/reset.sh            restore the clean snapshot, then verify
#     bash lab/reset.sh --verify   verify only (no restore): is the lab exactly in its clean state?
# Everything done in the lab since it was set up (sales, returns, users, roles, settings, a registered passkey) is thrown away; the passwords in
# DEMO_LOGIN.txt stay valid. Verified afterwards, and RESET OK is printed only when ALL hold:
#   - the paris_erp guards pass (app installed, importable in every container, listed once in apps.txt);
#   - access guard mode = enforce, the lab owner is the designated owner, the setup load mode is off;
#   - the fingerprint (counts of the fake data + hashes of every Has Role, User Permission, POS Profile User and PARIS Owner Device row)
#     equals the one taken with the clean snapshot.
set -uo pipefail
cd "$(dirname "$0")/.."
say() { echo "[$(date +%H:%M:%S)] $*"; }
exec 9>/tmp/erp_trial_setup.lock
flock -n 9 || { say "The lab is being set up or reset right now; try again in a few minutes."; exit 1; }
[ -f .demo_ready ] && grep -q '^lab@' .demo_ready || { say "The lab is not set up yet (wait for READY in demo.log)."; exit 1; }
if [ "${1:-}" != "--verify" ]; then
  say "RESET: returning the Owner Lab to its clean fake state (about 1-2 minutes)"
  bash lab/snapshot.sh restore || { say "RESET FAILED (restore); see the lines above"; exit 1; }
  if [ -f lab_state/migrate_after_restore ]; then      # TRIAL-HOST: the program was updated after the snapshot; its tables follow the new code
    docker compose -f frappe_docker/pwd.yml exec -T backend bench --site frontend migrate > lab_state/reset_migrate.log 2>&1 \
      || { say "RESET FAILED (migrate after restore); see lab_state/reset_migrate.log"; exit 1; }
    # 24 Dec: an app of this repository added after the snapshot (the Arabic translation) is installed on the site again, its code is in place
    for app in $(grep -v '^[[:space:]]*#' trial/EXTRA_APPS | tr -d ' \r' | grep -vx -e '' -e paris_erp); do
      [ -f "apps/$app/pyproject.toml" ] || continue
      docker compose -f frappe_docker/pwd.yml exec -T backend bench --site frontend list-apps 2>/dev/null | grep -q "^$app\b" && continue
      docker compose -f frappe_docker/pwd.yml exec -T backend bash -c "test -d /home/frappe/frappe-bench/apps/$app" || continue
      docker compose -f frappe_docker/pwd.yml exec -T backend bench --site frontend install-app "$app" >> lab_state/reset_migrate.log 2>&1 \
        || { say "RESET FAILED (installing $app again); see lab_state/reset_migrate.log"; exit 1; }
    done
  fi
  # review of f2c11d2 (L4): the snapshot brings back the lab's own unknown owner and cashier passwords, so the one-time pages may be opened again
  # (on purpose, with sudo paris-first-password-open / paris-cashier-password-open): their done marks go, old and new places. Each opening's own
  # used mark (fp-used/owner-<id>, cashier-<id>) stays: an earlier link never works again.
  PT=${PARIS_TRIAL_STATE:-/var/lib/paris-trial}
  if [ -d "$PT" ]; then
    if rm -f "$PT/fp/password-set" "$PT/fp/cashier-password-set" "$PT/fp-used/owner" 2>/dev/null; then
      say "the first-password pages may be opened again (their done marks were removed)"
    else
      say "NOTE: not every done mark of the first-password pages could be removed ($PT); a page whose mark stays, stays closed"
    fi
  fi
fi
g=0; bash scripts/app_runtime.sh --guards paris_erp > lab_state/reset_guards.log 2>&1 || g=1
now=$(bash lab/snapshot.sh fingerprint); clean=$(cat lab_state/clean_fingerprint.json 2>/dev/null)
owner=$(python3 -c 'import json; print(json.load(open("lab_state/users.json"))["owner"]["user"])')
bad=$(python3 - "$now" "$clean" "$owner" <<'PY'
import json, sys
try:
    now, clean = json.loads(sys.argv[1]), json.loads(sys.argv[2])
except ValueError:
    print("fingerprint unreadable"); sys.exit()
out = []
if now.get("access_guard_mode") != "enforce":
    out.append(f"access_guard_mode={now.get('access_guard_mode')}")
if now.get("owner_account") != sys.argv[3]:
    out.append(f"owner_account={now.get('owner_account')}")
if now.get("setup_load_mode") != 0:
    out.append(f"setup_load_mode={now.get('setup_load_mode')}")
out += [f"{k}: {clean.get(k)} -> {now.get(k)}" for k in sorted(set(now) | set(clean)) if now.get(k) != clean.get(k)]
print("; ".join(out))
PY
)
if [ "$g" = 0 ] && [ -z "$bad" ]; then
  say "RESET OK: the lab is in its clean fake state (guards pass, enforce, owner designated, setup load off, fingerprint identical)"
  exit 0
fi
say "RESET FAILED: guards_ok=$([ $g = 0 ] && echo yes || echo no) differences: ${bad:-none}"
grep "=FAIL" lab_state/reset_guards.log | cut -c1-200
exit 1
