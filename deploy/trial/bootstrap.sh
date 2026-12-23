#!/usr/bin/env bash
# TRIAL-HOST (D-135, D-141) PULL set-up: the server fetches ONE exact commit of the public repository itself (no key or secret in GitHub, no
# push deploy). Run on the server as root, from his Oracle Cloud Shell over SSH (the commands are in deploy/trial/README.md):
#   TRIAL_COMMIT=<40-character commit id>  TRIAL_HOSTNAME=<ip-with-dashes>.sslip.io  bash bootstrap.sh
# 1. fetches that commit over HTTPS (public repository, no credential) into /home/ubuntu/paris; checks that the checkout IS that commit and that
#    the commit is on the branch paris-trial-host or paris-lab of this repository (a fork's commit is refused); tracked folders cleaned
# 2. server_setup.sh as root (hardening, firewall 22/80/443 kept after reboots, Docker, HTTPS with Caddy), then checks the HTTPS certificate
#    BEFORE the long build (a failed certificate stops here, not an hour later)
# 3. trial_up.sh --deploy as the ubuntu user: first build, or an update that keeps the data and the logins; a database backup before every update
# 4. TRIAL_OWNER_START=1 (a second, short run once the build is DONE): prints the owner's user name and his STARTING password once on the
#    console (kept on the server only in lab_state/users.json and DEMO_LOGIN.txt, mode 600; never in a log); he signs in and changes it
#    himself at once on /update-password (old password + new one).
# One run at a time (lock). Fake data only.
set -euo pipefail
trap 'echo "STOP: bootstrap.sh line $LINENO failed (see the lines above)"' ERR
REPO=https://github.com/michaeltadres-sudo/erp-foundation-eval.git
API=https://api.github.com/repos/michaeltadres-sudo/erp-foundation-eval
DIR=/home/ubuntu/paris
say() { echo "[bootstrap $(date +%H:%M:%S)] $*"; }
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)"; exit 1; }
: "${TRIAL_COMMIT:?TRIAL_COMMIT (the exact commit id) is not set}"
: "${TRIAL_HOSTNAME:?TRIAL_HOSTNAME is not set}"
[[ "$TRIAL_COMMIT" =~ ^[0-9a-f]{40}$ ]] || { echo "TRIAL_COMMIT must be a full 40-character commit id"; exit 1; }
[[ "$TRIAL_HOSTNAME" =~ ^[a-z0-9.-]+\.sslip\.io$ ]] || { echo "TRIAL_HOSTNAME must be <ip-with-dashes>.sslip.io"; exit 1; }
id ubuntu >/dev/null 2>&1 || { echo "no ubuntu user"; exit 1; }
exec 8>/var/lock/paris-trial-bootstrap.lock
flock -n 8 || { echo "another bootstrap run is still going; wait for it (tail /home/ubuntu/bootstrap.log)"; exit 1; }
U="sudo -u ubuntu -H"

if [ "${TRIAL_OWNER_START:-}" = 1 ]; then
  [ -f "$DIR/.demo_ready" ] && [ "$(cat "$DIR/.trial_commit" 2>/dev/null)" = "$TRIAL_COMMIT" ] \
    || { echo "the build of $TRIAL_COMMIT is not DONE yet: wait for DONE in /home/ubuntu/bootstrap.log"; exit 1; }
  python3 - "$DIR/lab_state/users.json" <<'PY'
import json, sys
o = json.load(open(sys.argv[1]))["owner"]
print("OWNER_USER " + o["user"])
print("OWNER_START_PASSWORD " + o["password"])
PY
  echo "  He signs in at https://$TRIAL_HOSTNAME/login with these, then at once opens https://$TRIAL_HOSTNAME/update-password"
  echo "  (the old password, then his own new one). Not My Settings: that route needs the owner's passkey, which this copy has none of."
  echo "  (A lab reset, lab/reset.sh, brings this starting password back.)"
  exit 0
fi

command -v git >/dev/null && command -v jq >/dev/null || { apt-get -o DPkg::Lock::Timeout=600 update -q >/dev/null && DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600 install -yq git jq curl >/dev/null; }
say "1 check that $TRIAL_COMMIT is on this repository's trial or lab branch"
ok=no
seen=""
for b in paris-trial-host paris-lab; do
  st=$(curl -fsS -m 30 "$API/compare/$TRIAL_COMMIT...$b?per_page=1" 2>/dev/null | jq -r '.status // empty' || true)
  seen="$seen $b:${st:-no-answer}"
  case "$st" in identical|ahead) ok=yes; say "on $b ($st)"; break;; esac
done
[ "$ok" = yes ] || { echo "STOP: $TRIAL_COMMIT is not shown on paris-trial-host or paris-lab ($seen; no-answer = GitHub did not answer, try again)"; exit 1; }

say "1 fetch it (public, read only)"
if [ ! -d "$DIR/.git" ]; then
  $U git init -q "$DIR"
  $U git -C "$DIR" remote add origin "$REPO"
fi
$U git -C "$DIR" fetch -q --depth 1 origin "$TRIAL_COMMIT"
# an update must never set the copy up again from scratch: compare the setup number BEFORE checking out (review of b867d59, M2)
if [ -f "$DIR/.demo_ready" ]; then
  new_rev=$($U git -C "$DIR" show FETCH_HEAD:scripts/demo_up.sh | grep -oE '^SETUP_REV=[0-9]+' | cut -d= -f2)
  [ "$(cat "$DIR/.demo_ready")" = "lab@$new_rev" ] || { echo "STOP: commit $TRIAL_COMMIT would set the copy up again from scratch (data and logins lost); nothing changed"; exit 1; }
fi
prev=$($U git -C "$DIR" rev-parse -q --verify HEAD 2>/dev/null || true)
restore() { [ -n "$prev" ] && $U git -C "$DIR" -c advice.detachedHead=false checkout -q --force "$prev" && echo "the code is back on $prev"; }
trap 'echo "STOP: bootstrap.sh line $LINENO failed (see the lines above)"; restore' ERR
$U git -C "$DIR" -c advice.detachedHead=false checkout -q --force FETCH_HEAD
got=$($U git -C "$DIR" rev-parse HEAD)
[ "$got" = "$TRIAL_COMMIT" ] || { echo "STOP: fetched $got, not $TRIAL_COMMIT"; exit 1; }
$U git -C "$DIR" clean -q -ffd -- apps scripts lab deploy tests trial data      # nothing left from another version is packed into the program
[ -z "$($U git -C "$DIR" status --porcelain --untracked-files=no)" ] || { echo "STOP: the checkout differs from the commit"; exit 1; }
say "the checkout is exactly $TRIAL_COMMIT"

say "2 server set-up (root)"
TRIAL_HOSTNAME="$TRIAL_HOSTNAME" bash "$DIR/deploy/trial/server_setup.sh"
say "2 the HTTPS certificate for $TRIAL_HOSTNAME (before the long build)"
cert=no
for i in $(seq 1 30); do
  if curl -sS -o /dev/null -m 15 "https://$TRIAL_HOSTNAME/" 2>/dev/null; then cert=yes; break; fi
  sleep 10
done
[ "$cert" = yes ] || { echo "STOP: no valid HTTPS certificate for $TRIAL_HOSTNAME (ports 80/443 open in the Oracle security list? journalctl -u caddy)"; exit 1; }
say "the certificate is valid (Safari shows a normal padlock)"

say "3 the trial copy (ubuntu user; about an hour the first time)"
cd "$DIR"
$U env TRIAL_HOSTNAME="$TRIAL_HOSTNAME" sg docker -c "bash deploy/trial/trial_up.sh --deploy" </dev/null
echo "$TRIAL_COMMIT" > "$DIR/.trial_commit" && chown ubuntu "$DIR/.trial_commit"
trap - ERR
say "DONE: https://$TRIAL_HOSTNAME/login (commit $TRIAL_COMMIT)"
