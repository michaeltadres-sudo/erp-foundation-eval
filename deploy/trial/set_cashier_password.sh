#!/usr/bin/env bash
# TRIAL-HOST (24 Dec): set the password of ONE fake cashier of the trial copy, lab.cashier.br1@test.example (BR1), from STANDARD INPUT (one line),
# so the owner can try a sale, a return and closing a shift. Started only by the one-time page (first_password/service.py, opened on purpose with
# sudo paris-cashier-password-open) through its one sudo rule, or by lab/lab_check.py in the Owner Lab. The user is fixed here: no argument
# chooses it. It is refused unless that user is enabled, is not the owner and holds no role but PARIS Cashier (so it can never reach an account
# with more rights). The password is never on a command line, in an environment variable, a file or a log. Holds no secret.
set -uo pipefail
export LC_ALL=C.UTF-8
cd "$(dirname "$0")/../.."
# review of 987859e (Low) and of f2c11d2 (M1, L5): the page's user (paris-fp, through its sudo rule) may use this tool only while root's turn names
# an open cashier page (younger than 24 hours), once per opening; the open file is read by the same rule as the page (deploy/trial/fp_guard.sh)
. deploy/trial/fp_guard.sh || { echo "FAILED: the tool's guard (deploy/trial/fp_guard.sh) is missing"; exit 1; }
fp_guard cashier
IFS= read -r PW || true
[[ "$PW" != *[[:cntrl:]]* ]] || { unset PW; echo "REFUSED: the password has a character it may not have"; exit 2; }
[ "${#PW}" -ge 12 ] || { echo "REFUSED: the password must be 12 characters or more"; exit 2; }
[ "${#PW}" -le 128 ] || { echo "REFUSED: the password is too long"; exit 2; }
fp_claim cashier                    # review 25 Dec (N1): from here on this opening counts as used, also if the run is killed (fp_guard.sh)
C="docker compose -f frappe_docker/pwd.yml exec -T backend"
$C bash -c "umask 077; cat > /tmp/paris_set_cashier_pw_$$.py" <<'PY' || { fp_release cashier; echo "FAILED: the program is not running"; exit 1; }
import sys

import frappe

CASHIER = "lab.cashier.br1@test.example"
frappe.init(site="frontend", sites_path=".")
frappe.connect()
try:
    from frappe.sessions import clear_sessions
    from frappe.utils.password import update_password
    from paris_erp.owner import owner_account, same_user

    pw = sys.stdin.readline().rstrip("\n")
    u = frappe.db.get_value("User", CASHIER, ["name", "enabled"], as_dict=True)
    roles = set(frappe.get_all("Has Role", filters={"parent": CASHIER, "parenttype": "User"}, pluck="role"))
    owner = owner_account()
    if not u or not u.enabled or roles != {"PARIS Cashier"} or not owner or same_user(CASHIER, owner) or len(pw) < 12:
        print("FAILED: not the fake cashier with the cashier role only, or the password is too short")
        sys.exit(1)
    update_password(CASHIER, pw)
    clear_sessions(CASHIER, force=True)
    try:
        frappe.get_doc({"doctype": "Comment", "comment_type": "Info", "reference_doctype": "User", "reference_name": CASHIER,
                        "content": "PARIS: this trial cashier's password was set from the server (deploy/trial/set_cashier_password.sh)"}).insert(ignore_permissions=True)
    except Exception:
        pass
    frappe.db.commit()
    print("OK " + CASHIER)
finally:
    frappe.destroy()
PY
out=$(printf '%s\n' "$PW" | $C bash -c "cd /home/frappe/frappe-bench/sites && ../env/bin/python /tmp/paris_set_cashier_pw_$$.py; rc=\$?; rm -f /tmp/paris_set_cashier_pw_$$.py; exit \$rc" 2>&1 | grep -E '^(OK|FAILED)' | tail -1)
unset PW
case "$out" in
  OK*) fp_mark_used cashier; echo "DONE: the cashier password was changed (${out#OK }). / اتغيّر باسورد الكاشير."; exit 0;;
  FAILED*) fp_release cashier; echo "FAILED: the password was not changed (${out:-no answer from the program}). / الباسورد ما اتغيرش."; exit 1;;
  *) echo "FAILED: the password was not changed (${out:-no answer from the program}; this opening stays used, open the page again if needed). / الباسورد ما اتغيرش."; exit 1;;
esac
