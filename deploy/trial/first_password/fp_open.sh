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
# review of f2c11d2 (M1): whose turn it is lives in a folder only root may write (fp-turn, made by server_setup.sh); the two password tools obey it,
# not the page user's own folder (fp). Each opening's "used" mark is written by the tools as ubuntu in fp-used.
TURND=/var/lib/paris-trial/fp-turn
TURN=$TURND/turn
[ -d "$TURND" ] && [ ! -L "$TURND" ] && [ "$(stat -c %u "$TURND")" = 0 ] || { echo "STOP: $TURND is missing or not root's (run the update: server_setup.sh makes it)"; exit 1; }
if [ "$WHO" = owner ]; then
  [ ! -f "$FP/password-set" ] || { echo "STOP: the owner's password was already set through the page; it stays closed"; exit 1; }
  [ ! -e /var/lib/paris-trial/fp-used/owner ] || { echo "STOP: the owner's password was already set through the page; it stays closed"; exit 1; }
fi
[ -f /var/lib/paris-trial/open ] || { echo "STOP: the program itself is not open yet"; exit 1; }
systemctl stop paris-first-password 2>/dev/null
rm -f "$TURN"                                                        # from here on, any stop leaves no turn behind
tok=$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')
oid=$(printf '%s' "$tok" | sha256sum | cut -d' ' -f1)
# written in a root-only place first, then renamed into fp (a rename replaces a link there instead of following it: review M1)
fmt='%s\n'; [ "$WHO" = cashier ] && fmt='%s\ncashier\n'          # the second line tells the page whose password it sets
tmp=$(mktemp /var/lib/paris-trial/.fp-open.XXXXXX) && printf "$fmt" "$tok" > "$tmp" && chmod 644 "$tmp" && chown paris-fp:paris-fp "$tmp" \
  && mv -fT "$tmp" "$FP/first-password-open" || { rm -f "${tmp:-}"; echo "STOP: could not open"; exit 1; }
# root's turn for this opening: whose page, the opening id, the opening time (the tools refuse the page's user after 24 hours of THIS time)
ttmp=$(mktemp /var/lib/paris-trial/fp-turn/.turn.XXXXXX) && printf '%s\n%s\n%s\n' "$WHO" "$oid" "$(date +%s)" > "$ttmp" && chmod 644 "$ttmp" \
  && mv -fT "$ttmp" "$TURN" || { rm -f "${ttmp:-}" "$FP/first-password-open"; echo "STOP: could not write the turn"; exit 1; }
rm -f /var/lib/paris-trial/fp-confirm/confirm /var/lib/paris-trial/fp-confirm/result
[ "$WHO" = cashier ] && rm -f "$FP/cashier-password-set"
systemctl start paris-first-password
sleep 2
systemctl is-active --quiet paris-first-password || { rm -f "$FP/first-password-open" "$TURN"; echo "STOP: the page service did not start"; exit 1; }
host=$(grep -oE '^[a-z0-9.-]+\.sslip\.io' /etc/caddy/Caddyfile | head -1)
[ "$WHO" = cashier ] && what="the fake cashier lab.cashier.br1@test.example" || what="the owner"
echo "OPEN ($what): https://$host/first-password/$tok  (one use; closes after the password is set or in 24 hours; a new opening ends this link)"
