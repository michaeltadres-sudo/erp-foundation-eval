#!/usr/bin/env bash
# TRIAL-HOST: confirm the number the owner's phone shows (run as ubuntu on the server: paris-first-password-confirm 482915).
# The number names one browser session; only that session then gets the password form. Holds no secret.
set -uo pipefail
STATE=${FP_STATE:-/home/ubuntu/paris/lab_state}
n=$(printf '%s' "${1:-}" | tr -d ' -')
[[ "$n" =~ ^[0-9]{6}$ ]] || { echo "STOP: give the 6-digit number the page shows"; exit 1; }
rm -f "$STATE/fp_confirm_result"
( umask 077; printf '%s\n' "$n" > "$STATE/fp_confirm.tmp" && mv "$STATE/fp_confirm.tmp" "$STATE/fp_confirm" ) || { echo "STOP: could not write"; exit 1; }
for i in $(seq 1 20); do
  if [ -f "$STATE/fp_confirm_result" ]; then
    r=$(cat "$STATE/fp_confirm_result"); rm -f "$STATE/fp_confirm_result"
    case "$r" in
      CONFIRMED) echo "CONFIRMED: the page on his phone now shows the password form"; exit 0;;
      *) echo "NOT CONFIRMED: no open page shows that number (it may have expired; he can reload the page for a new one)"; exit 1;;
    esac
  fi
  sleep 1
done
rm -f "$STATE/fp_confirm"
echo "NOT CONFIRMED: the page service did not answer (is the page open? sudo paris-first-password-open)"; exit 1
