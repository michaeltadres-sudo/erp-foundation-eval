#!/usr/bin/env bash
# TRIAL-HOST (D-135) Part B, step 2: build, update or start the trial copy on the server (as the ubuntu user, in this repository's checkout).
#   bash deploy/trial/trial_up.sh --deploy    the deploy workflow: first build when there is none, otherwise UPDATE (new code; logins and data kept)
#   bash deploy/trial/trial_up.sh --rebuild   throw the old copy away and build from scratch (fake data and the other users' passwords made again)
#   bash deploy/trial/trial_up.sh --start     after a reboot (systemd unit paris-trial): start what is there
# The SAME Owner Lab stack and fake data as paris-lab (scripts/demo_up.sh, trial/TARGET = lab, lab/lab_up.sh), then the server's https name.
# Secrets come only on stdin, base64, one per line (TRIAL_SECRETS_STDIN=1): the free Gemini key, then the owner's own password (option a).
# Never on a command line, never printed; the logins stay on the server (mode 600), never in the repo or a log. Fake data only.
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
if [ "${TRIAL_SECRETS_STDIN:-}" = 1 ]; then
  IFS= read -r g64 || true; IFS= read -r p64 || true
  GEMINI_API_KEY=$(printf '%s' "${g64:-}" | base64 -d 2>/dev/null); LAB_OWNER_PW=$(printf '%s' "${p64:-}" | base64 -d 2>/dev/null)
  export GEMINI_API_KEY LAB_OWNER_PW
  unset g64 p64
fi

ping_ok() { for i in $(seq 1 "$1"); do curl -s -m 5 http://127.0.0.1:8080/api/method/ping | grep -q pong && return 0; sleep 5; done; return 1; }
if [ "$MODE" = --rebuild ] && [ -f .demo_ready ]; then
  say "rebuild: the old copy and its fake data are removed"
  [ -d frappe_docker ] && $COMPOSE down -v > /dev/null 2>&1
  rm -f .demo_ready DEMO_LOGIN.txt; rm -rf lab_state
fi
built=no; [ -f .demo_ready ] && grep -q '^lab@' .demo_ready && built=yes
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
  bash scripts/app_runtime.sh apps/paris_erp paris_erp > lab_state/update.log 2>&1 || { tail -15 lab_state/update.log | redact | cut -c1-200; say "STOP: the update failed"; exit 1; }
  touch lab_state/migrate_after_restore          # a reset restores the clean snapshot, then migrates it to this code (lab/reset.sh)
  if [ -n "${LAB_OWNER_PW:-}" ]; then            # he may have changed his password secret since the first build
    printf '%s' "$LAB_OWNER_PW" | $B bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -c "
import sys, frappe
frappe.init(site=\"frontend\", sites_path=\".\"); frappe.connect()
from frappe.utils.password import update_password
from paris_erp.owner import owner_account
update_password(owner_account(), sys.stdin.read()); frappe.db.commit(); print(\"owner password set\")"' 2>&1 | tail -1 | redact
  fi
fi

if [ "$built" = no ]; then
  say "the owner's starting password: replaced by a random one stored nowhere and shown to nobody (he sets his own with owner_password.sh)"
  $B bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -c "
import secrets, frappe
frappe.init(site=\"frontend\", sites_path=\".\"); frappe.connect()
from frappe.utils.password import update_password
from paris_erp.owner import owner_account
update_password(owner_account(), secrets.token_urlsafe(32)); frappe.db.commit(); print(\"owner password locked\")"' 2>&1 | tail -1 | redact
  python3 - <<'PY'
import json, re
u = json.load(open("lab_state/users.json")); old = u["owner"].pop("password", None); u["owner"]["password_note"] = "set by the owner himself"
json.dump(u, open("lab_state/users.json", "w"))
t = open("DEMO_LOGIN.txt").read()
if old:
    t = t.replace(old, "(set by the owner himself)")
open("DEMO_LOGIN.txt", "w").write(t)
PY
fi
say "the https name of this server"
$B bench --site frontend set-config paris_webauthn_origin "https://$TRIAL_HOSTNAME" > /dev/null || { say "STOP: passkey origin"; exit 1; }
$B bench --site frontend set-config host_name "https://$TRIAL_HOSTNAME" > /dev/null || { say "STOP: host name"; exit 1; }
$COMPOSE restart backend > /dev/null 2>&1
ping_ok 60 || { say "STOP: the program does not answer after the restart"; exit 1; }
code=$(curl -s -o /dev/null -w '%{http_code}' -m 20 "https://$TRIAL_HOSTNAME/login")
say "https://$TRIAL_HOSTNAME/login answers $code"
[ "$code" = 200 ] || { say "STOP: the https page does not answer 200 (the Oracle security list must allow 80 and 443)"; exit 1; }
out=$(docker ps --format '{{.Ports}}' | grep -E '0\.0\.0\.0:|:::' || true)
[ -z "$out" ] || { say "STOP: a port is published on every interface: $out"; exit 1; }
say "DONE ($MODE)"
