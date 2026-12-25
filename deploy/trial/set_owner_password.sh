#!/usr/bin/env bash
# TRIAL-HOST: set the trial copy's OWNER password from STANDARD INPUT (one line). Run in the repository folder by a user who may use Docker:
#   on the server it is started over SSH by owner_password.sh from his Oracle Cloud Shell; in the Owner Lab by lab/lab_check.py.
# The password is never on a command line, in an environment variable, a file or a log: it goes from stdin to the program's own password
# tool inside the container (the console path the program allows), and the owner's other sessions are signed out. Holds no secret.
set -uo pipefail
export LC_ALL=C.UTF-8          # a password's length in characters, as the program counts it
cd "$(dirname "$0")/../.."
# review of 987859e (Low) and of f2c11d2 (M1): the page's user (paris-fp, through its sudo rule) may set the owner's password only while root's turn
# names an open owner page (younger than 24 hours, not used yet) and the password was never set through the page; see deploy/trial/fp_guard.sh
. deploy/trial/fp_guard.sh || { echo "FAILED: the tool's guard (deploy/trial/fp_guard.sh) is missing"; exit 1; }
fp_guard owner
IFS= read -r PW || true
[[ "$PW" != *[[:cntrl:]]* ]] || { unset PW; echo "REFUSED: the password has a character it may not have"; exit 2; }
[ "${#PW}" -ge 12 ] || { echo "REFUSED: the password must be 12 characters or more"; exit 2; }
[ "${#PW}" -le 128 ] || { echo "REFUSED: the password is too long"; exit 2; }
fp_claim owner                    # review 25 Dec (N1): from here on this opening counts as used, also if the run is killed (fp_guard.sh)
C="docker compose -f frappe_docker/pwd.yml exec -T backend"
$C bash -c "umask 077; cat > /tmp/paris_set_owner_pw_$$.py" <<'PY' || { fp_release owner; echo "FAILED: the program is not running"; exit 1; }
import sys

import frappe

frappe.init(site="frontend", sites_path=".")
frappe.connect()
try:
    from frappe.sessions import clear_sessions
    from frappe.utils.password import update_password
    from paris_erp.owner import owner_account

    owner = owner_account()
    pw = sys.stdin.readline().rstrip("\n")
    if not owner or owner == "Administrator" or len(pw) < 12:
        print("FAILED: no owner on this copy, or the password is too short")
        sys.exit(1)
    update_password(owner, pw)
    clear_sessions(owner, force=True)
    try:                                   # a trace on his user record; never blocks the change
        frappe.get_doc({"doctype": "Comment", "comment_type": "Info", "reference_doctype": "User", "reference_name": owner,
                        "content": "PARIS: the owner's password was set from the server console (deploy/trial/set_owner_password.sh)"}).insert(ignore_permissions=True)
    except Exception:
        pass
    frappe.db.commit()
    print("OK " + owner)
finally:
    frappe.destroy()
PY
out=$(printf '%s\n' "$PW" | $C bash -c "cd /home/frappe/frappe-bench/sites && ../env/bin/python /tmp/paris_set_owner_pw_$$.py; rc=\$?; rm -f /tmp/paris_set_owner_pw_$$.py; exit \$rc" 2>&1 | grep -E '^(OK|FAILED)' | tail -1)
unset PW
case "$out" in
  OK*) fp_mark_used owner; echo "DONE: the owner password was changed (${out#OK }). / اتغيّر الباسورد."; exit 0;;
  FAILED*) fp_release owner; echo "FAILED: the password was not changed (${out:-no answer from the program}). / الباسورد ما اتغيرش."; exit 1;;
  *) echo "FAILED: the password may not have been changed (${out:-no answer from the program}). This opening stays used and the owner page stays closed: check whether the old password still signs in; then either set it with paris-password over SSH, or remove the mark with sudo rm /var/lib/paris-trial/fp-used/owner and open a new page with sudo paris-first-password-open. / الباسورد غالبًا ما اتغيرش."; exit 1;;
esac
