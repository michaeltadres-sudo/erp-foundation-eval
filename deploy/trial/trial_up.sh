#!/usr/bin/env bash
# TRIAL-HOST (D-135) Part B, step 2: build or rebuild the trial copy on the server (as the ubuntu user, in this repository's checkout).
#   bash deploy/trial/trial_up.sh            first build, or start again after a reboot
#   bash deploy/trial/trial_up.sh --rebuild  throw the old copy away and build the latest from scratch (new features; fake data again)
# The SAME Owner Lab stack and fake data as paris-lab (scripts/demo_up.sh with trial/TARGET = lab, lab/lab_up.sh), then:
#   - the passkey origin and host name are the server's own https name (TRIAL_HOSTNAME), not a Codespace
#   - the free Gemini key (secret GEMINI_API_KEY) goes in through stdin inside lab_up.sh, never on a command line or in the log (D-126)
# The logins stay on the server (DEMO_LOGIN.txt and lab_state/, mode 600, never in the repo or a log). Fake data only.
set -uo pipefail
cd "$(dirname "$0")/../.."
: "${TRIAL_HOSTNAME:?TRIAL_HOSTNAME is not set}"
[[ "$TRIAL_HOSTNAME" =~ ^[a-z0-9.-]+$ ]] || { echo "TRIAL_HOSTNAME has characters it may not have"; exit 1; }
say() { echo "[trial $(date +%H:%M:%S)] $*"; }
COMPOSE="docker compose -f frappe_docker/pwd.yml"
[ "$(tr -d ' \n\r' < trial/TARGET)" = lab ] || { say "STOP: trial/TARGET must be lab"; exit 1; }
if [ "${1:-}" = "--rebuild" ] && [ -f .demo_ready ]; then
  say "rebuild: the old copy and its fake data are removed"
  [ -d frappe_docker ] && $COMPOSE down -v > /dev/null 2>&1
  rm -f .demo_ready DEMO_LOGIN.txt; rm -rf lab_state
fi
bash scripts/demo_up.sh > demo.log 2>&1
chmod 600 demo.log DEMO_LOGIN.txt 2>/dev/null
grep -q "READY (lab)" demo.log || { grep -E "^\[|STOP" demo.log | tail -15 | sed -E 's/[A-Z2-7]{16,}/(redacted)/g' | cut -c1-200; say "STOP: the trial copy did not reach READY"; exit 1; }
say "the program is READY; setting its https name"
$COMPOSE exec -T backend bench --site frontend set-config paris_webauthn_origin "https://$TRIAL_HOSTNAME" > /dev/null || { say "STOP: passkey origin"; exit 1; }
$COMPOSE exec -T backend bench --site frontend set-config host_name "https://$TRIAL_HOSTNAME" > /dev/null || { say "STOP: host name"; exit 1; }
$COMPOSE restart backend > /dev/null 2>&1
for i in $(seq 1 60); do curl -s -m 5 http://127.0.0.1:8080/api/method/ping | grep -q pong && break; sleep 5; done
code=$(curl -s -o /dev/null -w '%{http_code}' -m 20 "https://$TRIAL_HOSTNAME/login")
say "https://$TRIAL_HOSTNAME/login answers $code"
[ "$code" = 200 ] || { say "STOP: the https page does not answer 200 (Oracle security list must allow 80 and 443)"; exit 1; }
bash lab/reset.sh --verify 2>&1 | tail -3 | cut -c1-200
say "DONE"
