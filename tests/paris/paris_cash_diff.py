"""Integration tests for the paris_erp POS closing cash difference, through ERPNext's REST API (TEST data only).
  paris_cash_diff.py main              CD1-CD15 on branch TEST-WH-BR2 (docs/PARIS_APP_PLAN.md, section 2)
  paris_cash_diff.py survival          after "compose stop/start": the posting still works (branch 4)
  paris_cash_diff.py after-uninstall   after uninstall-app: fields gone, stock POS closing still works (branch 5)
Every result is a "CHECK paris <name>=PASS|FAIL|NOT TESTED expected=... actual=..." line measured from the system."""
import datetime
import pathlib
import secrets
import sys

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import Report  # noqa: E402
from erp_api import ABBR, COMPANY, S, URL, _err, call, get_doc, get_list, wh  # noqa: E402
from erp_setup import ensure_pos_masters  # noqa: E402

MODE = sys.argv[1] if len(sys.argv) > 1 else "main"
R = Report("paris")
CUST = "TEST Walk-in Customer"
DIFF_ACC = f"TEST Cash Difference - {ABBR}"
CASHIER = "cashier@test.example"
CASHIER_ROLES = ["Sales User", "Sales Manager", "Accounts User", "Stock User"]   # as tests/trial_erpnext.py
FIELDS = ["Company-paris_cash_difference_account", "POS Closing Entry-paris_cash_difference_je", "Journal Entry-paris_pos_closing_entry"]
CLOSE = "erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices"
REPOST = "paris_erp.cash_difference.repost_cash_difference"
today = datetime.date.today().isoformat()


# ---------- REST helpers that work for any logged-in session (Administrator or the cashier) ----------
def insert_as(sess, doc):
    r = sess.post(f"{URL}/api/resource/{doc['doctype']}", json=doc, timeout=900)
    if r.status_code >= 400:
        raise _err("insert " + doc["doctype"], r)
    return r.json()["data"]


def call_as(sess, method, **data):
    r = sess.post(f"{URL}/api/method/{method}", data=data, timeout=900)
    if r.status_code >= 400:
        raise _err(method, r)
    return r.json().get("message")


def put(path, data):
    r = S.put(f"{URL}/api/resource/{path}", json=data, timeout=120)
    if r.status_code >= 400:
        raise _err("update " + path, r)
    return r.json()["data"]


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def set_feature(on):
    put("PARIS Settings/PARIS Settings", {"enable_cash_difference_posting": 1 if on else 0})


def set_account(acc):
    put(f"Company/{COMPANY}", {"paris_cash_difference_account": acc})


# ---------- masters ----------
DT = call("frappe.client.get_single_value", doctype="POS Settings", field="invoice_type") or "Sales Invoice"
print(f"INFO paris POS creates documents of type: {DT}", flush=True)
ensure_pos_masters(CUST)
ACC = {m: call("erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account", mode_of_payment=m, company=COMPANY)["account"]
       for m in ("Cash", "TEST Card")}
COMP = get_doc("Company", COMPANY)
CC = COMP["cost_center"]
print(f"INFO paris payment accounts: {ACC}; cost center: {CC}", flush=True)


def ensure_profile(name, warehouse, user="Administrator", currency="EGP"):
    if get_list("POS Profile", ["name"], {"name": name}):
        return
    insert_as(S, {"doctype": "POS Profile", "__newname": name, "company": COMPANY, "customer": CUST, "warehouse": wh(warehouse),
                  "currency": currency, "selling_price_list": "TEST RETAIL", "write_off_account": COMP["write_off_account"],
                  "write_off_cost_center": CC, "cost_center": CC, "validate_stock_on_save": 1, "allow_rate_change": 0,
                  "allow_discount_change": 1, "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0}],
                  "applicable_for_users": [{"user": user, "default": 0}]})


def item_source(warehouse):
    bins = get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(warehouse), "actual_qty": [">", 0]})
    prices = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
    for b in sorted(bins, key=lambda b: (-b["actual_qty"], b["item_code"])):
        if b["item_code"] in prices:
            yield b["item_code"], prices[b["item_code"]]


ITEMS = {}


def sell(profile, warehouse, mode, sess=S):
    """One piece, paid in full with one mode of payment. Returns the amount."""
    if warehouse not in ITEMS:
        ITEMS[warehouse] = item_source(warehouse)
    sku, price = next(ITEMS[warehouse])
    insert_as(sess, {"doctype": DT, "company": COMPANY, "customer": CUST, "is_pos": 1, "is_created_using_pos": 1, "pos_profile": profile,
                     "update_stock": 1, "posting_date": today, "set_warehouse": wh(warehouse), "selling_price_list": "TEST RETAIL",
                     "currency": "EGP", "taxes": [], "docstatus": 1, "account_for_change_amount": ACC["Cash"],
                     "items": [{"item_code": sku, "qty": 1, "price_list_rate": price, "rate": price, "warehouse": wh(warehouse)}],
                     "payments": [{"mode_of_payment": mode, "amount": price, "account": ACC[mode]}]})
    return price


def open_session(profile, user="Administrator", sess=S, cash=500.0):
    return insert_as(sess, {"doctype": "POS Opening Entry", "period_start_date": now(), "posting_date": today, "company": COMPANY,
                            "pos_profile": profile, "user": user, "docstatus": 1,
                            "balance_details": [{"mode_of_payment": "Cash", "opening_amount": cash},
                                                {"mode_of_payment": "TEST Card", "opening_amount": 0}]})


def closing_doc(opening, sess=S, counted=None, client_diff=None, expected_bump=None, amended_from=None):
    """Build the closing the way the closing screen does (browser-side numbers).
    counted: mode -> counted minus expected; client_diff: mode -> difference the client sends;
    expected_bump: mode -> amount added to the expected amount the client sends (tampering)."""
    counted, client_diff, expected_bump = counted or {}, client_diff or {}, expected_bump or {}
    end = (datetime.datetime.now() + datetime.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
    sess_data = call_as(sess, CLOSE, start=opening["period_start_date"], end=end, pos_profile=opening["pos_profile"], user=opening["user"])
    paid = {p["mode_of_payment"]: p["amount"] for p in sess_data["payments"]}
    recon, expected = [], {}
    for b in opening["balance_details"]:
        m = b["mode_of_payment"]
        exp = b["opening_amount"] + paid.get(m, 0)
        expected[m] = exp
        close = exp + counted.get(m, 0)
        sent_exp = exp + expected_bump.get(m, 0)
        recon.append({"mode_of_payment": m, "opening_amount": b["opening_amount"], "expected_amount": sent_exp, "closing_amount": close,
                      "difference": client_diff.get(m, close - sent_exp)})
    inv = sess_data["invoices"]
    doc = {"doctype": "POS Closing Entry", "pos_opening_entry": opening["name"], "period_start_date": opening["period_start_date"],
           "period_end_date": end, "posting_date": today, "company": COMPANY, "pos_profile": opening["pos_profile"], "user": opening["user"],
           "grand_total": sum(i["grand_total"] for i in inv), "net_total": sum(i["net_total"] for i in inv),
           "total_quantity": sum(i["total_qty"] for i in inv), "payment_reconciliation": recon, "docstatus": 1,
           "sales_invoices": [{"sales_invoice": i["name"], "posting_date": i["posting_date"], "customer": i["customer"], "grand_total": i["grand_total"],
                               "is_return": i["is_return"], "return_against": i["return_against"]} for i in inv if i["doctype"] == "Sales Invoice"],
           "pos_invoices": [{"pos_invoice": i["name"], "posting_date": i["posting_date"], "customer": i["customer"], "grand_total": i["grand_total"],
                             "is_return": i["is_return"], "return_against": i["return_against"]} for i in inv if i["doctype"] == "POS Invoice"]}
    if amended_from:
        doc["amended_from"] = amended_from
    return doc, expected


def submit_closing(doc, sess=S):
    try:
        return True, insert_as(sess, doc)
    except RuntimeError as e:
        return False, str(e)


def linked_jes(closing, docstatus=None):
    f = {"paris_pos_closing_entry": closing}
    if docstatus is not None:
        f["docstatus"] = docstatus
    return get_list("Journal Entry", ["name", "docstatus", "posting_date", "voucher_type"], f)


def gl_rows(je, active_only=True):
    f = {"voucher_type": "Journal Entry", "voucher_no": je}
    if active_only:
        f["is_cancelled"] = 0
    return get_list("GL Entry", ["account", "debit", "credit", "cost_center", "posting_date", "is_cancelled"], f)


def gl_set(je):
    return sorted((g["account"], g["debit"], g["credit"]) for g in gl_rows(je))


def all_je_count():
    return len(get_list("Journal Entry", ["name"], {"company": COMPANY}))


def shortage(amount):
    return sorted([(DIFF_ACC, float(amount), 0.0), (ACC["Cash"], 0.0, float(amount))])


def ensure_closed(user="Administrator"):
    """Close (exactly, no difference) or cancel any session the user left open, so the next test can open one."""
    for o in get_list("POS Opening Entry", ["name"], {"user": user, "status": "Open", "docstatus": 1}):
        op = get_doc("POS Opening Entry", o["name"])
        ok, res = submit_closing(closing_doc(op)[0])
        if not ok:
            print(f"INFO paris cleanup: exact closing of {o['name']} refused ({res[:200]}); cancelling the opening", flush=True)
            try:
                call("frappe.client.cancel", doctype="POS Opening Entry", name=o["name"])
            except RuntimeError as e:
                print(f"INFO paris cleanup: cancel of {o['name']} failed: {str(e)[:200]}", flush=True)


def run(name, fn, cleanup=True):
    try:
        fn()
    except Exception as e:  # any error is a FAIL of that test, never a silent skip
        R.check(name, f"error: {' '.join(str(e).split())[:400]}", "no error")
    finally:
        try:
            if cleanup:
                ensure_closed()
        except Exception as e:
            print(f"INFO paris cleanup after {name} failed: {str(e)[:200]}", flush=True)


STATE = {}


def posted(counted, sell_modes=("Cash",), profile=None, warehouse=None, sess=S, user="Administrator"):
    """Open, sell, close with the given counted differences; return (closing doc, linked active JEs)."""
    op = open_session(profile, user=user, sess=sess)
    for m in sell_modes:
        sell(profile, warehouse, m, sess=sess)
    ok, cl = submit_closing(closing_doc(op, sess=sess, counted=counted)[0], sess=sess)
    if not ok:
        raise RuntimeError(f"closing refused: {cl[:400]}")
    cl = get_doc("POS Closing Entry", cl["name"])
    return op, cl, linked_jes(cl["name"], 1)


# ======================= main: CD1-CD15 on branch 2 =======================
def main():
    W, P = "TEST-WH-BR2", "TEST PARIS BR2"
    ensure_profile(P, W)
    set_account(DIFF_ACC)
    set_feature(True)
    ensure_closed()

    def cd1():
        op, cl, jes = posted({"Cash": -20}, profile=P, warehouse=W)
        je = jes[0]["name"] if len(jes) == 1 else None
        rows = gl_rows(je) if je else []
        actual = {"jes": len(jes), "gl": gl_set(je) if je else [], "je_posting_date": jes[0]["posting_date"] if je else None,
                  "gl_dates": sorted({g["posting_date"] for g in rows}), "diff_line_cost_centers": sorted({g["cost_center"] for g in rows if g["account"] == DIFF_ACC}),
                  "closing_links_je": cl.get("paris_cash_difference_je") == je and je is not None, "je_voucher_type": jes[0]["voucher_type"] if je else None}
        want = {"jes": 1, "gl": shortage(20), "je_posting_date": cl["posting_date"], "gl_dates": [cl["posting_date"]], "diff_line_cost_centers": [CC],
                "closing_links_je": True, "je_voucher_type": "Cash Entry"}
        R.check("CD1_shortage_posts_one_je", actual, want)
        STATE["cd1"] = (op, cl, je)

    def cd7():
        op, cl, je = STATE["cd1"]
        call("frappe.client.cancel", doctype="POS Closing Entry", name=cl["name"])
        net = {}
        for g in gl_rows(je, active_only=False):
            net[g["account"]] = round(net.get(g["account"], 0) + g["debit"] - g["credit"], 2)
        R.check("CD7_cancel_reverses", {"closing": get_doc("POS Closing Entry", cl["name"])["docstatus"], "je": get_doc("Journal Entry", je)["docstatus"],
                                        "net_gl_by_account": net, "opening": get_doc("POS Opening Entry", op["name"])["status"]},
                {"closing": 2, "je": 2, "net_gl_by_account": {DIFF_ACC: 0.0, ACC["Cash"]: 0.0}, "opening": "Open"})

    def cd8():
        op, cl, _ = STATE["cd1"]
        op = get_doc("POS Opening Entry", op["name"])
        ok, new = submit_closing(closing_doc(op, counted={"Cash": -20}, amended_from=cl["name"])[0])
        if not ok:
            raise RuntimeError(f"amended closing refused: {new[:400]}")
        new = get_doc("POS Closing Entry", new["name"])
        active = [j["name"] for j in linked_jes(cl["name"], 1) + linked_jes(new["name"], 1)]
        R.check("CD8_amend_single_active_je", {"amended_from": new.get("amended_from"), "active_jes_old_and_new": len(active),
                                               "new_links_its_je": len(active) == 1 and new.get("paris_cash_difference_je") == active[0],
                                               "gl": gl_set(active[0]) if len(active) == 1 else []},
                {"amended_from": cl["name"], "active_jes_old_and_new": 1, "new_links_its_je": True, "gl": shortage(20)})
        STATE["cd8"] = (new, active[0] if active else None)

    def cd9():
        new, je = STATE["cd8"]
        before = all_je_count()
        res = call(REPOST, closing=new["name"])
        jes = linked_jes(new["name"], 1)
        R.check("CD9_idempotent_repost", {"returned": res, "active_jes": [j["name"] for j in jes], "all_je_delta": all_je_count() - before},
                {"returned": je, "active_jes": [je], "all_je_delta": 0})

    def cd10():
        _, je = STATE["cd8"]
        try:
            call("frappe.client.cancel", doctype="Journal Entry", name=je)
            outcome = "cancelled"
        except RuntimeError as e:
            outcome = "refused"
            print(f"INFO paris CD10 refusal message: {' '.join(str(e).split())[:300]}", flush=True)
        R.check("CD10_direct_je_cancel_blocked", (outcome, get_doc("Journal Entry", je)["docstatus"]), ("refused", 1))

    def cd2():
        _, _cl, jes = posted({"Cash": 15}, profile=P, warehouse=W)
        R.check("CD2_excess_posts_reverse", (len(jes), gl_set(jes[0]["name"]) if len(jes) == 1 else []),
                (1, sorted([(ACC["Cash"], 15.0, 0.0), (DIFF_ACC, 0.0, 15.0)])))

    def cd3():
        _, cl, _jes = posted({}, profile=P, warehouse=W)
        R.check("CD3_zero_difference_no_je", (len(linked_jes(cl["name"])), cl.get("paris_cash_difference_je") or None), (0, None))

    def cd4():
        _, cl, _jes = posted({"TEST Card": -10}, sell_modes=("Cash", "TEST Card"), profile=P, warehouse=W)
        com = get_list("Comment", ["content"], {"reference_doctype": "POS Closing Entry", "reference_name": cl["name"], "comment_type": "Comment"})
        print(f"INFO paris CD4 comments: {[c['content'][:200] for c in com]}", flush=True)
        card = [r["difference"] for r in cl["payment_reconciliation"] if r["mode_of_payment"] == "TEST Card"]
        R.check("CD4_card_difference_not_posted", {"jes": len(linked_jes(cl["name"])), "card_comments": sum("TEST Card" in c["content"] for c in com),
                                                   "card_difference_stored": card},
                {"jes": 0, "card_comments": 1, "card_difference_stored": [-10.0]})

    def cd5():
        op = open_session(P)
        sell(P, W, "Cash")
        ok, cl = submit_closing(closing_doc(op, counted={"Cash": -20}, client_diff={"Cash": 0})[0])
        if not ok:
            raise RuntimeError(f"closing refused: {cl[:400]}")
        cl = get_doc("POS Closing Entry", cl["name"])
        jes = linked_jes(cl["name"], 1)
        R.check("CD5_client_difference_ignored", {"stored_cash_difference": [r["difference"] for r in cl["payment_reconciliation"] if r["mode_of_payment"] == "Cash"],
                                                  "jes": len(jes), "gl": gl_set(jes[0]["name"]) if len(jes) == 1 else []},
                {"stored_cash_difference": [-20.0], "jes": 1, "gl": shortage(20)})

    def cd6():
        before = all_je_count()
        op = open_session(P)
        sell(P, W, "Cash")
        ok, res = submit_closing(closing_doc(op, counted={"Cash": -20}, expected_bump={"Cash": 100})[0])
        print(f"INFO paris CD6 outcome: {'submitted ' + res['name'] if ok else ' '.join(res.split())[:300]}", flush=True)
        R.check("CD6_tampered_expected_refused", {"refused": not ok, "all_je_delta": all_je_count() - before,
                                                  "opening_status": get_doc("POS Opening Entry", op["name"])["status"]},
                {"refused": True, "all_je_delta": 0, "opening_status": "Open"})

    def cd11():
        pw = "T" + secrets.token_hex(10)
        if get_list("User", ["name"], {"name": CASHIER}):
            put(f"User/{CASHIER}", {"new_password": pw})
        else:
            insert_as(S, {"doctype": "User", "email": CASHIER, "first_name": "TEST", "last_name": "Cashier", "send_welcome_email": 0,
                          "new_password": pw, "roles": [{"role": r} for r in CASHIER_ROLES]})
        PC = "TEST PARIS BR2 CASHIER"
        ensure_profile(PC, W, user=CASHIER)
        ensure_closed(CASHIER)
        c = requests.Session()
        c.post(URL + "/api/method/login", data={"usr": CASHIER, "pwd": pw}, timeout=60).raise_for_status()
        roles = sorted(x["role"] for x in get_list("Has Role", ["role"], {"parent": CASHIER, "parenttype": "User"}, parent="User"))
        print(f"INFO paris CD11 cashier roles: {roles}", flush=True)
        try:
            _, cl, jes = posted({"Cash": -20}, profile=PC, warehouse=W, sess=c, user=CASHIER)
            R.check("CD11_cashier_can_close", {"closed_by": cl["owner"], "jes": len(jes), "gl": gl_set(jes[0]["name"]) if len(jes) == 1 else []},
                    {"closed_by": CASHIER, "jes": 1, "gl": shortage(20)})
        finally:
            ensure_closed(CASHIER)

    def cd12():
        PU = "TEST PARIS BR2 USD"
        try:
            put("Currency/USD", {"enabled": 1})
            ensure_profile(PU, W, currency="USD")
            op = open_session(PU, cash=100.0)
        except RuntimeError as e:
            R.not_tested("CD12_multi_currency_refused", "a POS session in USD could not be opened on this site: " + " ".join(str(e).split())[:200])
            return
        before = all_je_count()
        ok, res = submit_closing(closing_doc(op, counted={"Cash": -10})[0])
        print(f"INFO paris CD12 outcome: {'submitted ' + res['name'] if ok else ' '.join(res.split())[:300]}", flush=True)
        if not ok:
            call("frappe.client.cancel", doctype="POS Opening Entry", name=op["name"])
        R.check("CD12_multi_currency_refused", {"refused": not ok, "message_names_currency": (not ok) and "currency" in res.lower(),
                                                "all_je_delta": all_je_count() - before},
                {"refused": True, "message_names_currency": True, "all_je_delta": 0})

    def cd13():
        set_account("")
        try:
            op = open_session(P)
            sell(P, W, "Cash")
            ok, res = submit_closing(closing_doc(op, counted={"Cash": -20})[0])
            print(f"INFO paris CD13 outcome: {'submitted ' + res['name'] if ok else ' '.join(res.split())[:300]}", flush=True)
            R.check("CD13_missing_account_refused", {"refused": not ok, "message_names_setting": (not ok) and "PARIS Cash Difference Account" in res},
                    {"refused": True, "message_names_setting": True})
        finally:
            set_account(DIFF_ACC)

    def cd14():
        set_feature(False)
        try:
            _, cl, _jes = posted({"Cash": -20}, profile=P, warehouse=W)
            R.check("CD14_disabled_no_je", {"jes": len(linked_jes(cl["name"])), "stored_cash_difference":
                                            [r["difference"] for r in cl["payment_reconciliation"] if r["mode_of_payment"] == "Cash"]},
                    {"jes": 0, "stored_cash_difference": [-20.0]})
        finally:
            set_feature(True)

    # CD7 re-opens CD1's session (ERPNext sets the opening back to Open); CD8 amends it, so no cleanup in between.
    run("CD1_shortage_posts_one_je", cd1)
    run("CD7_cancel_reverses", cd7, cleanup=False)
    for name, fn in (("CD8_amend_single_active_je", cd8),
                     ("CD9_idempotent_repost", cd9), ("CD10_direct_je_cancel_blocked", cd10), ("CD2_excess_posts_reverse", cd2),
                     ("CD3_zero_difference_no_je", cd3), ("CD4_card_difference_not_posted", cd4), ("CD5_client_difference_ignored", cd5),
                     ("CD6_tampered_expected_refused", cd6), ("CD11_cashier_can_close", cd11), ("CD12_multi_currency_refused", cd12),
                     ("CD13_missing_account_refused", cd13), ("CD14_disabled_no_je", cd14)):
        run(name, fn)
    R.not_tested("CD15_frozen_period", "planned as NOT TESTED: freezing the period would also freeze every later test on this shared site")
    R.finish("paris_cash_diff.json")


# ======================= survival: after compose stop/start =======================
def survival():
    W, P = "TEST-WH-BR4", "TEST PARIS BR4"
    ensure_profile(P, W)
    ensure_closed()
    feature = call("frappe.client.get_single_value", doctype="PARIS Settings", field="enable_cash_difference_posting")
    R.check("S1_settings_survive_restart", (feature, get_doc("Company", COMPANY).get("paris_cash_difference_account")), (1, DIFF_ACC))

    def s2():
        _, _cl, jes = posted({"Cash": -20}, profile=P, warehouse=W)
        R.check("S2_shortage_posts_one_je_after_restart", (len(jes), gl_set(jes[0]["name"]) if len(jes) == 1 else []), (1, shortage(20)))
    run("S2_shortage_posts_one_je_after_restart", s2)
    R.finish("paris_survival.json")


# ======================= after-uninstall: stock behaviour is back =======================
def after_uninstall():
    W, P = "TEST-WH-BR5", "TEST PARIS BR5"
    R.check("X1_custom_fields_removed", len(get_list("Custom Field", ["name"], {"name": ["in", FIELDS]})), 0)
    R.check("X2_settings_doctype_removed", len(get_list("DocType", ["name"], {"name": "PARIS Settings"})), 0)

    def x3():
        ensure_profile(P, W)
        ensure_closed()
        before = all_je_count()
        op = open_session(P)
        sell(P, W, "Cash")
        ok, cl = submit_closing(closing_doc(op, counted={"Cash": -20})[0])
        if not ok:
            raise RuntimeError(f"stock closing refused: {cl[:400]}")
        cl = get_doc("POS Closing Entry", cl["name"])
        R.check("X3_stock_pos_closing_still_works", {"closing": cl["docstatus"], "opening": get_doc("POS Opening Entry", op["name"])["status"],
                                                    "stored_cash_difference": [r["difference"] for r in cl["payment_reconciliation"] if r["mode_of_payment"] == "Cash"],
                                                    "all_je_delta": all_je_count() - before},
                {"closing": 1, "opening": "Closed", "stored_cash_difference": [-20.0], "all_je_delta": 0})
    run("X3_stock_pos_closing_still_works", x3)
    R.finish("paris_after_uninstall.json")


{"main": main, "survival": survival, "after-uninstall": after_uninstall}[MODE]()
