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
    """True ONLY when the call raises PermissionError. 'No rows' or an empty result is never a refusal (RF2r1 N2)."""
    try:
        fn()
    except frappe.PermissionError:
        return True
    except Exception as e:                      # R2-1: an unexpected error is a FAIL line, never a crash that hides the other checks
        print(f"INFO unexpected {type(e).__name__}", flush=True)
    return False


def _run(view, **kw):
    f = dict(view=view, **kw)
    return lambda: frappe.get_attr("frappe.desk.query_report.run")(REPORT, filters=json.dumps(f))


def _export(view):
    def go():
        frappe.response.clear()
        # Frappe 16.60.2: export_query() takes no arguments and reads frappe.local.form_dict
        frappe.local.form_dict = frappe._dict(report_name=REPORT, filters=json.dumps(dict(view=view)), file_format_type="CSV", visible_idx="[]")
        frappe.get_attr("frappe.desk.query_report.export_query")()
        if frappe.response.get("filecontent"):             # export_query returns None; a leak shows in frappe.response
            raise AssertionError("export produced file content")
    return go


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
                _out(f"{who}_export_refused_no_file_content", _refused(_export("Owner")) and not frappe.response.get("filecontent"))
                import paris_erp.paris_erp.report.paris_supplier_claim.paris_supplier_claim as R

                _out(f"{who}_execute_raises_PermissionError", _raises_perm(lambda: R.execute({"view": "Owner"})))
            finally:
                frappe.set_user(owner)
        # the owner: the three views run, the Supplier view carries exactly the 12 allowed keys and nothing else
        import paris_erp.paris_erp.report.paris_supplier_claim.paris_supplier_claim as R

        # positive control: the owner is NOT refused on the same calls (so a refusal above is the gate, not a broken call)
        for view in ("Owner", "Supplier", "Price drops"):
            kw = dict(supplier=(frappe.get_all("Supplier", limit=1, pluck="name") or ["SUP-X"])[0]) if view != "Owner" else {}
            r = _run(view, **kw)()
            _out(f"owner_{view.replace(' ', '_')}_run_positive_control", isinstance(r, dict) and bool(r.get("columns")))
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
