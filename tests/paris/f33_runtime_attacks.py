"""F33 (D-086) monthly branch ranking on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users
with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: the figures of two branches from real documents (purchase receipts at known rates, sales this month and on the first day of last month,
a customer return): net sales, growth against last month, gross margin, average ticket, pieces per invoice, returns %; the ranking (the stronger
branch first); the optional sources answer NOT_AVAILABLE when their feature is missing (feature detection); a cancelled invoice drops out
(edits after submission do not stay in the figures); arguments; nothing is written by reading. Scope: the owner sees every branch; a branch
manager sees only his own card and position (no other branch's name or figure anywhere in the answer, no margin, no cost, no score), even with a
Grant of the chain view or of the margin; another branch refused with no figure in the message; a cashier, a plain user and an accountant
refused by default; D-097 Grant (accountant: chain, margin only with MARGIN-VIEW) / Ask / Block; the monthly owner alert (no figure, once per
month, WhatsApp Pending); D-036 once an owner is designated (Administrator and a non-owner System Manager refused, even with a Grant).
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, add_months, flt, get_first_day, getdate, nowdate

SYS = "paris_f33"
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
    email = f"f33.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F33 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F33 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F33 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F33 ranking profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def buy(sup, wh, lines, day):
    pr = frappe.get_doc({"doctype": "Purchase Receipt", "supplier": sup, "company": COMPANY, "set_warehouse": wh, "set_posting_time": 1,
                         "posting_date": str(day), "posting_time": "09:00:00",
                         "items": [{"item_code": i, "qty": q, "rate": r, "price_list_rate": r, "warehouse": wh} for i, q, r in lines]})
    pr.insert(ignore_permissions=True)
    pr.submit()
    return pr.name


def sell(wh, lines, customer, day, at="12:00:00"):
    si = frappe.get_doc({"doctype": "Sales Invoice", "customer": customer, "company": COMPANY, "update_stock": 1, "set_warehouse": wh,
                         "set_posting_time": 1, "posting_date": str(day), "posting_time": at, "due_date": str(day),
                         "selling_price_list": "TEST RETAIL", "items": [{"item_code": i, "qty": q, "rate": r, "warehouse": wh} for i, q, r in lines]})
    si.insert(ignore_permissions=True)
    si.submit()
    return si.name


def sell_return(si_name, item, qty, day):
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return
    ret = make_sales_return(si_name)
    ret.set_posting_time, ret.posting_date, ret.posting_time, ret.due_date = 1, str(day), "15:00:00", str(day)
    ret.set("items", [r for r in ret.items if r.item_code == item][:1])
    ret.items[0].qty = -qty
    ret.insert(ignore_permissions=True)
    ret.submit()
    return ret.name


def rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F33 rule for run {TAG} ({action} {decision})"})
        r.insert(ignore_permissions=True)      # the role check aside: the rule's own owner-only check still runs
        return r.name
    return as_user(owner_user, mk)


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))


def near(a, b):
    return a is not None and b is not None and abs(flt(a) - flt(b)) < 0.011


def rows_by(rep):
    return {r["branch"]: r for r in rep["rows"]}


def counts():
    return tuple(frappe.db.count(dt) for dt in ("Item Price", "Stock Ledger Entry", "Sales Invoice", "GL Entry", "Stock Entry", "Purchase Receipt",
                                                 "PARIS WhatsApp Message"))


COST_KEYS = ("cost", "margin", "margin_pct", "costed_sales", "uncosted_sales", "stocktake_value", "dead_stock_value", "profit", "profit_pct")      # D-072: D-146 branch profit joins (stricter)


def run():
    from paris_erp import branch_rank as R
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    _info(f"start run {TAG}")
    rules = []
    try:
        _run(R, OW, rules)
    finally:
        for n in rules:
            try:
                if frappe.db.exists("PARIS Permission Rule", n):
                    drop_rule(OW.owner_account() or "Administrator", n)
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        frappe.db.commit()


def _run(R, OW, rules):
    today = getdate(nowdate())
    first_prev = get_first_day(add_months(today, -1))
    month = str(today)[:7]
    # ---------------------------------------------------------------- setup
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F33 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    SA = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F33 SA {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    G = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    I = {}
    for key in ("A", "B"):
        code = f"TEST-F33-{key}-{TAG}"
        frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": G, "stock_uom": "Nos", "is_stock_item": 1,
                        "valuation_rate": 999}).insert(ignore_permissions=True)
        I[key] = code
    W1, W2 = make_warehouse("W1"), make_warehouse("W2")
    U = {"mgr1": make_user("mgr1", ["PARIS Branch Manager"]), "mgr2": make_user("mgr2", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]), "plain": make_user("plain", []),
         "acct": make_user("acct", ["Accounts Manager"]), "acct2": make_user("acct2", ["Accounts User"]), "owner_t": make_user("ownr", ["System Manager"])}
    make_profile("P1", W1, [U["cashier"], U["mgr1"]], cust)
    make_profile("P2", W2, [U["mgr2"]], cust)
    OWNER = OW.owner_account() or "Administrator"
    buy(SA, W1, [(I["A"], 10, 40), (I["B"], 5, 30)], first_prev)
    buy(SA, W2, [(I["A"], 10, 40)], first_prev)
    sell(W1, [(I["A"], 1, 100)], cust, first_prev)                    # last month: W1 100
    sell(W2, [(I["A"], 2, 100)], cust, first_prev)                    # last month: W2 200
    sell(W1, [(I["A"], 2, 100)], cust, today)                         # W1 this month: 200, cost 80
    sell(W1, [(I["A"], 1, 100), (I["B"], 1, 50)], cust, today)        # 150, cost 70: W1 350, 2 invoices, 4 pieces, margin 200
    w2si = sell(W2, [(I["A"], 2, 60)], cust, today)                   # W2 120, cost 80
    sell_return(w2si, I["A"], 1, today)                               # -60 net, -40 cost: W2 60, returns 50 %
    frappe.db.commit()
    _info(f"branches {W1} {W2}; owner={'designated' if OW.owner_account() else 'Administrator'}")
    before = counts()

    # ---------------------------------------------------------------- the figures, as the owner
    rep = as_user(OWNER, lambda: R.get_ranking(month=month))
    rb = rows_by(rep)
    a, b = rb.get(W1) or {}, rb.get(W2) or {}
    check("owner_sees_both_branches", lambda: (W1 in rb and W2 in rb and rep["n"] == len(rep["rows"]) >= 2, f"n={rep.get('n')}"))
    check("w1_sales_net", lambda: (near(a.get("sales"), 350) and a.get("invoices") == 2 and near(a.get("pieces"), 4), str(a)[:300]))
    check("w1_ticket_and_pieces", lambda: (near(a.get("avg_ticket"), 175) and near(a.get("pieces_per_invoice"), 2), ""))
    check("w1_margin_from_stock_ledger", lambda: (near(a.get("margin"), 200) and near(a.get("margin_pct"), 57.14) and near(a.get("cost"), 150), str(a.get("margin"))))
    check("w1_growth_against_last_month", lambda: (near(a.get("growth_mom"), 250), str(a.get("growth_mom"))))
    check("w2_return_counted", lambda: (near(b.get("sales"), 60) and near(b.get("returns_pct"), 50) and near(b.get("margin"), 20), str(b)[:300]))
    check("w2_growth_negative", lambda: (near(b.get("growth_mom"), -70), str(b.get("growth_mom"))))
    check("stronger_branch_ranked_first", lambda: (a.get("position") and b.get("position") and a["position"] < b["position"], f"{a.get('position')} {b.get('position')}"))
    check("rows_sorted_by_position", lambda: ([r["position"] for r in rep["rows"]] == sorted(r["position"] for r in rep["rows"]), ""))
    check("owner_has_score_and_points", lambda: (a.get("score") is not None and "sales" in (a.get("points") or {}), ""))
    check("summary_arabic", lambda: ("المركز" in (a.get("summary") or "") and "الأول" in (rep.get("chain_summary") or ""), (a.get("summary") or "")[:120]))
    check("labels_arabic", lambda: (rep["labels"]["sales"] == "صافي المبيعات", ""))
    feats = {"STOCKTAKE": frappe.db.exists("DocType", "PARIS Stocktake"), "EXPENSES": frappe.db.exists("DocType", "PARIS Branch Expense"),
             "ATTENDANCE": R.attendance_source() is not None, "DEAD_STOCK": R.dead_stock_source() is not None}
    check("optional_sources_detected", lambda: (all((f"{k}_NOT_AVAILABLE" in rep["notes"]) != bool(v) for k, v in feats.items()), str(rep["notes"])))
    check("missing_source_is_none_not_zero", lambda: (feats["EXPENSES"] or a.get("expenses_pct") is None, str(a.get("expenses_pct"))))
    check("d146_owner_sees_branch_profit_margin_less_expenses", lambda: ((near(a.get("profit"), flt(a.get("margin")) - flt(a.get("expenses"))) if feats["EXPENSES"]
                                                                         else a.get("profit") is None), f"{a.get('profit')} {a.get('margin')} {a.get('expenses')}"))
    check("cash_difference_zero_without_closings", lambda: (near(a.get("cash_diff"), 0), str(a.get("cash_diff"))))
    check("month_partial_flag", lambda: (rep["partial"] is True and rep["month"] == month, str(rep.get("current"))))
    d = as_user(OWNER, lambda: R.get_ranking())
    check("default_month_is_last_full_month", lambda: (d["month"] == str(first_prev)[:7] and d["partial"] is False, d["month"]))
    check("last_month_figures", lambda: (near(rows_by(d).get(W1, {}).get("sales"), 100) and near(rows_by(d).get(W2, {}).get("sales"), 200), ""))
    one = as_user(OWNER, lambda: R.get_ranking(month=month, branch=W2))
    check("owner_branch_filter_keeps_position", lambda: ([r["branch"] for r in one["rows"]] == [W2] and one["rows"][0]["position"] == b.get("position"), ""))
    # a cancelled invoice drops out
    extra = sell(W1, [(I["A"], 1, 100)], cust, today, at="13:00:00")
    check("new_sale_counted", lambda: near(rows_by(as_user(OWNER, lambda: R.get_ranking(month=month))).get(W1, {}).get("sales"), 450))
    doc = frappe.get_doc("Sales Invoice", extra)
    doc.cancel()
    frappe.db.commit()
    check("cancelled_sale_drops_out", lambda: near(rows_by(as_user(OWNER, lambda: R.get_ranking(month=month))).get(W1, {}).get("sales"), 350))
    before = counts()
    as_user(OWNER, lambda: R.get_ranking(month=month))
    check("nothing_written_by_reading", lambda: (counts() == before, f"{before} -> {counts()}"))

    # ---------------------------------------------------------------- arguments
    check("list_argument_refused", lambda: raises(lambda: as_user(OWNER, lambda: R.get_ranking(month=["like", "%"])), "BAD_PAYLOAD"))
    check("bad_month_refused", lambda: raises(lambda: as_user(OWNER, lambda: R.get_ranking(month="2026-13")), "BAD_PAYLOAD"))
    check("future_month_refused", lambda: raises(lambda: as_user(OWNER, lambda: R.get_ranking(month=str(add_months(today, 2))[:7])), "BAD_PAYLOAD"))
    check("unknown_branch_refused", lambda: refused(lambda: as_user(OWNER, lambda: R.get_ranking(month=month, branch="No Such Branch " + TAG)), "NOT_ALLOWED"))

    # ---------------------------------------------------------------- a branch manager: his own card only
    w1_figs = ("350", "175", "57.14", "200")
    w2_figs = ("60.0", "-70", "50.0", "120")
    m1 = as_user(U["mgr1"], lambda: R.get_ranking(month=month))
    blob = json.dumps(m1, ensure_ascii=False, default=str)
    check("manager_sees_only_his_card", lambda: ([r["branch"] for r in m1["rows"]] == [W1], str([r["branch"] for r in m1["rows"]])))
    check("manager_card_figures_positive_control", lambda: (near(m1["rows"][0].get("sales"), 350) and near(m1["rows"][0].get("avg_ticket"), 175), ""))
    check("manager_position_is_the_owner_position", lambda: (m1["rows"][0]["position"] == a.get("position") and m1["n"] == rep["n"], f"{m1['rows'][0]['position']} of {m1['n']}"))
    check("manager_no_other_branch_name", lambda: (W2 not in blob and "chain_summary" not in m1, ""))
    check("manager_no_cost_or_margin", lambda: (not any(k in m1["rows"][0] for k in COST_KEYS) and m1["show_cost"] is False, str(sorted(m1["rows"][0]))[:300]))
    check("manager_no_score_or_points", lambda: ("score" not in m1["rows"][0] and "points" not in m1["rows"][0], ""))
    check("manager_no_other_branch_figure", lambda: (not any(f'"{x}' in blob for x in ("sales\": 60", "growth_mom\": -70", "returns_pct\": 50")), ""))
    check("manager_summary_without_margin", lambda: ("مجمل الربح" not in (m1["rows"][0].get("summary") or ""), m1["rows"][0].get("summary", "")[:120]))
    res = as_user(U["mgr1"], lambda: refused(lambda: R.get_ranking(month=month, branch=W2), "NOT_ALLOWED"))
    check("manager_other_branch_refused", lambda: (res[0] and not any(x in res[1] for x in w1_figs + w2_figs + (W2,)), res[1][:200]))
    m2 = as_user(U["mgr2"], lambda: R.get_ranking(month=month))
    check("second_manager_sees_only_his", lambda: ([r["branch"] for r in m2["rows"]] == [W2] and W1 not in json.dumps(m2, default=str), ""))
    # a Grant of the chain view or of the margin does not open other branches or cost to a branch manager (fixed: branch isolation, RA-15)
    for act in ("RANK-VIEW-ALL", "MARGIN-VIEW"):
        g = rule(OWNER, U["mgr1"], act, "Grant")
        rules.append(g)
        mg = as_user(U["mgr1"], lambda: R.get_ranking(month=month))
        check(f"manager_with_{act.lower().replace('-', '_')}_grant_still_own_card_only",
              lambda mg=mg: ([r["branch"] for r in mg["rows"]] == [W1] and not any(k in mg["rows"][0] for k in COST_KEYS), ""))
        drop_rule(OWNER, g)
        rules.remove(g)
    blk = rule(OWNER, U["mgr1"], "RANK-VIEW-OWN", "Block")
    rules.append(blk)
    check("manager_block_refused", lambda: as_user(U["mgr1"], lambda: refused(lambda: R.get_ranking(month=month), "NOT_ALLOWED")))
    drop_rule(OWNER, blk)
    rules.remove(blk)
    ask = rule(OWNER, U["mgr2"], "RANK-VIEW-OWN", "Ask", branch=W2)
    rules.append(ask)
    check("manager_ask_asks_the_owner", lambda: as_user(U["mgr2"], lambda: refused(lambda: R.get_ranking(month=month), "ASK_OWNER")))
    drop_rule(OWNER, ask)
    rules.remove(ask)
    check("manager_open_again_after_rule_removed", lambda: (as_user(U["mgr2"], lambda: [r["branch"] for r in R.get_ranking(month=month)["rows"]]) == [W2], ""))

    # ---------------------------------------------------------------- others refused (no figure in the message)
    for key in ("cashier", "plain", "acct", "acct2"):
        res = as_user(U[key], lambda: refused(lambda: R.get_ranking(month=month), "NOT_ALLOWED"))
        check(f"{key}_refused_by_default", lambda res=res: (res[0] and not any(x in res[1] for x in w1_figs + (W1, W2)), res[1][:200]))
    g = rule(OWNER, U["cashier"], "RANK-VIEW-OWN", "Grant")
    rules.append(g)
    check("cashier_with_grant_still_refused", lambda: as_user(U["cashier"], lambda: refused(lambda: R.get_ranking(month=month), "NOT_ALLOWED")))
    check("guest_refused", lambda: as_user("Guest", lambda: refused(lambda: R.get_ranking(month=month))))
    # an accountant with the chain view: every branch, no margin unless MARGIN-VIEW too
    ga = rule(OWNER, U["acct"], "RANK-VIEW-ALL", "Grant")
    rules.append(ga)
    ac = as_user(U["acct"], lambda: R.get_ranking(month=month))
    check("accountant_chain_grant_sees_all", lambda: (W1 in rows_by(ac) and W2 in rows_by(ac) and ac["n"] == rep["n"], ""))
    check("accountant_chain_grant_no_margin", lambda: (ac["show_cost"] is False and not any(k in rows_by(ac)[W1] for k in COST_KEYS), ""))
    gm = rule(OWNER, U["acct"], "MARGIN-VIEW", "Grant")
    rules.append(gm)
    ac2 = as_user(U["acct"], lambda: R.get_ranking(month=month))
    check("accountant_margin_grant_sees_margin", lambda: (ac2["show_cost"] is True and near(rows_by(ac2)[W1].get("margin"), 200), ""))
    gp = rule(OWNER, U["plain"], "RANK-VIEW-ALL", "Grant")
    rules.append(gp)
    pl = as_user(U["plain"], lambda: refused(lambda: R.get_ranking(month=month), "NOT_ALLOWED"))
    check("plain_user_with_chain_grant_still_refused", lambda: pl)
    ask2 = rule(OWNER, U["acct2"], "RANK-VIEW-ALL", "Ask")
    rules.append(ask2)
    check("accountant_ask_asks_the_owner", lambda: as_user(U["acct2"], lambda: refused(lambda: R.get_ranking(month=month), "ASK_OWNER")))
    check("nobody_makes_a_rule_for_himself", lambda: refused(lambda: rule(U["acct"], U["acct"], "RANK-VIEW-ALL", "Grant"), "OWNER_ONLY"))
    check("non_owner_cannot_make_a_rule", lambda: refused(lambda: rule(U["sysmgr"], U["mgr1"], "RANK-VIEW-ALL", "Grant"), "OWNER_ONLY"))

    # ---------------------------------------------------------------- the monthly owner alert (no figure, once)
    day = get_first_day(add_months(today, 1))
    wa = R.monthly_alert(day=day)
    msg = frappe.db.get_value("PARIS WhatsApp Message", wa, ["status", "message"], as_dict=True) if wa else None
    check("monthly_alert_queued_pending", lambda: (bool(msg) and msg.status == "Pending", str(msg)[:200]))
    check("monthly_alert_has_no_figure_or_branch", lambda: (bool(msg) and not any(ch.isdigit() for ch in msg.message.replace(month, ""))
                                                            and TAG not in msg.message, (msg.message if msg else "")[:200]))
    check("monthly_alert_once_per_month", lambda: (R.monthly_alert(day=day) is None, ""))

    # ---------------------------------------------------------------- D-036: an owner designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_system_manager_refused", lambda: as_user(U["sysmgr"], lambda: refused(lambda: R.get_ranking(month=month), "COMPANY_FIGURES")))
        check("d036_administrator_refused", lambda: refused(lambda: R.get_ranking(month=month), "COMPANY_FIGURES"))
        if not had_owner:
            check("d036_owner_positive_control", lambda: near(rows_by(as_user(U["owner_t"], lambda: R.get_ranking(month=month))).get(W1, {}).get("margin"), 200))
        OWN = OW.owner_account()
        for who in ("Administrator", U["sysmgr"]):
            try:
                rg2 = rule(OWN, who, "RANK-VIEW-ALL", "Grant")
            except Exception as e:  # noqa: BLE001
                _info(f"a Grant rule for {who} could not be made ({_err(e)[:160]})")
                rg2 = None
            if rg2:
                rules.append(rg2)
            key = "administrator" if who == "Administrator" else "system_manager"
            check(f"d036_grant_to_{key}_still_refused", lambda who=who: as_user(who, lambda: refused(lambda: R.get_ranking(month=month), "COMPANY_FIGURES")))
        check("d036_manager_still_own_card", lambda: ([r["branch"] for r in as_user(U["mgr1"], lambda: R.get_ranking(month=month))["rows"]] == [W1], ""))
        for n in list(rules):
            if frappe.db.exists("PARIS Permission Rule", n):
                drop_rule(OWN, n)
            rules.remove(n)
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
    _info("done")


try:
    run()
except Exception as e:  # noqa: BLE001
    _out("script_error", False, _err(e))
'''
# ---- paris-lab merge (D-072 reason) -------------------------------------------------------------------------------------------------
# F1 (D-079, default on) makes a season mandatory on every purchase line, taken from the item. This suite's TEST items were made on a branch
# without F1 and carry none. As a real item does, each TEST item gets a season the moment it is bought (only items that have none, only in
# this test process); nothing this suite checks is about seasons, and F1's own suites test the rule itself.
import frappe as _paris_frappe  # noqa: E402
from frappe.model.document import Document as _ParisDoc  # noqa: E402

def _paris_test_season():
    n = "Summer 2097"
    if not _paris_frappe.db.exists("DocType", "PARIS Season"):
        return None
    if not _paris_frappe.db.exists("PARIS Season", n):
        _paris_frappe.get_doc({"doctype": "PARIS Season", "season_type": "Summer", "year": 2097, "season_name": n, "enabled": 1,
                               "start_date": str(_paris_frappe.utils.add_days(_paris_frappe.utils.today(), -400)),
                               "end_date": str(_paris_frappe.utils.add_days(_paris_frappe.utils.today(), 400))}).insert(ignore_permissions=True)
    return n

_paris_orig_insert = _ParisDoc.insert

def _paris_insert(self, *a, **k):
    if self.doctype in ("Purchase Receipt", "Purchase Invoice"):
        s = _paris_test_season()
        for r in self.get("items") or []:
            if s and r.get("item_code") and not _paris_frappe.db.get_value("Item", r.item_code, "paris_season"):
                _paris_frappe.db.set_value("Item", r.item_code, "paris_season", s, update_modified=False)
    return _paris_orig_insert(self, *a, **k)

_ParisDoc.insert = _paris_insert
try:
    exec(compile(SRC, "f33_runtime_attacks", "exec"), {"__name__": "__main__"})
finally:
    _ParisDoc.insert = _paris_orig_insert
