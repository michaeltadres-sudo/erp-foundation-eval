#!/usr/bin/env bash
# OWNER LAB: open the one-time FIRST-DEVICE window for the lab owner's passkey (D-065: the first device only through a window opened on the server,
# with a one-time enrolment code). This is exactly the production path (paris_erp.stepup.open_first_device_window); nothing is switched off.
#     bash lab/owner_device.sh
# Then, within 15 minutes, as lab.owner on the phone: user menu (top right) -> "Owner device (PARIS)" -> the 6-digit code of the authenticator app,
# a name for the phone, the enrolment code printed below -> Register -> Face ID.
set -uo pipefail
cd "$(dirname "$0")/.."
COMPOSE="docker compose -f frappe_docker/pwd.yml"
out=$($COMPOSE exec -T backend bench --site frontend execute paris_erp.stepup.open_first_device_window \
  --kwargs "{'reason': 'Owner Lab: first passkey of the lab owner phone (fake data)'}" 2>&1 | tr -d '\r')
code=$(echo "$out" | grep -o '"enrolment_code": *"[^"]*"' | sed -E 's/.*: *"([^"]*)"/\1/')
if [ -z "$code" ]; then
  echo "The window was NOT opened:"; echo "$out" | grep -oE '\[[A-Z_]+\][^"]*' | head -3
  echo "(If the owner already has a passkey, a new phone is approved from it.)"
  exit 1
fi
echo ""
echo "  First-device window open for 15 minutes."
echo "  Enrolment code (one time):   $code"
echo "  رمز التسجيل لمرة واحدة:       $code"
echo ""
