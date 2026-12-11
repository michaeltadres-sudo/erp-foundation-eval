"""F23 (D-085) size curve per branch on a real site: run by paris-features.yml as one module in `bench --site frontend console` (fake data only,
TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: the curve on real variants (size / colour attributes), stock, sales and branch transfers (shares sold vs received, the size that ran out
early while the others kept selling, the size left over, transfers counted as received / sent, the period boundary); the split of a real
Purchase Receipt (whole pieces, never more than received, the minimum per branch, the owner's excluded branch); approval refused cleanly
([NOT_AVAILABLE]) on this base, which has no D-075 make_draft_transfer, and nothing written or moved; scope (cashier, plain user, non-owner
System Manager, accounts manager by default: nothing; a branch manager: his branches only, never another branch or the chain, never the split;
D-097 Grant / Ask / Block rules by the owner only); no cost / price / margin in any answer; owner-only settings; D-036 with an owner designated.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, flt, getdate, nowdate

SYS = "paris_f23"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
MONEY = ("rate", "cost", "amount", "price", "margin", "valuation", "value")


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
    email = f"f23.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F23 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F23 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F23 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F23 size curve profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def receive(wh, lines, day):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "set_posting_time": 1, "posting_date": str(day), "posting_time": "09:00:00",
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": 50} for i, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()
    return se.name


def transfer(src, tgt, lines, day):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Transfer", "purpose": "Material Transfer", "company": COMPANY,
                         "set_posting_time": 1, "posting_date": str(day), "posting_time": "18:00:00", "from_warehouse": src, "to_warehouse": tgt,
                         "items": [{"item_code": i, "qty": q, "s_warehouse": src, "t_warehouse": tgt} for i, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()
    return se.name


def sell(wh, lines, customer, day):
    si = frappe.get_doc({"doctype": "Sales Invoice", "customer": customer, "company": COMPANY, "update_stock": 1, "set_warehouse": wh,
                         "set_posting_time": 1, "posting_date": str(day), "posting_time": "12:00:00", "due_date": str(day),
                         "selling_price_list": "TEST RETAIL", "items": [{"item_code": i, "qty": q, "rate": 100, "warehouse": wh} for i, q in lines]})
    si.insert(ignore_permissions=True)
    si.submit()
    return si.name


def rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F23 rule for run {TAG} ({action} {decision})"})
        r.insert(ignore_permissions=True)      # the role check aside: the rule's own owner-only check still runs
        return r.name
    return as_user(owner_user, mk)


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))


REASON_N = [0]


def save_settings(user, **values):
    def mk():
        REASON_N[0] += 1
        doc = frappe.get_doc("PARIS Settings")
        for k, v in values.items():
            doc.set(k, v)
        doc.limit_change_reason = f"TEST F23 size curve settings change number {REASON_N[0]} for run {TAG}"
        doc.save()
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        return True
    return as_user(user, mk)


SZC_FIELDS = ("szc_weeks", "szc_min_per_branch", "szc_leftover_ratio", "szc_size_attributes", "szc_colour_attributes", "szc_excluded_branches")


def row(rows, branch, key):
    r = [x for x in rows if x["branch"] == branch and x["key"] == key]
    return r[0] if len(r) == 1 else None


def money_keys(obj):
    found = set()
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if any(w in str(k).lower() for w in MONEY):
                    found.add(k)
                walk(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                walk(v)
    walk(obj)
    return sorted(found)


def run():
    from paris_erp import owner as OW
    from paris_erp import size_curve as Z
    frappe.set_user("Administrator")
    _info(f"start run {TAG}")
    raw_had = {f: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,)) for f in SZC_FIELDS}
    rules = []
    try:
        _run(Z, OW, rules)
    finally:
        for n in rules:
            try:
                drop_rule(OW.owner_account() or "Administrator", n)
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        for f in SZC_FIELDS:
            if raw_had[f]:
                frappe.db.set_single_value("PARIS Settings", f, raw_had[f][0][0], update_modified=False)
            else:
                frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        _info("settings restored")


def _run(Z, OW, rules):
    today = getdate(nowdate())
    D0, D1, D2 = add_days(today, -6), add_days(today, -4), add_days(today, -2)
    # ---------------------------------------------------------------- setup: a category, a season, size x colour variants, three branches
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F23 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    sup = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F23 S {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    G = frappe.get_doc({"doctype": "Item Group", "item_group_name": f"F23 G {TAG}", "parent_item_group": "All Item Groups", "is_group": 0}).insert(ignore_permissions=True).name
    season = None
    for _i in range(40):
        y = 2050 + secrets.randbelow(49)
        if not frappe.db.exists("PARIS Season", f"Summer {y}"):
            season = frappe.get_doc({"doctype": "PARIS Season", "season_type": "Summer", "year": y, "season_name": f"Summer {y}",
                                     "start_date": str(add_days(today, -60)), "end_date": str(add_days(today, 30)), "enabled": 1}).insert(ignore_permissions=True).name
            break
    SA = frappe.get_doc({"doctype": "Item Attribute", "attribute_name": f"F23 Size {TAG}",
                         "item_attribute_values": [{"attribute_value": v, "abbr": v} for v in ("S", "M", "L")]}).insert(ignore_permissions=True).name
    CA = frappe.get_doc({"doctype": "Item Attribute", "attribute_name": f"F23 Colour {TAG}",
                         "item_attribute_values": [{"attribute_value": v, "abbr": v} for v in ("BLK", "WHT")]}).insert(ignore_permissions=True).name
    T = frappe.get_doc({"doctype": "Item", "item_code": f"TEST-F23-T-{TAG}", "item_name": f"TEST F23 T {TAG}", "item_group": G, "stock_uom": "Nos",
                        "is_stock_item": 1, "has_variants": 1, "variant_based_on": "Item Attribute", "paris_season": season,
                        "attributes": [{"attribute": SA}, {"attribute": CA}]}).insert(ignore_permissions=True).name
    I = {}
    for s, c in (("S", "BLK"), ("M", "BLK"), ("M", "WHT"), ("L", "BLK")):
        code = f"TEST-F23-{s}-{c}-{TAG}"
        frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "variant_of": T, "item_group": G, "stock_uom": "Nos", "is_stock_item": 1,
                        "valuation_rate": 50, "paris_season": season,
                        "attributes": [{"attribute": SA, "attribute_value": s}, {"attribute": CA, "attribute_value": c}]}).insert(ignore_permissions=True)
        I[s + c] = code
    W1, W2, W3, WC = (make_warehouse(k) for k in ("W1", "W2", "W3", "WC"))
    U = {"mgr1": make_user("mgr1", ["PARIS Branch Manager"]), "mgr2": make_user("mgr2", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]), "plain": make_user("plain", []),
         "acct": make_user("acct", ["Accounts Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    make_profile("P1", W1, [U["cashier"], U["mgr1"]], cust)
    make_profile("P2", W2, [U["mgr2"]], cust)
    make_profile("P3", W3, [], cust)
    OWNER = OW.owner_account() or "Administrator"
    frappe.db.commit()
    # day 0: stock; day 1: M sells out in W1, W2 sells some of each; day 2: W1 sells S and L, 2 L go from W1 to W2
    receive(W1, [(I["SBLK"], 10), (I["MBLK"], 6), (I["MWHT"], 4), (I["LBLK"], 10)], D0)
    receive(W2, [(I["SBLK"], 5), (I["MBLK"], 5), (I["LBLK"], 5)], D0)
    sell(W1, [(I["SBLK"], 2), (I["MBLK"], 6), (I["MWHT"], 4)], cust, D1)
    sell(W2, [(I["MBLK"], 2), (I["SBLK"], 4), (I["LBLK"], 1)], cust, D1)
    sell(W1, [(I["SBLK"], 3), (I["LBLK"], 1)], cust, D2)
    transfer(W1, W2, [(I["LBLK"], 2)], D2)
    pr = frappe.get_doc({"doctype": "Purchase Receipt", "supplier": sup, "company": COMPANY, "set_warehouse": WC, "set_posting_time": 1,
                         "posting_date": str(today), "items": [{"item_code": I[k], "qty": q, "rate": 50, "price_list_rate": 50, "warehouse": WC,
                                                                "paris_season": season} for k, q in (("SBLK", 9), ("MBLK", 7), ("LBLK", 3))]})
    pr.insert(ignore_permissions=True)
    pr.submit()
    PR = pr.name
    for f, v in (("szc_weeks", 12), ("szc_min_per_branch", 2), ("szc_leftover_ratio", 0.5), ("szc_excluded_branches", ""),
                 ("szc_size_attributes", "Size\nمقاس"), ("szc_colour_attributes", "Color\nColour\nلون")):
        frappe.db.set_single_value("PARIS Settings", f, v, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    _info(f"branches {W1} {W2} {W3}; central {WC}; group {G}; season {season}; receipt {PR}; owner={'designated' if OW.owner_account() else 'Administrator'}")
    check("setup_season_made", lambda: (bool(season), str(season)))

    # ---------------------------------------------------------------- the curve, as the owner
    cur = as_user(OWNER, lambda: Z.get_curve(item_group=G, season=season))
    rows = cur["rows"]
    _info(f"period {cur.get('period')} rows {len(rows)}")
    s1, m1, l1, l2 = row(rows, W1, "S"), row(rows, W1, "M"), row(rows, W1, "L"), row(rows, W2, "L")
    check("curve_sizes_from_variant_attributes", lambda: (bool(s1 and m1 and l1) and {r["key"] for r in rows if r["branch"] == W1} == {"S", "M", "L"},
                                                          str(sorted({(r["branch"][-10:], r["key"]) for r in rows}))))
    check("curve_period_is_the_season", lambda: (cur["period"][0] == str(add_days(today, -60)) and cur["period"][1] == str(today), str(cur["period"])))
    check("curve_received_and_sold_per_size", lambda: (s1 and (s1["received"], s1["sold"], s1["closing"]) == (10, 5, 5), str(s1)[:300]))
    check("curve_share_of_sales", lambda: (s1 and abs(s1["share_sold"] - 5 / 16) < 1e-6 and abs(m1["share_sold"] - 10 / 16) < 1e-6, f"{s1 and s1['share_sold']}"))
    check("curve_size_ran_out_early", lambda: (m1 and m1["flag"] == "early_out" and m1["stockout_date"] == str(D1) and m1["others_sold_while_out"] == 4,
                                               str(m1)[:300]))
    check("curve_size_left_over", lambda: (l1 and l1["flag"] == "leftover" and abs(l1["sell_through"] - 1 / 8) < 1e-6, str(l1)[:300]))
    check("curve_transfer_out_of_sender", lambda: (l1 and (l1["transfer_out"], l1["available"], l1["closing"]) == (2, 8, 7), str(l1)[:200]))
    check("curve_transfer_received_by_receiver", lambda: (l2 and (l2["received"], l2["transfer_in"], l2["closing"]) == (5, 2, 6), str(l2)[:200]))
    cc = as_user(OWNER, lambda: Z.get_curve(item_group=G, dim="colour"))["rows"]
    check("curve_by_colour", lambda: (row(cc, W1, "BLK") and row(cc, W1, "BLK")["sold"] == 12 and row(cc, W1, "WHT")["sold"] == 4, ""))
    cb = as_user(OWNER, lambda: Z.get_curve(item_group=G, from_date=str(D2), to_date=str(today)))["rows"]
    check("curve_period_boundary", lambda: (row(cb, W1, "S") and (row(cb, W1, "S")["opening"], row(cb, W1, "S")["sold"]) == (8, 3), str(row(cb, W1, "S"))[:200]))
    ch = as_user(OWNER, lambda: Z.get_curve(item_group=G, chain=1))["rows"]
    check("curve_chain_rows_for_the_owner", lambda: (row(ch, Z.L.CHAIN, "L") is not None and row(ch, Z.L.CHAIN, "L")["received"] == 15, str(row(ch, Z.L.CHAIN, "L"))[:200]))
    check("curve_season_filter", lambda: (as_user(OWNER, lambda: Z.get_curve(season=season))["rows"] == rows, ""))
    check("curve_default_period_is_the_owner_weeks", lambda: (as_user(OWNER, lambda: Z.get_curve(item_group=G))["period"][0] == str(add_days(today, -84)), ""))
    check("no_cost_or_price_in_the_curve", lambda: (not money_keys(cur) and not money_keys(ch), str(money_keys(cur) + money_keys(ch))))
    def read_only():
        before = (frappe.db.count("Stock Entry"), frappe.db.count("Stock Ledger Entry"), frappe.db.count("PARIS Audit Log", {"event": "size_split_approved"}))
        as_user(OWNER, lambda: Z.get_curve(item_group=G))
        as_user(OWNER, lambda: Z.get_split(PR))
        after = (frappe.db.count("Stock Entry"), frappe.db.count("Stock Ledger Entry"), frappe.db.count("PARIS Audit Log", {"event": "size_split_approved"}))
        return before == after, f"{before} {after}"
    check("curve_and_split_write_nothing", read_only)

    # ---------------------------------------------------------------- the split of the new receipt
    sp = as_user(OWNER, lambda: Z.get_split(PR))
    alloc = {ln["item_code"]: ln["alloc"] for ln in sp["plan"]["lines"]}
    _info(f"split {alloc}")
    check("split_by_size_demand", lambda: (alloc.get(I["SBLK"]) == {W1: 5, W2: 4}, str(alloc.get(I["SBLK"]))))
    check("split_stockout_counts_lost_sales", lambda: (alloc.get(I["MBLK"]) == {W1: 7}, str(alloc.get(I["MBLK"]))))
    check("split_minimum_per_branch", lambda: (alloc.get(I["LBLK"]) == {W1: 3}, str(alloc.get(I["LBLK"]))))
    def never_more():
        got = {ln["item_code"]: sum(ln["alloc"].values()) for ln in sp["plan"]["lines"]}
        return got == {I["SBLK"]: 9, I["MBLK"]: 7, I["LBLK"]: 3} and all(isinstance(v, int) for a in alloc.values() for v in a.values()), str(got)
    check("split_whole_pieces_never_more_than_received", never_more)
    check("split_transfers_leave_the_receipt_warehouse", lambda: (bool(sp["plan"]["transfers"]) and all(t["from"] == WC for t in sp["plan"]["transfers"]), ""))
    check("split_has_a_hash", lambda: (len(sp.get("plan_hash") or "") == 64, ""))
    check("no_cost_or_price_in_the_split", lambda: (not money_keys(sp), str(money_keys(sp))))
    check("split_unknown_receipt_refused", lambda: raises(lambda: as_user(OWNER, lambda: Z.get_split(f"NO-SUCH-PR-{TAG}")), "SZC_NOT_FOUND"))

    # ---------------------------------------------------------------- approval: D-075 is not on this base
    from paris_erp import size_curve_logic as SL
    check("d075_absent_on_this_base", lambda: (Z._draft_maker() is None, ""))
    se_before = frappe.db.count("Stock Entry")
    check("approve_refused_cleanly_not_available", lambda: raises(lambda: as_user(OWNER, lambda: Z.approve_split(PR, sp["plan_hash"])), "NOT_AVAILABLE"))
    check("approve_moved_and_wrote_nothing", lambda: (frappe.db.count("Stock Entry") == se_before
                                                       and not frappe.db.count("PARIS Audit Log", {"event": "size_split_approved"}), ""))
    check("receipt_unchanged_by_the_split", lambda: (frappe.db.get_value("Purchase Receipt", PR, "docstatus") == 1
                                                      and flt(frappe.db.get_value("Bin", {"item_code": I["SBLK"], "warehouse": WC}, "actual_qty")) == 9, ""))
    check("approve_refuses_a_bad_hash_shape", lambda: raises(lambda: as_user(OWNER, lambda: Z.approve_split(PR, "x")), "BAD_PAYLOAD"))
    check("cashier_cannot_approve", lambda: as_user(U["cashier"], lambda: refused(lambda: Z.approve_split(PR, sp["plan_hash"]), "NOT_ALLOWED")))
    check("branch_manager_cannot_approve", lambda: as_user(U["mgr1"], lambda: refused(lambda: Z.approve_split(PR, sp["plan_hash"]), "NOT_ALLOWED")))
    def post_only():
        methods = getattr(frappe, "allowed_http_methods_for_whitelisted_func", {}).get(Z.approve_split)
        return list(methods or []) == ["POST"], str(methods)
    check("approve_is_post_only", post_only)
    check("plan_logic_marks_a_second_approval", lambda: (SL.approval_problem(sp["plan"], sp["plan_hash"], True, {}, True) == "SZC_DONE", ""))

    # ---------------------------------------------------------------- the owner's settings
    check("system_manager_cannot_change_settings", lambda: refused(lambda: save_settings(U["sysmgr"], szc_weeks=9)))
    def sysmgr_direct():
        doc = frappe.get_doc("PARIS Settings")
        doc.szc_weeks = 9
        return as_user(U["sysmgr"], lambda: refused(lambda: Z.validate_settings(doc), "OWNER_ONLY"))
    check("system_manager_refused_by_the_szc_guard_itself", sysmgr_direct)
    check("bad_weeks_refused", lambda: raises(lambda: save_settings(OWNER, szc_weeks=0), "BAD_PAYLOAD"))
    check("bad_ratio_refused", lambda: raises(lambda: save_settings(OWNER, szc_leftover_ratio=3), "BAD_PAYLOAD"))
    check("unknown_excluded_branch_refused", lambda: raises(lambda: save_settings(OWNER, szc_excluded_branches=f"NO SUCH WH {TAG}"), "BAD_PAYLOAD"))
    check("owner_excludes_a_branch", lambda: save_settings(OWNER, szc_excluded_branches=W1))
    frappe.db.commit()
    check("settings_change_logged_with_reason", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "limit_change", "details": ["like", "%szc_excluded_branches%"],
                                                                                                         "reason": ["like", f"%{TAG}%"]}, limit=1)))
    sp2 = as_user(OWNER, lambda: Z.get_split(PR))
    alloc2 = {ln["item_code"]: ln["alloc"] for ln in sp2["plan"]["lines"]}
    check("excluded_branch_gets_nothing", lambda: (all(W1 not in a for a in alloc2.values()) and alloc2.get(I["SBLK"]) == {W2: 9}, str(alloc2)))
    check("plan_hash_changes_with_the_settings", lambda: (sp2["plan_hash"] != sp["plan_hash"], ""))
    check("owner_restores_the_branch", lambda: save_settings(OWNER, szc_excluded_branches=""))
    frappe.db.commit()

    # ---------------------------------------------------------------- who sees what
    check("cashier_refused_curve", lambda: as_user(U["cashier"], lambda: refused(lambda: Z.get_curve(item_group=G), "NOT_ALLOWED")))
    check("cashier_refused_split", lambda: as_user(U["cashier"], lambda: refused(lambda: Z.get_split(PR), "NOT_ALLOWED")))
    check("plain_user_refused_curve", lambda: as_user(U["plain"], lambda: refused(lambda: Z.get_curve(item_group=G), "NOT_ALLOWED")))
    check("system_manager_default_blocked", lambda: as_user(U["sysmgr"], lambda: refused(lambda: Z.get_curve(item_group=G), "NOT_ALLOWED")))
    check("accounts_manager_default_blocked", lambda: as_user(U["acct"], lambda: refused(lambda: Z.get_curve(item_group=G), "NOT_ALLOWED")))
    def mgr1_scope():
        r = as_user(U["mgr1"], lambda: Z.get_curve(item_group=G))
        br = {x["branch"] for x in r["rows"]}
        m = row(r["rows"], W1, "M")
        return br == {W1} and m is not None and m["flag"] == "early_out", f"{sorted(br)} {r.get('scope')}"
    check("branch_manager_sees_his_branch_only", mgr1_scope)
    check("branch_manager_refused_another_branch", lambda: as_user(U["mgr1"], lambda: refused(lambda: Z.get_curve(item_group=G, branch=W2), "NOT_ALLOWED")))
    check("branch_manager_refused_the_chain", lambda: as_user(U["mgr1"], lambda: refused(lambda: Z.get_curve(item_group=G, chain=1), "NOT_ALLOWED")))
    check("branch_manager_refused_the_split", lambda: as_user(U["mgr1"], lambda: refused(lambda: Z.get_split(PR), "NOT_ALLOWED")))
    check("other_branch_manager_sees_none_of_w1", lambda: as_user(U["mgr2"], lambda: (
        not [x for x in Z.get_curve(item_group=G)["rows"] if x["branch"] != W2], "")))
    rb = rule(OWNER, U["mgr1"], "SZC-VIEW", "Block")
    rules.append(rb)
    check("owner_blocks_a_branch_manager", lambda: as_user(U["mgr1"], lambda: refused(lambda: Z.get_curve(item_group=G), "NOT_ALLOWED")))
    drop_rule(OWNER, rb)
    rules.remove(rb)
    ra = rule(OWNER, U["mgr1"], "SZC-VIEW", "Ask")
    rules.append(ra)
    check("ask_rule_sends_the_request_to_the_owner", lambda: as_user(U["mgr1"], lambda: refused(lambda: Z.get_curve(item_group=G), "ASK_OWNER")))
    drop_rule(OWNER, ra)
    rules.remove(ra)
    check("unblocked_manager_sees_again", lambda: as_user(U["mgr1"], lambda: bool(Z.get_curve(item_group=G)["rows"])))
    rules.append(rule(OWNER, U["mgr2"], "SZC-SPLIT", "Grant"))
    check("granted_branch_manager_still_refused_the_chain_split", lambda: as_user(U["mgr2"], lambda: refused(lambda: Z.get_split(PR), "NOT_ALLOWED")))
    rules.append(rule(OWNER, U["acct"], "SZC-VIEW", "Grant"))
    def acct_grant():
        r = as_user(U["acct"], lambda: Z.get_curve(item_group=G, chain=1))
        return {W1, W2} <= {x["branch"] for x in r["rows"]}, str(r.get("scope"))
    check("owner_grants_the_chain_view_to_a_person", acct_grant)
    check("granted_view_is_not_the_split", lambda: as_user(U["acct"], lambda: refused(lambda: Z.get_split(PR), "NOT_ALLOWED")))
    check("nobody_sets_a_rule_but_the_owner", lambda: refused(lambda: rule(U["sysmgr"], U["mgr1"], "SZC-VIEW", "Grant"), "OWNER_ONLY"))
    check("nobody_gives_himself_a_rule", lambda: raises(lambda: rule(OWNER, OWNER, "SZC-VIEW", "Grant"), "BAD_PAYLOAD"))

    # ---------------------------------------------------------------- D-036: an owner designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_system_manager_refused", lambda: as_user(U["sysmgr"], lambda: refused(lambda: Z.get_curve(item_group=G), "COMPANY_FIGURES")))
        check("d036_administrator_refused_curve", lambda: refused(lambda: Z.get_curve(item_group=G), "COMPANY_FIGURES"))
        check("d036_administrator_refused_split", lambda: refused(lambda: Z.get_split(PR), "COMPANY_FIGURES"))
        check("d036_administrator_refused_approve", lambda: refused(lambda: Z.approve_split(PR, sp["plan_hash"]), "COMPANY_FIGURES"))
        if not had_owner:
            check("d036_owner_positive_control", lambda: as_user(U["owner_t"], lambda: bool(Z.get_curve(item_group=G)["rows"])))
        check("d036_branch_manager_still_sees_his_branch", lambda: as_user(U["mgr1"], lambda: {x["branch"] for x in Z.get_curve(item_group=G)["rows"]} == {W1}))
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
exec(compile(SRC, "paris_f23_runtime", "exec"), {"__name__": "__paris_f23__"})

print("INFO paris_f23 end of script", flush=True)
