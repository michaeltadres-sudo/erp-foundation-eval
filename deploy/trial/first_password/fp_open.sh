#!/usr/bin/env bash
# TRIAL-HOST: open the one-time first-password page (run as root on the server: sudo paris-first-password-open). Holds no secret.
# Each opening gets its own random link (the path is not in the repository), so nobody can reach the page without it. Only while the
# owner has not set his password through it yet; it closes by itself after one success or 24 hours. Running it again gives a new link
# and ends every earlier one.
set -uo pipefail
REPO=/home/ubuntu/paris
FP=/var/lib/paris-trial/fp
# --cashier (24 Dec): the same page for ONE fake cashier, lab.cashier.br1@test.example (sudo paris-cashier-password-open). Each opening allows one
# success; the owner's own page is not reopened by it.
WHO=owner
case "${1:-}" in
  "") ;;
  --cashier) WHO=cashier;;
  *) echo "STOP: unknown option (none, or --cashier)"; exit 1;;
esac
[ "$(id -u)" = 0 ] || { echo "STOP: run it with sudo"; exit 1; }
[ -f "$REPO/lab_state/owner_locked" ] || { echo "STOP: the trial copy is not built and locked yet"; exit 1; }
if [ "$WHO" = owner ]; then
  [ ! -f "$FP/password-set" ] || { echo "STOP: the owner's password was already set through the page; it stays closed"; exit 1; }
fi
[ -f /var/lib/paris-trial/open ] || { echo "STOP: the program itself is not open yet"; exit 1; }
systemctl stop paris-first-password 2>/dev/null
tok=$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')
# written in a root-only place first, then renamed into fp (a rename replaces a link there instead of following it: review M1)
fmt='%s\n'; [ "$WHO" = cashier ] && fmt='%s\ncashier\n'          # the second line tells the page whose password it sets
tmp=$(mktemp /var/lib/paris-trial/.fp-open.XXXXXX) && printf "$fmt" "$tok" > "$tmp" && chmod 644 "$tmp" && chown paris-fp:paris-fp "$tmp" \
  && mv -fT "$tmp" "$FP/first-password-open" || { rm -f "${tmp:-}"; echo "STOP: could not open"; exit 1; }
rm -f /var/lib/paris-trial/fp-confirm/confirm /var/lib/paris-trial/fp-confirm/result
[ "$WHO" = cashier ] && rm -f "$FP/cashier-password-set"
systemctl start paris-first-password
sleep 2
systemctl is-active --quiet paris-first-password || { rm -f "$FP/first-password-open"; echo "STOP: the page service did not start"; exit 1; }
host=$(grep -oE '^[a-z0-9.-]+\.sslip\.io' /etc/caddy/Caddyfile | head -1)
[ "$WHO" = cashier ] && what="the fake cashier lab.cashier.br1@test.example" || what="the owner"
echo "OPEN ($what): https://$host/first-password/$tok  (one use; closes after the password is set or in 24 hours; a new opening ends this link)"
