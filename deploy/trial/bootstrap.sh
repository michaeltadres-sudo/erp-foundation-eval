#!/usr/bin/env bash
# TRIAL-HOST (D-135, D-141) PULL set-up: the server fetches ONE exact commit of the public repository itself (no key or secret in GitHub, no
# push deploy). Run on the server as root, from his Oracle Cloud Shell over SSH (the one command is in deploy/trial/README.md):
#   TRIAL_COMMIT=<40-character commit id>  TRIAL_HOSTNAME=<ip-with-dashes>.sslip.io  bash bootstrap.sh
# What it does:
#   1. fetches that commit over plain HTTPS (public repository, no credential) into /home/ubuntu/paris and checks that what it got IS that commit
#      (a commit id names its content: a later push to any branch changes nothing here; only a new run with a new id updates)
#   2. server_setup.sh (hardening, firewall 22/80/443 kept after reboots, Docker, HTTPS with Caddy) - as root
#   3. trial_up.sh --deploy as the ubuntu user: first build, or an update that keeps the data and the logins (fake data only)
#   4. only with TRIAL_OWNER_LINK=1 (a second, short run once the build is done, so the link never lands in the build's log file): a one-time
#      link for the owner to choose his own password on his phone (Frappe's own set-password page; works once, for 30 minutes; printed once on
#      the console, never written to a file). A new link makes the old one stop working.
# Rollback: the same command with the previous commit id (code only; the data stays).
set -euo pipefail
REPO=https://github.com/michaeltadres-sudo/erp-foundation-eval.git
DIR=/home/ubuntu/paris
say() { echo "[bootstrap $(date +%H:%M:%S)] $*"; }
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)"; exit 1; }
: "${TRIAL_COMMIT:?TRIAL_COMMIT (the exact commit id) is not set}"
: "${TRIAL_HOSTNAME:?TRIAL_HOSTNAME is not set}"
[[ "$TRIAL_COMMIT" =~ ^[0-9a-f]{40}$ ]] || { echo "TRIAL_COMMIT must be a full 40-character commit id"; exit 1; }
[[ "$TRIAL_HOSTNAME" =~ ^[a-z0-9.-]+$ ]] || { echo "TRIAL_HOSTNAME has characters it may not have"; exit 1; }
id ubuntu >/dev/null 2>&1 || { echo "no ubuntu user"; exit 1; }
command -v git >/dev/null || { apt-get update -q >/dev/null && DEBIAN_FRONTEND=noninteractive apt-get install -yq git >/dev/null; }

say "1 fetch commit $TRIAL_COMMIT (public, read only)"
U="sudo -u ubuntu -H"
if [ ! -d "$DIR/.git" ]; then
  $U git init -q "$DIR"
  $U git -C "$DIR" remote add origin "$REPO"
fi
$U git -C "$DIR" fetch -q --depth 1 origin "$TRIAL_COMMIT"
$U git -C "$DIR" -c advice.detachedHead=false checkout -q --force FETCH_HEAD
got=$($U git -C "$DIR" rev-parse HEAD)
[ "$got" = "$TRIAL_COMMIT" ] || { echo "STOP: fetched $got, not $TRIAL_COMMIT"; exit 1; }
$U git -C "$DIR" status --porcelain --untracked-files=no | grep -q . && { echo "STOP: the checkout differs from the commit"; exit 1; }
say "the checkout is exactly $TRIAL_COMMIT"
first=yes; [ -f "$DIR/.demo_ready" ] && first=no
same=no; [ "$first" = no ] && [ "$(cat "$DIR/.trial_commit" 2>/dev/null)" = "$TRIAL_COMMIT" ] && same=yes
if [ "$same" = yes ] && [ "${TRIAL_OWNER_LINK:-}" = 1 ]; then
  say "this commit is already running: only a new owner link"
else
say "2 server set-up (root)"
TRIAL_HOSTNAME="$TRIAL_HOSTNAME" bash "$DIR/deploy/trial/server_setup.sh"

say "3 the trial copy (ubuntu user; about an hour the first time)"
cd "$DIR"
$U env TRIAL_HOSTNAME="$TRIAL_HOSTNAME" sg docker -c "bash deploy/trial/trial_up.sh --deploy" </dev/null
echo "$TRIAL_COMMIT" > "$DIR/.trial_commit" && chown ubuntu "$DIR/.trial_commit"
fi
cd "$DIR"

if [ "${TRIAL_OWNER_LINK:-}" = 1 ]; then
  say "4 the owner's one-time set-password link (30 minutes, works once)"
  C="docker compose -f frappe_docker/pwd.yml exec -T backend"
  $U sg docker -c "$C bash -c 'umask 077; cat > /tmp/paris_owner_link.py'" < deploy/trial/owner_link.py
  link=$($U sg docker -c "$C bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python /tmp/paris_owner_link.py; rm -f /tmp/paris_owner_link.py'" 2>/dev/null \
         | grep -E '^OWNER_(USER|LINK) ' || true)
  if [ -n "$link" ]; then
    echo ""; echo "$link"; echo ""
    echo "  The owner opens OWNER_LINK on his phone within 30 minutes and chooses his own password; then he signs in at"
    echo "  https://$TRIAL_HOSTNAME/login with OWNER_USER and that password. The link works once."
  else
    say "the owner's link could not be made; run again with TRIAL_OWNER_LINK=1"
  fi
fi
say "DONE: https://$TRIAL_HOSTNAME/login (commit $TRIAL_COMMIT)"
