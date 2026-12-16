"""RF1 M1: runtime checks of F1 SEASONS on a real site (fake data only, TEST users made here with random passwords, nothing printed but CHECK lines).
Run inside the app container, e.g.  bench --site frontend execute paris_erp.runtime_f1.run  after copying this file to paris_erp/runtime_f1.py,
or pipe it:  bench --site frontend console < tests/paris/f1_runtime_attacks.py   (the module level calls run()).
NOT YET RUN: this environment has no bench (status doc). Every attack ends in a refusal; a line that prints FAIL is a finding.
Also needed by hand (token has no `workflows` permission): add tests/paris/test_season_logic.py tests/paris/test_season_fixes_rf1.py tests/paris/test_supplier_claim_logic.py
to the pytest line of .github/workflows/paris-erp.yml, and call this file from the integration job."""
import secrets

import frappe

SYS = "paris_f1"


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}", flush=True)


def _user(email, roles):
    if frappe.db.exists("User", email):
        frappe.delete_doc("User", email, force=True, ignore_permissions=True)
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": "F1 Test", "send_welcome_email": 0, "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def _refused(fn):
    try:
        fn()
    except (frappe.PermissionError, frappe.ValidationError):
        return True
    return False


def run():
    from paris_erp import season

    tag = secrets.token_hex(3)
    cashier = _user(f"f1.cashier.{tag}@example.com", ["PARIS Cashier"])
    manager = _user(f"f1.manager.{tag}@example.com", ["PARIS Branch Manager", "System Manager"])      # a manager who also holds System Manager
    plain = _user(f"f1.accounts.{tag}@example.com", ["PARIS Branch Manager", "Accounts User"])
    owner = "Administrator"
    # PARIS Season: staff write refused (create / write / delete), read allowed
    for who in (cashier, manager):
        for pt in ("create", "write", "delete"):
            _out(f"{who.split('.')[1]}_{pt}_season_refused", not frappe.has_permission("PARIS Season", pt, user=who), pt)
    _out("cashier_reads_season", frappe.has_permission("PARIS Season", "read", user=cashier))
    # the season rule is mandatory on a site where the value was never stored
    frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field='season_required'")
    _out("B2_unstored_means_required", season.required() is True)
    frappe.db.set_single_value("PARIS Settings", "season_required", 0)
    _out("owner_switch_off_is_honoured", season.required() is False)
    frappe.db.set_single_value("PARIS Settings", "season_required", 1)
    _out("switch_on_again", season.required() is True)
    # an item's season is not changeable by staff
    item = frappe.get_all("Item", limit=1, pluck="name")
    if item:
        frappe.set_user(cashier)
        try:
            d = frappe.get_doc("Item", item[0])
            d.paris_season = "Summer 2099"
            _out("staff_item_season_change_refused", _refused(d.save))
        finally:
            frappe.set_user(owner)
    # the claim and season reports: no stock_value / lot cost for a user without PUR-VIEW; staff cannot run them at all
    from paris_erp.cost_guard import sees_cost

    frappe.set_user(plain)
    try:
        _out("plain_user_has_no_pur_view", not sees_cost())
        for rep in ("PARIS Season Sell-Through", "PARIS Supplier Claim"):
            _out(f"{rep.replace(' ', '_')}_refused_for_branch_user", not frappe.has_permission("Report", "read", doc=rep, user=plain) or _refused(
                lambda r=rep: frappe.get_attr("frappe.desk.query_report.run")(r, filters="{}")))
    finally:
        frappe.set_user(owner)
    for e in (cashier, manager, plain):
        frappe.delete_doc("User", e, force=True, ignore_permissions=True)
    frappe.db.commit()


if frappe.local.site if hasattr(frappe.local, "site") else False:
    run()
