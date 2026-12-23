"""SHIFT-1 (owner decision D-132, Michael 20 Dec 2026, option A) on a real site: piped into `bench --site frontend console` by
paris-features.yml (fake data only: TEST users with random passwords, TEST warehouses and POS Profiles; only CHECK / INFO lines are printed;
an unexpected error prints a FAIL line, never a traceback). Written before the code.
The cashier opens his shift through paris_erp.api.pos.open_shift without the Sales Manager role:
- the method is whitelisted for POST only and not for Guest;
- refused: Guest, a user without PARIS Cashier (listed plain user, listed branch manager without the cashier role), a cashier of branch A on
  branch B's profile, a disabled profile, an unknown profile, NaN / negative / text / too large / unknown-mode amounts; nothing is written;
- a second opening by the same cashier (same profile or another of his profiles) and a second cashier on a profile with an open shift;
- a POS Opening Entry made by the cashier any other way (frappe.client.insert, ERPNext create_opening_voucher, a submit of a draft, a code
  path with ignore_permissions, his REST insert as the older suites make it) passes the SAME checks (paris-audit regression fix, run
  50573030157): each refusal of open_shift is also a refusal there (another user's name, another branch, no cashier role, bad / too large
  amounts, unknown mode, a second shift, a second cashier), a valid one opens and is logged; he cannot cancel his shift or type its state;
  he holds no Sales Manager role and none of its powers
  (create Sales Order / Quotation / Pricing Rule / Sales Person, write Customer / POS Profile / Item Price, cancel Sales Invoice), and cannot sell
  on another branch's profile or read another branch's shift;
- the opening is logged (shift_opened) with the amounts; the answer carries no expected figure;
- every shift_opened / shift_open_refused row is complete for the owner's report (transaction, before, after, branch, reason);
- positive controls: the owner (System Manager) still opens a shift directly with his own permissions, for a cashier and in his own name
  (review 3 T01), without the cashier checks; a branch manager who sells (PARIS
  Cashier + PARIS Branch Manager) opens his own through open_shift and reads the expected amounts of his cashier's shift (shift_summary);
  the closing path (close_shift) is unchanged and a closed shift can be opened again;
- over HTTP: Guest and GET refused, a REST insert / create_opening_voucher with a bad amount or in another user's name refused, four openings
  sent at the same time by the same cashier give exactly one shift, through open_shift and through the REST insert.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets
import threading

import frappe
from frappe.utils import flt, now_datetime, nowdate

SYS = "paris_shift1"
COMPANY = "TEST PARIS GROUP"
OPENING = "POS Opening Entry"
TAG = secrets.token_hex(3)
PW = {}
DRAFTS = []
ROWS = {"opened": []}
NEED = ("employee", "event", "action", "transaction", "before", "after", "timestamp", "reason", "branch")


def incomplete(names):
    """Owner-report rows (exceptions_report.row) missing a column, judged as review 5 N03 and paris_audit H02 judge them."""
    from paris_erp import exceptions_report as X
    bad = []
    for n in names:
        r = X.row(frappe.get_doc("PARIS Audit Log", n))
        miss = [k for k in NEED if r.get(k) in (None, "", {})]
        if miss:
            bad.append((r["event"], n, miss))
    return bad


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        msg = " ".join(log)
    return f"{type(e).__name__}: {msg[:260]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out(name, False, _err(e))
        return False


def refused(fn, code=None):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return (code is None or code in str(e) or code in _err(e)), _err(e)[:200]
    frappe.db.rollback()
    return False, "not refused"


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def make_user(key, roles):
    email = f"shift1.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"SHIFT1 {key}", "send_welcome_email": 0, "new_password": PW[email]})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer, modes, disabled=0):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST SHIFT1 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": m, "default": 1 if i == 0 else 0} for i, m in enumerate(modes)],
                        "applicable_for_users": [{"user": u, "default": 0} for u in users],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST SHIFT1 profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    if disabled:
        frappe.db.set_value("POS Profile", p.name, "disabled", 1)
    return p.name


def open_shifts(user=None, profile=None):
    from paris_erp import shift_guard
    return shift_guard.open_shifts(user=user, pos_profile=profile)


def n_openings(user):
    return frappe.db.count(OPENING, {"user": user})


def api():
    from paris_erp.api import pos as P
    return P


def opn(user, profile, cash):
    return as_user(user, lambda: getattr(api(), "open_shift")(profile, cash))


def close(user, profile, counted):
    r = as_user(user, lambda: api().close_shift(profile, json.dumps(counted)))
    frappe.db.commit()
    return r


def run():
    frappe.set_user("Administrator")
    P = api()
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST SHIFT1 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    WA = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"SHIFT1 A {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    WB = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"SHIFT1 B {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    card = "TEST Card" if frappe.db.exists("Mode of Payment Account", {"parent": "TEST Card", "company": COMPANY}) else None
    modes = ["Cash"] + ([card] if card else [])
    U = {"cash_a": make_user("casha", ["PARIS Cashier"]), "cash_a2": make_user("casha2", ["PARIS Cashier"]), "cash_b": make_user("cashb", ["PARIS Cashier"]),
         "cash_c": make_user("cashc", ["PARIS Cashier"]), "mgr_a": make_user("mgra", ["PARIS Cashier", "PARIS Branch Manager"]),
         "mgr_only": make_user("mgronly", ["PARIS Branch Manager"]), "plain": make_user("plain", []), "owner_t": make_user("ownr", ["System Manager"])}
    PA = make_profile("A", WA, [U["cash_a"], U["cash_a2"], U["plain"], U["mgr_only"]], cust, modes)
    PA2 = make_profile("A2", WA, [U["mgr_a"], U["cash_a"]], cust, modes)
    PA3 = make_profile("A3", WA, [U["cash_c"]], cust, modes)
    PB = make_profile("B", WB, [U["cash_b"]], cust, modes)
    PD = make_profile("D", WA, [U["cash_a"]], cust, modes, disabled=1)
    # review 3 T01: the owner listed on a sales screen must be the designated owner account (D-033 R8-9); the run uses the site's own
    # designated owner when there is one (PARIS Settings is not changed here)
    OWN = frappe.db.get_single_value("PARIS Settings", "owner_account")
    OWN = OWN if OWN and frappe.db.get_value("User", OWN, "enabled") and "System Manager" in frappe.get_roles(OWN) else None
    PO = make_profile("O", WB, [OWN], cust, modes) if OWN else None
    frappe.db.commit()
    _info(f"modes {modes}")

    # ---------------------------------------------------------------- the method itself
    fn = getattr(P, "open_shift", None)
    check("whitelisted", lambda: (fn in frappe.whitelisted, ""))
    check("not_for_guest", lambda: (fn not in frappe.guest_methods, ""))
    # D-072 (UPG-1664): Frappe v16.68.0 keeps the methods as a tuple
    check("post_only", lambda: (list(frappe.allowed_http_methods_for_whitelisted_func.get(fn) or []) == ["POST"], str(frappe.allowed_http_methods_for_whitelisted_func.get(fn))))

    # ---------------------------------------------------------------- no Sales Manager, none of its powers
    roles = set(frappe.get_roles(U["cash_a"]))
    check("cashier_has_no_sales_manager_role", lambda: ("Sales Manager" not in roles and "Sales User" not in roles, str(sorted(roles))))
    for dt, ptype in (("POS Opening Entry", "cancel"), ("POS Opening Entry", "delete"), ("POS Opening Entry", "amend"),
                      ("Sales Order", "create"), ("Quotation", "create"), ("Pricing Rule", "create"), ("Sales Person", "create"), ("Customer", "write"),
                      ("POS Profile", "write"), ("Item Price", "write"), ("Sales Invoice", "cancel"), ("Territory", "create"), ("Customer Group", "create")):
        check(f"cashier_no_{ptype}_{dt.replace(' ', '_').lower()}",
              lambda dt=dt, ptype=ptype: (not frappe.has_permission(dt, ptype, user=U["cash_a"]), ""))
    check("cashier_keeps_closing_rights_control", lambda: (frappe.has_permission("POS Closing Entry", "create", user=U["cash_a"])
                                                           and frappe.has_permission("POS Opening Entry", "write", user=U["cash_a"]), ""))
    # the rights of 33fd9f3 (before SHIFT-1): create / submit stay with the role; what he can create is decided by the shift_open checks
    check("cashier_opening_rights_are_the_pre_shift1_ones", lambda: (all(frappe.has_permission(OPENING, p, user=U["cash_a"]) for p in ("read", "write", "create", "submit")), ""))

    # ---------------------------------------------------------------- refusals before anything is written
    n0 = n_openings(U["cash_a"])
    check("guest_refused", lambda: refused(lambda: opn("Guest", PA, 100), "PERMISSION"))
    check("listed_user_without_cashier_role_refused", lambda: refused(lambda: opn(U["plain"], PA, 100), "NOT_A_CASHIER"))
    check("listed_branch_manager_without_cashier_role_refused", lambda: refused(lambda: opn(U["mgr_only"], PA, 100), "NOT_A_CASHIER"))
    check("cashier_of_A_on_B_profile_refused", lambda: refused(lambda: opn(U["cash_a"], PB, 100), "PERMISSION"))
    check("disabled_profile_refused", lambda: refused(lambda: opn(U["cash_a"], PD, 100), "PERMISSION"))
    check("unknown_profile_refused", lambda: refused(lambda: opn(U["cash_a"], f"NO SUCH PROFILE {TAG}", 100), "BAD_PAYLOAD"))
    check("profile_as_list_refused", lambda: refused(lambda: opn(U["cash_a"], [PA], 100), "BAD_PAYLOAD"))
    for label, bad, code in (("nan", "NaN", "BAD_PAYLOAD"), ("nan_float", float("nan"), "BAD_PAYLOAD"), ("infinity", "Infinity", "BAD_PAYLOAD"),
                             ("negative", -5, "BAD_PAYLOAD"), ("negative_text", "-5", "BAD_PAYLOAD"), ("text", "abc", "BAD_PAYLOAD"),
                             ("exponent", "1e5", "BAD_PAYLOAD"), ("bool", True, "BAD_PAYLOAD"), ("three_decimals", "10.123", "BAD_PAYLOAD"),
                             ("too_large", 10 ** 9, "OPENING_TOO_LARGE"), ("unknown_mode", json.dumps({"Bitcoin": 5}), "BAD_PAYLOAD"),
                             ("negative_in_object", json.dumps({"Cash": -1}), "BAD_PAYLOAD"), ("bad_json", "{Cash: 1", "BAD_PAYLOAD")):
        check(f"amount_{label}_refused", lambda bad=bad, code=code: refused(lambda: opn(U["cash_a"], PA, bad), code))
    check("refusals_wrote_no_opening", lambda: (n_openings(U["cash_a"]) == n0, f"{n0} -> {n_openings(U['cash_a'])}"))

    # ---------------------------------------------------------------- any other way: the same checks (regression fix)
    from frappe import client as FC

    def body(user, profile, rows=None, docstatus=1):
        return {"doctype": OPENING, "period_start_date": str(now_datetime()), "posting_date": nowdate(), "company": COMPANY, "pos_profile": profile,
                "user": user, "docstatus": docstatus, "balance_details": rows if rows is not None else [{"mode_of_payment": m, "opening_amount": 0} for m in modes]}

    def ins(user, b):
        return as_user(user, lambda: FC.insert(json.dumps(b)))

    def flag_ins(user, b):
        def go():
            d = frappe.get_doc(dict(b, docstatus=0))
            d.flags.ignore_permissions = True       # a code path that skips permissions still meets the PARIS checks
            d.insert()
            d.submit()
            return d.name
        return as_user(user, go)

    ca = U["cash_a"]
    big = [{"mode_of_payment": "Cash", "opening_amount": 10 ** 9}]
    for label, fn, code in (
            ("insert_in_another_users_name", lambda: ins(ca, body(U["cash_a2"], PA)), "PERMISSION"),
            ("insert_on_another_branch_profile", lambda: ins(ca, body(ca, PB)), None),      # refused first by branch.has_permission (existing)
            ("insert_on_disabled_profile", lambda: ins(ca, body(ca, PD)), "PERMISSION"),
            ("insert_negative_amount", lambda: ins(ca, body(ca, PA, [{"mode_of_payment": "Cash", "opening_amount": -5}])), "BAD_PAYLOAD"),
            ("insert_three_decimals", lambda: ins(ca, body(ca, PA, [{"mode_of_payment": "Cash", "opening_amount": 10.123}])), "BAD_PAYLOAD"),
            ("insert_too_large", lambda: ins(ca, body(ca, PA, big)), "OPENING_TOO_LARGE"),
            ("insert_unknown_mode", lambda: ins(ca, body(ca, PA, [{"mode_of_payment": "Bitcoin", "opening_amount": 1}])), None),   # Frappe's link check or BAD_PAYLOAD
            ("ignore_permissions_mode_not_on_the_profile", lambda: flag_ins(ca, body(ca, PA, [{"mode_of_payment": "Gift Card", "opening_amount": 1}])),
             "BAD_PAYLOAD" if frappe.db.exists("Mode of Payment", "Gift Card") else None),
            ("insert_draft_too_large", lambda: ins(ca, body(ca, PA, big, docstatus=0)), "OPENING_TOO_LARGE"),
            ("ignore_permissions_in_another_users_name", lambda: flag_ins(ca, body(U["cash_a2"], PA)), "PERMISSION"),
            ("ignore_permissions_too_large", lambda: flag_ins(ca, body(ca, PA, big)), "OPENING_TOO_LARGE"),
            ("ignore_permissions_listed_user_without_cashier_role", lambda: flag_ins(U["plain"], body(U["plain"], PA)), "NOT_A_CASHIER"),
            ("ignore_permissions_branch_manager_without_cashier_role", lambda: flag_ins(U["mgr_only"], body(U["mgr_only"], PA)), "NOT_A_CASHIER"),
            ("ignore_permissions_cashier_of_A_on_B", lambda: flag_ins(ca, body(ca, PB)), "PERMISSION")):
        check(f"other_route_{label}_refused", lambda fn=fn, code=code: refused(fn, code))

    def voucher(rows):
        from erpnext.selling.page.point_of_sale.point_of_sale import create_opening_voucher
        return create_opening_voucher(PA, COMPANY, json.dumps(rows))
    check("erpnext_create_opening_voucher_too_large_refused", lambda: refused(lambda: as_user(ca, lambda: voucher(big)), "OPENING_TOO_LARGE"))

    def draft_for(user, rows=None):
        d = frappe.get_doc(dict(body(user, PA, rows), docstatus=0))
        d.insert(ignore_permissions=True)          # a draft made for him (Administrator here)
        frappe.db.commit()
        DRAFTS.append(d.name)
        return d.name
    check("cashier_submit_of_a_too_large_draft_refused", lambda: refused(lambda: as_user(ca, lambda: frappe.get_doc(OPENING, draft_for(ca, big)).submit()),
                                                                          "OPENING_TOO_LARGE"))
    check("cashier_submit_of_a_draft_in_another_name_refused", lambda: refused(lambda: as_user(ca, lambda: frappe.get_doc(OPENING, draft_for(U["cash_a2"])).submit()),
                                                                                "PERMISSION"))
    for dn in DRAFTS:
        frappe.delete_doc(OPENING, dn, ignore_permissions=True, force=True)
    frappe.db.commit()
    check("other_ways_refusals_wrote_no_opening", lambda: (frappe.db.count(OPENING, {"user": ["in", [ca, U["cash_a2"], U["plain"], U["mgr_only"]]], "docstatus": 1}) == 0, ""))

    # a valid opening by the document route (as the older suites make it): opens, logged; then the same one-shift rules
    r_doc = None
    try:
        r_doc = ins(U["cash_a2"], body(U["cash_a2"], PA, [{"mode_of_payment": "Cash", "opening_amount": 700}]))
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info("document route open: " + _err(e))
    dname = (r_doc or {}).get("name")
    check("other_route_valid_opening_opens", lambda: (bool(dname) and frappe.db.get_value(OPENING, dname, ["docstatus", "user", "status"]) == (1, U["cash_a2"], "Open"),
                                                      str(dname)))
    dlog = frappe.get_all("PARIS Audit Log", filters={"event": "shift_opened", "reference_name": dname or "-"}, fields=["name", "user", "details", "branch"])
    check("other_route_valid_opening_logged", lambda: (len(dlog) == 1 and dlog[0].user == U["cash_a2"] and dlog[0].branch == WA
                                                       and '"Cash": 700' in (dlog[0].details or "").replace(".0", ""), str(dlog)[:200]))
    check("other_route_second_shift_same_cashier_refused", lambda: refused(lambda: ins(U["cash_a2"], body(U["cash_a2"], PA)), "SHIFT_ALREADY_OPEN"))
    check("other_route_second_cashier_on_open_profile_refused", lambda: refused(lambda: ins(ca, body(ca, PA)), "SHIFT_OPEN_ELSEWHERE"))
    check("open_shift_second_cashier_on_profile_opened_by_document_route_refused", lambda: refused(lambda: opn(ca, PA, 0), "SHIFT_OPEN_ELSEWHERE"))
    if dname:
        try:
            close(U["cash_a2"], PA, {"Cash": 700})
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info("close document-route shift: " + _err(e))
    check("other_route_shift_closes_on_the_cashier_screen", lambda: (not open_shifts(user=U["cash_a2"]), ""))
    ROWS["opened"] += [x.name for x in dlog]

    # ---------------------------------------------------------------- the opening
    r = opn(U["cash_a"], PA, "1500")
    frappe.db.commit()
    name = r.get("name")
    doc = frappe.get_doc(OPENING, name) if name else None
    check("cashier_opens_his_shift", lambda: (doc is not None and doc.docstatus == 1 and doc.user == U["cash_a"] and doc.pos_profile == PA
                                              and doc.status == "Open", str(r)[:200]))
    check("opening_amounts_recorded", lambda: ({d.mode_of_payment: flt(d.opening_amount) for d in doc.balance_details}
                                               == dict({m: 0.0 for m in modes}, Cash=1500.0), str([(d.mode_of_payment, d.opening_amount) for d in doc.balance_details])))
    check("opening_owner_is_the_cashier", lambda: (doc.owner == U["cash_a"], doc.owner))
    check("answer_carries_no_expected_figure", lambda: (set(r) <= {"name", "period_start_date", "user", "pos_profile", "status", "balance_details"}, str(sorted(r))))
    logs = frappe.get_all("PARIS Audit Log", filters={"event": "shift_opened", "reference_name": name}, fields=["user", "details", "pos_profile", "branch"])
    ROWS["opened"] += frappe.get_all("PARIS Audit Log", filters={"event": "shift_opened", "reference_name": name}, pluck="name")
    check("opening_logged", lambda: (len(logs) == 1 and logs[0].user == U["cash_a"] and logs[0].pos_profile == PA and logs[0].branch == WA
                                     and '"Cash": 1500' in (logs[0].details or "").replace(".0", ""), str(logs)[:200]))
    check("cashier_still_has_no_sales_manager_after_opening", lambda: ("Sales Manager" not in frappe.get_roles(U["cash_a"]), ""))
    check("the_shift_sells_control", lambda: (as_user(U["cash_a"], lambda: P._open_shift(frappe.get_doc("POS Profile", PA)).name) == name, ""))

    # ---------------------------------------------------------------- once open
    check("second_opening_same_profile_refused", lambda: refused(lambda: opn(U["cash_a"], PA, 0), "SHIFT_ALREADY_OPEN"))
    check("second_opening_other_profile_of_his_refused", lambda: refused(lambda: opn(U["cash_a"], PA2, 0), "SHIFT_ALREADY_OPEN"))
    check("second_cashier_on_an_open_profile_refused", lambda: refused(lambda: opn(U["cash_a2"], PA, 0), "SHIFT_OPEN_ELSEWHERE"))
    check("one_open_shift_for_the_cashier", lambda: (len(open_shifts(user=U["cash_a"])) == 1, ""))
    check("cashier_cannot_cancel_his_opening", lambda: refused(lambda: as_user(U["cash_a"], lambda: FC.cancel(OPENING, name))))
    check("cashier_cannot_type_the_state", lambda: refused(lambda: as_user(U["cash_a"], lambda: FC.set_value(OPENING, name, "status", "Closed"))))
    check("cashier_cannot_change_the_opening_amount", lambda: refused(lambda: as_user(U["cash_a"], lambda: FC.set_value(
        "POS Opening Entry Detail", doc.balance_details[0].name, "opening_amount", 99999))))
    check("cashier_cannot_sell_on_another_branch_profile", lambda: refused(lambda: as_user(U["cash_a"], lambda: P.submit_invoice(json.dumps(
        {"client_uuid": secrets.token_hex(16), "pos_profile": PB, "items": [], "payments": []}))), "PERMISSION"))

    # ---------------------------------------------------------------- positive controls: owner, branch manager
    def owner_open():
        d = frappe.get_doc({"doctype": OPENING, "period_start_date": str(now_datetime()), "posting_date": nowdate(), "company": COMPANY, "pos_profile": PB,
                            "user": U["cash_b"], "balance_details": [{"mode_of_payment": m, "opening_amount": 200 if m == "Cash" else 0} for m in modes]})
        d.insert()            # the owner's own permissions (System Manager), no ignore_permissions
        d.submit()
        return d.name
    ob = None
    try:
        ob = as_user(U["owner_t"], owner_open)
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info("owner path: " + _err(e))
    check("owner_opens_directly_unchanged", lambda: (bool(ob) and frappe.db.get_value(OPENING, ob, "docstatus") == 1, str(ob)))
    check("owner_path_has_no_cashier_check_row", lambda: (not frappe.db.exists("PARIS Audit Log", {"event": "shift_opened", "reference_name": ob or "-"}), ""))

    def owner_own():
        d = frappe.get_doc({"doctype": OPENING, "period_start_date": str(now_datetime()), "posting_date": nowdate(), "company": COMPANY, "pos_profile": PO,
                            "user": OWN, "docstatus": 1, "balance_details": [{"mode_of_payment": m, "opening_amount": 500 if m == "Cash" else 0} for m in modes]})
        d.insert()            # review 3 T01: the owner (no PARIS Cashier role) opens a shift in his own name with his own permissions
        return d.name
    oo = None
    if OWN and open_shifts(user=OWN):
        _info(f"NOT TESTED owner_opens_his_own_shift_unchanged: the designated owner {OWN} already has an open shift on this site")
    elif OWN:
        try:
            oo = as_user(OWN, owner_own)
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info("owner own shift: " + _err(e))
        check("owner_opens_his_own_shift_unchanged", lambda: (bool(oo) and frappe.db.get_value(OPENING, oo, ["docstatus", "user"]) == (1, OWN), str(oo)))
        check("owner_own_shift_has_no_cashier_check_row", lambda: (not frappe.db.exists("PARIS Audit Log", {"event": "shift_opened", "reference_name": oo or "-"}), ""))
    else:
        _info("NOT TESTED owner_opens_his_own_shift_unchanged: no designated owner account on this site")
    if ob:
        check("cashier_cannot_read_another_branch_shift", lambda: (not frappe.has_permission(OPENING, "read", doc=frappe.get_doc(OPENING, ob), user=U["cash_a"]), ""))
    other_si = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "is_pos": 1, "pos_profile": ["not in", [PA, PA2, PA3, PD]]}, pluck="name", limit=1)
    if other_si:
        check("cashier_cannot_read_another_branch_sale", lambda: (not frappe.has_permission("Sales Invoice", "read", doc=frappe.get_doc("Sales Invoice", other_si[0]),
                                                                                             user=U["cash_a"]), other_si[0]))
    else:
        _info("NOT TESTED cashier_cannot_read_another_branch_sale: no POS sale of another branch on this site")
    rm = None
    try:
        rm = opn(U["mgr_a"], PA2, 300)
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info("manager open: " + _err(e))
    check("selling_branch_manager_opens_his_own_shift", lambda: (bool(rm) and frappe.db.get_value(OPENING, rm["name"], "user") == U["mgr_a"], str(rm)[:160]))
    summ = None
    try:
        summ = as_user(U["mgr_a"], lambda: P.shift_summary(PA))
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info("shift_summary: " + _err(e))
    check("branch_manager_reads_his_cashiers_expected_amounts", lambda: (bool(summ) and summ["shift"] == name and not summ["blind"]
                                                                         and any(m["mode_of_payment"] == "Cash" and flt(m["expected_amount"]) == 1500 for m in summ["modes"]),
                                                                         str(summ)[:200]))
    check("cashier_preview_stays_blind", lambda: (as_user(U["cash_a"], lambda: P.close_shift(PA, None, 1))["blind"] == 1, ""))

    # ---------------------------------------------------------------- closing unchanged, open again
    c = None
    try:
        c = close(U["cash_a"], PA, {"Cash": 1500})
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info("close: " + _err(e))
    check("closing_path_unchanged", lambda: (bool(c) and c.get("status") == "closed" and not open_shifts(user=U["cash_a"])
                                             and frappe.get_doc(OPENING, name).status == "Closed", str(c)[:200]))
    r2 = None
    try:
        r2 = opn(U["cash_a"], PA, 0)
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info("reopen: " + _err(e))
    check("opens_again_after_closing", lambda: (bool(r2) and r2["name"] != name, str(r2)[:120]))
    for who, prof, cnt in ((U["cash_a"], PA, {"Cash": 0}), (U["mgr_a"], PA2, {"Cash": 300}), (U["cash_b"], PB, {"Cash": 200})):
        try:
            if open_shifts(user=who):
                close(who, prof, cnt)
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"cleanup close {prof}: {_err(e)}")

    if oo:
        try:
            frappe.get_doc(OPENING, oo).cancel()        # the owner's TEST shift (nothing sold on it) is taken back by Administrator
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"cleanup owner shift {oo}: {_err(e)}")

    http_checks(U, PA3, modes)
    frappe.db.commit()


def http_checks(U, PA3, modes):
    try:
        import requests
    except ImportError:
        _info("NOT TESTED over HTTP: requests missing")
        return
    url = None
    for u in ("http://frontend:8080", "http://localhost:8000", "http://backend:8000", "http://localhost:8080"):
        try:
            if "pong" in requests.get(u + "/api/method/ping", timeout=10).text:
                url = u
                break
        except Exception:  # noqa: BLE001
            continue
    if not url:
        _info("NOT TESTED over HTTP: no web server reachable from the console")
        return
    M = url + "/api/method/paris_erp.api.pos.open_shift"
    g = requests.post(M, data={"pos_profile": PA3, "opening_cash": "100"}, timeout=60)
    check("http_guest_refused", lambda: (g.status_code in (401, 403), g.status_code))
    user = U["cash_c"]

    def session():
        s = requests.Session()
        s.post(url + "/api/method/login", data={"usr": user, "pwd": PW[user]}, timeout=60).raise_for_status()
        return s
    s = session()
    gg = s.get(M, params={"pos_profile": PA3, "opening_cash": "100"}, timeout=60)
    check("http_get_refused", lambda: (gg.status_code >= 400, gg.status_code))
    bal = [{"mode_of_payment": m, "opening_amount": 0} for m in modes]
    R = url + "/api/resource/POS Opening Entry"

    def rest_body(u, rows):
        return {"doctype": OPENING, "period_start_date": str(now_datetime())[:19], "posting_date": nowdate(), "company": COMPANY, "pos_profile": PA3,
                "user": u, "docstatus": 1, "balance_details": rows}
    big = [{"mode_of_payment": "Cash", "opening_amount": 10 ** 9}]
    for label, resp, code in (
            ("rest_insert_too_large", s.post(R, json=rest_body(user, big), timeout=60), "OPENING_TOO_LARGE"),
            ("rest_insert_negative", s.post(R, json=rest_body(user, [{"mode_of_payment": "Cash", "opening_amount": -1}]), timeout=60), "BAD_PAYLOAD"),
            ("rest_insert_in_another_users_name", s.post(R, json=rest_body(U["cash_a"], bal), timeout=60), "PERMISSION"),
            ("create_opening_voucher_too_large", s.post(url + "/api/method/erpnext.selling.page.point_of_sale.point_of_sale.create_opening_voucher",
                                                       data={"pos_profile": PA3, "company": COMPANY, "balance_details": json.dumps(big)}, timeout=60), "OPENING_TOO_LARGE")):
        check(f"http_{label}_refused", lambda resp=resp, code=code: (resp.status_code >= 400 and code in resp.text, f"{resp.status_code} {resp.text[:160]}"))
    frappe.db.commit()
    check("http_refusals_wrote_no_opening", lambda: (frappe.db.count(OPENING, {"user": user}) == 0, ""))
    import time
    time.sleep(3)               # refusal rows are written after the response (audit_log.defer, after_request)
    frappe.db.commit()
    refused_rows = frappe.get_all("PARIS Audit Log", filters={"event": "shift_open_refused", "user": user}, pluck="name")
    check("http_refusals_logged", lambda: (len(refused_rows) >= 4, str(len(refused_rows))))
    check("http_refusal_rows_complete_for_the_owner_report", lambda: (bool(refused_rows) and not incomplete(refused_rows), str(incomplete(refused_rows))[:300]))

    sessions = [session() for _ in range(4)]
    out = [None] * 4
    gate = threading.Barrier(4)

    def go(i):
        try:
            gate.wait(timeout=30)
            out[i] = sessions[i].post(M, data={"pos_profile": PA3, "opening_cash": "50"}, timeout=120)
        except Exception as e:  # noqa: BLE001
            out[i] = e
    ts = [threading.Thread(target=go, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    [t.join(180) for t in ts]
    frappe.db.commit()          # a fresh read: the web workers wrote in their own transactions
    ok = [o for o in out if not isinstance(o, Exception) and o is not None and o.status_code == 200]
    bad = [o for o in out if not isinstance(o, Exception) and o is not None and o.status_code != 200]
    codes = sorted({next((c for c in ("SHIFT_ALREADY_OPEN", "SHIFT_OPEN_ELSEWHERE", "SHIFT_BUSY") if c in o.text), str(o.status_code)) for o in bad})
    n = frappe.db.count(OPENING, {"user": user, "docstatus": 1})
    check("http_parallel_openings_give_one_shift", lambda: (len(ok) == 1 and n == 1 and len(open_shifts(user=user)) == 1,
                                                            f"ok={len(ok)} refused={len(bad)} codes={codes} errors={[str(o)[:80] for o in out if isinstance(o, Exception)]} shifts={n}"))
    check("http_parallel_refusals_are_clean", lambda: (len(bad) == 3 and all(c in ("SHIFT_ALREADY_OPEN", "SHIFT_OPEN_ELSEWHERE", "SHIFT_BUSY") for c in codes), str(codes)))
    if ok:
        check("http_answer_is_the_shift", lambda: (ok[0].json()["message"]["user"] == user, ok[0].text[:120]))
    try:
        if open_shifts(user=user):
            close(user, PA3, {"Cash": 50})
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"cleanup close http: {_err(e)}")

    # the cashier's own REST insert (the route of the older suites), four at the same time: the same locks give one shift
    out2 = [None] * 4
    gate2 = threading.Barrier(4)
    b60 = rest_body(user, [{"mode_of_payment": "Cash", "opening_amount": 60}])     # built here: the threads have no Frappe context

    def go2(i):
        try:
            gate2.wait(timeout=30)
            out2[i] = sessions[i].post(R, json=b60, timeout=120)
        except Exception as e:  # noqa: BLE001
            out2[i] = e
    ts = [threading.Thread(target=go2, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    [t.join(180) for t in ts]
    frappe.db.commit()
    ok2 = [o for o in out2 if not isinstance(o, Exception) and o is not None and o.status_code == 200]
    bad2 = [o for o in out2 if not isinstance(o, Exception) and o is not None and o.status_code != 200]
    codes2 = sorted({next((c for c in ("SHIFT_ALREADY_OPEN", "SHIFT_OPEN_ELSEWHERE", "SHIFT_BUSY", "Cashier is currently assigned", "is open") if c in o.text),
                          str(o.status_code)) for o in bad2})
    check("http_parallel_rest_inserts_give_one_shift", lambda: (len(ok2) == 1 and len(open_shifts(user=user)) == 1,
                                                                f"ok={len(ok2)} refused={len(bad2)} codes={codes2} errors={[str(o)[:80] for o in out2 if isinstance(o, Exception)]}"))
    if ok2:
        nm = ok2[0].json()["data"]["name"]
        lg = frappe.get_all("PARIS Audit Log", filters={"event": "shift_opened", "reference_name": nm}, pluck="name")
        check("http_rest_opening_logged_once", lambda: (len(lg) == 1, str(lg)))
        ROWS["opened"] += lg
    try:
        if open_shifts(user=user):
            close(user, PA3, {"Cash": 60})
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"cleanup close http rest: {_err(e)}")
    opened = list(dict.fromkeys(ROWS["opened"] + frappe.get_all("PARIS Audit Log", filters={"event": "shift_opened", "user": user}, pluck="name")))
    check("shift_opened_rows_complete_for_the_owner_report", lambda: (len(opened) >= 3 and not incomplete(opened), f"{len(opened)} {str(incomplete(opened))[:300]}"))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_shift1_runtime", "exec"), {"__name__": "__paris_shift1__"})

print("INFO paris_shift1 end of script", flush=True)
