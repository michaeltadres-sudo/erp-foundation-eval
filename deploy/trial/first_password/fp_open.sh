#!/usr/bin/env bash
# TRIAL-HOST: open the one-time first-password page (run as root on the server: sudo paris-first-password-open). Holds no secret.
# Only while the owner has not set his password through it yet; it closes by itself after one success or 24 hours.
set -uo pipefail
REPO=/home/ubuntu/paris
[ -f "$REPO/lab_state/owner_locked" ] || { echo "STOP: the trial copy is not built and locked yet"; exit 1; }
[ ! -f "$REPO/lab_state/owner_password_set" ] || { echo "STOP: the owner's password was already set through the page; it stays closed"; exit 1; }
[ -f /var/lib/paris-trial/open ] || { echo "STOP: the program itself is not open yet"; exit 1; }
install -o ubuntu -g ubuntu -m 644 /dev/null /var/lib/paris-trial/first-password-open
systemctl restart paris-first-password
sleep 2
systemctl is-active --quiet paris-first-password || { rm -f /var/lib/paris-trial/first-password-open; echo "STOP: the page service did not start"; exit 1; }
host=$(grep -oE '^[a-z0-9.-]+\.sslip\.io' /etc/caddy/Caddyfile | head -1)
echo "OPEN: https://$host/first-password  (one use; closes by itself after the password is set or in 24 hours)"
