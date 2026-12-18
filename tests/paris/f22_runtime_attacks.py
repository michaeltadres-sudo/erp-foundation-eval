"""F22 (D-085) automatic purchase order suggestions on a real site: run by paris-features.yml as one module in `bench --site frontend console`
(fake data only, TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: real purchase receipts, sales invoices, a stock transfer into a transit warehouse, an open purchase order, a POS invoice not yet
consolidated; the suggested quantity per item / size (velocity over N weeks x (lead time + cover), min from the item's reorder rows, stock + in
transit + open orders subtracted), the supplier (item default, else the last purchase), the season (ended: nothing), dead stock excluded, an item
with no supplier listed but never drafted; the daily "when needed" run (only the lines at the reorder point) and the weekly run (owner day), once
per day, an open PARIS draft never duplicated, the owner alerted (desk + WhatsApp Pending, no figure), nothing sent to a supplier, nothing
submitted; the draft mark cannot be added or removed by hand; approval (submit) is the owner's (D-097 APO-APPROVE: Block / Ask / Grant), no
change after approval; the Excel per supplier (Arabic, right to left, cost columns for cost readers only); the owner's settings (owner only,
ranges, logged); scope (cashier, plain user, non-owner System Manager, accounts manager by default: nothing; a branch manager: his branch's rows
only, never another branch, never cost, never the chain drafts or the Excel even with a Grant; D-097 Grant / Ask / Block per person, a cost Block
for a cost reader); D-036 with an owner designated.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import io
import json
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, getdate, nowdate

SYS = "paris_f22"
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
    email = f"f22.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F22 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key, wtype=None):
    d = {"doctype": "Warehouse", "warehouse_name": f"F22 {key} {TAG}", "company": COMPANY}
    if wtype:
        d["warehouse_type"] = wtype
    w = frappe.get_doc(d)
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F22 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F22 purchase suggestion profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def buy(sup, wh, lines, day, season):
    pr = frappe.get_doc({"doctype": "Purchase Receipt", "supplier": sup, "company": COMPANY, "set_warehouse": wh, "set_posting_time": 1,
                         "posting_date": str(day), "posting_time": "09:00:00",
                         "items": [{"item_code": i, "qty": q, "rate": r, "price_list_rate": r, "warehouse": wh, "paris_season": s or season}
                                   for i, q, r, s in lines]})
    pr.insert(ignore_permissions=True)
    pr.submit()
    return pr.name


def sell(wh, lines, customer, day):
    si = frappe.get_doc({"doctype": "Sales Invoice", "customer": customer, "company": COMPANY, "update_stock": 1, "set_warehouse": wh,
                         "set_posting_time": 1, "posting_date": str(day), "posting_time": "12:00:00", "due_date": str(day),
                         "selling_price_list": "TEST RETAIL", "items": [{"item_code": i, "qty": q, "rate": 100, "warehouse": wh} for i, q in lines]})
    si.insert(ignore_permissions=True)
    si.submit()
    return si.name


def stock_entry(purpose, lines, day, transit=False):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": purpose, "purpose": purpose, "company": COMPANY, "set_posting_time": 1,
                         "posting_date": str(day), "posting_time": "10:00:00", "add_to_transit": 1 if transit else 0,
                         "items": [dict(x, conversion_factor=1) for x in lines]})
    se.insert(ignore_permissions=True)
    se.submit()
    return se.name


def rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F22 rule for run {TAG} ({action} {decision})"})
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
        doc.limit_change_reason = f"TEST F22 purchase suggestion settings change number {REASON_N[0]} for run {TAG}"
        doc.save()
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        return True
    return as_user(user, mk)


APO_FIELDS = ("apo_weekday", "apo_velocity_weeks", "apo_cover_weeks", "apo_default_lead_days", "apo_dead_days", "apo_daily_check",
              "apo_supplier_lead_days", "apo_receive_warehouse")


def line(res, item):
    r = [x for x in res.get("lines", []) if x["item_code"] == item]
    return r[0] if len(r) == 1 else None


def brow(res, branch, item):
    r = [x for x in res.get("branch_rows", []) if x["branch"] == branch and x["item_code"] == item]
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


def po_lines(name):
    return sorted((r.item_code, r.qty) for r in frappe.get_all("Purchase Order Item", filters={"parent": name}, fields=["item_code", "qty"]))


def excel(user, supplier, purchase_order=None):
    def go():
        frappe.local.response = frappe._dict()
        from paris_erp import auto_po as AP
        AP.download_excel(supplier=supplier, purchase_order=purchase_order)
        return dict(frappe.local.response)
    resp = as_user(user, go)
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(resp["filecontent"]))
    ws = wb.worksheets[0]
    cells = [[c.value for c in row] for row in ws.iter_rows()]
    return resp, ws, cells


def run():
    from paris_erp import owner as OW
    from paris_erp import auto_po as AP
    frappe.set_user("Administrator")
    _info(f"start run {TAG}")
    raw_had = {f: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,)) for f in APO_FIELDS}
    rules = []
    try:
        _run(AP, OW, rules)
    finally:
        for n in rules:
            try:
                drop_rule(OW.owner_account() or "Administrator", n)
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        for f in APO_FIELDS:
            if raw_had[f]:
                frappe.db.set_single_value("PARIS Settings", f, raw_had[f][0][0], update_modified=False)
            else:
                frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        _info("settings restored")


def _run(AP, OW, rules):
    L = AP.L
    today = getdate(nowdate())
    def D(n):
        return add_days(today, -n)
    # ---------------------------------------------------------------- setup
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F22 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    SA = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F22 SA {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    SB = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F22 SB {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    G = frappe.get_doc({"doctype": "Item Group", "item_group_name": f"F22 G {TAG}", "parent_item_group": "All Item Groups", "is_group": 0}).insert(ignore_permissions=True).name
    seasons = []
    for start, end in ((D(90), add_days(today, 60)), (D(200), D(3))):
        for _i in range(40):
            y = 2050 + secrets.randbelow(49)
            if not frappe.db.exists("PARIS Season", f"Summer {y}") and f"Summer {y}" not in seasons:
                seasons.append(frappe.get_doc({"doctype": "PARIS Season", "season_type": "Summer", "year": y, "season_name": f"Summer {y}",
                                               "start_date": str(start), "end_date": str(end), "enabled": 1}).insert(ignore_permissions=True).name)
                break
    season, ended = seasons
    if not frappe.db.exists("Warehouse Type", "Transit"):
        frappe.get_doc({"doctype": "Warehouse Type", "name": "Transit"}).insert(ignore_permissions=True)
    W1, W2, W3 = (make_warehouse(k) for k in ("W1", "W2", "W3"))
    STORE = make_warehouse("STORE")
    TR = make_warehouse("TR", "Transit")
    SZ = frappe.get_doc({"doctype": "Item Attribute", "attribute_name": f"F22 Size {TAG}",
                         "item_attribute_values": [{"attribute_value": v, "abbr": v} for v in ("S", "M", "L", "XL", "XXL", "3XL")]}).insert(ignore_permissions=True).name
    T = frappe.get_doc({"doctype": "Item", "item_code": f"TEST-F22-T-{TAG}", "item_name": f"TEST F22 T {TAG}", "item_group": G, "stock_uom": "Nos",
                        "is_stock_item": 1, "has_variants": 1, "variant_based_on": "Item Attribute", "paris_season": season,
                        "attributes": [{"attribute": SZ}]}).insert(ignore_permissions=True).name
    I = {}
    spec = {"X": ("S", SA, season, None), "Y": ("M", None, season, None), "Z": ("L", SA, season, (W1, 5, 5)), "Q": ("XL", SA, ended, None),
            "R": ("XXL", SB, season, (W2, 4, 6)), "P": ("3XL", None, season, None)}
    for key, (sz, sup, ssn, reorder) in spec.items():
        code = f"TEST-F22-{key}-{TAG}"
        d = {"doctype": "Item", "item_code": code, "item_name": code, "variant_of": T, "item_group": G, "stock_uom": "Nos", "is_stock_item": 1,
             "valuation_rate": 999, "paris_season": ssn, "attributes": [{"attribute": SZ, "attribute_value": sz}]}
        if sup:
            d["item_defaults"] = [{"company": COMPANY, "default_supplier": sup}]
        if reorder:
            d["reorder_levels"] = [{"warehouse": reorder[0], "warehouse_reorder_level": reorder[1], "warehouse_reorder_qty": reorder[2],
                                    "material_request_type": "Purchase"}]
        frappe.get_doc(d).insert(ignore_permissions=True)
        I[key] = code
    U = {"mgr1": make_user("mgr1", ["PARIS Branch Manager"]), "mgr2": make_user("mgr2", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]), "plain": make_user("plain", []),
         "acct": make_user("acct", ["Accounts Manager"]), "owner_t": make_user("ownr", ["System Manager"]), "posu": make_user("posu", ["PARIS Cashier"]),
         "pm": make_user("pm", ["Purchase Manager", "Purchase User"]), "buyer": make_user("buyer", ["Purchase User"])}
    make_profile("P1", W1, [U["cashier"], U["mgr1"]], cust)
    make_profile("P2", W2, [U["mgr2"]], cust)
    P3 = make_profile("P3", W3, [U["posu"]], cust)
    OWNER = OW.owner_account() or "Administrator"
    for f, v in (("apo_weekday", "Wednesday"), ("apo_velocity_weeks", 4), ("apo_cover_weeks", 1), ("apo_default_lead_days", 7), ("apo_dead_days", 60),
                 ("apo_daily_check", 1), ("apo_supplier_lead_days", ""), ("apo_receive_warehouse", STORE)):
        frappe.db.set_single_value("PARIS Settings", f, v, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    # X: SA by item default, 12 sold in 4 weeks (3 a week), 1 left in W1, 1 in transit, 2 on an open order -> target 6, suggest 2 (not at the point)
    # Y: SB from the last purchase, 6 sold (1.5 a week), none left -> suggest 3, at the reorder point
    # Z: min 5 in W1, 3 on hand, never sold -> dead; Q: season ended; R: SB, min 4 / max 10, 1 sold -> suggest 4 at the point
    # P: no supplier (stock from a material receipt), 5 sold, 1 left in W3 -> suggest 2, listed, never drafted
    buy(SA, W1, [(I["Z"], 3, 20, None)], D(100), season)
    buy(SA, W1, [(I["Q"], 10, 25, ended)], D(150), season)
    buy(SA, W1, [(I["X"], 10, 40, None)], D(60), season)
    buy(SA, W2, [(I["X"], 4, 40, None)], D(60), season)
    buy(SB, W1, [(I["Y"], 6, 50, None)], D(50), season)
    buy(SB, W2, [(I["R"], 1, 30, None)], D(30), season)
    stock_entry("Material Receipt", [{"item_code": I["P"], "qty": 5, "t_warehouse": W1, "basic_rate": 30},
                                     {"item_code": I["P"], "qty": 1, "t_warehouse": W3, "basic_rate": 30}], D(40))
    sell(W1, [(I["X"], 8)], cust, D(12))
    sell(W1, [(I["Q"], 6)], cust, D(10))
    sell(W1, [(I["Y"], 6)], cust, D(8))
    sell(W2, [(I["X"], 4)], cust, D(6))
    sell(W1, [(I["P"], 5)], cust, D(5))
    sell(W2, [(I["R"], 1)], cust, D(3))
    se_tr = None
    try:
        se_tr = stock_entry("Material Transfer", [{"item_code": I["X"], "qty": 1, "s_warehouse": W1, "t_warehouse": TR}], D(2), transit=True)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"transfer into the transit warehouse failed ({_err(e)[:200]})")
    po = frappe.get_doc({"doctype": "Purchase Order", "supplier": SA, "company": COMPANY, "transaction_date": str(today),
                         "schedule_date": str(add_days(today, 7)), "set_warehouse": STORE,
                         "items": [{"item_code": I["X"], "qty": 2, "rate": 40, "warehouse": STORE, "schedule_date": str(add_days(today, 7))}]})
    po.insert(ignore_permissions=True)
    po.submit()
    frappe.db.commit()
    _info(f"branches {W1} {W2} {W3}; store {STORE}; transit {TR} ({se_tr}); season {season}; ended {ended}; owner={'designated' if OW.owner_account() else 'Administrator'}")
    check("setup_transfer_into_transit", lambda: (bool(se_tr), str(se_tr)))

    # ---------------------------------------------------------------- the list, as the owner
    res = as_user(OWNER, lambda: AP.get_suggestions())
    x, y, z, q, r, p = (line(res, I[k]) for k in ("X", "Y", "Z", "Q", "R", "P"))
    _info("lines " + str([(v["item_code"][-12:], v["reason"], v["sold"], v["available"], v["suggested"]) for v in res["lines"] if v["item_code"] in I.values()]))
    check("x_sales_velocity_over_n_weeks", lambda: (x and x["sold"] == 12 and x["velocity"] == 3 and x["weeks"] == 4, str(x)[:300]))
    check("x_stock_transit_open_order", lambda: (x and x["on_hand"] == 1 and x["in_transit"] == 1 and x["on_order"] == 2, str(x)[:300]))
    check("x_suggested_two", lambda: (x and x["target"] == 6 and x["suggested"] == 2 and x["reason"] == "ORDER" and not x["at_reorder_point"], str(x)[:300]))
    check("x_size_and_supplier_from_item_default", lambda: (x and x["size"] == "S" and x["supplier"] == SA, str(x)[:200]))
    check("y_supplier_from_last_purchase", lambda: (y and y["supplier"] == SB and y["suggested"] == 3 and y["at_reorder_point"], str(y)[:300]))
    check("z_dead_stock_excluded", lambda: (z and z["reason"] == "DEAD" and z["suggested"] == 0 and z["min_qty"] == 5, str(z)[:300]))
    check("q_season_ended_excluded", lambda: (q and q["reason"] == "SEASON_ENDED" and q["suggested"] == 0, str(q)[:300]))
    check("r_min_max_from_reorder_rows", lambda: (r and r["min_qty"] == 4 and r["max_qty"] == 10 and r["suggested"] == 4 and r["at_reorder_point"], str(r)[:300]))
    check("p_no_supplier_listed", lambda: (p and p["no_supplier"] and p["suggested"] == 2, str(p)[:300]))
    check("rate_is_the_last_purchase_from_the_supplier", lambda: (x and x["rate"] == 40 and x["amount"] == 80 and y["rate"] == 50, ""))
    check("rate_is_not_item_valuation_rate", lambda: (x and x["rate"] != 999, ""))
    def read_only():
        cnt = ("Purchase Order", "Stock Ledger Entry", "Stock Entry", "Item Price", "Material Request")
        before = [frappe.db.count(c) for c in cnt]
        as_user(OWNER, lambda: AP.get_suggestions())
        return before == [frappe.db.count(c) for c in cnt], str(before)
    check("the_list_writes_nothing", read_only)
    check("list_argument_refused", lambda: raises(lambda: as_user(OWNER, lambda: AP.get_suggestions(supplier=["like", "%"])), "BAD_PAYLOAD"))
    check("supplier_filter_positive_control", lambda: ({v["supplier"] for v in as_user(OWNER, lambda: AP.get_suggestions(supplier=SB))["lines"]} == {SB}, ""))

    # ---------------------------------------------------------------- a POS invoice not yet consolidated is a sale
    def pos_sale():
        from paris_erp import pos_guard
        from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
        cash = get_bank_cash_account("Cash", COMPANY).get("account")
        op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": f"{today} 00:00:01", "posting_date": str(today), "company": COMPANY,
                             "pos_profile": P3, "user": U["posu"], "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]})
        op.insert(ignore_permissions=True)
        op.submit()
        if frappe.db.get_single_value("POS Settings", "invoice_type") == "Sales Invoice":
            frappe.db.set_single_value("POS Settings", "invoice_type", "POS Invoice")
        inv = frappe.get_doc({"doctype": "POS Invoice", "company": COMPANY, "customer": cust, "pos_profile": P3, "is_pos": 1, "set_posting_time": 1,
                              "posting_date": str(today), "selling_price_list": "TEST RETAIL", "update_stock": 1,
                              "items": [{"item_code": I["P"], "qty": 1, "rate": 100, "price_list_rate": 100, "warehouse": W3}],
                              "payments": [{"mode_of_payment": "Cash", "amount": 100, "account": cash, "default": 1}]})
        with pos_guard.cashier_api():
            inv.insert(ignore_permissions=True)
            inv.submit()
        return inv.name
    inv_type0 = frappe.db.get_single_value("POS Settings", "invoice_type")
    try:
        pinv = pos_sale()
        frappe.db.set_single_value("POS Settings", "invoice_type", inv_type0)
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        pinv = None
        _info(f"no POS Invoice could be made in the console on this site ({_err(e)[:200]})")
        check("pending_pos_query_runs_on_this_schema", lambda: (AP._pending_pos([I["P"]], today, today) == [], ""))
    if pinv:
        p2 = line(as_user(OWNER, lambda: AP.get_suggestions()), I["P"])
        check("pending_pos_invoice_is_a_sale", lambda: (p2 and p2["sold"] == 6 and p2["on_hand"] == 0 and p2["suggested"] == 3, str(p2)[:300]))
        frappe.db.set_value("POS Invoice", pinv, "consolidated_invoice", f"SIM-{TAG}", update_modified=False)      # simulated consolidation
        p3 = line(as_user(OWNER, lambda: AP.get_suggestions()), I["P"])
        check("consolidated_pos_invoice_not_counted_from_pos", lambda: (p3 and p3["sold"] == 5, str(p3)[:200]))
        frappe.db.rollback()

    # ---------------------------------------------------------------- the daily "when needed" run, the weekly run
    far = add_days(today, 7 * (3000 + secrets.randbelow(2000)))
    far2 = add_days(far, 1)
    owner_mobile = frappe.db.get_value("User", OWNER, "mobile_no") or "(no phone on file)"
    sent0 = (frappe.db.count("Email Queue"), frappe.db.count("Communication", {"reference_doctype": "Purchase Order"}))
    daily = AP.run_auto("daily", far)
    frappe.db.commit()
    dpo = {d["supplier"]: d["purchase_order"] for d in (daily or {}).get("drafts", []) if d["supplier"] in (SA, SB)}
    check("daily_run_drafts_only_suppliers_at_the_reorder_point", lambda: (sorted(dpo) == [SB], str(daily)[:300]))
    check("daily_draft_has_only_the_lines_at_the_point", lambda: (SB in dpo and po_lines(dpo[SB]) == sorted([(I["R"], 4), (I["Y"], 3)]), str(dpo.get(SB) and po_lines(dpo[SB]))))
    dmeta = frappe.db.get_value("Purchase Order", dpo.get(SB), ["docstatus", "paris_auto_po", "set_warehouse", "supplier"], as_dict=True) if dpo.get(SB) else None
    check("daily_draft_is_a_draft_marked_to_the_store", lambda: (dmeta and dmeta.docstatus == 0 and dmeta.paris_auto_po == f"daily:{far}" and dmeta.set_warehouse == STORE, str(dmeta)))
    check("daily_draft_rates_from_last_purchase", lambda: (SB in dpo and sorted(frappe.get_all("Purchase Order Item", filters={"parent": dpo[SB]}, pluck="rate")) == [30, 50], ""))
    msg = frappe.db.get_value("PARIS WhatsApp Message", daily.get("whatsapp"), ["status", "phone", "message", "customer_name"], as_dict=True) if daily and daily.get("whatsapp") else None
    check("owner_whatsapp_queued_pending", lambda: (msg and msg.status == "Pending" and msg.phone == owner_mobile and msg.customer_name == OWNER, str(msg)[:200]))
    check("owner_whatsapp_has_no_figure", lambda: (msg and str(far) in msg.message and not any(ch.isdigit() for ch in msg.message.replace(str(far), "")), msg and msg.message[:200]))
    check("owner_desk_alert", lambda: bool(frappe.db.exists("Notification Log", {"for_user": OWNER, "subject": ["like", f"%{far}%"]})))
    check("daily_run_once_per_day", lambda: (AP.run_auto("daily", far) is None and frappe.db.count("Purchase Order", {"paris_auto_po": f"daily:{far}"}) == 1, ""))
    weekly = AP.run_auto("weekly", far2)
    frappe.db.commit()
    wpo = {d["supplier"]: d["purchase_order"] for d in (weekly or {}).get("drafts", []) if d["supplier"] in (SA, SB)}
    wskip = {s["supplier"]: s["why"] for s in (weekly or {}).get("skipped", [])}
    check("weekly_run_drafts_every_supplier_with_a_need", lambda: (sorted(wpo) == [SA] and po_lines(wpo[SA]) == [(I["X"], 2)], str(weekly)[:300]))
    check("open_draft_never_duplicated", lambda: (wskip.get(SB) == "DRAFT_EXISTS", str(wskip)))
    check("no_supplier_never_drafted", lambda: (not frappe.db.exists("Purchase Order Item", {"item_code": I["P"]}) and I["P"] in json.dumps(weekly.get("unassigned")), str(weekly.get("unassigned"))[:200]))
    check("dead_and_ended_never_drafted", lambda: (not frappe.db.exists("Purchase Order Item", {"item_code": ["in", [I["Z"], I["Q"]]]}), ""))
    check("nothing_sent_to_a_supplier", lambda: ((frappe.db.count("Email Queue"), frappe.db.count("Communication", {"reference_doctype": "Purchase Order"})) == sent0, str(sent0)))
    check("nothing_submitted_automatically", lambda: (frappe.db.count("Purchase Order", {"paris_auto_po": ["is", "set"], "docstatus": 1, "supplier": ["in", [SA, SB]]}) == 0, ""))
    man = as_user(OWNER, lambda: AP.make_drafts())
    mine = [d for d in man["drafts"] if d["supplier"] in (SA, SB)]
    check("manual_drafts_skip_open_drafts", lambda: (not mine and {s["supplier"]: s["why"] for s in man["skipped"] if s["supplier"] in (SA, SB)} == {SA: "DRAFT_EXISTS", SB: "DRAFT_EXISTS"}, str(man)[:300]))
    res2 = as_user(OWNER, lambda: AP.get_suggestions())
    check("list_shows_the_open_drafts", lambda: (res2["drafts"].get(SA) == [wpo.get(SA)] and res2["drafts"].get(SB) == [dpo.get(SB)], str(res2["drafts"])[:200]))
    check("weekly_job_is_a_paris_scheduler_event", lambda: ("paris_erp.auto_po.scheduled_daily" in json.dumps(frappe.get_hooks("scheduler_events", app_name="paris_erp")), ""))
    check("owner_day_is_the_weekly_run", lambda: (AP.kind_for(today) == L.run_kind(today, AP.settings()) and L.run_kind(today, dict(AP.settings(), apo_weekday=L.WEEKDAYS[today.weekday()])) == "weekly", ""))

    # ---------------------------------------------------------------- the Excel per supplier
    resp, ws, cells = excel(OWNER, SA)
    flat = [c for row in cells for c in row if c is not None]
    hdr = next((row for row in cells if "الكمية المقترحة" in row), [])
    xrow = next((row for row in cells if I["X"] in row), [])
    check("excel_is_an_xlsx_file", lambda: (resp.get("type") == "binary" and str(resp.get("filename", "")).endswith(".xlsx"), str(resp.get("filename"))))
    check("excel_right_to_left_arabic", lambda: (ws.sheet_view.rightToLeft is True and "الموديل" in hdr and any(SA in str(c) for c in flat), str(hdr)[:200]))
    check("excel_owner_sees_cost_columns", lambda: ("السعر" in hdr and "القيمة" in hdr, ""))
    check("excel_row_suggested_qty", lambda: (bool(xrow) and xrow[hdr.index("الكمية المقترحة")] == 2, str(xrow)[:200]))

    # ---------------------------------------------------------------- the draft mark, approval, no change after approval
    def pm_clear_mark():
        doc = frappe.get_doc("Purchase Order", dpo[SB])
        doc.paris_auto_po = None
        doc.save()
    check("mark_cannot_be_removed_by_hand", lambda: as_user(U["pm"], lambda: raises(pm_clear_mark, "APO_MARK")))
    frappe.db.rollback()
    def pm_fake_draft(mark):
        doc = frappe.get_doc({"doctype": "Purchase Order", "supplier": SA, "company": COMPANY, "transaction_date": str(today), "schedule_date": str(add_days(today, 7)),
                              "set_warehouse": STORE, "paris_auto_po": mark,
                              "items": [{"item_code": I["X"], "qty": 1, "rate": 40, "warehouse": STORE, "schedule_date": str(add_days(today, 7))}]})
        doc.insert()
        return doc.name
    check("mark_cannot_be_added_by_hand", lambda: as_user(U["pm"], lambda: raises(lambda: pm_fake_draft(f"weekly:{far2}"), "APO_MARK")))
    frappe.db.rollback()
    check("plain_purchase_order_positive_control", lambda: as_user(U["pm"], lambda: bool(pm_fake_draft(None))))
    frappe.db.rollback()
    def owner_edit():
        doc = frappe.get_doc("Purchase Order", dpo[SB])
        for it in doc.items:
            if it.item_code == I["R"]:
                it.qty = 5
        doc.flags.ignore_permissions = True
        doc.save()
        return sorted((i.item_code, i.qty) for i in doc.items) == sorted([(I["R"], 5), (I["Y"], 3)])
    check("owner_edits_the_draft", lambda: as_user(OWNER, owner_edit))
    frappe.db.commit()
    def submit(name):
        doc = frappe.get_doc("Purchase Order", name)
        doc.flags.ignore_permissions = True
        doc.submit()
        return frappe.db.get_value("Purchase Order", name, "docstatus") == 1
    check("purchase_manager_cannot_approve_by_default", lambda: as_user(U["pm"], lambda: refused(lambda: submit(dpo[SB]), "NOT_ALLOWED")))
    frappe.db.rollback()
    ra = rule(OWNER, U["pm"], "APO-APPROVE", "Ask")
    rules.append(ra)
    check("ask_rule_sends_the_approval_to_the_owner", lambda: as_user(U["pm"], lambda: refused(lambda: submit(dpo[SB]), "ASK_OWNER")))
    frappe.db.rollback()
    drop_rule(OWNER, ra)
    rules.remove(ra)
    check("owner_approves_the_draft", lambda: as_user(OWNER, lambda: submit(dpo[SB])))
    frappe.db.commit()
    check("approval_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "auto_po_approved", "reference_name": dpo[SB]}, limit=1)))
    def edit_after():
        doc = frappe.get_doc("Purchase Order", dpo[SB])
        doc.items[0].qty = 99
        doc.flags.ignore_permissions = True
        doc.save()
    check("no_change_after_approval", lambda: as_user(OWNER, lambda: raises(edit_after)))
    frappe.db.rollback()
    def clear_after():
        doc = frappe.get_doc("Purchase Order", dpo[SB])
        doc.paris_auto_po = None
        doc.flags.ignore_permissions = True
        doc.save()
    check("mark_not_removed_after_approval", lambda: as_user(OWNER, lambda: raises(clear_after)))
    frappe.db.rollback()
    check("approved_lines_unchanged", lambda: (po_lines(dpo[SB]) == sorted([(I["R"], 5), (I["Y"], 3)]) and frappe.db.get_value("Purchase Order", dpo[SB], "paris_auto_po") == f"daily:{far}", ""))
    _r2, _ws2, pcells = excel(OWNER, None, purchase_order=dpo[SB])
    phdr = next((row for row in pcells if "الكمية المقترحة" in row), [])
    prows = sorted((row[phdr.index("الصنف")], row[phdr.index("الكمية المقترحة")]) for row in pcells if row and phdr and row[phdr.index("الصنف")] in (I["Y"], I["R"]))
    check("excel_of_the_approved_order_has_the_owner_edits", lambda: (prows == sorted([(I["R"], 5), (I["Y"], 3)]), str(prows)))
    y2 = line(as_user(OWNER, lambda: AP.get_suggestions()), I["Y"])
    check("approved_order_counts_as_on_order", lambda: (y2 and y2["on_order"] == 3 and y2["suggested"] == 0, str(y2)[:200]))
    rg = rule(OWNER, U["pm"], "APO-APPROVE", "Grant")
    rules.append(rg)
    check("owner_grants_approval_to_a_person", lambda: as_user(U["pm"], lambda: submit(wpo[SA])))
    frappe.db.commit()
    drop_rule(OWNER, rg)
    rules.remove(rg)

    # ---------------------------------------------------------------- the owner's settings
    check("system_manager_cannot_change_settings", lambda: refused(lambda: save_settings(U["sysmgr"], apo_cover_weeks=2)))
    def sysmgr_direct():
        doc = frappe.get_doc("PARIS Settings")
        doc.apo_cover_weeks = 2
        return as_user(U["sysmgr"], lambda: refused(lambda: AP.validate_settings(doc), "OWNER_ONLY"))
    check("system_manager_refused_by_the_apo_guard_itself", sysmgr_direct)
    check("branch_manager_cannot_change_settings", lambda: as_user(U["mgr1"], lambda: raises(lambda: save_settings(U["mgr1"], apo_cover_weeks=2))))
    check("bad_weeks_refused", lambda: raises(lambda: save_settings(OWNER, apo_velocity_weeks=0), "BAD_PAYLOAD"))
    check("bad_weekday_refused", lambda: raises(lambda: save_settings(OWNER, apo_weekday="Funday")))
    check("unknown_supplier_lead_refused", lambda: raises(lambda: save_settings(OWNER, apo_supplier_lead_days=f"NO SUCH SUP {TAG} | 5"), "BAD_PAYLOAD"))
    check("unknown_warehouse_refused", lambda: raises(lambda: save_settings(OWNER, apo_receive_warehouse=f"NO SUCH WH {TAG}")))
    check("owner_sets_two_weeks_cover", lambda: save_settings(OWNER, apo_cover_weeks=2))
    frappe.db.commit()
    check("settings_change_logged_with_reason", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "limit_change", "details": ["like", "%apo_cover_weeks%"],
                                                                                                         "reason": ["like", f"%{TAG}%"]}, limit=1)))
    x3 = line(as_user(OWNER, lambda: AP.get_suggestions()), I["X"])
    check("owner_cover_setting_applies", lambda: (x3 and x3["horizon_days"] == 21 and x3["target"] == 9, str(x3)[:200]))
    check("owner_supplier_lead_time", lambda: save_settings(OWNER, apo_cover_weeks=1, apo_supplier_lead_days=f"{SA} | 14"))
    frappe.db.commit()
    x4 = line(as_user(OWNER, lambda: AP.get_suggestions()), I["X"])
    check("supplier_lead_time_applies", lambda: (x4 and x4["lead_days"] == 14 and x4["target"] == 9, str(x4)[:200]))
    check("owner_clears_lead_times", lambda: save_settings(OWNER, apo_supplier_lead_days=""))
    frappe.db.commit()

    # ---------------------------------------------------------------- who sees what
    for who in ("cashier", "plain", "sysmgr", "acct"):
        check(f"{who}_refused_list", lambda who=who: as_user(U[who], lambda: refused(lambda: AP.get_suggestions(), "NOT_ALLOWED")))
    check("cashier_refused_drafts", lambda: as_user(U["cashier"], lambda: refused(lambda: AP.make_drafts(), "NOT_ALLOWED")))
    check("cashier_refused_excel", lambda: as_user(U["cashier"], lambda: refused(lambda: AP.download_excel(supplier=SA), "NOT_ALLOWED")))
    check("cashier_cannot_read_a_draft_order", lambda: (not frappe.has_permission("Purchase Order", "read", doc=wpo[SA], user=U["cashier"]), ""))
    _info(f"branch manager ERPNext read of a purchase order: {bool(frappe.has_permission('Purchase Order', 'read', doc=wpo[SA], user=U['mgr1']))}")
    m1 = as_user(U["mgr1"], lambda: AP.get_suggestions())
    m1x = brow(m1, W1, I["X"])
    check("branch_manager_sees_his_branch_only", lambda: (bool(m1.get("branch_rows")) and {v["branch"] for v in m1["branch_rows"]} == {W1} and not m1.get("lines"), str(m1.get("scope"))))
    check("branch_manager_branch_row", lambda: (m1x and m1x["sold"] == 8 and m1x["on_hand"] == 1 and m1x["velocity"] == 2 and m1x["need"] == 1, str(m1x)[:200]))
    check("branch_manager_sees_no_cost_no_chain", lambda: (not money_keys(m1) and W2 not in json.dumps(m1, default=str) and SA not in json.dumps(m1, default=str)
                                                           and not m1.get("drafts"), str(money_keys(m1))))
    check("branch_manager_refused_another_branch", lambda: as_user(U["mgr1"], lambda: refused(lambda: AP.get_suggestions(branch=W2), "NOT_ALLOWED")))
    check("branch_manager_refused_drafts", lambda: as_user(U["mgr1"], lambda: refused(lambda: AP.make_drafts(), "NOT_ALLOWED")))
    check("branch_manager_refused_excel", lambda: as_user(U["mgr1"], lambda: refused(lambda: AP.download_excel(supplier=SA), "NOT_ALLOWED")))
    m2 = as_user(U["mgr2"], lambda: AP.get_suggestions())
    check("other_branch_manager_sees_none_of_w1", lambda: (bool(m2.get("branch_rows")) and {v["branch"] for v in m2["branch_rows"]} == {W2}, str(m2.get("scope"))))
    for act, fn in (("APO-DRAFT", lambda: AP.make_drafts()), ("APO-EXCEL", lambda: AP.download_excel(supplier=SA))):
        rgx = rule(OWNER, U["mgr1"], act, "Grant")
        rules.append(rgx)
        check(f"branch_manager_grant_{act.lower()}_never_opens_the_chain", lambda fn=fn: as_user(U["mgr1"], lambda: refused(fn, "NOT_ALLOWED")))
        drop_rule(OWNER, rgx)
        rules.remove(rgx)
    rc = rule(OWNER, U["mgr1"], "APO-COST", "Grant")
    rules.append(rc)
    check("cost_grant_never_opens_cost_to_branch_staff", lambda: (not money_keys(as_user(U["mgr1"], lambda: AP.get_suggestions())), ""))
    drop_rule(OWNER, rc)
    rules.remove(rc)
    rbw = rule(OWNER, U["mgr1"], "APO-VIEW", "Grant", branch=W2)
    rules.append(rbw)
    check("grant_for_a_branch_not_his_gives_nothing", lambda: ({v["branch"] for v in as_user(U["mgr1"], lambda: AP.get_suggestions())["branch_rows"]} == {W1}, ""))
    drop_rule(OWNER, rbw)
    rules.remove(rbw)
    rb = rule(OWNER, U["mgr1"], "APO-VIEW", "Block")
    rules.append(rb)
    check("owner_blocks_a_branch_manager", lambda: as_user(U["mgr1"], lambda: refused(lambda: AP.get_suggestions(), "NOT_ALLOWED")))
    drop_rule(OWNER, rb)
    rules.remove(rb)
    rk = rule(OWNER, U["mgr1"], "APO-VIEW", "Ask")
    rules.append(rk)
    check("ask_rule_sends_the_request_to_the_owner", lambda: as_user(U["mgr1"], lambda: refused(lambda: AP.get_suggestions(), "ASK_OWNER")))
    drop_rule(OWNER, rk)
    rules.remove(rk)
    check("unblocked_manager_sees_again", lambda: as_user(U["mgr1"], lambda: bool(AP.get_suggestions()["branch_rows"])))
    check("purchase_manager_blocked_by_default", lambda: as_user(U["pm"], lambda: refused(lambda: AP.get_suggestions(), "NOT_ALLOWED")))
    check("purchase_user_blocked_by_default", lambda: as_user(U["buyer"], lambda: refused(lambda: AP.get_suggestions(), "NOT_ALLOWED")))
    for act in ("APO-VIEW", "APO-EXCEL"):
        rules.append(rule(OWNER, U["pm"], act, "Grant"))
        rules.append(rule(OWNER, U["buyer"], act, "Grant"))
    pmr = as_user(U["pm"], lambda: AP.get_suggestions())
    check("owner_grants_the_view_purchase_manager_sees_chain_and_cost", lambda: (line(pmr, I["X"]) is not None and line(pmr, I["X"]).get("rate") == 40, ""))
    br = as_user(U["buyer"], lambda: AP.get_suggestions())
    check("owner_grants_the_view_purchase_user_sees_the_chain", lambda: (line(br, I["X"]) is not None, ""))
    check("granted_purchase_user_cannot_make_drafts", lambda: as_user(U["buyer"], lambda: refused(lambda: AP.make_drafts(), "NOT_ALLOWED")))
    rd = rule(OWNER, U["pm"], "APO-DRAFT", "Grant")
    rules.append(rd)
    pmd = as_user(U["pm"], lambda: AP.make_drafts(supplier=SB))
    check("owner_grants_drafting_to_a_purchase_manager", lambda: (isinstance(pmd, dict) and not pmd["drafts"], str(pmd)[:200]))
    drop_rule(OWNER, rd)
    rules.remove(rd)
    rcb = rule(OWNER, U["buyer"], "APO-COST", "Block")
    rules.append(rcb)
    check("owner_blocks_cost_for_a_cost_reader", lambda: (not money_keys(as_user(U["buyer"], lambda: AP.get_suggestions())), ""))
    _r, _ws, bcells = excel(U["buyer"], SA)
    bhdr = next((row for row in bcells if "الكمية المقترحة" in row), [])
    check("excel_without_cost_columns_for_a_cost_block", lambda: (bool(bhdr) and "السعر" not in bhdr and "القيمة" not in bhdr, str(bhdr)[:200]))
    drop_rule(OWNER, rcb)
    rules.remove(rcb)
    rv = rule(OWNER, U["acct"], "APO-VIEW", "Grant")
    rules.append(rv)
    check("owner_grants_the_view_to_an_accountant", lambda: (line(as_user(U["acct"], lambda: AP.get_suggestions()), I["X"]) is not None, ""))
    check("granted_view_is_not_drafting", lambda: as_user(U["acct"], lambda: refused(lambda: AP.make_drafts(), "NOT_ALLOWED")))
    check("make_drafts_is_post_only", lambda: (list(getattr(frappe, "allowed_http_methods_for_whitelisted_func", {}).get(AP.make_drafts) or []) == ["POST"], ""))
    check("nobody_sets_a_rule_but_the_owner", lambda: refused(lambda: rule(U["sysmgr"], U["mgr1"], "APO-VIEW", "Grant"), "OWNER_ONLY"))
    check("nobody_gives_himself_a_rule", lambda: raises(lambda: rule(OWNER, OWNER, "APO-VIEW", "Grant"), "BAD_PAYLOAD"))

    # ---------------------------------------------------------------- D-036: an owner designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_system_manager_refused", lambda: as_user(U["sysmgr"], lambda: refused(lambda: AP.get_suggestions(), "COMPANY_FIGURES")))
        check("d036_administrator_refused_list", lambda: refused(lambda: AP.get_suggestions(), "COMPANY_FIGURES"))
        check("d036_administrator_refused_drafts", lambda: refused(lambda: AP.make_drafts(), "COMPANY_FIGURES"))
        check("d036_administrator_refused_excel", lambda: refused(lambda: AP.download_excel(supplier=SA), "COMPANY_FIGURES"))
        if not had_owner:
            check("d036_owner_positive_control", lambda: as_user(U["owner_t"], lambda: line(AP.get_suggestions(), I["X"]) is not None))
        check("d036_branch_manager_still_sees_his_branch", lambda: as_user(U["mgr1"], lambda: {v["branch"] for v in AP.get_suggestions()["branch_rows"]} == {W1}))
        OWN = OW.owner_account()
        for who in ("Administrator", U["sysmgr"]):
            try:
                rg2 = rule(OWN, who, "APO-VIEW", "Grant")
            except Exception as e:  # noqa: BLE001
                _info(f"a Grant rule for {who} could not be made ({_err(e)[:160]})")
                rg2 = None
            if rg2:
                rules.append(rg2)
            key = "administrator" if who == "Administrator" else "system_manager"
            check(f"d036_grant_to_{key}_still_refused", lambda who=who: as_user(who, lambda: refused(lambda: AP.get_suggestions(), "COMPANY_FIGURES")))
            if rg2:
                drop_rule(OWN, rg2)
                rules.remove(rg2)
        from paris_erp import access_control as AC
        from paris_erp import audit_log as ALOG
        from paris_erp import stepup as STU
        am0, need0 = ALOG.auth_method, STU.needed
        _info(f"access mode {AC.mode()}")
        def owner_validate(impersonated=False):
            doc = frappe.get_doc("PARIS Settings")
            doc.apo_cover_weeks = 3
            doc.limit_change_reason = f"TEST F22 step-up check for run {TAG}"
            def go():
                if impersonated:
                    frappe.session.data = frappe._dict(frappe.session.data or {}, impersonated_by=f"impersonator.{TAG}@example.com")
                return AP.validate_settings(doc)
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
        check("settings_owner_himself_positive_control", lambda: save_settings(OWN, apo_cover_weeks=1))
        frappe.db.commit()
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
exec(compile(SRC, "paris_f22_runtime", "exec"), {"__name__": "__paris_f22__"})

print("INFO paris_f22 end of script", flush=True)
