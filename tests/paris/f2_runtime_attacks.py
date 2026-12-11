"""RF2 M3: runtime access attacks on the PARIS Supplier Claim report on a real site (fake data only, TEST users with random passwords, only CHECK lines are printed).
Run like f1_runtime_attacks.py:  bench --site frontend console < tests/paris/f2_runtime_attacks.py
NOT YET RUN: this environment has no bench. Every attack must end in a refusal with no rows; a line that prints FAIL is a finding.
Still open (needs a bench): seed fake PI -> SI -> return -> transfer -> reconciliation documents and compare the report with hand-computed figures."""
import json
import secrets

import frappe

SYS = "paris_f2"
REPORT = "PARIS Supplier Claim"
SUPPLIER_KEYS = ("model", "item", "size", "colour", "season", "invoice", "invoice_date", "qty", "purchase_price", "sale_price", "difference", "claim")


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}", flush=True)


def _user(email, roles):
    if frappe.db.exists("User", email):
        frappe.delete_doc("User", email, force=True, ignore_permissions=True)
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": "F2 Test", "send_welcome_email": 0, "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def _refused(fn):
    """True only when the call is refused AND returns no rows."""
    try:
        res = fn()
    except (frappe.PermissionError, frappe.ValidationError):
        return True
    return not res or not (res.get("result") if isinstance(res, dict) else res)


def _run(view, **kw):
    f = dict(view=view, **kw)
    return lambda: frappe.get_attr("frappe.desk.query_report.run")(REPORT, filters=json.dumps(f))


def _export(view):
    return lambda: frappe.get_attr("frappe.desk.query_report.export_query")(filters=json.dumps(dict(view=view)), report_name=REPORT, file_format_type="CSV", visible_idx=[])


def run():
    tag = secrets.token_hex(3)
    users = {
        "system_manager": _user(f"f2.sysmgr.{tag}@example.com", ["System Manager"]),
        "accounts_manager": _user(f"f2.accmgr.{tag}@example.com", ["Accounts Manager"]),
        "accounts_user": _user(f"f2.accuser.{tag}@example.com", ["Accounts User"]),
        "branch_manager_accounts": _user(f"f2.bm.{tag}@example.com", ["PARIS Branch Manager", "Accounts Manager"]),
        "cashier": _user(f"f2.cashier.{tag}@example.com", ["PARIS Cashier"]),
    }
    owner = "Administrator"
    frappe.db.commit()
    try:
        for who, email in users.items():
            frappe.set_user(email)
            try:
                for view in ("Owner", "Supplier", "Price drops"):
                    _out(f"{who}_{view.replace(' ', '_')}_run_refused", _refused(_run(view, supplier="SUP-X")))
                _out(f"{who}_export_refused", _refused(_export("Owner")))
                from paris_erp.report.paris_supplier_claim import paris_supplier_claim as R

                _out(f"{who}_execute_raises_PermissionError", _raises_perm(lambda: R.execute({"view": "Owner"})))
            finally:
                frappe.set_user(owner)
        # the owner: the three views run, the Supplier view carries exactly the 12 allowed keys and nothing else
        from paris_erp.report.paris_supplier_claim import paris_supplier_claim as R

        for view in ("Owner", "Price drops"):
            cols, rows = R.execute({"view": view})[:2]
            _out(f"owner_{view.replace(' ', '_')}_runs", isinstance(rows, list))
        sup = frappe.get_all("Supplier", limit=1, pluck="name")
        if sup:
            cols, rows = R.execute({"view": "Supplier", "supplier": sup[0]})[:2]
            _out("owner_supplier_view_has_exactly_12_columns", tuple(c["fieldname"] for c in cols) == SUPPLIER_KEYS)
            _out("owner_supplier_view_rows_have_only_allowed_keys", all(set(r) <= set(SUPPLIER_KEYS) for r in rows))
        _out("supplier_view_without_supplier_refused", _raises(lambda: R.execute({"view": "Supplier"})))
    finally:
        frappe.set_user(owner)
        for e in users.values():
            frappe.delete_doc("User", e, force=True, ignore_permissions=True)
        frappe.db.commit()


def _raises_perm(fn):
    try:
        fn()
    except frappe.PermissionError:
        return True
    return False


def _raises(fn):
    try:
        fn()
    except (frappe.PermissionError, frappe.ValidationError):
        return True
    return False


if frappe.local.site if hasattr(frappe.local, "site") else False:
    run()
