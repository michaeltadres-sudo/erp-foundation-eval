"""F23 (D-085) size curve per branch on a real site: run by paris-features.yml as one module in `bench --site frontend console` (fake data only,
TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: the curve on real variants (size / colour attributes), stock, sales and branch transfers (shares sold vs received, the size that ran out
early while the others kept selling, the size left over, transfers counted as received / sent, the period boundary); the split of a real
Purchase Receipt (whole pieces, never more than received, the minimum per branch, the owner's excluded branch); approval refused cleanly
([NOT_AVAILABLE]) on this base, which has no D-075 make_draft_transfer, and nothing written or moved; scope (cashier, plain user, non-owner
System Manager, accounts manager by default: nothing; a branch manager: his branches only, never another branch or the chain, never the split;
D-097 Grant / Ask / Block rules by the owner only); no cost / price / margin in any answer; owner-only settings; D-036 with an owner designated.
Fable review (11 Dec): a separate group in W3 for a customer return, a cancelled invoice, a delivery note, a stock reconciliation, a stock-out
per model, a same-day stock-out, the Item Group tree, paging, disabled items, list / dict arguments, the pending POS read; a Grant for a
branch that is not his; D-036 Grants to Administrator / a non-accountant System Manager; the settings step-up and an impersonated owner.
T23 (paris-integ, Claude round 3, 16 Dec): the approval WITH D-075 installed, end to end (the t23_ checks, at the end of the run so that no
earlier check sees their data): a receipt landed in a BRANCH, split and approved by the owner, makes the D-075 drafts (items, sizes, quantities,
source and target as planned); nothing moves before the sending keeper submits, then the stock moves as planned and the receiving branch
confirms; another branch's manager (also with the owner's Grant), the receipt branch's manager and keeper are refused; a plan_hash of a plan that
changed after it was shown, and a forged one, are refused; a second approval (same hash, fresh hash, after the submit, two at the same moment
on two connections) makes no second set; a chain-wide stock grant holder may approve. Nothing above was changed for T23 (only added).
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import secrets
import threading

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


def deliver(wh, lines, customer, day):
    dn = frappe.get_doc({"doctype": "Delivery Note", "customer": customer, "company": COMPANY, "set_warehouse": wh, "set_posting_time": 1,
                         "posting_date": str(day), "posting_time": "13:00:00", "selling_price_list": "TEST RETAIL",
                         "items": [{"item_code": i, "qty": q, "rate": 100, "warehouse": wh} for i, q in lines]})
    dn.insert(ignore_permissions=True)
    dn.submit()
    return dn.name


def sell_return(si_name, item, qty, day):
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return
    ret = make_sales_return(si_name)
    ret.set_posting_time, ret.posting_date, ret.posting_time, ret.due_date = 1, str(day), "15:00:00", str(day)
    ret.set("items", [r for r in ret.items if r.item_code == item][:1])
    ret.items[0].qty = -qty
    ret.insert(ignore_permissions=True)
    ret.submit()
    return ret.name


def reconcile(wh, item, qty, day):
    sr = frappe.get_doc({"doctype": "Stock Reconciliation", "company": COMPANY, "purpose": "Stock Reconciliation", "set_posting_time": 1,
                         "posting_date": str(day), "posting_time": "10:00:00",
                         "items": [{"item_code": item, "warehouse": wh, "qty": qty, "valuation_rate": 50}]})
    sr.insert(ignore_permissions=True)
    sr.submit()
    return sr.name


def template(key, group, attribute):
    return frappe.get_doc({"doctype": "Item", "item_code": f"TEST-F23-T{key}-{TAG}", "item_name": f"TEST F23 T{key} {TAG}", "item_group": group,
                           "stock_uom": "Nos", "is_stock_item": 1, "has_variants": 1, "variant_based_on": "Item Attribute",
                           "attributes": [{"attribute": attribute}]}).insert(ignore_permissions=True).name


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
        try:
            r.insert(ignore_permissions=True)      # the role check aside: the rule's own owner-only check still runs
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
    U["posu"] = make_user("posu", ["PARIS Cashier"])
    P3 = make_profile("P3", W3, [U["posu"]], cust)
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
    check("split_flags_a_source_that_is_not_a_branch", lambda: (all(t.get("source_is_branch") is False for t in sp["plan"]["transfers"])
                                                                and "SZC_SOURCE_NOT_BRANCH" in sp["plan"].get("notes", []), str(sp["plan"].get("notes"))))
    check("split_has_a_hash", lambda: (len(sp.get("plan_hash") or "") == 64, ""))
    check("no_cost_or_price_in_the_split", lambda: (not money_keys(sp), str(money_keys(sp))))
    check("split_unknown_receipt_refused", lambda: raises(lambda: as_user(OWNER, lambda: Z.get_split(f"NO-SUCH-PR-{TAG}")), "SZC_NOT_FOUND"))

    # ---------------------------------------------------------------- approval: D-075 is not on this base
    from paris_erp import size_curve_logic as SL
    # paris-lab merge (D-072 reason): on the merged site D-075 IS installed. Without it the approval is refused NOT_AVAILABLE (as before); with it,
    # this test's receipt lands in a warehouse that is not a branch, so D-075's source rule refuses it (SZC_SOURCE). Either way nothing moves
    # (checked below, unchanged). The approval that really makes D-075 drafts is not covered here: task T23 (Duet).
    # T23 (16 Dec): it is now covered by the t23_ checks at the end of the run (a receipt landed in a branch); the lines above are unchanged.
    has_d075 = Z._draft_maker() is not None
    check("d075_state_known", lambda: (True, f"D-075 installed: {has_d075}"))
    se_before = frappe.db.count("Stock Entry")
    check("approve_refused_cleanly_not_available", lambda: raises(lambda: as_user(OWNER, lambda: Z.approve_split(PR, sp["plan_hash"])),
                                                                  "SZC_SOURCE" if has_d075 else "NOT_AVAILABLE"))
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

    # ---------------------------------------------------------------- Fable review (11 Dec): per model, same-day stock-out, return, cancel,
    # delivery note, reconciliation, the Item Group tree, paging, disabled items, argument shapes, pending POS invoices (a separate group in W3)
    E0, E1, E2, E3, E4 = (add_days(today, -n) for n in (10, 8, 7, 5, 3))
    PG = frappe.get_doc({"doctype": "Item Group", "item_group_name": f"F23 PG {TAG}", "parent_item_group": "All Item Groups", "is_group": 1}).insert(ignore_permissions=True).name
    G2 = frappe.get_doc({"doctype": "Item Group", "item_group_name": f"F23 G2 {TAG}", "parent_item_group": PG, "is_group": 0}).insert(ignore_permissions=True).name
    TA, TB = template("A", G2, SA), template("B", G2, SA)
    V = {}
    for t, key, sizes in ((TA, "A", ("S", "M", "L")), (TB, "B", ("S", "M"))):
        for sz in sizes:
            code = f"TEST-F23-{key}{sz}-{TAG}"
            frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "variant_of": t, "item_group": G2, "stock_uom": "Nos", "is_stock_item": 1,
                            "valuation_rate": 50, "attributes": [{"attribute": SA, "attribute_value": sz}]}).insert(ignore_permissions=True)
            V[key + sz] = code
    receive(W3, [(V["AS"], 6), (V["AM"], 2), (V["BM"], 5)], E0)
    si1 = sell(W3, [(V["AM"], 2), (V["AS"], 1)], cust, E1)
    reconcile(W3, V["BS"], 4, E1)
    sell(W3, [(V["AS"], 1), (V["BS"], 1)], cust, E2)
    si_c = sell(W3, [(V["AS"], 1)], cust, E2)
    frappe.get_doc("Sales Invoice", si_c).cancel()
    receive(W3, [(V["AL"], 3)], E3)
    sell(W3, [(V["AL"], 3)], cust, E3)
    deliver(W3, [(V["AS"], 1)], cust, E4)
    sell_return(si1, V["AS"], 1, E4)
    frappe.db.commit()
    ga = as_user(OWNER, lambda: Z.get_curve(item_group=G2, model=TA))["rows"]
    gb = as_user(OWNER, lambda: Z.get_curve(item_group=G2, model=TB))["rows"]
    g2 = as_user(OWNER, lambda: Z.get_curve(item_group=G2))["rows"]
    a_s, a_m, a_l, b_s = row(ga, W3, "S"), row(ga, W3, "M"), row(ga, W3, "L"), row(gb, W3, "S")
    _info(f"model A {[(x['key'], x['sales'], x['returned'], x['closing'], x['stockout_date'], x['others_sold_while_out']) for x in ga]}")
    check("curve_customer_return_lowers_sold", lambda: (a_s and (a_s["sales"], a_s["returned"], a_s["sold"], a_s["closing"]) == (3, 1, 2, 4), str(a_s)[:300]))
    check("cancelled_invoice_is_in_the_ledger_positive_control", lambda: (frappe.db.count("Stock Ledger Entry", {"voucher_no": si_c, "is_cancelled": 1}) > 0, si_c))
    check("curve_cancelled_invoice_not_counted", lambda: (a_s and a_m and a_s["sales"] == 3 and a_m["others_sold_while_out"] == 5, str(a_m)[:300]))
    e4 = as_user(OWNER, lambda: Z.get_curve(item_group=G2, model=TA, from_date=str(E4), to_date=str(E4)))["rows"]
    check("curve_delivery_note_is_a_sale", lambda: (row(e4, W3, "S") and (row(e4, W3, "S")["sales"], row(e4, W3, "S")["returned"]) == (1, 1), str(row(e4, W3, "S"))[:300]))
    check("curve_reconciliation_counts_as_available", lambda: (b_s and (b_s["adjust_in"], b_s["available"], b_s["sold"], b_s["closing"]) == (4, 4, 1, 3)
                                                              and abs(b_s["sell_through"] - 0.25) < 1e-6, str(b_s)[:300]))
    check("curve_stockout_per_model_and_size", lambda: (row(g2, W3, "M") and row(g2, W3, "M")["closing"] == 5 and row(g2, W3, "M")["stockout_date"] == str(E1)
                                                        and row(g2, W3, "M")["flag"] == "early_out", str(row(g2, W3, "M"))[:300]))
    check("curve_same_day_receipt_and_sell_out_is_a_stockout", lambda: (a_l and a_l["stockout_date"] == str(E3) and a_l["lost_estimate"] == 3
                                                                        and a_l["flag"] == "early_out", str(a_l)[:300]))
    check("curve_lost_estimate_capped_at_sold", lambda: (all(x["lost_estimate"] <= x["sold"] + 1e-9 for x in g2 + ga + gb + rows), ""))
    tree = as_user(OWNER, lambda: Z.get_curve(item_group=PG))["rows"]
    check("curve_item_group_tree", lambda: (bool(tree) and {x["group"] for x in tree} == {PG} and row(tree, W3, "M") is not None
                                            and row(tree, W3, "M")["closing"] == 5, str(sorted({x["group"] for x in tree}))))
    check("curve_leaf_group_positive_control", lambda: ({x["group"] for x in g2} == {G2}, ""))
    page0 = Z.ITEM_PAGE
    try:
        Z.ITEM_PAGE = 1
        paged = as_user(OWNER, lambda: Z.get_curve(item_group=G2))["rows"]
    finally:
        Z.ITEM_PAGE = page0
    check("curve_pages_items_instead_of_refusing", lambda: (paged == g2 and len({x["key"] for x in paged}) == 3, f"{len(paged)} {len(g2)}"))
    frappe.db.set_value("Item", V["AL"], "disabled", 1, update_modified=False)
    try:
        dis = as_user(OWNER, lambda: Z.get_curve(item_group=G2, model=TA))["rows"]
    finally:
        frappe.db.set_value("Item", V["AL"], "disabled", 0, update_modified=False)
    check("curve_keeps_disabled_items_history", lambda: (row(dis, W3, "L") is not None and row(dis, W3, "L")["sold"] == 3, ""))
    for arg in ("item_group", "season", "model", "branch"):
        check(f"curve_{arg}_list_refused", lambda arg=arg: raises(lambda: as_user(OWNER, lambda: Z.get_curve(**{arg: ["like", "%"]})), "BAD_PAYLOAD"))
    check("curve_dict_arg_refused", lambda: raises(lambda: as_user(OWNER, lambda: Z.get_curve(item_group={"name": ["like", "%"]})), "BAD_PAYLOAD"))
    check("split_list_arg_refused", lambda: raises(lambda: as_user(OWNER, lambda: Z.get_split(["like", "%"])), "BAD_PAYLOAD"))
    check("curve_string_arg_positive_control", lambda: (bool(as_user(OWNER, lambda: Z.get_curve(item_group=str(G2)))["rows"]), ""))
    check("pending_pos_query_runs_on_this_schema", lambda: (Z._pending_pos(sorted(V.values()), [W3], today) == [], ""))
    def pos_sale():
        from paris_erp import pos_guard
        from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
        cash = get_bank_cash_account("Cash", COMPANY).get("account")
        # ERPNext 16 needs an open POS session for the profile, and POS Settings allowing POS Invoices (restored below)
        op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": f"{today} 00:00:01", "posting_date": str(today), "company": COMPANY,
                             "pos_profile": P3, "user": U["posu"], "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]})
        op.insert(ignore_permissions=True)
        op.submit()
        if frappe.db.get_single_value("POS Settings", "invoice_type") == "Sales Invoice":
            frappe.db.set_single_value("POS Settings", "invoice_type", "POS Invoice")
        x = frappe.get_doc({"doctype": "POS Invoice", "company": COMPANY, "customer": cust, "pos_profile": P3, "is_pos": 1, "set_posting_time": 1,
                            "posting_date": str(today), "selling_price_list": "TEST RETAIL", "update_stock": 1,
                            "items": [{"item_code": V["BM"], "qty": 1, "rate": 100, "price_list_rate": 100, "warehouse": W3}],
                            "payments": [{"mode_of_payment": "Cash", "amount": 100, "account": cash, "default": 1}]})
        with pos_guard.cashier_api():
            x.insert(ignore_permissions=True)
            x.submit()
        return x.name
    inv_type0 = frappe.db.get_single_value("POS Settings", "invoice_type")
    try:
        pinv = pos_sale()
        frappe.db.set_single_value("POS Settings", "invoice_type", inv_type0)
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        pinv = None
        _info(f"no POS Invoice could be made in the console on this site ({_err(e)[:200]}); the pending POS read is checked on the schema only")
    if pinv:
        b_m = row(as_user(OWNER, lambda: Z.get_curve(item_group=G2, model=TB))["rows"], W3, "M")
        check("pending_pos_invoice_counts_as_a_sale", lambda: (b_m and b_m["sales"] == 1 and b_m["closing"] == 4, str(b_m)[:200]))
        frappe.db.set_value("POS Invoice", pinv, "consolidated_invoice", si1, update_modified=False)      # simulated consolidation
        b_m2 = row(as_user(OWNER, lambda: Z.get_curve(item_group=G2, model=TB))["rows"], W3, "M")
        check("consolidated_pos_invoice_not_counted_twice", lambda: (b_m2 and b_m2["sales"] == 0, str(b_m2)[:200]))
        frappe.db.rollback()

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
    def mgr2_scope():
        got = as_user(U["mgr2"], lambda: Z.get_curve(item_group=G))["rows"]
        # Fable review (D-072 record): the old check passed on an empty answer; it now needs mgr2's own W2 rows first
        return bool(got) and row(got, W2, "S") is not None and not [x for x in got if x["branch"] != W2], str(sorted({x["branch"] for x in got}))
    check("other_branch_manager_sees_none_of_w1", mgr2_scope)
    rbw = rule(OWNER, U["mgr1"], "SZC-VIEW", "Grant", branch=W2)
    rules.append(rbw)
    def branch_grant_elsewhere():
        got = as_user(U["mgr1"], lambda: Z.get_curve(item_group=G))
        return {x["branch"] for x in got["rows"]} == {W1} and row(got["rows"], W1, "S") is not None, str(got.get("scope"))
    check("grant_for_a_branch_not_his_gives_nothing", branch_grant_elsewhere)
    check("grant_for_a_branch_not_his_branch_param_refused", lambda: as_user(U["mgr1"], lambda: refused(lambda: Z.get_curve(item_group=G, branch=W2), "NOT_ALLOWED")))
    drop_rule(OWNER, rbw)
    rules.remove(rbw)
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
        OWN = OW.owner_account()
        for who in ("Administrator", U["sysmgr"]):
            try:
                rg = rule(OWN, who, "SZC-VIEW", "Grant")
            except Exception as e:  # noqa: BLE001
                _info(f"a Grant rule for {who} could not be made ({_err(e)[:160]})")
                rg = None
            if rg:
                rules.append(rg)
            key = "administrator" if who == "Administrator" else "system_manager"
            check(f"d036_grant_to_{key}_still_refused", lambda who=who: as_user(who, lambda: refused(lambda: Z.get_curve(item_group=G, chain=1), "COMPANY_FIGURES")))
            check(f"d036_grant_to_{key}_split_still_refused", lambda who=who: as_user(who, lambda: refused(lambda: Z.get_split(PR), "COMPANY_FIGURES")))
            if rg:
                drop_rule(OWN, rg)
                rules.remove(rg)
        check("d036_owner_sees_the_chain_positive_control", lambda: as_user(OWN, lambda: bool(Z.get_curve(item_group=G, chain=1)["rows"])))
        # settings: the designated owner, enforce mode, his own session and a step-up
        from paris_erp import access_control as AC
        from paris_erp import audit_log as ALOG
        from paris_erp import stepup as STU
        am0, need0 = ALOG.auth_method, STU.needed
        _info(f"access mode {AC.mode()}")
        def owner_validate(impersonated=False):
            doc = frappe.get_doc("PARIS Settings")
            doc.szc_weeks = 9
            doc.limit_change_reason = f"TEST F23 step-up check for run {TAG}"
            def go():
                if impersonated:
                    frappe.session.data = frappe._dict(frappe.session.data or {}, impersonated_by=f"impersonator.{TAG}@example.com")
                return Z.validate_settings(doc)
            return as_user(OWN, go)
        try:
            if AC.mode() == "enforce":
                ALOG.auth_method, STU.needed = (lambda: "cookie"), (lambda: True)
                check("settings_owner_without_stepup_refused", lambda: refused(owner_validate, "STEP_UP_REQUIRED"))
                STU.needed = lambda: False
                check("settings_impersonated_owner_refused", lambda: refused(lambda: owner_validate(True), "OWNER_ONLY"))
            else:
                _out("settings_stepup_needs_enforce_mode", False, f"mode {AC.mode()}")
        finally:
            ALOG.auth_method, STU.needed = am0, need0
            frappe.db.rollback()
        check("settings_owner_himself_positive_control", lambda: save_settings(OWN, szc_weeks=11))
        frappe.db.commit()
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()

    # ---------------------------------------------------------------- T23 (paris-integ, Claude round 3): the approval WITH D-075 installed
    t23(Z, OW, rules, {"W1": W1, "W2": W2, "W3": W3, "I": I, "sup": sup, "season": season, "U": U, "OWNER": OW.owner_account() or "Administrator",
                       "has_d075": has_d075})


# ==================================================================== T23: a split of a receipt landed in a BRANCH, approved with D-075 installed
def t23_receipt(sup, wh, lines, season):
    pr = frappe.get_doc({"doctype": "Purchase Receipt", "supplier": sup, "company": COMPANY, "set_warehouse": wh, "set_posting_time": 1,
                         "posting_date": str(getdate(nowdate())), "items": [{"item_code": i, "qty": q, "rate": 50, "price_list_rate": 50, "warehouse": wh,
                                                                             "paris_season": season} for i, q in lines]})
    pr.insert(ignore_permissions=True)
    pr.submit()
    return pr.name


def t23_drafts(pr):
    """The Stock Entries an approval of this receipt made (run_approval writes the receipt's name in their remarks)."""
    return sorted(frappe.get_all("Stock Entry", filters={"remarks": ["like", f"%split (F23) of {pr} approved%"]}, pluck="name"))


def t23_approvals(pr):
    return frappe.db.count("PARIS Audit Log", {"event": "size_split_approved", "reference_doctype": "Purchase Receipt", "reference_name": pr})


def t23_stock(items, whs):
    bins = {(i, w): flt(frappe.db.get_value("Bin", {"item_code": i, "warehouse": w}, "actual_qty")) for i in items for w in whs}
    sle = frappe.db.count("Stock Ledger Entry", {"item_code": ["in", sorted(items)], "is_cancelled": 0})
    return bins, sle


def t23_rows(names):
    out = []
    for n in names:
        out += [(r.item_code, r.s_warehouse, r.t_warehouse, flt(r.qty)) for r in
                frappe.get_all("Stock Entry Detail", filters={"parent": n, "parenttype": "Stock Entry"}, fields=["item_code", "s_warehouse", "t_warehouse", "qty"])]
    return sorted(out)


def t23_planned(plan):
    return sorted((it["item_code"], t["from"], t["to"], flt(it["qty"])) for t in plan["transfers"] for it in t["items"])


def t23_submit(user, name):
    def go():
        frappe.get_doc("Stock Entry", name).submit()
    return as_user(user, go)


def t23(Z, OW, rules, X):
    """Task T23: the F23 approval of a split of a receipt that landed in a BRANCH makes the D-075 drafts (items, sizes, quantities, source and
    target as planned); nothing moves before the sending branch's keeper submits; after his submit the stock moves as planned; another branch's
    manager (also with the owner's SZC-APPROVE Grant) and the receipt branch's own manager are refused and nothing is made; a plan that changed
    after it was shown (its plan_hash) and a forged hash are refused and nothing is made; a second approval (the same hash, a fresh hash, after
    the submit, two at the same moment) makes no second set of drafts; a holder of the chain-wide stock grant (D-075 part 2) may approve.
    Every refusal has its positive control (the owner's, then the holder's approval)."""
    W1, W2, W3, I, U, OWNER = X["W1"], X["W2"], X["W3"], X["I"], X["U"], X["OWNER"]
    items, whs = sorted(I.values()), [W1, W2, W3]
    frappe.set_user("Administrator")
    check("t23_d075_installed_on_this_site", lambda: (X["has_d075"], f"make_draft_transfer present: {X['has_d075']}"))
    # keepers (D-075): W1 sends, W2 receives; a W3 keeper holding the owner's chain-wide stock grant (D-075 part 2)
    K = {"k1": make_user("t23k1", ["PARIS Stock Keeper"]), "k2": make_user("t23k2", ["PARIS Stock Keeper"]), "hold": make_user("t23hold", ["PARIS Stock Keeper"])}
    for user, wh in ((K["k1"], W1), (K["k2"], W2), (K["hold"], W3)):
        as_user(OWNER, lambda user=user, wh=wh: frappe.get_doc({"doctype": "PARIS Stock Keeper", "user": user, "warehouse": wh}).insert(ignore_permissions=True))
    as_user(OWNER, lambda: frappe.get_doc({"doctype": "PARIS Stock Chain Grant", "user": K["hold"], "duration": "No end date",
                                           "reason": f"TEST F23 T23 chain-wide stock for the run {TAG}"}).insert(ignore_permissions=True))
    # the receipt lands in the BRANCH W1 (not a central warehouse): S, M and L of the model, enough for W2 to get a share of each size
    PRB = t23_receipt(X["sup"], W1, [(I["SBLK"], 9), (I["MBLK"], 22), (I["LBLK"], 10)], X["season"])
    frappe.db.commit()
    _info(f"T23 receipt {PRB} into branch {W1}; keepers {K['k1']} (W1) {K['k2']} (W2) {K['hold']} (W3, chain grant)")
    sp = as_user(OWNER, lambda: Z.get_split(PRB))
    plan, hb = sp["plan"], sp["plan_hash"]
    size_of = {ln["item_code"]: ln["size"] for ln in plan["lines"]}
    _info(f"T23 plan transfers {[(t['from'][-12:], t['to'][-12:], [(size_of.get(i['item_code']), i['qty']) for i in t['items']]) for t in plan['transfers']]}")

    def plan_ok():
        ts = plan["transfers"]
        sizes = {size_of.get(it["item_code"]) for t in ts for it in t["items"]}
        ok = (bool(ts) and all(t["from"] == W1 and t["source_is_branch"] is True and t["to"] in (W2, W3) for t in ts)
              and "SZC_SOURCE_NOT_BRANCH" not in plan.get("notes", []) and len(sizes) >= 2 and sp.get("approval_available") is True)
        return ok, f"transfers {len(ts)} sizes {sorted(sizes)} notes {plan.get('notes')}"
    check("t23_split_of_a_branch_receipt_leaves_the_branch_in_several_sizes", plan_ok)
    check("t23_split_keeps_the_receipt_branch_share", lambda: (all(ln["alloc"].get(W1, 0) + sum(n for b, n in ln["alloc"].items() if b != W1) + ln["kept"]
                                                                   == ln["qty"] for ln in plan["lines"])
                                                               and t23_planned(plan) == sorted((ln["item_code"], W1, b, flt(n)) for ln in plan["lines"]
                                                                                              for b, n in ln["alloc"].items() if b != W1), ""))
    se0 = frappe.db.count("Stock Entry")
    st0 = t23_stock(items, whs)

    def nothing_made(tag=""):
        return (frappe.db.count("Stock Entry") == se0 and not t23_drafts(PRB) and t23_approvals(PRB) == 0 and t23_stock(items, whs) == st0,
                f"{tag} SE {frappe.db.count('Stock Entry')}/{se0} drafts {t23_drafts(PRB)} approvals {t23_approvals(PRB)}")

    # ---------------------------------------------------------------- who: another branch's manager, the receipt branch's manager
    check("t23_other_branch_manager_refused", lambda: as_user(U["mgr2"], lambda: refused(lambda: Z.approve_split(PRB, hb), "NOT_ALLOWED")))
    frappe.db.rollback()
    check("t23_other_branch_manager_made_nothing", lambda: nothing_made("mgr2"))
    rg = rule(OWNER, U["mgr2"], "SZC-APPROVE", "Grant")
    rules.append(rg)
    check("t23_other_branch_manager_with_owner_grant_still_refused", lambda: as_user(U["mgr2"], lambda: refused(lambda: Z.approve_split(PRB, hb), "NOT_ALLOWED")))
    frappe.db.rollback()
    drop_rule(OWNER, rg)
    rules.remove(rg)
    check("t23_receipt_branch_manager_refused_chain_only", lambda: as_user(U["mgr1"], lambda: refused(lambda: Z.approve_split(PRB, hb), "NOT_ALLOWED")))
    frappe.db.rollback()
    check("t23_keeper_of_the_receipt_branch_refused", lambda: as_user(K["k1"], lambda: refused(lambda: Z.approve_split(PRB, hb), "NOT_ALLOWED")))
    frappe.db.rollback()
    check("t23_refusals_made_nothing", lambda: nothing_made("managers/keeper"))

    # ---------------------------------------------------------------- plan_hash: the plan changed after it was shown; a forged hash
    frappe.db.set_single_value("PARIS Settings", "szc_excluded_branches", W2, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    try:
        h_changed = as_user(OWNER, lambda: Z.get_split(PRB))["plan_hash"]
        check("t23_plan_changed_positive_control", lambda: (h_changed != hb, "the hash moved with the plan"))
        check("t23_stale_plan_hash_refused", lambda: raises(lambda: as_user(OWNER, lambda: Z.approve_split(PRB, hb)), "SZC_STALE"))
        frappe.db.rollback()
    finally:
        frappe.db.set_single_value("PARIS Settings", "szc_excluded_branches", "", update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
    check("t23_stale_plan_hash_made_nothing", lambda: nothing_made("stale"))
    check("t23_forged_plan_hash_refused", lambda: raises(lambda: as_user(OWNER, lambda: Z.approve_split(PRB, "0" * 64)), "SZC_STALE"))
    frappe.db.rollback()
    check("t23_forged_plan_hash_made_nothing", lambda: nothing_made("forged"))
    check("t23_same_plan_same_hash_again", lambda: (as_user(OWNER, lambda: Z.get_split(PRB))["plan_hash"] == hb, "restored settings give the shown plan"))

    # ---------------------------------------------------------------- the owner approves the plan he saw (positive control of every refusal above)
    res = as_user(OWNER, lambda: Z.approve_split(PRB, hb, note=f"TEST F23 T23 approval {TAG}"))
    frappe.db.commit()
    drafts = t23_drafts(PRB)
    _info(f"T23 approval {res.get('approved')} drafts {drafts}")
    check("t23_owner_approval_makes_one_draft_per_branch", lambda: (len(drafts) == len(plan["transfers"]) == len(res["transfers"])
                                                                    and sorted(t["stock_entry"] for t in res["transfers"]) == drafts, str(drafts)))

    def drafts_match():
        got, want = t23_rows(drafts), t23_planned(plan)
        heads = [frappe.db.get_value("Stock Entry", n, ["docstatus", "purpose", "from_warehouse", "to_warehouse"], as_dict=True) for n in drafts]
        ok = (got == want and all(h.docstatus == 0 and h.purpose == "Material Transfer" and h.from_warehouse == W1 and h.to_warehouse in (W2, W3)
                                  for h in heads))
        return ok, f"got {[(r[0][-14:], r[2][-12:], r[3]) for r in got]} want {[(r[0][-14:], r[2][-12:], r[3]) for r in want]}"
    check("t23_drafts_have_the_planned_items_qtys_source_target", drafts_match)

    def sizes_match():
        by = {}
        for it, _s, tgt, q in t23_rows(drafts):
            by[(size_of.get(it), tgt)] = by.get((size_of.get(it), tgt), 0) + q
        want = {}
        for ln in plan["lines"]:
            for b, n in ln["alloc"].items():
                if b != W1:
                    want[(ln["size"], b)] = want.get((ln["size"], b), 0) + n
        return by == want and len({k[0] for k in by}) >= 2, f"{sorted(by.items())}"
    check("t23_drafts_carry_each_size_share_of_the_plan", sizes_match)
    check("t23_approval_logged_once", lambda: (t23_approvals(PRB) == 1, str(t23_approvals(PRB))))
    check("t23_no_cost_or_price_in_the_approval", lambda: (not money_keys(res), str(money_keys(res))))
    check("t23_drafts_not_pending_before_submit", lambda: (all(not frappe.db.get_value("Stock Entry", n, "paris_receipt_status") for n in drafts), ""))
    check("t23_nothing_moves_before_the_sender_submits", lambda: (t23_stock(items, whs) == st0, f"{t23_stock(items, whs)[1]} vs {st0[1]} ledger rows"))

    # ---------------------------------------------------------------- a second approval makes no second set of drafts
    check("t23_second_approval_same_hash_refused", lambda: raises(lambda: as_user(OWNER, lambda: Z.approve_split(PRB, hb)), "SZC_DONE"))
    frappe.db.rollback()
    check("t23_second_approval_fresh_hash_refused", lambda: raises(lambda: as_user(OWNER, lambda: Z.approve_split(PRB, Z.get_split(PRB)["plan_hash"])), "SZC_DONE"))
    frappe.db.rollback()
    check("t23_second_approval_made_no_second_set", lambda: (t23_drafts(PRB) == drafts and t23_approvals(PRB) == 1, str(t23_drafts(PRB))))

    # ---------------------------------------------------------------- D-075: only the SENDING keeper submits; then the stock moves as planned
    w2_draft = [n for n in drafts if frappe.db.get_value("Stock Entry", n, "to_warehouse") == W2]
    check("t23_receiving_keeper_cannot_submit", lambda: (bool(w2_draft), "no draft to W2") if not w2_draft else refused(lambda: t23_submit(K["k2"], w2_draft[0])))
    frappe.db.rollback()
    check("t23_receipt_branch_manager_cannot_submit", lambda: refused(lambda: t23_submit(U["mgr1"], drafts[0])))
    frappe.db.rollback()
    check("t23_refused_submits_moved_nothing", lambda: (t23_stock(items, whs) == st0 and all(frappe.db.get_value("Stock Entry", n, "docstatus") == 0 for n in drafts), ""))

    def sender_submits():
        for n in drafts:
            t23_submit(K["k1"], n)
        frappe.db.commit()
        st = [frappe.db.get_value("Stock Entry", n, ["docstatus", "paris_receipt_status"]) for n in drafts]
        return all(tuple(x) == (1, "Pending") for x in st), str(st)
    check("t23_sending_keeper_submits_and_receipt_is_pending", sender_submits)

    def moved_as_planned():
        bins, sle = t23_stock(items, whs)
        want = dict(st0[0])
        rows = t23_planned(plan)
        for it, src, tgt, q in rows:
            want[(it, src)] -= q
            want[(it, tgt)] += q
        return bins == want and sle == st0[1] + 2 * len(rows), f"{[(k[0][-14:], k[1][-12:], v) for k, v in sorted(bins.items()) if v != st0[0][k]]} sle {sle - st0[1]}"
    check("t23_stock_moves_as_planned_after_the_submit", moved_as_planned)

    def receiver_confirms():
        from paris_erp import stock_transfer
        if not w2_draft:
            return False, "no draft to W2"
        r = as_user(U["mgr2"], lambda: stock_transfer.confirm_receipt(w2_draft[0]))
        frappe.db.commit()
        return r["status"] == "Received", str(r)[:200]
    check("t23_receiving_branch_confirms", receiver_confirms)
    check("t23_approval_after_the_submit_still_refused", lambda: raises(lambda: as_user(OWNER, lambda: Z.approve_split(PRB, Z.get_split(PRB)["plan_hash"])), "SZC_DONE"))
    frappe.db.rollback()
    check("t23_no_new_drafts_after_the_submit", lambda: (t23_drafts(PRB) == drafts and t23_approvals(PRB) == 1, str(t23_drafts(PRB))))

    # ---------------------------------------------------------------- two approvals of one receipt at the same moment (two connections)
    PRC = t23_receipt(X["sup"], W1, [(I["SBLK"], 9), (I["MBLK"], 22), (I["LBLK"], 10)], X["season"])
    frappe.db.commit()
    spc = as_user(OWNER, lambda: Z.get_split(PRC))
    frappe.db.commit()
    site, sites_path = frappe.local.site, frappe.local.sites_path
    gate, res2 = threading.Barrier(2), [None, None]

    def go(k):
        frappe.init(site=site, sites_path=sites_path)
        frappe.connect()
        try:
            from paris_erp import size_curve as Zt
            frappe.set_user(OWNER)
            frappe.db.sql("select count(*) from `tabPARIS Audit Log` where event = 'size_split_approved'")    # read before the race, as a request does
            gate.wait(60)
            r = Zt.approve_split(PRC, spc["plan_hash"])
            frappe.db.commit()
            res2[k] = ("ok", len(r["transfers"]))
        except Exception as e:  # noqa: BLE001
            try:
                frappe.db.rollback()
            except Exception:  # noqa: BLE001
                pass
            res2[k] = ("refused", _err(e)[:200])
        finally:
            frappe.destroy()
    ts = [threading.Thread(target=go, args=(k,)) for k in (0, 1)]
    [t.start() for t in ts]
    [t.join(240) for t in ts]
    frappe.db.commit()          # a fresh snapshot for the main connection

    def one_set():
        oks = [x for x in res2 if x and x[0] == "ok"]
        dc = t23_drafts(PRC)
        return (len(oks) == 1 and t23_approvals(PRC) == 1 and len(dc) == len(spc["plan"]["transfers"]) and t23_rows(dc) == t23_planned(spc["plan"]),
                f"results {res2} drafts {len(dc)} approvals {t23_approvals(PRC)}")
    check("t23_two_approvals_at_once_make_one_set", one_set)
    # added after the red run 49908504807 (a new check, nothing weakened): the request that loses the race gets the clean [SZC_DONE], not a 500
    check("t23_concurrent_loser_refused_cleanly", lambda: (sum(1 for x in res2 if x and x[0] == "refused" and "SZC_DONE" in x[1]) == 1, str(res2)))

    # ---------------------------------------------------------------- an allowed approver other than the owner: the chain-wide stock grant holder
    PRD = t23_receipt(X["sup"], W1, [(I["SBLK"], 9), (I["LBLK"], 10)], X["season"])
    frappe.db.commit()
    spd = as_user(K["hold"], lambda: Z.get_split(PRD))

    def holder_approves():
        r = as_user(K["hold"], lambda: Z.approve_split(PRD, spd["plan_hash"]))
        frappe.db.commit()
        dd = t23_drafts(PRD)
        return (len(dd) == len(spd["plan"]["transfers"]) == len(r["transfers"]) and t23_rows(dd) == t23_planned(spd["plan"])
                and all(frappe.db.get_value("Stock Entry", n, "docstatus") == 0 for n in dd)), str(dd)
    check("t23_chain_grant_holder_approval_makes_the_drafts", holder_approves)
    check("t23_holder_cannot_submit_another_branch_transfer", lambda: refused(lambda: t23_submit(K["hold"], t23_drafts(PRD)[0])) if t23_drafts(PRD) else (False, "no draft"))
    frappe.db.rollback()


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
