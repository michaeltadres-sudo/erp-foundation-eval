"""F19 (D-084) dead / slow stock alert on a real site: run by paris-features.yml as one module in `bench --site frontend console` (fake data only,
TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: real purchase receipts (two suppliers, two prices), sales invoices, a POS invoice not yet consolidated; no sale for N days and the slow
season sell-through; the suggested action (transfer to the branch where it sells, markdown, return to an allowed supplier, bundle); the FIFO value
from the lot ledger (oldest lots first, not Item.valuation_rate); chain rows; the owner's settings (owner only, ranges, logged); the owner's
marks (recorded only: no price, stock or document change; closed means closed; not on the list refused; POST only; the audit rows cannot be
edited); the weekly alert (one desk alert and one WhatsApp message Pending, no figure, once per week); scope (cashier, plain user, non-owner
System Manager, accounts manager by default: nothing; a branch manager: his branch only, no cost, no chain, never the other branch a transfer
would go to; D-097 Grant / Ask / Block per person, a cost Grant never opens cost to branch staff); D-036 with an owner designated.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, flt, getdate, nowdate

SYS = "paris_f19"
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
    email = f"f19.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F19 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F19 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F19 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F19 dead stock profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def buy(sup, wh, lines, day, season):
    pr = frappe.get_doc({"doctype": "Purchase Receipt", "supplier": sup, "company": COMPANY, "set_warehouse": wh, "set_posting_time": 1,
                         "posting_date": str(day), "posting_time": "09:00:00",
                         "items": [{"item_code": i, "qty": q, "rate": r, "price_list_rate": r, "warehouse": wh, "paris_season": season} for i, q, r in lines]})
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


def rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F19 rule for run {TAG} ({action} {decision})"})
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
        doc.limit_change_reason = f"TEST F19 dead stock settings change number {REASON_N[0]} for run {TAG}"
        doc.save()
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        return True
    return as_user(user, mk)


DSA_FIELDS = ("dsa_no_sale_days", "dsa_sell_through_pct", "dsa_min_age_days", "dsa_markdown_pct", "dsa_bundle_max_qty", "dsa_return_suppliers")


def find(rows, branch, item):
    r = [x for x in rows if x["branch"] == branch and x["item_code"] == item]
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
    from paris_erp import dead_stock as DS
    frappe.set_user("Administrator")
    _info(f"start run {TAG}")
    raw_had = {f: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,)) for f in DSA_FIELDS}
    rules = []
    try:
        _run(DS, OW, rules)
    finally:
        for n in rules:
            try:
                drop_rule(OW.owner_account() or "Administrator", n)
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        for f in DSA_FIELDS:
            if raw_had[f]:
                frappe.db.set_single_value("PARIS Settings", f, raw_had[f][0][0], update_modified=False)
            else:
                frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        _info("settings restored")


def _run(DS, OW, rules):
    L = DS.L
    today = getdate(nowdate())
    def D(n):
        return add_days(today, -n)
    # ---------------------------------------------------------------- setup
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F19 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    SA = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F19 SA {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    SB = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F19 SB {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    G = frappe.get_doc({"doctype": "Item Group", "item_group_name": f"F19 G {TAG}", "parent_item_group": "All Item Groups", "is_group": 0}).insert(ignore_permissions=True).name
    season = None
    for _i in range(40):
        y = 2050 + secrets.randbelow(49)
        if not frappe.db.exists("PARIS Season", f"Winter {y}"):
            season = frappe.get_doc({"doctype": "PARIS Season", "season_type": "Winter", "year": y, "season_name": f"Winter {y}",
                                     "start_date": str(D(90)), "end_date": str(add_days(today, 30)), "enabled": 1}).insert(ignore_permissions=True).name
            break
    SZ = frappe.get_doc({"doctype": "Item Attribute", "attribute_name": f"F19 Size {TAG}",
                         "item_attribute_values": [{"attribute_value": v, "abbr": v} for v in ("S", "M", "L", "XL", "XXL", "3XL")]}).insert(ignore_permissions=True).name
    T = frappe.get_doc({"doctype": "Item", "item_code": f"TEST-F19-T-{TAG}", "item_name": f"TEST F19 T {TAG}", "item_group": G, "stock_uom": "Nos",
                        "is_stock_item": 1, "has_variants": 1, "variant_based_on": "Item Attribute", "paris_season": season,
                        "attributes": [{"attribute": SZ}]}).insert(ignore_permissions=True).name
    I = {}
    for key, sz in (("X", "S"), ("Y", "M"), ("Z", "L"), ("Q", "XL"), ("R", "XXL"), ("P", "3XL")):
        code = f"TEST-F19-{key}-{TAG}"
        frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "variant_of": T, "item_group": G, "stock_uom": "Nos", "is_stock_item": 1,
                        "valuation_rate": 999, "paris_season": season, "attributes": [{"attribute": SZ, "attribute_value": sz}]}).insert(ignore_permissions=True)
        I[key] = code
    W1, W2, W3 = (make_warehouse(k) for k in ("W1", "W2", "W3"))
    U = {"mgr1": make_user("mgr1", ["PARIS Branch Manager"]), "mgr2": make_user("mgr2", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]), "plain": make_user("plain", []),
         "acct": make_user("acct", ["Accounts Manager"]), "owner_t": make_user("ownr", ["System Manager"]), "posu": make_user("posu", ["PARIS Cashier"])}
    make_profile("P1", W1, [U["cashier"], U["mgr1"]], cust)
    make_profile("P2", W2, [U["mgr2"]], cust)
    P3 = make_profile("P3", W3, [U["posu"]], cust)
    OWNER = OW.owner_account() or "Administrator"
    for f, v in (("dsa_no_sale_days", 60), ("dsa_sell_through_pct", 20), ("dsa_min_age_days", 30), ("dsa_markdown_pct", 20),
                 ("dsa_bundle_max_qty", 2), ("dsa_return_suppliers", "")):
        frappe.db.set_single_value("PARIS Settings", f, v, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    # in date order: Q bought long ago; X bought twice (two prices, two suppliers) in W1 and once in W2; R in W2 and P in W3 never sold;
    # X sells in W2 lately but not in W1 for 80 days; Y slow in W1 (2 of 20 in the season); Z new
    buy(SB, W1, [(I["Q"], 5, 50)], D(200), season)
    sell(W1, [(I["Q"], 3)], cust, D(130))
    buy(SA, W1, [(I["X"], 10, 40)], D(100), season)
    buy(SA, W2, [(I["X"], 10, 40), (I["R"], 6, 50)], D(100), season)
    buy(SA, W3, [(I["P"], 4, 50)], D(100), season)
    buy(SB, W1, [(I["X"], 5, 60)], D(90), season)
    sell(W1, [(I["X"], 3)], cust, D(80))
    buy(SA, W1, [(I["Y"], 20, 50)], D(50), season)
    buy(SA, W1, [(I["Z"], 10, 50)], D(10), season)
    sell(W2, [(I["X"], 4)], cust, D(10))
    sell(W1, [(I["Y"], 2)], cust, D(5))
    sell(W2, [(I["X"], 3)], cust, D(3))
    ip = frappe.get_doc({"doctype": "Item Price", "item_code": I["Y"], "price_list": "TEST RETAIL", "price_list_rate": 100}).insert(ignore_permissions=True).name
    frappe.db.commit()
    _info(f"branches {W1} {W2} {W3}; group {G}; season {season}; owner={'designated' if OW.owner_account() else 'Administrator'}")
    check("setup_season_made", lambda: (bool(season), str(season)))

    # ---------------------------------------------------------------- the list, as the owner
    res = as_user(OWNER, lambda: DS.get_alerts(chain=1))
    rows = [r for r in res["rows"] if r["item_code"] in I.values()]
    x1, x2, y1, z1, q1, r2, p3 = (find(rows, b, I[k]) for b, k in ((W1, "X"), (W2, "X"), (W1, "Y"), (W1, "Z"), (W1, "Q"), (W2, "R"), (W3, "P")))
    _info(f"rows {[(r['branch'][-9:], r['item_code'][-12:], r['reason'], r['action']) for r in rows]} notes {res.get('notes')}")
    check("no_sale_for_n_days_listed", lambda: (x1 and x1["reason"] == "NO_SALE" and x1["days_since_last_sale"] == 80 and x1["qty"] == 12, str(x1)[:300]))
    check("item_details_size_season_supplier", lambda: (x1 and x1["size"] == "S" and x1["season"] == season and x1["supplier"] == SA, str(x1)[:300]))
    check("fifo_value_oldest_lots_first", lambda: (x1 and x1.get("fifo_value") == 7 * 40 + 5 * 60 and x1.get("cost_complete") is True, str(x1 and x1.get("fifo_value"))))
    check("fifo_value_is_not_item_valuation_rate", lambda: (x1 and x1.get("fifo_value") != 12 * 999, ""))
    check("transfer_to_the_branch_where_it_sells", lambda: (x1 and x1["action"] == "Transfer" and x1["target"] == W2 and x1["action_qty"] == 7, str(x1)[:300]))
    check("selling_branch_not_listed", lambda: (x2 is None, str(x2)[:100]))
    check("slow_season_sell_through_listed", lambda: (y1 and y1["reason"] == "SLOW" and abs(y1["sell_through"] - 0.1) < 1e-9 and y1["received"] == 20, str(y1)[:300]))
    check("slow_gets_a_markdown_suggestion", lambda: (y1 and y1["action"] == "Markdown" and y1["markdown_pct"] == 20, str(y1)[:200]))
    check("new_stock_not_listed", lambda: (z1 is None, str(z1)[:100]))
    check("few_old_pieces_bundle", lambda: (q1 and q1["reason"] == "NO_SALE" and q1["action"] == "Bundle" and q1["qty"] == 2 and q1["supplier"] == SB, str(q1)[:300]))
    check("never_sold_counts_from_arrival", lambda: (r2 and r2["last_sale"] is None and r2["days_since_last_sale"] == 100, str(r2)[:200]))
    ch = {r["item_code"]: r for r in rows if r["chain"]}
    check("chain_row_not_dead_when_a_branch_sells", lambda: (I["X"] not in ch, ""))
    check("chain_rows_for_the_owner", lambda: (ch.get(I["Y"]) and ch[I["Y"]]["qty"] == 18 and ch[I["Y"]]["reason"] == "SLOW", str(ch.get(I["Y"]))[:200]))
    check("week_key_shown", lambda: (res["week"] == L.week_key(today), res["week"]))
    def read_only():
        before = (frappe.db.count("Stock Entry"), frappe.db.count("Stock Ledger Entry"), frappe.db.count("PARIS Price Change"), frappe.db.count("Item Price"))
        as_user(OWNER, lambda: DS.get_alerts(chain=1))
        after = (frappe.db.count("Stock Entry"), frappe.db.count("Stock Ledger Entry"), frappe.db.count("PARIS Price Change"), frappe.db.count("Item Price"))
        return before == after, f"{before} {after}"
    check("the_list_writes_nothing", read_only)
    check("list_argument_refused", lambda: raises(lambda: as_user(OWNER, lambda: DS.get_alerts(branch=["like", "%"])), "BAD_PAYLOAD"))
    check("branch_filter_positive_control", lambda: ({r["branch"] for r in as_user(OWNER, lambda: DS.get_alerts(branch=W2))["rows"]} == {W2}, ""))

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
        x = frappe.get_doc({"doctype": "POS Invoice", "company": COMPANY, "customer": cust, "pos_profile": P3, "is_pos": 1, "set_posting_time": 1,
                            "posting_date": str(today), "selling_price_list": "TEST RETAIL", "update_stock": 1,
                            "items": [{"item_code": I["P"], "qty": 1, "rate": 100, "price_list_rate": 100, "warehouse": W3}],
                            "payments": [{"mode_of_payment": "Cash", "amount": 100, "account": cash, "default": 1}]})
        with pos_guard.cashier_api():
            x.insert(ignore_permissions=True)
            x.submit()
        return x.name
    check("pos_branch_dead_before_the_sale", lambda: (p3 and p3["reason"] == "NO_SALE" and p3["qty"] == 4, str(p3)[:200]))
    inv_type0 = frappe.db.get_single_value("POS Settings", "invoice_type")
    try:
        pinv = pos_sale()
        frappe.db.set_single_value("POS Settings", "invoice_type", inv_type0)
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        pinv = None
        _info(f"no POS Invoice could be made in the console on this site ({_err(e)[:200]})")
        check("pending_pos_query_runs_on_this_schema", lambda: (DS._pending_pos([I["P"]], today) == [], ""))
    if pinv:
        p3b = find(as_user(OWNER, lambda: DS.get_alerts(branch=W3))["rows"], W3, I["P"])
        check("pending_pos_invoice_is_a_sale", lambda: (p3b is None, str(p3b)[:200]))
        frappe.db.set_value("POS Invoice", pinv, "consolidated_invoice", f"SIM-{TAG}", update_modified=False)      # simulated consolidation
        p3c = find(as_user(OWNER, lambda: DS.get_alerts(branch=W3))["rows"], W3, I["P"])
        check("consolidated_pos_invoice_not_counted_from_pos", lambda: (p3c is not None and p3c["days_since_last_sale"] == 100, str(p3c)[:200]))
        frappe.db.rollback()

    # ---------------------------------------------------------------- the owner's settings
    check("system_manager_cannot_change_settings", lambda: refused(lambda: save_settings(U["sysmgr"], dsa_no_sale_days=90)))
    def sysmgr_direct():
        doc = frappe.get_doc("PARIS Settings")
        doc.dsa_no_sale_days = 90
        return as_user(U["sysmgr"], lambda: refused(lambda: DS.validate_settings(doc), "OWNER_ONLY"))
    check("system_manager_refused_by_the_dsa_guard_itself", sysmgr_direct)
    check("branch_manager_cannot_change_settings", lambda: as_user(U["mgr1"], lambda: raises(lambda: save_settings(U["mgr1"], dsa_no_sale_days=90))))
    check("bad_days_refused", lambda: raises(lambda: save_settings(OWNER, dsa_no_sale_days=3), "BAD_PAYLOAD"))
    check("bad_pct_refused", lambda: raises(lambda: save_settings(OWNER, dsa_sell_through_pct=150), "BAD_PAYLOAD"))
    check("unknown_supplier_refused", lambda: raises(lambda: save_settings(OWNER, dsa_return_suppliers=f"NO SUCH SUP {TAG}"), "BAD_PAYLOAD"))
    check("owner_sets_90_days", lambda: save_settings(OWNER, dsa_no_sale_days=90))
    frappe.db.commit()
    check("settings_change_logged_with_reason", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "limit_change", "details": ["like", "%dsa_no_sale_days%"],
                                                                                                         "reason": ["like", f"%{TAG}%"]}, limit=1)))
    r90 = as_user(OWNER, lambda: DS.get_alerts())["rows"]
    check("owner_days_setting_applies", lambda: (find(r90, W1, I["X"]) is None and find(r90, W2, I["R"]) is not None, ""))
    check("owner_allows_returns_to_a_supplier", lambda: save_settings(OWNER, dsa_no_sale_days=60, dsa_return_suppliers=SA))
    frappe.db.commit()
    yr = find(as_user(OWNER, lambda: DS.get_alerts(branch=W1))["rows"], W1, I["Y"])
    check("return_to_an_allowed_supplier", lambda: (yr and yr["action"] == "Return" and yr["supplier"] == SA, str(yr)[:200]))
    check("owner_clears_returns", lambda: save_settings(OWNER, dsa_return_suppliers=""))
    frappe.db.commit()

    # ---------------------------------------------------------------- the owner's marks
    def price_state():
        return (frappe.db.get_value("Item Price", ip, "price_list_rate"), frappe.db.count("PARIS Price Change", {"item_code": I["Y"]}),
                frappe.db.count("Stock Entry"), frappe.db.count("Stock Ledger Entry"))
    ps0 = price_state()
    mk = as_user(OWNER, lambda: DS.mark_action(W1, I["Y"], "Markdown", markdown_pct=25, note=f"TEST F19 {TAG}"))
    check("owner_marks_a_markdown", lambda: (mk and mk["status"] == "Marked" and mk["markdown_pct"] == 25, str(mk)[:200]))
    check("markdown_mark_changes_no_price_no_stock", lambda: (price_state() == ps0, f"{ps0} {price_state()}"))
    mt = as_user(OWNER, lambda: DS.mark_action(W1, I["X"], "Transfer", target_branch=W2))
    check("owner_marks_a_transfer", lambda: (mt and mt["action"] == "Transfer", str(mt)[:200]))
    check("transfer_mark_moves_nothing", lambda: (price_state() == ps0, ""))
    frappe.db.commit()
    lst = as_user(OWNER, lambda: DS.get_alerts(branch=W1))["rows"]
    check("mark_shown_in_the_list", lambda: (find(lst, W1, I["Y"])["mark"]["action"] == "Markdown" and find(lst, W1, I["X"])["mark"]["target"] == W2, ""))
    check("transfer_to_the_same_branch_refused", lambda: raises(lambda: as_user(OWNER, lambda: DS.mark_action(W1, I["X"], "Transfer", target_branch=W1)), "BAD_PAYLOAD"))
    check("markdown_without_pct_refused", lambda: raises(lambda: as_user(OWNER, lambda: DS.mark_action(W1, I["X"], "Markdown")), "BAD_PAYLOAD"))
    check("unknown_action_refused", lambda: raises(lambda: as_user(OWNER, lambda: DS.mark_action(W1, I["X"], "Delete")), "BAD_PAYLOAD"))
    check("item_not_on_the_list_refused", lambda: raises(lambda: as_user(OWNER, lambda: DS.mark_action(W1, I["Z"], "Keep")), "DSA_NOT_IN_LIST"))
    check("close_without_mark_refused", lambda: raises(lambda: as_user(OWNER, lambda: DS.close_action(W1, I["Q"], "Done")), "DSA_NO_MARK"))
    cl = as_user(OWNER, lambda: DS.close_action(W1, I["Y"], "Done"))
    frappe.db.commit()
    check("owner_closes_a_decision", lambda: (cl and cl["status"] == "Done", str(cl)[:200]))
    check("edit_after_close_refused", lambda: raises(lambda: as_user(OWNER, lambda: DS.mark_action(W1, I["Y"], "Markdown", markdown_pct=50)), "DSA_CLOSED"))
    check("close_twice_refused", lambda: raises(lambda: as_user(OWNER, lambda: DS.close_action(W1, I["Y"], "Dropped")), "DSA_CLOSED"))
    check("closed_mark_still_shown", lambda: (find(as_user(OWNER, lambda: DS.get_alerts(branch=W1))["rows"], W1, I["Y"])["mark"]["status"] == "Done", ""))
    def audit_row_edit():
        doc = frappe.get_doc("PARIS Audit Log", mk["marked"])
        doc.reason = "changed afterwards"
        doc.save(ignore_permissions=True)
    check("mark_audit_row_cannot_be_edited", lambda: raises(audit_row_edit))
    frappe.db.rollback()
    check("mark_audit_row_cannot_be_deleted", lambda: raises(lambda: frappe.delete_doc("PARIS Audit Log", mk["marked"], ignore_permissions=True)))
    frappe.db.rollback()
    check("mark_audit_row_unchanged", lambda: (frappe.db.get_value("PARIS Audit Log", mk["marked"], "reason") == f"TEST F19 {TAG}", ""))
    for fn in (DS.mark_action, DS.close_action):
        check(f"{fn.__name__}_is_post_only", lambda fn=fn: (list(getattr(frappe, "allowed_http_methods_for_whitelisted_func", {}).get(fn) or []) == ["POST"], ""))

    # ---------------------------------------------------------------- the weekly alert
    far = add_days(today, 7 * (3000 + secrets.randbelow(2000)))
    wk = L.week_key(far)
    owner_mobile = frappe.db.get_value("User", OWNER, "mobile_no") or "(no phone on file)"
    wa = DS.weekly_alert(far)
    frappe.db.commit()
    msg = frappe.db.get_value("PARIS WhatsApp Message", wa, ["status", "phone", "message", "customer_name"], as_dict=True) if wa else None
    check("weekly_whatsapp_queued_pending", lambda: (msg and msg.status == "Pending" and msg.phone == owner_mobile and msg.customer_name == OWNER, str(msg)[:200]))
    check("weekly_whatsapp_has_no_figure", lambda: (msg and wk in msg.message and "580" not in msg.message and "18" not in msg.message.replace(wk, ""), msg and msg.message[:200]))
    check("weekly_desk_alert_for_the_owner", lambda: bool(frappe.db.exists("Notification Log", {"for_user": OWNER, "subject": ["like", f"%{wk}%"]})))
    check("weekly_alert_once_per_week", lambda: (DS.weekly_alert(far) is None and frappe.db.count("PARIS WhatsApp Message", {"message": ["like", f"%{wk}%"]}) == 1, ""))
    check("weekly_job_is_a_paris_scheduler_event", lambda: ("paris_erp.dead_stock.scheduled_weekly" in json.dumps(frappe.get_hooks("scheduler_events", app_name="paris_erp")), ""))

    # ---------------------------------------------------------------- who sees what
    check("cashier_refused", lambda: as_user(U["cashier"], lambda: refused(lambda: DS.get_alerts(), "NOT_ALLOWED")))
    check("cashier_refused_mark", lambda: as_user(U["cashier"], lambda: refused(lambda: DS.mark_action(W1, I["X"], "Keep"), "NOT_ALLOWED")))
    check("plain_user_refused", lambda: as_user(U["plain"], lambda: refused(lambda: DS.get_alerts(), "NOT_ALLOWED")))
    check("system_manager_default_blocked", lambda: as_user(U["sysmgr"], lambda: refused(lambda: DS.get_alerts(), "NOT_ALLOWED")))
    check("accounts_manager_default_blocked", lambda: as_user(U["acct"], lambda: refused(lambda: DS.get_alerts(), "NOT_ALLOWED")))
    m1 = as_user(U["mgr1"], lambda: DS.get_alerts())
    m1x = find(m1["rows"], W1, I["X"])
    check("branch_manager_sees_his_branch_only", lambda: (bool(m1["rows"]) and {r["branch"] for r in m1["rows"]} == {W1} and m1x is not None, str(m1.get("scope"))))
    check("branch_manager_sees_no_cost", lambda: (not money_keys(m1), str(money_keys(m1))))
    check("branch_manager_never_sees_the_other_branch", lambda: (m1x and m1x["action"] == "Transfer" and m1x["target"] is None and m1x["target_hidden"]
                                                                  and m1x["mark"] and m1x["mark"]["target"] is None and W2 not in json.dumps(m1, default=str), ""))
    check("branch_manager_refused_another_branch", lambda: as_user(U["mgr1"], lambda: refused(lambda: DS.get_alerts(branch=W2), "NOT_ALLOWED")))
    check("branch_manager_refused_the_chain", lambda: as_user(U["mgr1"], lambda: refused(lambda: DS.get_alerts(chain=1), "NOT_ALLOWED")))
    check("branch_manager_cannot_mark_by_default", lambda: as_user(U["mgr1"], lambda: refused(lambda: DS.mark_action(W1, I["Q"], "Bundle"), "NOT_ALLOWED")))
    def mgr2_scope():
        got = as_user(U["mgr2"], lambda: DS.get_alerts())["rows"]
        return bool(got) and find(got, W2, I["R"]) is not None and not [x for x in got if x["branch"] != W2], str(sorted({x["branch"] for x in got}))
    check("other_branch_manager_sees_none_of_w1", mgr2_scope)
    rm = rule(OWNER, U["mgr1"], "DSA-MARK", "Grant", branch=W1)
    rules.append(rm)
    mq = as_user(U["mgr1"], lambda: DS.mark_action(W1, I["Q"], "Bundle"))
    frappe.db.commit()
    check("owner_grants_marking_to_a_branch_manager", lambda: (mq and mq["status"] == "Marked", str(mq)[:200]))
    check("granted_manager_cannot_mark_another_branch", lambda: as_user(U["mgr1"], lambda: refused(lambda: DS.mark_action(W2, I["R"], "Markdown", markdown_pct=20), "NOT_ALLOWED")))
    rbw = rule(OWNER, U["mgr1"], "DSA-VIEW", "Grant", branch=W2)
    rules.append(rbw)
    check("grant_for_a_branch_not_his_gives_nothing", lambda: ({r["branch"] for r in as_user(U["mgr1"], lambda: DS.get_alerts())["rows"]} == {W1}, ""))
    drop_rule(OWNER, rbw)
    rules.remove(rbw)
    rc = rule(OWNER, U["mgr1"], "DSA-COST", "Grant")
    rules.append(rc)
    check("cost_grant_never_opens_cost_to_branch_staff", lambda: (not money_keys(as_user(U["mgr1"], lambda: DS.get_alerts())), ""))
    drop_rule(OWNER, rc)
    rules.remove(rc)
    rb = rule(OWNER, U["mgr1"], "DSA-VIEW", "Block")
    rules.append(rb)
    check("owner_blocks_a_branch_manager", lambda: as_user(U["mgr1"], lambda: refused(lambda: DS.get_alerts(), "NOT_ALLOWED")))
    drop_rule(OWNER, rb)
    rules.remove(rb)
    ra = rule(OWNER, U["mgr1"], "DSA-VIEW", "Ask")
    rules.append(ra)
    check("ask_rule_sends_the_request_to_the_owner", lambda: as_user(U["mgr1"], lambda: refused(lambda: DS.get_alerts(), "ASK_OWNER")))
    drop_rule(OWNER, ra)
    rules.remove(ra)
    check("unblocked_manager_sees_again", lambda: as_user(U["mgr1"], lambda: bool(DS.get_alerts()["rows"])))
    rv = rule(OWNER, U["acct"], "DSA-VIEW", "Grant")
    rules.append(rv)
    def acct_view():
        r = as_user(U["acct"], lambda: DS.get_alerts(chain=1))
        x = find(r["rows"], W1, I["X"])
        return {W1, W2} <= {x["branch"] for x in r["rows"]} and x and x.get("fifo_value") == 580 and x["target"] == W2, str(r.get("scope"))
    check("owner_grants_the_chain_view_cost_reader_sees_cost", acct_view)
    rcb = rule(OWNER, U["acct"], "DSA-COST", "Block")
    rules.append(rcb)
    check("owner_blocks_cost_for_a_cost_reader", lambda: (not money_keys(as_user(U["acct"], lambda: DS.get_alerts(chain=1))), ""))
    check("granted_view_is_not_marking", lambda: as_user(U["acct"], lambda: refused(lambda: DS.mark_action(W1, I["X"], "Keep"), "NOT_ALLOWED")))
    check("nobody_sets_a_rule_but_the_owner", lambda: refused(lambda: rule(U["sysmgr"], U["mgr1"], "DSA-VIEW", "Grant"), "OWNER_ONLY"))
    check("nobody_gives_himself_a_rule", lambda: raises(lambda: rule(OWNER, OWNER, "DSA-VIEW", "Grant"), "BAD_PAYLOAD"))

    # ---------------------------------------------------------------- D-036: an owner designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_system_manager_refused", lambda: as_user(U["sysmgr"], lambda: refused(lambda: DS.get_alerts(), "COMPANY_FIGURES")))
        check("d036_administrator_refused_list", lambda: refused(lambda: DS.get_alerts(), "COMPANY_FIGURES"))
        check("d036_administrator_refused_mark", lambda: refused(lambda: DS.mark_action(W1, I["X"], "Keep"), "COMPANY_FIGURES"))
        if not had_owner:
            check("d036_owner_positive_control", lambda: as_user(U["owner_t"], lambda: bool(DS.get_alerts(chain=1)["rows"])))
        check("d036_branch_manager_still_sees_his_branch", lambda: as_user(U["mgr1"], lambda: {x["branch"] for x in DS.get_alerts()["rows"]} == {W1}))
        OWN = OW.owner_account()
        for who in ("Administrator", U["sysmgr"]):
            try:
                rg = rule(OWN, who, "DSA-VIEW", "Grant")
            except Exception as e:  # noqa: BLE001
                _info(f"a Grant rule for {who} could not be made ({_err(e)[:160]})")
                rg = None
            if rg:
                rules.append(rg)
            key = "administrator" if who == "Administrator" else "system_manager"
            check(f"d036_grant_to_{key}_still_refused", lambda who=who: as_user(who, lambda: refused(lambda: DS.get_alerts(chain=1), "COMPANY_FIGURES")))
            if rg:
                drop_rule(OWN, rg)
                rules.remove(rg)
        from paris_erp import access_control as AC
        from paris_erp import audit_log as ALOG
        from paris_erp import stepup as STU
        am0, need0 = ALOG.auth_method, STU.needed
        _info(f"access mode {AC.mode()}")
        def owner_validate(impersonated=False):
            doc = frappe.get_doc("PARIS Settings")
            doc.dsa_no_sale_days = 45
            doc.limit_change_reason = f"TEST F19 step-up check for run {TAG}"
            def go():
                if impersonated:
                    frappe.session.data = frappe._dict(frappe.session.data or {}, impersonated_by=f"impersonator.{TAG}@example.com")
                return DS.validate_settings(doc)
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
        check("settings_owner_himself_positive_control", lambda: save_settings(OWN, dsa_no_sale_days=61))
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
exec(compile(SRC, "paris_f19_runtime", "exec"), {"__name__": "__paris_f19__"})

print("INFO paris_f19 end of script", flush=True)
