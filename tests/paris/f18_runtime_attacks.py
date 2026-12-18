"""F18 (D-084) smart branch transfer suggestions on a real site: run by paris-features.yml as one module in `bench --site frontend console` (fake data
only, TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: the analysis on real stock / sales / D-075 drafts (slow -> selling branch, never more than free stock minus in-transit, the open D-075
transfer of the same pair, the minimum quantity, the excluded branch, the previous run superseded); scope (cashier, plain user, branch manager,
non-owner System Manager: nothing; the chain-wide stock grant holder: all; a branch manager the owner allowed: his branches only and never the other
branch's figures or the doctype itself); approval (once only, never a changed line, never another branch for a branch-scoped approver, Ask / Block
rules) makes an ordinary D-075 DRAFT and moves nothing, and the D-075 rules still apply (only the sending keeper submits, only the receiving branch
confirms); the line is never edited, deleted, renamed, shared, given a file or inserted by a client (Administrator included); owner-only settings;
the weekly schedule; D-036. Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import flt

SYS = "paris_f18"
DT = "PARIS Transfer Suggestion"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)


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
    email = f"f18.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F18 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F18 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F18 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F18 transfer suggestions profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, group):
    code = f"TEST-F18-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": 50}).insert(ignore_permissions=True)
    return code


def receive(wh, lines):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": 50} for i, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()
    return se.name


def sell(wh, lines, customer):
    si = frappe.get_doc({"doctype": "Sales Invoice", "customer": customer, "company": COMPANY, "update_stock": 1, "set_warehouse": wh,
                         "selling_price_list": "TEST RETAIL", "items": [{"item_code": i, "qty": q, "rate": 100, "warehouse": wh} for i, q in lines]})
    si.insert(ignore_permissions=True)
    si.submit()
    return si.name


def issue(wh, item, qty):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Issue", "purpose": "Material Issue", "company": COMPANY,
                         "from_warehouse": wh, "items": [{"item_code": item, "qty": qty, "s_warehouse": wh}]})
    se.insert(ignore_permissions=True)
    se.submit()
    return se.name


def with_form(fd, fn):
    old = frappe.local.form_dict
    frappe.local.form_dict = frappe._dict(fd)
    try:
        return fn()
    finally:
        frappe.local.form_dict = old


def route_call(cmd, **kw):
    """What a request to /api/method/<cmd> runs (as frappe.handler.execute_cmd): the override hook first, the whitelist check, then frappe.call
    with the form (like the other features' runtime tests)."""
    target = cmd
    for hook in reversed(frappe.get_hooks("override_whitelisted_methods", {}).get(cmd, [])):
        target = hook
        break
    fn = frappe.get_attr(target)
    if fn not in frappe.whitelisted:
        raise frappe.PermissionError(f"not whitelisted: {cmd}")
    frappe.local.response = frappe._dict({"docs": []})
    return with_form(dict(kw, cmd=cmd), lambda: frappe.call(fn, **kw))


def keeper_draft(user, src, tgt, item, qty):
    def mk():
        se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Transfer", "purpose": "Material Transfer", "company": COMPANY,
                             "from_warehouse": src, "to_warehouse": tgt, "items": [{"item_code": item, "qty": qty, "s_warehouse": src, "t_warehouse": tgt}]})
        se.insert()
        return se.name
    return as_user(user, mk)


def actual(item, wh):
    return flt(frappe.db.get_value("Bin", {"item_code": item, "warehouse": wh}, "actual_qty"))


def rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F18 rule for run {TAG} ({action} {decision})"})
        r.insert(ignore_permissions=True)      # the role check aside: the rule's own owner-only check still runs
        return r.name
    return as_user(owner_user, mk)


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))


def lines_of(run_id, item=None):
    f = {"run_id": run_id}
    if item:
        f["item_code"] = item
    return frappe.get_all(DT, filters=f, fields=["name", "item_code", "from_branch", "to_branch", "qty", "status", "src_free", "expected_extra_units",
                                                 "reason", "stock_entry"])


REASON_N = [0]


def save_settings(user, **values):
    def mk():
        REASON_N[0] += 1
        doc = frappe.get_doc("PARIS Settings")
        for k, v in values.items():
            doc.set(k, v)
        doc.limit_change_reason = f"TEST F18 transfer settings change number {REASON_N[0]} for run {TAG}"
        doc.save()
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        return True
    return as_user(user, mk)


TRS_FIELDS = ("trs_enabled", "trs_run_weekday", "trs_weeks", "trs_min_cover_weeks", "trs_target_cover_weeks", "trs_max_cover_weeks", "trs_min_velocity",
              "trs_min_qty", "trs_season_only", "trs_current_season", "trs_excluded_branches")


def run():
    from paris_erp import clock
    from paris_erp import owner as OW
    from paris_erp import stock_transfer
    from paris_erp import transfer_suggest as T
    frappe.set_user("Administrator")
    had = {f: frappe.db.get_single_value("PARIS Settings", f) for f in TRS_FIELDS}
    raw_had = {f: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,)) for f in TRS_FIELDS}
    rules = []
    try:
        _run(T, OW, clock, stock_transfer, rules)
    finally:
        for n in rules:
            try:
                drop_rule(OW.owner_account() or "Administrator", n)
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        for f in TRS_FIELDS:
            if raw_had[f]:
                frappe.db.set_single_value("PARIS Settings", f, raw_had[f][0][0], update_modified=False)
            else:
                frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        _info(f"settings restored ({len(had)} fields)")


def _run(T, OW, clock, stock_transfer, rules):
    # ---------------------------------------------------------------- setup: four branches, people, items, stock, sales, D-075 drafts
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F18 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    W1, W2, W3, W4 = (make_warehouse(k) for k in ("W1", "W2", "W3", "W4"))
    U = {"mgr1": make_user("mgr1", ["PARIS Branch Manager"]), "mgr2": make_user("mgr2", ["PARIS Branch Manager"]),
         "mgr3": make_user("mgr3", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]),
         "keeper1": make_user("kp1", ["PARIS Stock Keeper"]), "keeper2": make_user("kp2", ["PARIS Stock Keeper"]),
         "holder": make_user("hold", ["PARIS Stock Keeper"]), "sysmgr": make_user("sys", ["System Manager"]), "plain": make_user("plain", []),
         "owner_t": make_user("ownr", ["System Manager"]), "acc": make_user("acc", ["Accounts User"])}
    make_profile("P1", W1, [U["cashier"], U["mgr1"]], cust)
    make_profile("P2", W2, [U["mgr2"]], cust)
    make_profile("P3", W3, [U["mgr3"]], cust)
    P4 = make_profile("P4", W4, [], cust)
    WX = make_warehouse("WX")                     # a warehouse that is no branch (no POS Profile)
    OWNER = OW.owner_account() or "Administrator"
    for user, wh in ((U["keeper1"], W1), (U["keeper2"], W2), (U["holder"], W3)):
        as_user(OWNER, lambda user=user, wh=wh: frappe.get_doc({"doctype": "PARIS Stock Keeper", "user": user, "warehouse": wh}).insert(ignore_permissions=True))
    as_user(OWNER, lambda: frappe.get_doc({"doctype": "PARIS Stock Chain Grant", "user": U["holder"], "duration": "No end date",
                                           "reason": f"TEST F18 chain-wide stock for the run {TAG}"}).insert(ignore_permissions=True))
    frappe.db.commit()
    group = (frappe.get_all("Item Group", filters={"is_group": 0, "name": "Products"}, pluck="name")
             or frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1))[0]
    I1, I2, I3, I4, I5 = (make_item(k, group) for k in ("I1", "I2", "I3", "I4", "I5"))
    I6, I7, I8, I9 = (make_item(k, group) for k in ("I6", "I7", "I8", "I9"))      # Fable review: stock changed / two-item draft / open transfer
    INS = f"TEST-F18-NS-{TAG}"                                                     # not a stock item: a draft of it fails inside insert
    frappe.get_doc({"doctype": "Item", "item_code": INS, "item_name": INS, "item_group": group, "stock_uom": "Nos", "is_stock_item": 0}).insert(ignore_permissions=True)
    receive(W1, [(I1, 60), (I2, 60), (I3, 2), (I5, 60), (I6, 20), (I7, 30), (I8, 30), (I9, 30)])
    receive(W2, [(I1, 13), (I2, 13), (I3, 13), (I4, 13), (I5, 13), (I6, 13), (I9, 13)])
    receive(W3, [(I6, 13), (I7, 13), (I8, 13)])
    receive(W4, [(I4, 60)])
    sell(W2, [(I1, 12), (I2, 12), (I3, 12), (I4, 12), (I5, 12), (I6, 12), (I9, 12)], cust)
    sell(W3, [(I6, 12), (I7, 12), (I8, 12)], cust)
    D2 = keeper_draft(U["keeper1"], W1, W2, I2, 4)       # an open D-075 transfer of I2 for the pair W1 -> W2
    D5 = keeper_draft(U["keeper1"], W1, W3, I5, 55)      # I5: 55 of W1's 60 already in a draft leaving W1
    frappe.db.commit()
    # the owner's settings for this run (the documented defaults), no exclusion yet
    for f, v in (("trs_enabled", 1), ("trs_weeks", 4), ("trs_min_cover_weeks", 2), ("trs_target_cover_weeks", 4), ("trs_max_cover_weeks", 8),
                 ("trs_min_velocity", 0.5), ("trs_min_qty", 3), ("trs_season_only", 0), ("trs_current_season", ""), ("trs_excluded_branches", "")):
        frappe.db.set_single_value("PARIS Settings", f, v, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    _info(f"branches {W1} {W2} {W3} {W4}; owner={'designated' if OW.owner_account() else 'Administrator'}; drafts {D2} {D5}")
    check("setup_keeper_draft_is_a_d075_draft", lambda: (frappe.db.get_value("Stock Entry", D2, "docstatus") == 0, D2))
    check("setup_stock_and_sales", lambda: (actual(I1, W1) == 60 and actual(I1, W2) == 1, f"{actual(I1, W1)} {actual(I1, W2)}"))

    # ---------------------------------------------------------------- run 1: the analysis on real data
    def cashier_refused(fn, action, code=None):
        # Fable review (D-072): a cashier's refusal must come from the FIXED guard, not only from the role gate: the refusal AND viewer()["fixed"]
        ok, detail = as_user(U["cashier"], lambda: refused(fn, code))
        fixed = T.viewer(U["cashier"], action)["fixed"]
        return ok and fixed == "NOT_ALLOWED", f"{detail}; fixed={fixed}"
    check("cashier_cannot_run", lambda: cashier_refused(lambda: T.run_now(), "TRS-RUN"))
    check("branch_manager_cannot_run", lambda: as_user(U["mgr1"], lambda: refused(lambda: T.run_now(), "NOT_ALLOWED")))
    r1 = as_user(OWNER, lambda: T.run_now())
    R1 = r1["run_id"]
    _info(f"run 1 {r1}")
    L1a = lines_of(R1, I1)
    check("slow_to_selling_branch_line", lambda: (len(L1a) == 1 and (L1a[0].from_branch, L1a[0].to_branch, L1a[0].qty) == (W1, W2, 11),
                                                   str([(x.from_branch, x.to_branch, x.qty) for x in L1a])))
    check("expected_benefit_in_units", lambda: (L1a and abs(flt(L1a[0].expected_extra_units) - 11) < 0.01 and bool(L1a[0].reason), str(L1a[0].expected_extra_units if L1a else None)))
    check("open_d075_transfer_same_pair_not_suggested", lambda: (lines_of(R1, I2) == [], str(lines_of(R1, I2))))
    check("below_minimum_quantity_not_suggested", lambda: (lines_of(R1, I3) == [], str(lines_of(R1, I3))))
    L5a = lines_of(R1, I5)
    check("never_more_than_free_minus_in_transit", lambda: (len(L5a) == 1 and L5a[0].qty == 5 and L5a[0].to_branch == W2, str([(x.from_branch, x.qty) for x in L5a])))
    check("excluded_branch_positive_control_line_exists", lambda: (len(lines_of(R1, I4)) == 1 and lines_of(R1, I4)[0].from_branch == W4, str(lines_of(R1, I4))))
    def no_same():
        rows = frappe.get_all(DT, filters={"run_id": R1}, fields=["from_branch", "to_branch"], limit=0)
        return bool(rows) and all(x.from_branch != x.to_branch for x in rows), f"{len(rows)} lines"
    check("no_line_to_or_from_the_same_branch", no_same)
    check("nothing_moved_by_the_run", lambda: (actual(I1, W1) == 60 and actual(I1, W2) == 1, f"{actual(I1, W1)} {actual(I1, W2)}"))
    check("run_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "transfer_suggestion_run", "reference_name": R1}, limit=1)))

    # ---------------------------------------------------------------- Fable BLOCKER 1: a branch excluded / no longer a branch AFTER the run
    def set_raw(field, value):
        frappe.db.set_single_value("PARIS Settings", field, value, update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    L4 = (lines_of(R1, I4) or [frappe._dict(name=None)])[0].name
    set_raw("trs_excluded_branches", W4)
    check("excluded_after_the_run_refused_at_approval", lambda: raises(lambda: as_user(OWNER, lambda: T.approve([L4])), "TRS_EXCLUDED"))
    set_raw("trs_excluded_branches", "")
    frappe.db.set_value("POS Profile", P4, "disabled", 1, update_modified=False)
    check("no_longer_a_branch_refused_at_approval", lambda: raises(lambda: as_user(OWNER, lambda: T.approve([L4])), "TRS_EXCLUDED"))
    frappe.db.set_value("POS Profile", P4, "disabled", 0, update_modified=False)
    check("excluded_line_still_open_after_the_refusals", lambda: (frappe.db.get_value(DT, L4, "status") == "Open", frappe.db.get_value(DT, L4, "status")))
    check("branch_back_positive_control_line_approved", lambda: as_user(OWNER, lambda: T.approve([L4])["approved"] == [L4]))
    frappe.db.commit()

    # ---------------------------------------------------------------- the owner's settings: exclusion, and only the owner
    check("system_manager_cannot_change_settings", lambda: refused(lambda: save_settings(U["sysmgr"], trs_weeks=9)))
    def sysmgr_direct():
        doc = frappe.get_doc("PARIS Settings")
        doc.trs_weeks = 9
        return as_user(U["sysmgr"], lambda: refused(lambda: T.validate_settings(doc), "OWNER_ONLY"))
    check("system_manager_refused_by_the_trs_guard_itself", sysmgr_direct)
    check("bad_weeks_refused", lambda: raises(lambda: save_settings(OWNER, trs_weeks=0), "BAD_PAYLOAD"))
    check("min_above_target_refused", lambda: raises(lambda: save_settings(OWNER, trs_min_cover_weeks=5), "BAD_PAYLOAD"))
    check("unknown_excluded_branch_refused", lambda: raises(lambda: save_settings(OWNER, trs_excluded_branches=f"NO SUCH WH {TAG}"), "BAD_PAYLOAD"))
    check("owner_excludes_a_branch", lambda: save_settings(OWNER, trs_excluded_branches=W4))
    frappe.db.commit()
    check("settings_change_supersedes_open_lines", lambda: (not frappe.get_all(DT, filters={"run_id": R1, "status": "Open"}, limit=1)
                                                            and frappe.db.get_value(DT, L1a[0].name, "status") == "Superseded"
                                                            and frappe.db.get_value(DT, L4, "status") == "Approved",
                                                            str(frappe.get_all(DT, filters={"run_id": R1}, pluck="status"))))
    check("settings_change_logged_with_reason", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "limit_change", "details": ["like", "%trs_excluded_branches%"],
                                                                                                         "reason": ["like", f"%{TAG}%"]}, limit=1)))
    # ---------------------------------------------------------------- run 2
    R2 = as_user(OWNER, lambda: T.run_now())["run_id"]
    L1 = lines_of(R2, I1)[0].name
    L5 = lines_of(R2, I5)[0].name
    OLD1 = L1a[0].name
    check("excluded_branch_never_used", lambda: (lines_of(R2, I4) == [], str(lines_of(R2, I4))))
    check("previous_run_superseded", lambda: (frappe.db.get_value(DT, OLD1, "status") == "Superseded", frappe.db.get_value(DT, OLD1, "status")))
    check("superseded_line_cannot_be_approved", lambda: raises(lambda: as_user(OWNER, lambda: T.approve([OLD1])), "TRS_NOT_OPEN"))
    def superseded_reset():
        # Fable SHOULD-FIX 8: the seal covers the status: a superseded line set back to Open by SQL is refused
        frappe.db.sql("update `tabPARIS Transfer Suggestion` set status = 'Open' where name = %s", (OLD1,))
        try:
            return raises(lambda: as_user(OWNER, lambda: T.approve([OLD1])), "TRS_TAMPERED")
        finally:
            frappe.db.sql("update `tabPARIS Transfer Suggestion` set status = 'Superseded' where name = %s", (OLD1,))
    check("superseded_line_reset_to_open_by_sql_refused", superseded_reset)

    # ---------------------------------------------------------------- Fable SHOULD-FIX 5: "this season only" never runs open
    if frappe.get_meta("Item").has_field("paris_season"):
        _info("Item.paris_season exists on this site: the no-season-field checks do not apply")
    else:
        set_raw("trs_season_only", 1)
        set_raw("trs_current_season", f"SS{TAG}")
        check("season_only_without_a_season_field_refuses_the_run", lambda: raises(lambda: as_user(OWNER, lambda: T.run_now()), "TRS_SETUP"))
        set_raw("trs_season_only", 0)
        set_raw("trs_current_season", "")
        check("season_only_without_a_season_field_refused_in_settings", lambda: raises(lambda: save_settings(
            OWNER, trs_season_only=1, trs_current_season=f"SS{TAG}"), "TRS_SETUP"))
        set_raw("trs_season_only", 0)
        set_raw("trs_current_season", "")
        check("season_off_positive_control_lines_still_open", lambda: (frappe.db.get_value(DT, lines_of(R2, I1)[0].name, "status") == "Open", ""))
        frappe.db.commit()

    # ---------------------------------------------------------------- who sees what
    check("cashier_refused_list", lambda: cashier_refused(lambda: T.list_suggestions(limit=2000), "TRS-VIEW"))
    # HTTP-shaped: what /api/method/<cmd> runs (whitelist, override hook, form)
    LS = "paris_erp.transfer_suggest.list_suggestions"
    check("route_owner_lists", lambda: as_user(OWNER, lambda: any(r["name"] == L1 for r in route_call(LS, limit=2000)["rows"])))
    check("route_cashier_refused", lambda: cashier_refused(lambda: route_call(LS, limit=2000), "TRS-VIEW"))
    check("route_branch_manager_refused", lambda: as_user(U["mgr1"], lambda: refused(lambda: route_call(LS, limit=2000), "NOT_ALLOWED")))
    check("route_make_draft_not_reachable", lambda: as_user(OWNER, lambda: refused(lambda: route_call(
        "paris_erp.stock_transfer.make_draft_transfer", source=W1, target=W2, lines=[{"item_code": I1, "qty": 1}]))))
    check("route_approve_refused_for_a_plain_user", lambda: as_user(U["plain"], lambda: refused(lambda: route_call(
        "paris_erp.transfer_suggest.approve", names=L1))))
    check("cashier_refused_read", lambda: as_user(U["cashier"], lambda: refused(lambda: frappe.client.get(DT, L1))))
    check("plain_user_refused_list", lambda: as_user(U["plain"], lambda: refused(lambda: T.list_suggestions(limit=2000))))
    check("branch_manager_default_blocked", lambda: as_user(U["mgr1"], lambda: refused(lambda: T.list_suggestions(limit=2000), "NOT_ALLOWED")))
    check("branch_manager_refused_read", lambda: as_user(U["mgr1"], lambda: refused(lambda: frappe.client.get(DT, L1))))
    check("branch_manager_list_has_none", lambda: as_user(U["mgr1"], lambda: (not frappe.get_list(DT, filters={"name": L1}), "")))
    check("system_manager_default_blocked", lambda: as_user(U["sysmgr"], lambda: refused(lambda: T.list_suggestions(limit=2000), "NOT_ALLOWED")))
    check("system_manager_refused_read", lambda: as_user(U["sysmgr"], lambda: refused(lambda: frappe.client.get(DT, L1))))
    check("system_manager_list_has_none", lambda: as_user(U["sysmgr"], lambda: (not frappe.get_list(DT, filters={"name": L1}), "")))
    def holder_sees():
        rows = as_user(U["holder"], lambda: T.list_suggestions(limit=2000))["rows"]
        mine = [r for r in rows if r["name"] == L1]
        return bool(mine) and mine[0].get("src_free") == 60 and "seal" not in mine[0], str(mine[:1])
    check("chain_grant_holder_sees_every_line", holder_sees)
    check("chain_grant_holder_reads_the_doctype", lambda: as_user(U["holder"], lambda: frappe.client.get(DT, L1)["name"] == L1))
    check("owner_sees_every_line", lambda: as_user(OWNER, lambda: any(r["name"] == L1 for r in T.list_suggestions(limit=2000)["rows"])))
    def no_money():
        rows = as_user(OWNER, lambda: T.list_suggestions(limit=2000))["rows"]
        bad = sorted({k for r in rows for k in r if any(w in k for w in ("rate", "cost", "amount", "price", "margin", "valuation"))})
        return not bad, str(bad)
    check("no_cost_or_margin_in_the_list", no_money)
    rules.append(rule(OWNER, U["mgr2"], "TRS-VIEW", "Grant"))
    rules.append(rule(OWNER, U["mgr3"], "TRS-VIEW", "Grant"))
    def mgr2_scope():
        rows = as_user(U["mgr2"], lambda: T.list_suggestions(limit=2000))["rows"]
        names = {r["name"] for r in rows}
        foreign = [r["name"] for r in rows if W2 not in (r["from_branch"], r["to_branch"])]
        hidden = all("src_free" not in r and "src_velocity" not in r and "reason" not in r for r in rows if r["from_branch"] != W2)
        return L1 in names and not foreign and hidden, f"{len(rows)} rows, foreign={foreign[:3]}, hidden={hidden}"
    check("allowed_manager_sees_only_his_branch_without_the_other_branch_figures", mgr2_scope)
    SRC_SIDE = ("src_free", "src_velocity", "src_cover_before", "src_cover_after", "reason_code")
    TGT_SIDE = ("tgt_free", "tgt_velocity", "tgt_cover_before", "tgt_cover_after", "expected_extra_units")
    NEVER_ONE_SIDED = ("reason", "run_by", "decided_by", "decision_note", "seal")
    def one_sided(user, wh):
        # Fable SHOULD-FIX 7: what describes the OTHER branch (and who ran / decided / why) never reaches a one-sided viewer
        rows = as_user(user, lambda: T.list_suggestions(status="All", limit=2000)["rows"])
        bad = []
        for r in rows:
            if r["from_branch"] == wh and r["to_branch"] == wh:
                continue
            forbidden = NEVER_ONE_SIDED + (SRC_SIDE if r["from_branch"] != wh else ()) + (TGT_SIDE if r["to_branch"] != wh else ())
            bad += [(r["name"], k) for k in forbidden if k in r]
        own = all(("expected_extra_units" in r) if r["to_branch"] == wh else ("src_free" in r) for r in rows)
        return bool(rows) and not bad and own, f"{len(rows)} rows, bad={bad[:4]}, own_side_kept={own}"
    check("receiving_side_viewer_gets_nothing_of_the_sending_branch", lambda: one_sided(U["mgr2"], W2))
    rules.append(rule(OWNER, U["mgr1"], "TRS-VIEW", "Grant"))
    check("sending_side_viewer_gets_nothing_of_the_receiving_branch", lambda: one_sided(U["mgr1"], W1))
    check("allowed_manager_still_refused_the_doctype", lambda: as_user(U["mgr2"], lambda: refused(lambda: frappe.client.get(DT, L1))))
    check("allowed_manager_of_another_branch_sees_none_of_it", lambda: as_user(U["mgr3"], lambda: (
        not [r for r in T.list_suggestions(limit=2000)["rows"] if r["name"] in (L1, L5)], "")))
    check("allowed_manager_cannot_run_the_chain_analysis", lambda: as_user(U["mgr2"], lambda: refused(lambda: T.run_now(), "NOT_ALLOWED")))
    rb = rule(OWNER, U["holder"], "TRS-VIEW", "Block")
    rules.append(rb)
    check("owner_blocks_a_holder", lambda: as_user(U["holder"], lambda: refused(lambda: T.list_suggestions(limit=2000), "NOT_ALLOWED")))
    check("blocked_holder_refused_the_doctype", lambda: as_user(U["holder"], lambda: refused(lambda: frappe.client.get(DT, L1))))
    drop_rule(OWNER, rb)
    rules.remove(rb)
    check("unblocked_holder_sees_again", lambda: as_user(U["holder"], lambda: any(r["name"] == L1 for r in T.list_suggestions(limit=2000)["rows"])))
    check("nobody_sets_a_rule_but_the_owner", lambda: refused(lambda: rule(U["sysmgr"], U["mgr1"], "TRS-VIEW", "Grant"), "OWNER_ONLY"))
    # Fable review: the cashier is out by the FIXED guard: even the owner's Grant on every action opens nothing
    for a in ("TRS-VIEW", "TRS-APPROVE", "TRS-RUN"):
        rules.append(rule(OWNER, U["cashier"], a, "Grant"))
    check("cashier_with_owner_grant_still_fixed_out", lambda: (all(T.viewer(U["cashier"], a)["fixed"] == "NOT_ALLOWED"
                                                                   for a in ("TRS-VIEW", "TRS-APPROVE", "TRS-RUN")), ""))
    check("cashier_with_owner_grant_refused_by_the_fixed_guard_itself", lambda: as_user(U["cashier"], lambda: refused(
        lambda: T._require("TRS-VIEW", "test"), "NOT_ALLOWED")))
    check("cashier_with_owner_grant_refused_list", lambda: cashier_refused(lambda: T.list_suggestions(limit=2000), "TRS-VIEW"))
    check("fixed_guard_positive_control_granted_manager_passes", lambda: as_user(U["mgr2"], lambda: (bool(T._require("TRS-VIEW", "test")["branches"]), "")))
    # Fable SHOULD-FIX 6 (D-097): an accountant the owner grants TRS-VIEW sees the list (no doctype role needed); without the grant, refused
    check("accountant_default_blocked", lambda: as_user(U["acc"], lambda: refused(lambda: T.list_suggestions(limit=2000), "NOT_ALLOWED")))
    rules.append(rule(OWNER, U["acc"], "TRS-VIEW", "Grant"))
    def acc_sees():
        rows = as_user(U["acc"], lambda: T.list_suggestions(limit=2000))["rows"]
        mine = [r for r in rows if r["name"] == L1]
        return bool(mine) and mine[0].get("src_free") == 60, f"{len(rows)} rows"
    check("accountant_granted_trs_view_sees_the_list", acc_sees)
    check("accountant_granted_list_over_the_route", lambda: as_user(U["acc"], lambda: any(r["name"] == L1 for r in route_call(LS, limit=2000)["rows"])))
    check("accountant_granted_view_still_cannot_approve", lambda: as_user(U["acc"], lambda: refused(lambda: T.approve([L1]), "NOT_ALLOWED")))
    check("accountant_granted_view_still_cannot_run", lambda: as_user(U["acc"], lambda: refused(lambda: T.run_now(), "NOT_ALLOWED")))

    # ---------------------------------------------------------------- approval
    check("cashier_cannot_approve", lambda: cashier_refused(lambda: T.approve([L1]), "TRS-APPROVE"))
    check("branch_manager_cannot_approve", lambda: as_user(U["mgr1"], lambda: refused(lambda: T.approve([L1]), "NOT_ALLOWED")))
    rules.append(rule(OWNER, U["mgr2"], "TRS-APPROVE", "Grant"))
    check("allowed_manager_cannot_approve_a_line_leaving_another_branch", lambda: as_user(U["mgr2"], lambda: refused(lambda: T.approve([L1]), "NOT_ALLOWED")))
    ra = rule(OWNER, U["holder"], "TRS-APPROVE", "Ask")
    rules.append(ra)
    check("ask_rule_sends_the_approval_to_the_owner", lambda: as_user(U["holder"], lambda: refused(lambda: T.approve([L1]), "ASK_OWNER")))
    drop_rule(OWNER, ra)
    rules.remove(ra)
    check("nothing_approved_by_the_refusals", lambda: (frappe.db.get_value(DT, L1, "status") == "Open", frappe.db.get_value(DT, L1, "status")))
    S0 = frappe.db.get_value(DT, L1, "seal")            # the seal of the Open line (a SQL reset below puts it back)
    res = as_user(U["holder"], lambda: T.approve([L1], note=f"TEST F18 approve {TAG}"))
    frappe.db.commit()
    SE1 = frappe.db.get_value(DT, L1, "stock_entry")
    def draft_ok():
        se = frappe.get_doc("Stock Entry", SE1)
        rows = [(r.item_code, r.s_warehouse, r.t_warehouse, flt(r.qty)) for r in se.items]
        return (se.docstatus == 0 and se.purpose == "Material Transfer" and rows == [(I1, W1, W2, 11.0)]
                and frappe.db.get_value(DT, L1, "status") == "Approved"), f"{SE1} {se.docstatus} {rows}"
    check("holder_approval_makes_a_d075_draft", draft_ok)
    check("approval_moves_nothing", lambda: (actual(I1, W1) == 60 and actual(I1, W2) == 1, f"{actual(I1, W1)} {actual(I1, W2)}"))
    check("approval_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "transfer_suggestion_approved", "reference_name": L1}, limit=1)))
    check("approval_returns_the_draft", lambda: (res["transfers"][0]["stock_entry"] == SE1, str(res)[:200]))
    check("approved_twice_refused", lambda: raises(lambda: as_user(OWNER, lambda: T.approve([L1])), "TRS_NOT_OPEN"))
    check("edit_after_approval_refused_owner", lambda: as_user(OWNER, lambda: refused(lambda: frappe.client.set_value(DT, L1, "qty", 50))))
    check("edit_after_approval_refused_administrator", lambda: refused(lambda: frappe.client.set_value(DT, L1, "status", "Open"), "TRS_LOCKED"))
    check("status_unchanged_after_the_refused_edits", lambda: (frappe.db.get_value(DT, L1, "status") == "Approved" and frappe.db.get_value(DT, L1, "qty") == 11, ""))
    def reset_to_open():
        # Fable SHOULD-FIX 8: an approved line reset to Open by SQL is refused (the seal covers status / draft / decider); with the OLD Open seal
        # put back too, the approval already recorded in the PARIS Audit Log still refuses it
        keep = frappe.db.get_value(DT, L1, ["status", "stock_entry", "decided_by", "decided_on", "seal"], as_dict=True)
        out = []
        try:
            frappe.db.sql("update `tabPARIS Transfer Suggestion` set status = 'Open', stock_entry = NULL, decided_by = NULL, decided_on = NULL where name = %s", (L1,))
            out.append(raises(lambda: as_user(OWNER, lambda: T.approve([L1])), "TRS_TAMPERED"))
            frappe.db.sql("update `tabPARIS Transfer Suggestion` set seal = %s where name = %s", (S0, L1))
            out.append(raises(lambda: as_user(OWNER, lambda: T.approve([L1])), "TRS_NOT_OPEN"))
        finally:
            frappe.db.sql("update `tabPARIS Transfer Suggestion` set status = %s, stock_entry = %s, decided_by = %s, decided_on = %s, seal = %s where name = %s",
                          (keep.status, keep.stock_entry, keep.decided_by, keep.decided_on, keep.seal, L1))
        return all(o[0] for o in out), " | ".join(o[1] for o in out)
    check("approved_line_reset_to_open_by_sql_refused", reset_to_open)
    check("version_rows_none_after_approve", lambda: (not frappe.get_all("Version", filters={"ref_doctype": DT}, limit=1), ""))
    check("delete_refused", lambda: refused(lambda: frappe.delete_doc(DT, L1), "TRS_LOCKED"))
    check("rename_refused", lambda: raises(lambda: frappe.rename_doc(DT, L1, f"F18-{TAG}"), "TRS_LOCKED"))
    check("client_insert_refused", lambda: as_user(OWNER, lambda: refused(lambda: frappe.client.insert(
        {"doctype": DT, "item_code": I3, "from_branch": W1, "to_branch": W2, "qty": 2, "status": "Open"}))))
    check("administrator_insert_refused", lambda: refused(lambda: frappe.get_doc({"doctype": DT, "item_code": I3, "from_branch": W1, "to_branch": W2,
                                                                                 "qty": 2, "status": "Open"}).insert(ignore_permissions=True), "TRS_LOCKED"))
    def share():
        r = as_user(OWNER, lambda: refused(lambda: frappe.get_doc({"doctype": "DocShare", "share_doctype": DT, "share_name": L5, "user": U["mgr1"],
                                                                     "read": 1}).insert(ignore_permissions=True)))
        frappe.db.rollback()
        return r[0] and not frappe.get_all("DocShare", filters={"share_doctype": DT, "share_name": L5}), r[1]
    check("share_refused", share)
    def attach():
        r = as_user(OWNER, lambda: refused(lambda: frappe.get_doc({"doctype": "File", "file_name": f"f18-{TAG}.txt", "attached_to_doctype": DT,
                                                                     "attached_to_name": L5, "content": "x", "is_private": 1}).insert(ignore_permissions=True)))
        frappe.db.rollback()
        return r[0] and not frappe.get_all("File", filters={"attached_to_doctype": DT}), r[1]
    check("file_refused", attach)
    check("no_version_rows", lambda: (not frappe.get_all("Version", filters={"ref_doctype": DT}, limit=1), ""))
    # a line changed in the database after the analysis is refused (the seal); the same line restored is approved (positive control)
    frappe.db.sql("update `tabPARIS Transfer Suggestion` set qty = 50 where name = %s", (L5,))
    check("changed_line_refused", lambda: as_user(OWNER, lambda: refused(lambda: T.approve([L5]), "TRS_TAMPERED")))
    frappe.db.sql("update `tabPARIS Transfer Suggestion` set qty = 5 where name = %s", (L5,))
    check("restored_line_approved_by_the_owner", lambda: as_user(OWNER, lambda: T.approve([L5])["approved"] == [L5]))
    frappe.db.commit()
    SE5 = frappe.db.get_value(DT, L5, "stock_entry")
    check("second_draft_of_the_pair", lambda: (bool(SE5) and SE5 != SE1, f"{SE1} {SE5}"))

    # ---------------------------------------------------------------- the D-075 rules still apply to the draft
    def submit_as(user, name):
        def go():
            se = frappe.get_doc("Stock Entry", name)
            se.submit()
        return as_user(user, go)
    check("holder_cannot_submit_another_branch_transfer", lambda: refused(lambda: submit_as(U["holder"], SE1)))
    check("receiving_keeper_cannot_submit", lambda: refused(lambda: submit_as(U["keeper2"], SE1)))
    frappe.db.rollback()
    def keeper_submits():
        submit_as(U["keeper1"], SE1)
        frappe.db.commit()
        return (frappe.db.get_value("Stock Entry", SE1, "docstatus") == 1 and frappe.db.get_value("Stock Entry", SE1, "paris_receipt_status") == "Pending",
                str(frappe.db.get_value("Stock Entry", SE1, ["docstatus", "paris_receipt_status"])))
    check("sending_keeper_submits_and_receipt_is_pending", keeper_submits)
    check("stock_moved_only_on_the_keeper_submit", lambda: (actual(I1, W1) == 49 and actual(I1, W2) == 12, f"{actual(I1, W1)} {actual(I1, W2)}"))
    check("sender_cannot_confirm_receipt", lambda: as_user(U["keeper1"], lambda: refused(lambda: stock_transfer.confirm_receipt(SE1), "RECEIPT_REFUSED")))
    def receiver_confirms():
        r = as_user(U["keeper2"], lambda: stock_transfer.confirm_receipt(SE1))
        frappe.db.commit()
        return r["status"] == "Received", str(r)
    check("receiving_branch_confirms", receiver_confirms)
    check("make_draft_refuses_same_branch", lambda: raises(lambda: stock_transfer.make_draft_transfer(W1, W1, [{"item_code": I1, "qty": 1}]), "TRANSFER_REFUSED"))
    check("make_draft_is_not_whitelisted", lambda: (stock_transfer.make_draft_transfer not in frappe.whitelisted, ""))

    # ---------------------------------------------------------------- Fable SHOULD-FIX 4: make_draft_transfer itself requires two branches of one company
    check("make_draft_refuses_a_non_branch_target", lambda: raises(lambda: stock_transfer.make_draft_transfer(W1, WX, [{"item_code": I1, "qty": 1}]), "TRANSFER_REFUSED"))
    check("make_draft_refuses_a_non_branch_source", lambda: raises(lambda: stock_transfer.make_draft_transfer(WX, W2, [{"item_code": I1, "qty": 1}]), "TRANSFER_REFUSED"))
    check("no_draft_left_by_the_refusals", lambda: (not frappe.get_all("Stock Entry Detail", filters={"t_warehouse": WX}, limit=1)
                                                    and not frappe.get_all("Stock Entry Detail", filters={"s_warehouse": WX}, limit=1), ""))
    OTHER = {}
    def other_company_branch():
        co = frappe.get_all("Company", filters={"name": ["!=", COMPANY]}, pluck="name", limit=1)
        if not co:
            c = frappe.get_doc({"doctype": "Company", "company_name": f"TEST F18 OTHER {TAG}", "abbr": f"T8{TAG[:3].upper()}",
                                "default_currency": frappe.get_cached_value("Company", COMPANY, "default_currency"),
                                "country": frappe.get_cached_value("Company", COMPANY, "country")})
            c.insert(ignore_permissions=True)
            co = [c.name]
        wo = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F18 WO {TAG}", "company": co[0]}).insert(ignore_permissions=True).name
        p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F18 PO {TAG}", "company": co[0], "warehouse": wo,
                            "currency": frappe.get_cached_value("Company", COMPANY, "default_currency")})
        p.flags.ignore_validate = p.flags.ignore_mandatory = p.flags.ignore_links = True
        p.insert(ignore_permissions=True)
        OTHER.update(wh=wo, profile=p.name)
        return True, f"{co[0]} {wo}"
    if check("setup_a_branch_of_another_company", other_company_branch):
        check("make_draft_refuses_a_branch_of_another_company", lambda: raises(lambda: stock_transfer.make_draft_transfer(
            W1, OTHER["wh"], [{"item_code": I1, "qty": 1}]), "TRANSFER_REFUSED"))
        frappe.db.set_value("POS Profile", OTHER["profile"], "disabled", 1, update_modified=False)
    frappe.db.commit()
    # the sanctioned set is empty after an insert that failed inside ERPNext (a non-stock item)
    check("sanctioned_set_empty_after_a_failed_insert", lambda: (raises(lambda: stock_transfer.make_draft_transfer(W1, W2, [{"item_code": INS, "qty": 1}]))[0]
                                                                 and not stock_transfer._SANCTIONED, str(stock_transfer._SANCTIONED)))
    frappe.db.rollback()

    # ---------------------------------------------------------------- Fable TEST GAPS: the guard after the change, on the F18 draft SE5 (W1 -> W2)
    def try_insert(user):
        return as_user(user, lambda: frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Transfer", "purpose": "Material Transfer",
                                                     "company": COMPANY, "from_warehouse": W1, "to_warehouse": W2,
                                                     "items": [{"item_code": I1, "qty": 1, "s_warehouse": W1, "t_warehouse": W2}]}).insert())
    def try_save(user, name):
        def go():
            se = frappe.get_doc("Stock Entry", name)
            se.remarks = f"edited by a test {TAG}"
            se.save()
        return as_user(user, go)
    def try_delete(user, name):
        return as_user(user, lambda: frappe.delete_doc("Stock Entry", name))
    for who in ("cashier", "mgr1", "holder"):
        check(f"{who}_insert_stock_entry_refused", lambda who=who: refused(lambda: try_insert(U[who])))
        check(f"{who}_save_f18_draft_refused", lambda who=who: refused(lambda: try_save(U[who], SE5)))
        check(f"{who}_delete_f18_draft_refused", lambda who=who: refused(lambda: try_delete(U[who], SE5)))
        frappe.db.rollback()
    check("f18_draft_intact_after_the_refusals", lambda: (frappe.db.get_value("Stock Entry", SE5, "docstatus") == 0
                                                          and "edited by a test" not in (frappe.db.get_value("Stock Entry", SE5, "remarks") or ""), ""))
    check("sanctioned_set_empty_after_the_refused_inserts", lambda: (not stock_transfer._SANCTIONED, ""))
    def keeper_saves():
        try_save(U["keeper1"], SE5)
        frappe.db.commit()
        return "edited by a test" in (frappe.db.get_value("Stock Entry", SE5, "remarks") or ""), ""
    check("sending_keeper_saves_the_f18_draft_positive_control", keeper_saves)
    # Fable SHOULD-FIX 1: the sending keeper deleting the draft; then somebody with the delete right (Administrator here)
    def keeper_delete():
        try:
            try_delete(U["keeper1"], SE5)
        except frappe.PermissionError as e:
            return True, "refused by D-075 rights (the keeper has no delete right on Stock Entry): " + _err(e)
        except Exception as e:  # noqa: BLE001
            return False, "not a permission refusal: " + _err(e)
        return True, "deleted by the keeper"
    check("sending_keeper_delete_of_the_f18_draft", keeper_delete)
    frappe.db.rollback()
    def admin_deletes():
        if frappe.db.exists("Stock Entry", SE5):
            frappe.delete_doc("Stock Entry", SE5)
        frappe.db.commit()
        st = frappe.db.get_value(DT, L5, "status")
        logged = bool(frappe.get_all("PARIS Audit Log", filters={"event": "transfer_suggestion_draft_deleted", "reference_name": L5}, limit=1))
        return (not frappe.db.exists("Stock Entry", SE5)) and st == "Draft Deleted" and logged, f"status={st} logged={logged}"
    check("f18_draft_deleted_and_the_line_marked", admin_deletes)
    check("draft_deleted_line_cannot_be_approved", lambda: raises(lambda: as_user(OWNER, lambda: T.approve([L5])), "TRS_NOT_OPEN"))

    # ---------------------------------------------------------------- Fable TEST GAPS: stock changed, dismiss, two-item draft, open transfer, duplicates
    L6 = sorted(lines_of(R2, I6), key=lambda x: x.to_branch)
    check("setup_two_lines_of_one_item_from_one_source", lambda: ([(x.from_branch, x.to_branch, x.qty) for x in L6] == [(W1, W2, 11), (W1, W3, 9)],
                                                                   str([(x.from_branch, x.to_branch, x.qty) for x in L6])))
    if len(L6) == 2:
        issue(W1, I6, 5)          # free in W1: 15 (the two lines need 20)
        check("two_lines_over_the_free_stock_in_one_call_refused", lambda: raises(lambda: as_user(OWNER, lambda: T.approve([L6[0].name, L6[1].name])),
                                                                                  "TRS_STOCK_CHANGED"))
        check("nothing_approved_by_the_refused_call", lambda: (all(frappe.db.get_value(DT, x.name, "status") == "Open" for x in L6), ""))
        check("first_line_within_the_free_stock_approved", lambda: as_user(OWNER, lambda: T.approve([L6[0].name])["approved"] == [L6[0].name]))
        check("second_line_same_item_and_source_refused_after_the_first", lambda: raises(lambda: as_user(OWNER, lambda: T.approve([L6[1].name])),
                                                                                         "TRS_STOCK_CHANGED"))
        check("branch_manager_cannot_dismiss", lambda: as_user(U["mgr1"], lambda: refused(lambda: T.dismiss([L6[1].name]), "NOT_ALLOWED")))
        check("owner_dismisses_an_open_line", lambda: as_user(OWNER, lambda: (T.dismiss([L6[1].name], note=f"TEST F18 dismiss {TAG}")["dismissed"] == [L6[1].name]
                                                                             and frappe.db.get_value(DT, L6[1].name, "status") == "Dismissed", "")))
        check("dismiss_twice_refused", lambda: raises(lambda: as_user(OWNER, lambda: T.dismiss([L6[1].name])), "TRS_NOT_OPEN"))
        check("dismissed_line_cannot_be_approved", lambda: raises(lambda: as_user(OWNER, lambda: T.approve([L6[1].name])), "TRS_NOT_OPEN"))
        check("dismiss_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "transfer_suggestion_dismissed", "reference_name": L6[1].name}, limit=1)))
        frappe.db.commit()
    L7 = (lines_of(R2, I7) or [frappe._dict(name=None)])[0].name
    L8 = (lines_of(R2, I8) or [frappe._dict(name=None)])[0].name
    def sql_copy():
        # Fable SHOULD-FIX 8: a row copied by SQL under another name keeps the seal of the original: refused (the seal covers the name)
        cols = [c for c in frappe.db.get_table_columns(DT) if c != "name"]
        x = f"f18copy{TAG}"
        cl = ", ".join(f"`{c}`" for c in cols)
        frappe.db.sql(f"insert into `tabPARIS Transfer Suggestion` (`name`, {cl}) select %s, {cl} from `tabPARIS Transfer Suggestion` where name = %s", (x, L8))
        try:
            return raises(lambda: as_user(OWNER, lambda: T.approve([x])), "TRS_TAMPERED")
        finally:
            frappe.db.sql("delete from `tabPARIS Transfer Suggestion` where name = %s", (x,))
    check("sql_copy_under_another_name_refused", sql_copy)
    def two_items():
        r = as_user(OWNER, lambda: T.approve([L7, L8]))
        frappe.db.commit()
        se7, se8 = frappe.db.get_value(DT, L7, "stock_entry"), frappe.db.get_value(DT, L8, "stock_entry")
        rows = sorted((d.item_code, d.s_warehouse, d.t_warehouse, flt(d.qty)) for d in frappe.get_doc("Stock Entry", se7).items)
        want = sorted([(I7, W1, W3, 11.0), (I8, W1, W3, 11.0)])
        return se7 == se8 and rows == want and len(r["transfers"]) == 1 and frappe.db.get_value("Stock Entry", se7, "docstatus") == 0, f"{se7} {se8} {rows}"
    check("two_items_of_one_pair_make_one_draft", two_items)
    L9 = (lines_of(R2, I9) or [frappe._dict(name=None)])[0].name
    DUP = []
    def forge_dup():
        # what two analyses at the same moment could leave: a second, validly sealed, Open line of the same item and pair
        src = frappe.db.get_value(DT, L9, ["run_id", "item_code", "from_branch", "to_branch", "qty", "expected_extra_units", "reason_code", "src_free",
                                           "src_velocity", "tgt_free", "tgt_velocity", "run_on", "run_by"], as_dict=True)
        d = frappe.get_doc(dict(src, doctype=DT, status="Open"))
        d.flags.paris_trs = d.flags.ignore_permissions = d.flags.ignore_links = True
        d.insert()
        T._reseal(d.name)
        DUP.append(d.name)
        return True, d.name
    check("setup_a_duplicate_line", forge_dup)
    check("two_lines_same_item_and_pair_in_one_call_refused", lambda: raises(lambda: as_user(OWNER, lambda: T.approve([L9] + DUP)), "TRS_DUPLICATE"))
    for x in DUP:
        frappe.db.sql("delete from `tabPARIS Transfer Suggestion` where name = %s", (x,))
    frappe.db.commit()
    DK = keeper_draft(U["keeper1"], W1, W2, I9, 1)        # an open D-075 transfer of I9 for the pair, made after the run
    frappe.db.commit()
    check("open_transfer_after_the_run_refused", lambda: raises(lambda: as_user(OWNER, lambda: T.approve([L9])), "TRS_OPEN_TRANSFER"))
    frappe.delete_doc("Stock Entry", DK)
    frappe.db.commit()
    check("open_transfer_gone_line_approved_positive_control", lambda: as_user(OWNER, lambda: T.approve([L9])["approved"] == [L9]))
    frappe.db.commit()
    check("version_rows_none_after_approve_dismiss_and_delete", lambda: (not frappe.get_all("Version", filters={"ref_doctype": DT}, limit=1), ""))
    def run_takes_the_lock():
        # Fable SHOULD-FIX 3: the analysis takes a row lock first (two analyses at once wait for each other)
        seen = []
        orig = frappe.db.sql
        def spy(q, *a, **k):
            seen.append(str(q).lower())
            return orig(q, *a, **k)
        frappe.db.sql = spy
        try:
            as_user(OWNER, lambda: T.run_now())
        finally:
            frappe.db.sql = orig
        frappe.db.commit()
        hit = [q for q in seen if "for update" in q and "tabsingles" in q]
        return bool(hit), (hit[0][:120] if hit else f"{len(seen)} queries, none locks")
    check("run_takes_a_lock_first", run_takes_the_lock)

    # ---------------------------------------------------------------- the weekly schedule
    today = clock.today().weekday()
    frappe.db.set_single_value("PARIS Settings", "trs_run_weekday", (today + 1) % 7, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    check("schedule_not_due_on_another_day", lambda: (T.scheduled() == "not due", ""))
    frappe.db.set_single_value("PARIS Settings", "trs_run_weekday", today, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    def due_runs():
        r = T.scheduled()
        return isinstance(r, dict) and bool(r.get("run_id")), str(r)
    check("schedule_runs_on_the_owner_weekday", due_runs)
    check("approved_lines_stay_approved_after_a_new_run", lambda: (frappe.db.get_value(DT, L1, "status") == "Approved", ""))

    # ---------------------------------------------------------------- D-036: an owner designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_system_manager_refused", lambda: as_user(U["sysmgr"], lambda: refused(lambda: T.list_suggestions(limit=2000), "COMPANY_FIGURES")))
        check("d036_administrator_refused_on_every_route", lambda: refused(lambda: T.refuse_request("Administrator", f"/api/resource/{DT}", {}), "COMPANY_FIGURES"))
        check("d036_administrator_refused_frappe_client", lambda: refused(lambda: T.refuse_request("Administrator", "/api/method/frappe.client.get_list",
                                                                                                    {"doctype": DT}), "COMPANY_FIGURES"))
        check("d036_administrator_not_a_viewer", lambda: (not T.viewer("Administrator")["chain"], ""))
        check("d036_owner_positive_control", lambda: as_user(OW.owner_account(), lambda: isinstance(T.list_suggestions(limit=2000)["rows"], list)))
        check("d036_owner_route_positive_control", lambda: (as_user(OW.owner_account(), lambda: T.refuse_request(OW.owner_account(), f"/api/resource/{DT}", {})) is None, ""))
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f18_runtime", "exec"), {"__name__": "__paris_f18__"})

print("INFO paris_f18 end of script", flush=True)
