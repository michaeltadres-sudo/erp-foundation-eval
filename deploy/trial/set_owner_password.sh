#!/usr/bin/env bash
# TRIAL-HOST: set the trial copy's OWNER password from STANDARD INPUT (one line). Run in the repository folder by a user who may use Docker:
#   on the server it is started over SSH by owner_password.sh from his Oracle Cloud Shell; in the Owner Lab by lab/lab_check.py.
# The password is never on a command line, in an environment variable, a file or a log: it goes from stdin to the program's own password
# tool inside the container (the console path the program allows), and the owner's other sessions are signed out. Holds no secret.
set -uo pipefail
export LC_ALL=C.UTF-8          # a password's length in characters, as the program counts it
cd "$(dirname "$0")/../.."
# review of 987859e (Low): the page's user (paris-fp, through its sudo rule) may set the owner's password only while it was never set through the page
FPD=${FP_DIR:-/var/lib/paris-trial/fp}          # (another folder only for the tests; sudo does not pass it on)
if [ "${SUDO_USER:-}" = paris-fp ] && [ -e "$FPD/password-set" ]; then echo "REFUSED: the owner's password was already set through the page"; exit 2; fi
IFS= read -r PW || true
[ "${#PW}" -ge 12 ] || { echo "REFUSED: the password must be 12 characters or more"; exit 2; }
[ "${#PW}" -le 128 ] || { echo "REFUSED: the password is too long"; exit 2; }
C="docker compose -f frappe_docker/pwd.yml exec -T backend"
$C bash -c "umask 077; cat > /tmp/paris_set_owner_pw_$$.py" <<'PY' || { echo "FAILED: the program is not running"; exit 1; }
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
  OK*) echo "DONE: the owner password was changed (${out#OK }). / اتغيّر الباسورد."; exit 0;;
  *) echo "FAILED: the password was not changed (${out:-no answer from the program}). / الباسورد ما اتغيرش."; exit 1;;
esac
