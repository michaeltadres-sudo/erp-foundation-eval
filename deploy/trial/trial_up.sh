#!/usr/bin/env bash
# TRIAL-HOST (D-135) Part B, step 2: build, update or start the trial copy on the server (as the ubuntu user, in this repository's checkout).
#   bash deploy/trial/trial_up.sh --deploy    the deploy workflow: first build when there is none, otherwise UPDATE (new code; logins and data kept)
#   bash deploy/trial/trial_up.sh --rebuild   throw the old copy away and build from scratch (fake data and the other users' passwords made again)
#   bash deploy/trial/trial_up.sh --start     after a reboot (systemd unit paris-trial): start what is there
# The SAME Owner Lab stack and fake data as paris-lab (scripts/demo_up.sh, trial/TARGET = lab, lab/lab_up.sh), then the server's https name.
# No password or key comes in from outside: the owner and the technical account are locked to random passwords stored nowhere (once,
# marker lab_state/owner_locked), and he sets his own with `ssh -t ubuntu@<IP> paris-password`. Nothing is printed. Fake data only.
set -uo pipefail
umask 077
cd "$(dirname "$0")/../.."
: "${TRIAL_HOSTNAME:?TRIAL_HOSTNAME is not set}"
[[ "$TRIAL_HOSTNAME" =~ ^[a-z0-9.-]+$ ]] || { echo "TRIAL_HOSTNAME has characters it may not have"; exit 1; }
MODE=${1:---deploy}
case "$MODE" in --deploy|--rebuild|--start) ;; *) echo "unknown mode $MODE"; exit 1;; esac
say() { echo "[trial $(date +%H:%M:%S)] $*"; }
redact() { sed -E 's/[A-Za-z0-9+\/=_-]{20,}/(redacted)/g'; }
COMPOSE="docker compose -f frappe_docker/pwd.yml"
B="$COMPOSE exec -T backend"
export TRIAL_BIND_LOCAL=1
[ "$(tr -d ' \n\r' < trial/TARGET)" = lab ] || { say "STOP: trial/TARGET must be lab"; exit 1; }
unset LAB_OWNER_PW GEMINI_API_KEY TRIAL_SECRETS_STDIN   # no password or key comes in from outside (23 Dec): he sets his own with paris-password

OPEN=${PARIS_OPEN_FLAG:-/var/lib/paris-trial/open}   # (another path only for the tests; Caddy reads the fixed one)
# review of f2c11d2 (M2): an update that stops once the new program went into the containers must say so. This mark (the commit being
# installed) is written just before the first app goes in and removed only at the end of a good update; while it is there, every stop says
# HALF-UPDATED and what to do, and a start after a reboot says it first (also server_setup.sh's paris-trial-half-check, outside the checkout).
HALF=lab_state/update_incomplete
half_msg() {
  say "STOP: HALF-UPDATED: the containers already run the new program of $(head -c 40 "$HALF" 2>/dev/null) and the database was migrated (a backup was taken first); if bootstrap.sh now says the code is back on an older commit, that is the checkout on disk only, not the containers. Do: run the same update again (safe), or restore the backup taken at the start together with the older commit, then rm /home/ubuntu/paris/lab_state/update_incomplete (only after that rollback)."
}
on_exit() { local rc=$?; if [ "$rc" -ne 0 ] && [ -f "$HALF" ]; then half_msg; fi; return "$rc"; }
trap on_exit EXIT
if [ "$MODE" = --start ] && [ -f "$HALF" ]; then
  say "NOTE: HALF-UPDATED: an update to $(head -c 40 "$HALF") stopped after the new program went into the containers; starting what is there. Run the same update again."
fi
# Caddy serves the program only while this file exists (Caddyfile.tmpl); a holding page otherwise
if [ "$MODE" = --rebuild ] || [ ! -f lab_state/owner_locked ]; then rm -f "$OPEN" "$(dirname "$OPEN")/fp/first-password-open"; fi
[ "$MODE" = --rebuild ] && rm -f "$HALF" "$(dirname "$OPEN")/fp/password-set" "$(dirname "$OPEN")/fp-used/owner"   # a rebuilt copy has a new random owner password: the page may open again
[ -f "$OPEN" ] && [ ! -f lab_state/owner_locked ] && { say "STOP: the program could not be closed to the internet ($OPEN)"; exit 1; }

ping_ok() { for i in $(seq 1 "$1"); do curl -s -m 5 http://127.0.0.1:8080/api/method/ping | grep -q pong && return 0; sleep 5; done; return 1; }
if [ "$MODE" = --rebuild ] && [ -f .demo_ready ]; then
  say "rebuild: the old copy and its fake data are removed"
  [ -d frappe_docker ] && $COMPOSE down -v > /dev/null 2>&1
  rm -f .demo_ready DEMO_LOGIN.txt; rm -rf lab_state
fi
built=no; [ -f .demo_ready ] && grep -q '^lab@' .demo_ready && built=yes
if [ "$built" = no ] && [ "$MODE" != --start ]; then rm -f "$OPEN" "$(dirname "$OPEN")/fp/first-password-open" "$(dirname "$OPEN")/fp/password-set" "$(dirname "$OPEN")/fp/cashier-password-set" "$(dirname "$OPEN")/fp-used/owner" lab_state/owner_locked; fi   # a new site: an old lock mark means nothing
if [ "$built" = yes ] && [ "$MODE" != --rebuild ]; then          # --deploy and --start (a reboot) alike: never a silent rebuild
  want="lab@$(grep -oE '^SETUP_REV=[0-9]+' scripts/demo_up.sh | cut -d= -f2)"
  [ "$(cat .demo_ready)" = "$want" ] || { say "STOP: this version would set the copy up again from scratch (data and logins lost); run --rebuild on purpose"; exit 1; }
fi
if [ "$built" = yes ] && [ "$MODE" = --deploy ]; then
  say "update: a database backup first"
  $COMPOSE start > /dev/null 2>&1 || true
  ping_ok 60 || { say "STOP: the program does not answer, so no backup could be taken"; exit 1; }
  $B bench --site frontend backup > /dev/null 2>&1 || { say "STOP: the backup before the update failed"; exit 1; }
fi
if [ "$built" = no ] && [ "$MODE" = --start ]; then say "nothing built yet; the deploy workflow builds it"; exit 0; fi

# demo_up.sh builds when nothing is there, and only starts (with its self-heal) when the copy is built
bash scripts/demo_up.sh > demo.log 2>&1
grep -q "READY (lab)" demo.log || { grep -E "^\[|STOP" demo.log | tail -15 | redact | cut -c1-200; say "STOP: the trial copy did not reach READY"; exit 1; }

if [ "$built" = yes ] && [ "$MODE" = --deploy ]; then
  say "update: the new program code goes in; logins and data are kept"
  ( umask 022; git rev-parse -q --verify HEAD 2>/dev/null || echo "(unknown commit)" ) > "$HALF"
  bash scripts/app_runtime.sh apps/paris_erp paris_erp > lab_state/update.log 2>&1 || { tail -15 lab_state/update.log | redact | cut -c1-200; say "STOP: the update failed"; exit 1; }
  # 24 Dec: every other app of this repository named in trial/EXTRA_APPS (the Arabic translation) also goes in, and is installed on the
  # site when it was added after the copy was built (app_runtime.sh installs it only when it is missing)
  for app in $(grep -v '^[[:space:]]*#' trial/EXTRA_APPS | tr -d ' \r' | grep -vx -e '' -e paris_erp); do
    [ -f "apps/$app/pyproject.toml" ] || continue
    say "update: $app"
    bash scripts/app_runtime.sh "apps/$app" "$app" >> lab_state/update.log 2>&1 || { tail -15 lab_state/update.log | redact | cut -c1-200; say "STOP: the update of $app failed"; exit 1; }
  done
  touch lab_state/migrate_after_restore          # a reset restores the clean snapshot, then migrates it to this code (lab/reset.sh)
  # 24 Dec: fake sales from the last fake day up to yesterday (never today) (never twice for one day; sales entered by hand stay); a failure does not stop the update
  bash deploy/trial/topup.sh 2>&1 | tail -1 | redact | cut -c1-200
  # the Owner Lab's test of this update path (lab/lab_check.py update_check) stops here: no lock, no https name, nothing opened
  if [ "${TRIAL_UPDATE_ONLY:-}" = 1 ]; then rm -f "$HALF"; say "UPDATE DONE (lab test: stops after the update)"; exit 0; fi
fi

if [ ! -f lab_state/owner_locked ]; then      # once, and again on the next run if a run stopped before the end
  say "the owner's and the technical account's lab passwords: replaced by random ones stored nowhere and shown to nobody (he sets his own with paris-password)"
  lock=$($B bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -c "
import secrets, frappe
frappe.init(site=\"frontend\", sites_path=\".\"); frappe.connect()
from frappe.utils.password import update_password
from frappe.sessions import clear_sessions
from paris_erp.owner import owner_account
o = owner_account()
assert o and o != \"Administrator\"
for u in (o, \"Administrator\"):
    update_password(u, secrets.token_urlsafe(32)); clear_sessions(u, force=True)
frappe.db.commit(); print(\"owner password locked\")"' 2>&1)
  printf '%s\n' "$lock" | grep -qx "owner password locked" || { say "STOP: the owner's password could not be locked"; exit 1; }
  # the old lab passwords must now be refused (each sent to curl on stdin, never on a command line); one form per line, none if already cleaned
  python3 - > lab_state/.old_logins <<'PY'
import json, re, urllib.parse
u = json.load(open("lab_state/users.json"))["owner"]
if u.get("password"):
    print(urllib.parse.urlencode({"usr": u["user"], "pwd": u["password"]}))
m = re.search(r"user: Administrator\s+password: (\S+)", open("DEMO_LOGIN.txt").read())
if m:
    print(urllib.parse.urlencode({"usr": "Administrator", "pwd": m.group(1)}))
PY
  while IFS= read -r form; do
    code=$(printf '%s' "$form" | curl -s -o /dev/null -w '%{http_code}' -m 30 --data @- http://127.0.0.1:8080/api/method/login)
    [ "$code" = 401 ] || { rm -f lab_state/.old_logins; say "STOP: an old lab password still works after the lock ($code)"; exit 1; }
  done < lab_state/.old_logins
  rm -f lab_state/.old_logins
  python3 - <<'PY'
import json, re
u = json.load(open("lab_state/users.json")); old = u["owner"].pop("password", None); u["owner"]["password_note"] = "set by the owner himself (paris-password)"
json.dump(u, open("lab_state/users.json", "w"))
t = open("DEMO_LOGIN.txt").read()
if old:
    t = t.replace(old, "(set by the owner himself)")
t = re.sub(r"(?m)^.*(setup key:|otpauth://|authenticator app|second factor|Google Authenticator).*\n?", "", t)                       # the owner's second-factor key stays only in lab_state/owner_totp (600)
t = re.sub(r"(?s)Technical account \(not for trying the program\).*", "Technical account: locked (random, stored nowhere)\n", t)
open("DEMO_LOGIN.txt", "w").write(t)
PY
  chmod 600 DEMO_LOGIN.txt lab_state/users.json lab_state/owner_totp 2>/dev/null || true
  # a lab reset goes back to the clean snapshot: take it again now, so a reset keeps both accounts locked
  bash lab/snapshot.sh take > lab_state/snapshot_after_lock.log 2>&1 || { say "STOP: the snapshot after the lock failed"; exit 1; }
  touch lab_state/owner_locked
fi
say "the https name of this server"
$B bench --site frontend set-config paris_webauthn_origin "https://$TRIAL_HOSTNAME" > /dev/null || { say "STOP: passkey origin"; exit 1; }
$B bench --site frontend set-config host_name "https://$TRIAL_HOSTNAME" > /dev/null || { say "STOP: host name"; exit 1; }
# D-149: the owner's «ركّب التحديث» button exists on this trial copy only (never on a real system: no such config there)
$B bench --site frontend set-config paris_trial_update 1 > /dev/null || { say "STOP: the update button's switch"; exit 1; }
$COMPOSE restart backend > /dev/null 2>&1
ping_ok 60 || { say "STOP: the program does not answer after the restart"; exit 1; }
out=$(docker ps --format '{{.Ports}}' | grep -E '0\.0\.0\.0:|:::' || true)
[ -z "$out" ] || { say "STOP: a port is published on every interface: $out"; exit 1; }
[ -f lab_state/owner_locked ] || { say "STOP: the accounts are not locked, the program stays closed to the internet"; exit 1; }
# the very last step: the program is opened to the internet (a holding page until here)
( umask 022; : > "$OPEN" ) && chmod 644 "$OPEN" || { say "STOP: could not open the program to the internet ($OPEN)"; exit 1; }
say "the program is now open on https (it was a holding page until here)"
code=$(curl -s -o /dev/null -w '%{http_code}' -m 20 "https://$TRIAL_HOSTNAME/login")
say "https://$TRIAL_HOSTNAME/login answers $code"
if [ "$code" != 200 ] && [ "${PARIS_GOING_BACK:-}" = 1 ] && ping_ok 1; then      # D-149: the program answers here; its https name needs the internet
  say "NOTE: going back: https was not checked ($code)"; code=200
fi
[ "$code" = 200 ] || { say "STOP: the https page does not answer 200 (the Oracle security list must allow 80 and 443)"; exit 1; }
[ "$MODE" = --deploy ] && rm -f "$HALF"                 # a good update (or build) to the end: no longer half-updated
say "DONE ($MODE)"
