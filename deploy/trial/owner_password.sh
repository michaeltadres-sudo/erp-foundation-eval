#!/usr/bin/env bash
# TRIAL-HOST (spare way; the main one is pw_tty.sh on the server): in his Oracle Cloud Shell:   bash pw.sh
# It asks for his new owner password twice (hidden), checks it, and sends it over SSH (the key already in his Cloud Shell) on STANDARD INPUT to
# the server, which sets it with the program's own tool. Never on a command line, in a file or in a log. Holds no secret: the server's address
# is read from ~/.paris_trial_ip (written there by whoever set up the server), and the key from ~/.paris_trial_key if that file names one.
set -uo pipefail
export LC_ALL=C.UTF-8          # a password's length in characters, as the program counts it
IP=$(tr -d ' \r\n' < "$HOME/.paris_trial_ip" 2>/dev/null)
[[ "$IP" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || { echo "No server address in ~/.paris_trial_ip. / عنوان السيرفر مش موجود."; exit 1; }
KEY=(); [ -s "$HOME/.paris_trial_key" ] && KEY=(-i "$(tr -d '\r\n' < "$HOME/.paris_trial_key")")
echo "New password for the PARIS trial copy (12 characters or more; nothing shows while you type)."
echo "اكتب الباسورد الجديد (12 حرف أو أكتر، مش هيظهر وانت بتكتب)."
IFS= read -rs -p "Password / الباسورد: " P1; echo
IFS= read -rs -p "Again / تاني: " P2; echo
if [ "$P1" != "$P2" ]; then unset P1 P2; echo "The two do not match; run bash pw.sh again. / الاتنين مش زي بعض، جرّب تاني."; exit 1; fi
if [ "${#P1}" -lt 12 ]; then unset P1 P2; echo "Too short: 12 characters or more. / قصير، لازم 12 حرف أو أكتر."; exit 1; fi
out=$(printf '%s\n' "$P1" | ssh "${KEY[@]}" -o BatchMode=yes -o ConnectTimeout=20 "ubuntu@$IP" 'if cd paris && id -nG | grep -qw docker; then bash deploy/trial/set_owner_password.sh; else echo "FAILED: not on this server or no docker"; fi' 2>&1 | tail -1)
unset P1 P2
case "$out" in
  DONE*) echo "تمام، الباسورد اتغيّر. ادخل البرنامج بالباسورد الجديد. / Done: sign in with your new password.";;
  *) echo "حصلت مشكلة والباسورد ما اتغيرش. / Not changed: ${out:-no answer (is the server reachable? / السيرفر مش بيرد)}"; exit 1;;
esac
