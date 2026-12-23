#!/usr/bin/env bash
# TRIAL-HOST: the owner sets his own password for the trial copy. He types in his Oracle Cloud Shell ONE short line:
#     ssh -t ubuntu@<IP> paris-password
# (paris-password = this file, installed by server_setup.sh). It asks on the server's terminal twice, hidden, and hands it on standard input to
# set_owner_password.sh. Never on a command line, in an environment variable, a file, a log, or any chat. Holds no secret.
set -uo pipefail
export LC_ALL=C.UTF-8          # a password's length in characters, as the program counts it
cd "${PARIS_DIR:-/home/ubuntu/paris}" || { echo "The program is not on this server yet. / البرنامج لسه ما اتنزلش."; exit 1; }
[ -t 0 ] || { echo "Run it with ssh -t so it can ask you. / شغّله بـ ssh -t."; exit 1; }
id -nG | grep -qw docker || { echo "FAILED: this user may not run the program (docker). / المستخدم مش مسموح له."; exit 1; }
echo "New password for the PARIS trial copy (12 characters or more; nothing shows while you type)."
echo "اكتب الباسورد الجديد (12 حرف أو أكتر، مش هيظهر وانت بتكتب)."
IFS= read -rs -p "Password / الباسورد: " P1; echo
IFS= read -rs -p "Again / تاني: " P2; echo
if [ "$P1" != "$P2" ]; then unset P1 P2; echo "The two do not match; try again. / الاتنين مش زي بعض، جرّب تاني."; exit 1; fi
if [ "${#P1}" -lt 12 ]; then unset P1 P2; echo "Too short: 12 characters or more. / قصير، لازم 12 حرف أو أكتر."; exit 1; fi
out=$(printf '%s\n' "$P1" | bash deploy/trial/set_owner_password.sh 2>&1 | tail -1)
unset P1 P2
case "$out" in
  DONE*) echo "تمام، الباسورد اتغيّر. ادخل البرنامج بالباسورد الجديد. / Done: sign in with your new password.";;
  *) echo "حصلت مشكلة والباسورد ما اتغيرش. / Not changed: $out"; exit 1;;
esac
