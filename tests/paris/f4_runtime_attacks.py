"""F4 (D-079, D-075, D-097, D-036) the monthly stocktake per branch on a real site: run in `bench --site frontend console` by paris-features.yml
(fake data only: TEST users with random passwords, TEST warehouses, items and a POS profile; only CHECK / INFO lines are printed; an unexpected
error prints a FAIL line).
Checks: the owner-only small-difference limits (reason, logged, step-up); opening, counting (grid and barcode), voiding, the second count of big
differences, submission, reasons, the D-079 tiers (a manager approves SMALL, LARGE needs the owner or whom he grants), the stock entries posted
(Material Issue / Receipt, never a Stock Reconciliation; ledger never cancelled), stale and moved-during-count; BLIND counting (no system
quantity stored or returned before submission; Version rows, DocShare, direct writes; stock routes, reports and the cashier screen closed to a
named counter, with positive controls); one branch counting / approving another; D-097 Grant / Ask; every difference reaches the owner (desk
alert + WhatsApp queued Pending) whoever approves; the shrinkage report by reason / season / branch, scoped, values for cost readers; D-036.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets

import frappe
import frappe.client  # noqa: F401
import frappe.share  # noqa: F401
from frappe.utils import cint, flt, now_datetime

SYS = "paris_f4"
DT = "PARIS Stocktake"
CDT = "PARIS Stocktake Count"
LDT = "PARIS Stocktake Line"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
FIELDS = ("stocktake_small_max_pieces", "stocktake_small_max_percent", "owner_account")
REASON_N = [0]


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        import traceback
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        where = [f"{f.name}:{f.lineno}" for f in traceback.extract_tb(e.__traceback__)[-4:]]
        msg = f"{' '.join(log)} at {' < '.join(reversed(where))}"
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        _out(name, False, _err(e))
        return False


def refused(fn, code=None):
    try:
        fn()
    except frappe.PermissionError as e:
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        return False, "not a PermissionError: " + _err(e)
    return False, "not refused"


def raises(fn, code=None):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return (code is None or code in str(e)), _err(e)
    return False, "not refused"


def not_code(fn, code):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return code not in str(e), _err(e)
    return True, "went through"


def empty_or_refused(fn):
    try:
        r = fn()
    except frappe.PermissionError as e:
        return True, "refused: " + _err(e)[:80]
    return (not r), f"rows={len(r or [])}"


def as_user(user, fn):
    from paris_erp import branch as B
    from paris_erp import stocktake as S
    frappe.set_user(user)
    B.clear_cache()
    S._clear_counter_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()
        S._clear_counter_cache()


def make_user(key, roles):
    email = f"f4.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F4 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F4 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F4 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F4 stocktake profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, group, barcode=None):
    code = f"TEST-F4-{key}-{TAG}"
    d = {"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1, "valuation_rate": 50}
    if barcode:
        d["barcodes"] = [{"barcode": barcode}]
    frappe.get_doc(d).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": "TEST RETAIL", "price_list_rate": 100}).insert(ignore_permissions=True)
    return code


def receive(wh, lines):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": 50} for i, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()
    return se.name


def actual(item, wh):
    return flt(frappe.db.get_value("Bin", {"item_code": item, "warehouse": wh}, "actual_qty"))


def rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F4 rule for run {TAG} ({action} {decision})"})
        try:
            r.insert(ignore_permissions=True)
        except Exception as e:  # noqa: BLE001
            if not branch or "NOT_HIS_BRANCH" not in str(e):
                raise
            # paris-lab merge (D-072 reason): D-118 (Michael, 15 Dec) refuses a rule for a branch the person does not work in. The refusal is
            # recorded as a check; the row is then written directly, as one made before D-118 would exist, so every check below still proves
            # that such a rule opens nothing (defence in depth, unchanged).
            _out(f"d118_refused_{action}_{branch}".replace(" ", "_"), True, str(e)[:90])
            if not r.name:
                r.name = frappe.generate_hash(length=10)
            r.db_insert()
        return r.name
    return as_user(owner_user, mk)


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))


def save_settings(user, **values):
    def mk():
        REASON_N[0] += 1
        doc = frappe.get_doc("PARIS Settings")
        for k, v in values.items():
            doc.set(k, v)
        doc.limit_change_reason = f"TEST F4 stocktake settings change number {REASON_N[0]} for run {TAG}"
        doc.save()
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        return True
    return as_user(user, mk)


def audit_has(event, name):
    return bool(frappe.db.exists("PARIS Audit Log", {"event": event, "reference_name": name}))


def alerted(owner_user, name, word):
    n = frappe.db.exists("Notification Log", {"for_user": owner_user, "document_type": DT, "document_name": name})
    m = frappe.get_all("PARIS WhatsApp Message", filters={"message": ["like", f"%{name}%"]}, fields=["status", "message"])
    ok = bool(n) and any(r.status == "Pending" and word in (r.message or "") for r in m)
    return ok, f"notification={bool(n)} messages={[(r.status, (r.message or '')[:40]) for r in m]}"


def via_hooks(user, path, method="GET", fd=None):
    from werkzeug.test import EnvironBuilder
    from werkzeug.wrappers import Request
    old = (getattr(frappe.local, "request", None), frappe.local.form_dict, getattr(frappe.local, "request_ip", None))
    frappe.local.request = Request(EnvironBuilder(path=path, method=method).get_environ())
    frappe.local.request_ip = "127.0.0.1"

    def go():
        frappe.local.form_dict = frappe._dict(fd or {})
        return [frappe.get_attr(h)() for h in frappe.get_hooks("before_request")]
    try:
        return as_user(user, go)
    finally:
        frappe.local.request, frappe.local.form_dict, frappe.local.request_ip = old


def deep_keys(obj):
    out = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(str(k))
            out |= deep_keys(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            out |= deep_keys(v)
    return out


SYSTEM_KEYS = {"system_qty", "diff_qty", "actual_qty", "projected_qty", "stock", "valuation_rate", "value", "short_pieces", "over_pieces", "tier"}


def run():
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    raw_had = {f: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,)) for f in FIELDS}
    rules = []
    try:
        _run(rules, raw_had)
    finally:
        frappe.db.rollback()
        for n in rules:
            try:
                drop_rule(OW.owner_account() or "Administrator", n)
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        for f in FIELDS:
            if raw_had[f]:
                frappe.db.set_single_value("PARIS Settings", f, raw_had[f][0][0], update_modified=False)
            else:
                frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        _info("settings restored")


def _run(rules, raw_had):
    from paris_erp import access_control as AC
    from paris_erp import audit_log
    from paris_erp import owner as OW
    from paris_erp import stocktake as S
    from paris_erp import stocktake_logic as L
    from paris_erp.api import pos as P
    T0 = now_datetime()
    # ---------------------------------------------------------------- setup
    check("limits_installed_default_3_pieces_1_percent", lambda: (S.limits() == (3, 1.0) and bool(raw_had[FIELDS[0]]) and bool(raw_had[FIELDS[1]]),
                                                                    f"{S.limits()} {raw_had[FIELDS[0]]} {raw_had[FIELDS[1]]}"))
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F4 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    WA, WB = make_warehouse("WA"), make_warehouse("WB")
    U = {"acc": make_user("acc", ["Accounts Manager"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]),
         "mgr_a2": make_user("mgra2", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]),
         "plain": make_user("plain", []), "owner_t": make_user("ownr", ["System Manager"])}
    PA = make_profile("PA", WA, [U["cashier"], U["mgr_a"], U["mgr_a2"]], cust)
    make_profile("PB", WB, [U["mgr_b"]], cust)
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    BC4 = f"F4{secrets.randbelow(10 ** 10):010d}"
    I1, I2, I3, I4 = make_item("I1", group), make_item("I2", group), make_item("I3", group), make_item("I4", group, BC4)
    receive(WA, [(I1, 10), (I2, 10), (I3, 100), (I4, 5)])
    receive(WB, [(I1, 10)])
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branches A={WA} B={WB} owner={'designated' if OW.owner_account() else 'Administrator'}")
    sr0 = frappe.db.count("Stock Reconciliation")

    # ---------------------------------------------------------------- the owner's small-difference limits
    WHY = f"TEST F4 stocktake small-difference limits for run {TAG}"
    for who in ("mgr_a", "acc", "sysmgr", "cashier"):
        check(f"limits_refused_{who}", lambda who=who: as_user(U[who], lambda: refused(lambda: S.set_limits(4, 2, WHY), "OWNER_ONLY")))
    def other_settings(who):
        # Frappe resets a permlevel-1 field the user may not write to its stored value (validate_higher_perm_levels) instead of refusing:
        # the proof is that the stored value did not change (or the save was refused)
        try:
            save_settings(U[who], stocktake_small_max_pieces=9)
        except Exception as e:  # noqa: BLE001
            return True, "refused: " + _err(e)[:100]
        stored = frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field='stocktake_small_max_pieces'")
        return cint(stored[0][0]) == 3 if stored else False, f"saved, stored value {stored}"
    for who in ("acc", "sysmgr"):
        check(f"limits_settings_doc_refused_{who}", lambda who=who: other_settings(who))
        frappe.db.rollback()
    frappe.db.rollback()
    check("limits_unchanged_after_refusals", lambda: (S.limits() == (3, 1.0), str(S.limits())))
    check("limits_reason_required", lambda: raises(lambda: as_user(OWNER, lambda: S.set_limits(4, 2, "short")), "REASON_REQUIRED"))
    check("limits_out_of_range_refused", lambda: raises(lambda: as_user(OWNER, lambda: S.set_limits(5000, 2, WHY + " range")), "BAD_PAYLOAD"))
    frappe.db.rollback()
    check("limits_owner_sets_positive", lambda: (as_user(OWNER, lambda: S.set_limits(4, 2, WHY + " up")) == {"max_pieces": 4, "max_percent": 2.0}
                                                 and S.limits() == (4, 2.0), str(S.limits())))
    check("limits_change_logged", lambda: (audit_has("stocktake_setting", "PARIS Settings"), ""))
    check("limits_same_reason_twice_refused", lambda: raises(lambda: as_user(OWNER, lambda: S.set_limits(3, 1, WHY + " up")), "REASON_REQUIRED"))
    frappe.db.rollback()
    as_user(OWNER, lambda: S.set_limits(3, 1, WHY + " back"))
    frappe.db.commit()
    check("limits_back_to_default", lambda: (S.limits() == (3, 1.0), str(S.limits())))

    # ---------------------------------------------------------------- opening: who and where
    check("open_refused_cashier", lambda: as_user(U["cashier"], lambda: refused(lambda: S.open_count(WA), "NOT_ALLOWED")))
    check("open_refused_plain_user", lambda: as_user(U["plain"], lambda: refused(lambda: S.open_count(WA), "NOT_ALLOWED")))
    check("open_other_branch_refused", lambda: as_user(U["mgr_b"], lambda: refused(lambda: S.open_count(WA), "NOT_YOUR_BRANCH")))
    check("open_counter_without_count_right_refused", lambda: as_user(U["mgr_a"], lambda: refused(lambda: S.open_count(WA, [U["mgr_a"], U["cashier"]]),
                                                                                                       "STK_NOT_A_COUNTER")))
    check("open_counter_of_other_branch_refused", lambda: as_user(U["mgr_a"], lambda: refused(lambda: S.open_count(WA, [U["mgr_b"]]), "STK_NOT_A_COUNTER")))
    frappe.db.rollback()
    r1 = as_user(U["mgr_a"], lambda: S.open_count(WA, json.dumps([U["mgr_a"]]), note=f"TEST F4 count 1 {TAG}"))
    S1 = r1["name"]
    frappe.db.commit()
    check("open_positive", lambda: (frappe.db.get_value(DT, S1, "status") == "Counting" and frappe.db.get_value(DT, S1, "branch") == WA, str(r1)))
    check("open_second_count_same_branch_refused", lambda: raises(lambda: as_user(U["mgr_a"], lambda: S.open_count(WA)), "STK_OPEN_EXISTS"))
    check("open_logged", lambda: (audit_has("stocktake_opened", S1), ""))

    # ---------------------------------------------------------------- counting
    def add(user, name, qty, item=None, barcode=None):
        return as_user(user, lambda: S.add_count(name, qty, item_code=item, barcode=barcode))
    check("count_refused_cashier", lambda: refused(lambda: add(U["cashier"], S1, 1, I1), "NOT_ALLOWED"))
    check("count_refused_other_branch_manager", lambda: refused(lambda: add(U["mgr_b"], S1, 1, I1)))
    check("count_refused_unnamed_manager_same_branch", lambda: refused(lambda: add(U["mgr_a2"], S1, 1, I1), "STK_NOT_A_COUNTER"))
    check("count_bad_qty_refused", lambda: raises(lambda: add(U["mgr_a"], S1, -2, I1), "BAD_PAYLOAD"))
    check("count_unknown_barcode_refused", lambda: raises(lambda: add(U["mgr_a"], S1, None, barcode="NOPE" + TAG), "STK_UNKNOWN_ITEM"))
    frappe.db.rollback()
    c1 = add(U["mgr_a"], S1, 10, I1)
    add(U["mgr_a"], S1, 9, I2)
    add(U["mgr_a"], S1, 100, I3)
    add(U["mgr_a"], S1, 4, I4)
    scan = add(U["mgr_a"], S1, None, barcode=BC4)
    extra = add(U["mgr_a"], S1, 3, I1)
    frappe.db.commit()
    check("count_answer_has_no_system_quantity", lambda: (not (deep_keys(c1) | deep_keys(scan)) & SYSTEM_KEYS, str(sorted(deep_keys(c1)))))
    check("count_by_barcode_adds_one", lambda: (scan["item_code"] == I4 and scan["qty"] == 1 and scan["counted_total"] == 5, str(scan)))
    check("void_other_counter_entry_refused", lambda: refused(lambda: as_user(U["mgr_a2"], lambda: S.void_count(extra["entry"]))))
    as_user(U["mgr_a"], lambda: S.void_count(extra["entry"]))
    frappe.db.commit()
    grid = as_user(U["mgr_a"], lambda: S.count_items(S1, search=f"TEST-F4-I1-{TAG}"))
    check("void_own_entry_positive", lambda: (grid["items"] and grid["items"][0]["counted"] == 10, str(grid)[:200]))
    check("grid_has_no_stock_level", lambda: (not deep_keys(grid) & SYSTEM_KEYS, str(sorted(deep_keys(grid)))))

    # ---------------------------------------------------------------- BLIND: nothing holds or returns the system quantity before submission
    check("blind_no_line_exists_before_submission", lambda: (frappe.db.count(LDT, {"stocktake": S1}) == 0, ""))
    check("blind_count_entries_hold_no_system_quantity", lambda: (not set(frappe.get_meta(CDT).get_valid_columns()) & SYSTEM_KEYS, ""))
    check("blind_head_result_empty_before_submission", lambda: (not any(frappe.db.get_value(DT, S1, ["counted_pieces", "short_pieces", "over_pieces", "diff_lines"])), ""))
    v1 = as_user(U["mgr_a"], lambda: S.get_stocktake(S1))
    check("blind_get_stocktake_counter", lambda: (not deep_keys(v1) & SYSTEM_KEYS and not v1.get("lines"), str(sorted(deep_keys(v1)))))
    v1o = as_user(OWNER, lambda: S.get_stocktake(S1))
    check("blind_get_stocktake_even_owner_before_submission", lambda: (not deep_keys(v1o) & SYSTEM_KEYS and not v1o.get("lines"), ""))
    check("blind_client_get_head_counter_no_system_qty", lambda: (not set(as_user(U["mgr_a"], lambda: frappe.client.get(DT, S1))) & {"system_qty", "diff_qty"}, ""))
    check("blind_line_list_counter_empty", lambda: empty_or_refused(lambda: as_user(U["mgr_a"], lambda: frappe.get_list(LDT, filters={"stocktake": S1}, pluck="name"))))
    check("blind_bin_list_counter", lambda: empty_or_refused(lambda: as_user(U["mgr_a"], lambda: frappe.get_list("Bin", filters={"warehouse": WA}, fields=["actual_qty"]))))
    check("blind_sle_list_counter", lambda: empty_or_refused(lambda: as_user(U["mgr_a"], lambda: frappe.get_list("Stock Ledger Entry", filters={"warehouse": WA},
                                                                                                               fields=["qty_after_transaction"]))))
    for label, path, fd in (("bin_rest", "/api/resource/Bin", {}), ("sle_rest", "/api/resource/Stock Ledger Entry", {}),
                            ("bin_get_list", "/api/method/frappe.client.get_list", {"doctype": "Bin"}),
                            ("item_dashboard", "/api/method/erpnext.stock.dashboard.item_dashboard.get_data", {"warehouse": WA}),
                            ("stock_balance_util", "/api/method/erpnext.stock.utils.get_stock_balance", {"item_code": I1, "warehouse": WA}),
                            ("bin_details", "/api/method/erpnext.stock.get_item_details.get_bin_details", {"item_code": I1, "warehouse": WA}),
                            ("stock_reco_balance", "/api/method/erpnext.stock.doctype.stock_reconciliation.stock_reconciliation.get_stock_balance_for",
                             {"item_code": I1, "warehouse": WA}),
                            ("report_stock_balance", "/api/method/frappe.desk.query_report.run", {"report_name": "Stock Balance"}),
                            ("report_stock_ledger", "/api/method/frappe.desk.query_report.run", {"report_name": "Stock Ledger"}),
                            ("report_page", "/app/query-report/Stock Balance", {}),
                            ("cmd_form", "/", {"cmd": "erpnext.stock.utils.get_stock_balance"})):
        check(f"blind_route_{label}_refused_counter", lambda path=path, fd=fd: refused(lambda: S.refuse_request(U["mgr_a"], path, fd), "STK_BLIND"))
        check(f"blind_route_{label}_not_refused_non_counter_control", lambda path=path, fd=fd: (S.refuse_request(U["mgr_b"], path, fd) is None, ""))
    check("blind_route_through_every_before_request_hook", lambda: refused(lambda: via_hooks(U["mgr_a"], "/api/method/erpnext.stock.utils.get_stock_balance", "POST",
                                                                                             {"item_code": I1, "warehouse": WA})))
    check("route_guard_registered", lambda: ("paris_erp.stocktake.before_request" in frappe.get_hooks("before_request")
                                             and "paris_erp.stocktake.after_auth" in frappe.get_hooks("auth_hooks"), ""))
    check("blind_route_other_report_control", lambda: (S.refuse_request(U["mgr_a"], "/api/method/frappe.desk.query_report.run", {"report_name": "General Ledger"}) is None, ""))
    rows_a = as_user(U["mgr_a"], lambda: P.scan_barcode(PA, BC4))
    rows_c = as_user(U["cashier"], lambda: P.scan_barcode(PA, BC4))
    check("blind_pos_screen_hides_stock_from_counter", lambda: (rows_a["item"]["stock"] is None, str(rows_a)[:200]))
    check("blind_pos_screen_shows_stock_to_non_counter_control", lambda: (flt(rows_c["item"]["stock"]) == 5, str(rows_c)[:200]))
    # Version rows and shares
    V1 = frappe.get_doc({"doctype": "Version", "ref_doctype": DT, "docname": S1, "data": json.dumps({"changed": [["note", "a", "b"]], "note": f"TEST F4 {TAG}"})}).insert(
        ignore_permissions=True).name
    frappe.db.commit()
    for who in ("mgr_a", "acc", "sysmgr"):
        check(f"version_rows_hidden_from_{who}", lambda who=who: empty_or_refused(lambda: as_user(U[who], lambda: frappe.get_list("Version", filters={"ref_doctype": DT},
                                                                                                                                  pluck="name"))))
        check(f"version_by_name_refused_{who}", lambda who=who: as_user(U[who], lambda: refused(lambda: frappe.client.get("Version", V1))))
        check(f"version_route_refused_{who}", lambda who=who: refused(lambda: S.refuse_request(U[who], f"/api/resource/Version/{V1}", {}), "PERMISSION"))
    check("version_route_customer_control", lambda: (S.refuse_request(U["sysmgr"], "/api/resource/Version", {"filters": json.dumps([["ref_doctype", "=", "Customer"]])}) is None, ""))
    check("version_owner_positive", lambda: (V1 in as_user(OWNER, lambda: frappe.get_list("Version", filters={"ref_doctype": DT}, pluck="name")), ""))
    check("docshare_stocktake_refused", lambda: refused(lambda: frappe.share.add(DT, S1, U["mgr_b"]), "STK_NO_SHARE"))
    check("docshare_count_refused", lambda: refused(lambda: frappe.share.add(CDT, c1["entry"], U["mgr_b"]), "STK_NO_SHARE"))
    check("docshare_everyone_refused", lambda: refused(lambda: frappe.share.add(DT, S1, everyone=1), "STK_NO_SHARE"))
    check("docshare_guard_other_document_control", lambda: (S.guard_share(frappe._dict(share_doctype="Customer", share_name=cust)) is None, ""))
    frappe.db.rollback()
    # direct writes (Administrator included)

    def direct_save():
        d = frappe.get_doc(DT, S1)
        d.status = "Posted"
        d.save(ignore_permissions=True)
    check("direct_save_refused", lambda: refused(direct_save, "STK_LOCKED"))
    check("direct_count_insert_refused", lambda: refused(lambda: frappe.get_doc({"doctype": CDT, "stocktake": S1, "branch": WA, "item_code": I1, "qty": 50,
                                                                                    "counter": U["mgr_a"]}).insert(ignore_permissions=True), "STK_LOCKED"))
    check("direct_line_insert_refused", lambda: refused(lambda: frappe.get_doc({"doctype": LDT, "stocktake": S1, "branch": WA, "item_code": I1}).insert(
        ignore_permissions=True), "STK_LOCKED"))
    check("direct_delete_refused", lambda: raises(lambda: frappe.delete_doc(DT, S1, ignore_permissions=True)))
    check("direct_delete_hook_refuses", lambda: refused(lambda: S.on_trash_doc(frappe.get_doc(DT, S1)), "STK_LOCKED"))
    check("direct_rename_refused", lambda: raises(lambda: frappe.rename_doc(DT, S1, S1 + "X", force=True)))
    frappe.db.rollback()
    check("direct_writes_left_it_counting", lambda: (frappe.db.get_value(DT, S1, "status") == "Counting", ""))
    frappe.db.rollback()

    # ---------------------------------------------------------------- submission (SMALL) and the manager's approval
    check("submit_refused_cashier", lambda: as_user(U["cashier"], lambda: refused(lambda: S.submit(S1), "NOT_ALLOWED")))
    check("submit_refused_other_branch_manager", lambda: as_user(U["mgr_b"], lambda: refused(lambda: S.submit(S1))))
    frappe.db.rollback()
    s1 = as_user(U["mgr_a"], lambda: S.submit(S1))
    frappe.db.commit()
    line = {r.item_code: r for r in frappe.get_all(LDT, filters={"stocktake": S1}, fields=["item_code", "system_qty", "counted_qty", "diff_qty", "reason", "value"])}
    check("submit_small_positive", lambda: (frappe.db.get_value(DT, S1, "status") == "Submitted" and frappe.db.get_value(DT, S1, "tier") == "Small", str(s1.get("status"))))
    check("submit_lines_after_submission", lambda: (flt(line[I2].system_qty) == 10 and flt(line[I2].counted_qty) == 9 and flt(line[I2].diff_qty) == -1
                                                    and flt(line[I1].diff_qty) == 0 and flt(line[I4].counted_qty) == 5, str({k: dict(v) for k, v in line.items()})[:300]))
    check("submit_reviewer_sees_quantities_not_values", lambda: (s1.get("lines") and not any("value" in x or "valuation_rate" in x for x in s1["lines"])
                                                                and not s1.get("values_shown"), str(sorted(deep_keys(s1)))[:200]))
    va = as_user(U["acc"], lambda: S.get_stocktake(S1))
    check("submit_cost_reader_sees_values", lambda: (va.get("values_shown") and any("value" in x for x in va.get("lines") or []), ""))
    check("blind_over_pos_screen_back_after_submission_control", lambda: (as_user(U["mgr_a"], lambda: P.scan_barcode(PA, BC4))["item"]["stock"] == 5, ""))
    check("lines_hidden_from_cashier", lambda: empty_or_refused(lambda: as_user(U["cashier"], lambda: frappe.get_list(LDT, filters={"stocktake": S1}, pluck="name"))))
    check("lines_hidden_from_other_branch_manager", lambda: empty_or_refused(lambda: as_user(U["mgr_b"], lambda: frappe.get_list(LDT, filters={"stocktake": S1},
                                                                                                                                 pluck="name"))))
    check("lines_client_get_other_branch_refused", lambda: as_user(U["mgr_b"], lambda: refused(lambda: frappe.client.get(LDT, frappe.db.get_value(LDT, {"stocktake": S1}, "name")))))
    def manager_values():
        try:
            rows = as_user(U["mgr_a"], lambda: frappe.get_list(LDT, filters={"stocktake": S1}, fields=["name", "value"], limit_page_length=0))
        except frappe.PermissionError as e:
            return True, "refused: " + _err(e)[:80]
        return (bool(rows) and not any(r.get("value") for r in rows)), f"rows={len(rows)}"
    check("lines_value_field_hidden_from_manager", manager_values)
    check("owner_alerted_on_submission_small", lambda: alerted(OWNER, S1, "مُقدَّم"))
    check("approve_without_reason_refused", lambda: raises(lambda: as_user(U["mgr_a"], lambda: S.approve(S1)), "STK_REASON_REQUIRED"))
    check("reason_unknown_value_refused", lambda: raises(lambda: as_user(U["mgr_a"], lambda: S.set_reason(S1, I2, "Lost")), "BAD_PAYLOAD"))
    check("reason_on_line_without_difference_refused", lambda: raises(lambda: as_user(U["mgr_a"], lambda: S.set_reason(S1, I1, "Theft")), "STK_NO_DIFFERENCE"))
    check("reason_other_branch_refused", lambda: as_user(U["mgr_b"], lambda: refused(lambda: S.set_reason(S1, I2, "Theft"))))
    frappe.db.rollback()
    as_user(U["mgr_a"], lambda: S.set_reason(S1, I2, "Theft"))
    frappe.db.commit()
    check("approve_small_refused_cashier", lambda: as_user(U["cashier"], lambda: refused(lambda: S.approve(S1))))
    check("approve_small_refused_other_branch_manager", lambda: as_user(U["mgr_b"], lambda: refused(lambda: S.approve(S1))))
    frappe.db.rollback()
    a1 = as_user(U["mgr_a"], lambda: S.approve(S1, note="TEST F4 small"))
    frappe.db.commit()
    IE1 = frappe.db.get_value(DT, S1, "issue_entry")
    check("approve_small_by_manager_positive", lambda: (frappe.db.get_value(DT, S1, "status") == "Posted" and bool(IE1), str(a1.get("status"))))
    check("posted_as_material_issue", lambda: (frappe.db.get_value("Stock Entry", IE1, ["purpose", "docstatus"]) == ("Material Issue", 1)
                                              and not frappe.db.get_value(DT, S1, "receipt_entry"), str(frappe.db.get_value("Stock Entry", IE1, ["purpose", "docstatus"]))))
    check("stock_after_approval", lambda: (actual(I2, WA) == 9 and actual(I1, WA) == 10, f"I2={actual(I2, WA)}"))
    check("line_valued_by_the_ledger", lambda: (flt(frappe.db.get_value(LDT, {"stocktake": S1, "item_code": I2}, "value")) == -50, str(frappe.db.get_value(LDT, {"stocktake": S1, "item_code": I2}, "value"))))
    check("owner_alerted_even_when_manager_approves", lambda: alerted(OWNER, S1, "اعتمده"))
    check("approval_logged", lambda: (audit_has("stocktake_approved", S1), ""))
    check("approve_twice_refused", lambda: raises(lambda: as_user(U["mgr_a"], lambda: S.approve(S1)), "STK_CLOSED"))

    def cancel_issue():
        se = frappe.get_doc("Stock Entry", IE1)
        se.flags.ignore_permissions = True
        se.cancel()
    check("ledger_issue_cancel_refused_administrator", lambda: refused(cancel_issue, "STK_LEDGER"))
    check("ledger_issue_delete_refused", lambda: raises(lambda: frappe.delete_doc("Stock Entry", IE1, ignore_permissions=True)))
    frappe.db.rollback()
    check("ledger_issue_still_submitted", lambda: (frappe.db.get_value("Stock Entry", IE1, "docstatus") == 1, ""))

    # ---------------------------------------------------------------- second count of big differences, LARGE needs the owner
    S2 = as_user(U["mgr_a"], lambda: S.open_count(WA, [U["mgr_a"]]))["name"]
    add(U["mgr_a"], S2, 4, I1)       # 10 in stock: 6 short, more than 3: second count
    add(U["mgr_a"], S2, 9, I2)
    add(U["mgr_a"], S2, 100, I3)
    add(U["mgr_a"], S2, 7, I4)       # 5 in stock: 2 over (within 3)
    frappe.db.commit()
    s2a = as_user(U["mgr_a"], lambda: S.submit(S2))
    frappe.db.commit()
    check("recount_big_difference", lambda: (s2a.get("status") == "Recount" and [x["item_code"] for x in s2a["recount_items"]] == [I1], str(s2a)[:200]))
    check("recount_answer_has_no_quantity", lambda: (not deep_keys(s2a) & (SYSTEM_KEYS | {"qty", "counted_qty"}), str(sorted(deep_keys(s2a)))))
    check("recount_no_line_yet", lambda: (frappe.db.count(LDT, {"stocktake": S2}) == 0, ""))
    check("recount_other_item_refused", lambda: raises(lambda: add(U["mgr_a"], S2, 1, I2), "STK_NOT_IN_RECOUNT"))
    frappe.db.rollback()
    add(U["mgr_a"], S2, 6, I1)       # second count: 4 short, still more than 3: LARGE
    frappe.db.commit()
    as_user(U["mgr_a"], lambda: S.submit(S2))
    frappe.db.commit()
    check("submit_large", lambda: (frappe.db.get_value(DT, S2, ["status", "tier"]) == ("Submitted", "Large")
                                   and flt(frappe.db.get_value(LDT, {"stocktake": S2, "item_code": I1}, "counted_qty")) == 6
                                   and cint(frappe.db.get_value(LDT, {"stocktake": S2, "item_code": I1}, "count_round")) == 2, ""))
    check("owner_alerted_on_submission_large", lambda: alerted(OWNER, S2, "مُقدَّم"))
    as_user(U["mgr_a"], lambda: S.set_reason(S2, I1, "Unknown"))
    as_user(U["mgr_a"], lambda: S.set_reason(S2, I4, "Error"))
    frappe.db.commit()
    check("approve_large_own_count_refused_manager", lambda: as_user(U["mgr_a"], lambda: refused(lambda: S.approve(S2), "NOT_ALLOWED")))
    check("reject_large_refused_manager", lambda: as_user(U["mgr_a"], lambda: refused(lambda: S.reject(S2, "TEST F4 a reason long enough"), "NOT_ALLOWED")))
    check("approve_large_refused_accountant", lambda: as_user(U["acc"], lambda: refused(lambda: S.approve(S2), "NOT_ALLOWED")))
    frappe.db.rollback()
    rules.append(rule(OWNER, U["mgr_b"], "STK-APPROVE-LARGE", "Grant", WA))
    frappe.db.commit()
    check("grant_never_opens_another_branch", lambda: as_user(U["mgr_b"], lambda: refused(lambda: S.approve(S2))))
    rules.append(rule(OWNER, U["mgr_a"], "STK-APPROVE-LARGE", "Ask", WA))
    frappe.db.commit()
    check("ask_rule_refuses_with_ask_owner", lambda: as_user(U["mgr_a"], lambda: refused(lambda: S.approve(S2), "ASK_OWNER")))
    frappe.db.rollback()
    check("still_submitted_after_refusals", lambda: (frappe.db.get_value(DT, S2, "status") == "Submitted", ""))
    as_user(OWNER, lambda: S.approve(S2, note="TEST F4 owner large"))
    frappe.db.commit()
    check("owner_approves_large_positive", lambda: (frappe.db.get_value(DT, S2, "status") == "Posted" and frappe.db.get_value(DT, S2, "decided_by") == OWNER, ""))
    RE2 = frappe.db.get_value(DT, S2, "receipt_entry")
    check("surplus_posted_as_material_receipt", lambda: (frappe.db.get_value("Stock Entry", RE2, ["purpose", "docstatus"]) == ("Material Receipt", 1)
                                                         and actual(I4, WA) == 7 and actual(I1, WA) == 6, f"I4={actual(I4, WA)} I1={actual(I1, WA)}"))
    check("owner_alerted_on_owner_approval", lambda: alerted(OWNER, S2, "اعتمده"))

    # ---------------------------------------------------------------- D-097 Grant: the owner hands LARGE approval to one manager
    drop_rule(OWNER, rules.pop())
    rules.append(rule(OWNER, U["mgr_a"], "STK-APPROVE-LARGE", "Grant", WA))
    frappe.db.commit()
    S3 = as_user(U["mgr_a"], lambda: S.open_count(WA, [U["mgr_a"]]))["name"]
    for it, q in ((I1, 6), (I2, 9), (I3, 95), (I4, 7)):
        add(U["mgr_a"], S3, q, it)
    as_user(U["mgr_a"], lambda: S.submit(S3))
    add(U["mgr_a"], S3, 95, I3)
    as_user(U["mgr_a"], lambda: S.submit(S3))
    as_user(U["mgr_a"], lambda: S.set_reason(S3, I3, "Damage"))
    frappe.db.commit()
    check("grant_large_tier", lambda: (frappe.db.get_value(DT, S3, "tier") == "Large", ""))
    check("grant_large_approval_positive", lambda: (as_user(U["mgr_a"], lambda: S.approve(S3)).get("status") == "Posted", ""))
    frappe.db.commit()
    check("owner_alerted_on_granted_approval", lambda: alerted(OWNER, S3, "اعتمده"))

    # ---------------------------------------------------------------- moved during the count, stale stock, rejection
    S4 = as_user(U["mgr_a"], lambda: S.open_count(WA, [U["mgr_a"]]))["name"]
    frappe.db.commit()
    receive(WA, [(I2, 1)])           # a receipt while counting
    frappe.db.commit()
    for it, q in ((I1, 6), (I2, 10), (I3, 94), (I4, 7)):
        add(U["mgr_a"], S4, q, it)
    as_user(U["mgr_a"], lambda: S.submit(S4))
    frappe.db.commit()
    check("moved_during_count_is_large", lambda: (frappe.db.get_value(DT, S4, ["tier", "moved_during_count"]) == ("Large", 1), str(frappe.db.get_value(DT, S4, ["tier", "moved_during_count"]))))
    as_user(U["mgr_a"], lambda: S.set_reason(S4, I3, "Unknown"))
    receive(WA, [(I3, 2)])           # stock moves after submission
    frappe.db.commit()
    check("stale_stock_refused", lambda: raises(lambda: as_user(OWNER, lambda: S.approve(S4)), "STK_STALE"))
    frappe.db.rollback()
    check("reject_needs_reason", lambda: raises(lambda: as_user(OWNER, lambda: S.reject(S4, "no")), "BAD_PAYLOAD"))
    as_user(OWNER, lambda: S.reject(S4, f"TEST F4 count again, stock moved {TAG}"))
    frappe.db.commit()
    check("reject_positive_nothing_posted", lambda: (frappe.db.get_value(DT, S4, "status") == "Rejected" and not frappe.db.get_value(DT, S4, "issue_entry"), ""))
    check("owner_alerted_on_rejection", lambda: alerted(OWNER, S4, "مرفوض"))
    check("never_a_stock_reconciliation", lambda: (frappe.db.count("Stock Reconciliation") == sr0, f"{sr0} -> {frappe.db.count('Stock Reconciliation')}"))
    S5 = as_user(U["mgr_a"], lambda: S.open_count(WA, [U["mgr_a"]]))["name"]
    check("cancel_needs_reason", lambda: raises(lambda: as_user(U["mgr_a"], lambda: S.cancel(S5, "x")), "BAD_PAYLOAD"))
    check("cancel_other_branch_refused", lambda: as_user(U["mgr_b"], lambda: refused(lambda: S.cancel(S5, "TEST F4 a reason long enough"))))
    as_user(U["mgr_a"], lambda: S.cancel(S5, f"TEST F4 cancelled {TAG}"))
    frappe.db.commit()
    check("cancel_positive", lambda: (frappe.db.get_value(DT, S5, "status") == "Cancelled", ""))

    # ---------------------------------------------------------------- the shrinkage report
    month = str(frappe.db.get_value(DT, S1, "posting_date"))[:7]
    rep = as_user(U["acc"], lambda: S.shrinkage_report(month))
    reasons = {b["key"]: b for b in rep["by_reason"]}
    check("report_by_reason", lambda: (reasons.get("Theft", {}).get("short_pieces", 0) >= 1 and reasons.get("Unknown", {}).get("short_pieces", 0) >= 4
                                       and reasons.get("Error", {}).get("over_pieces", 0) >= 2 and reasons.get("Damage", {}).get("short_pieces", 0) >= 5, str(reasons)[:300]))
    check("report_by_season", lambda: (any(b["key"] == (L.NO_SEASON if not rep.get("season_source") else b["key"]) for b in rep["by_season"]), str(rep["by_season"])[:200]))
    check("report_by_branch", lambda: (any(b["key"] == WA for b in rep["by_branch"]), ""))
    check("report_values_for_cost_reader", lambda: (rep["values_shown"] and any("short_value" in b for b in rep["by_reason"]), ""))
    check("report_every_difference_listed_with_approver", lambda: (any(x["stocktake"] == S1 and x["approved_by"] == U["mgr_a"] for x in rep["lines"])
                                                                  and not any(x["stocktake"] == S4 for x in rep["lines"]), ""))
    rep_o = as_user(OWNER, lambda: S.shrinkage_report(month))
    check("report_owner_sees_manager_approved_differences", lambda: ({S1, S2, S3} <= {x["stocktake"] for x in rep_o["lines"]}, ""))
    rep_a = as_user(U["mgr_a"], lambda: S.shrinkage_report(month))
    check("report_manager_his_branch_no_values", lambda: (rep_a["lines"] and all(x["branch"] == WA for x in rep_a["lines"]) and not rep_a["values_shown"]
                                                         and not any("value" in x for x in rep_a["lines"]), ""))
    rep_b = as_user(U["mgr_b"], lambda: S.shrinkage_report(month))
    check("report_other_branch_manager_sees_none_of_a", lambda: (not any(x["branch"] == WA for x in rep_b["lines"]), ""))
    check("report_refused_cashier", lambda: as_user(U["cashier"], lambda: refused(lambda: S.shrinkage_report(month), "NOT_ALLOWED")))
    check("report_bad_month_refused", lambda: raises(lambda: as_user(U["acc"], lambda: S.shrinkage_report("2026-13")), "BAD_PAYLOAD"))
    lst_b = as_user(U["mgr_b"], lambda: S.list_stocktakes())
    check("list_other_branch_hidden", lambda: (not any(x["branch"] == WA for x in lst_b["stocktakes"]), ""))
    check("list_other_branch_by_filter_refused", lambda: as_user(U["mgr_b"], lambda: refused(lambda: S.list_stocktakes(branch=WA))))
    check("list_get_list_other_branch_hidden", lambda: empty_or_refused(lambda: as_user(U["mgr_b"], lambda: frappe.get_list(DT, filters={"branch": WA}, pluck="name"))))

    # ---------------------------------------------------------------- an owner designated: D-036, his step-up
    had_owner = OW.owner_account()
    st0 = AC._stepup_needed
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        OWN = OW.owner_account()
        check("d036_owner_designated_for_this_block", lambda: bool(OWN))
        check("d036_system_manager_refused", lambda: as_user(U["sysmgr"], lambda: refused(lambda: S.list_stocktakes(), "COMPANY_FIGURES")))
        check("d036_administrator_refused", lambda: refused(lambda: S.list_stocktakes(), "COMPANY_FIGURES"))
        check("d036_administrator_report_refused", lambda: refused(lambda: S.shrinkage_report(month), "COMPANY_FIGURES"))
        for label, path, fd in (("rest", f"/api/resource/{LDT}", {}), ("client_get_list", "/api/method/frappe.client.get_list", {"doctype": LDT}),
                                ("reportview", "/api/method/frappe.desk.reportview.get", {"doctype": DT})):
            check(f"d036_administrator_route_{label}_refused", lambda path=path, fd=fd: refused(lambda: S.refuse_request("Administrator", path, fd), "COMPANY_FIGURES"))
            check(f"d036_system_manager_route_{label}_refused", lambda path=path, fd=fd: refused(lambda: S.refuse_request(U["sysmgr"], path, fd), "COMPANY_FIGURES"))
        check("d036_owner_route_positive", lambda: (S.refuse_request(OWN, f"/api/resource/{LDT}", {}) is None, ""))
        check("d036_owner_report_positive", lambda: (bool(as_user(OWN, lambda: S.shrinkage_report(month))["lines"]), ""))
        check("d036_accountant_positive", lambda: (bool(as_user(U["acc"], lambda: S.list_stocktakes())["stocktakes"]), ""))
        check("d036_administrator_cannot_approve_large", lambda: refused(lambda: S.approve(S2)))
        AC._stepup_needed = lambda: True
        check("owner_limits_need_stepup", lambda: as_user(OWN, lambda: refused(lambda: S.set_limits(4, 2, WHY + " stepup"), "STEP_UP")))
        frappe.db.rollback()
    finally:
        AC._stepup_needed = st0
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
    _ = audit_log
    _info(f"stocktakes {S1} {S2} {S3} {S4} {S5}; started {T0}")


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f4_runtime", "exec"), {"__name__": "__paris_f4__"})

print("INFO paris_f4 end of script", flush=True)
