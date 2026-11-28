"""Cashier scenario on ERPNext's own POS documents through the REST API."""
import datetime
import json

import pos_scenario as P
from common import Report
from erp_api import ABBR, COMPANY, S, URL, call, get_doc, get_list, insert, onhand, wh

R = Report("erpnext")
W = P.BRANCH_WH
PROFILE, CUST = "TEST POS " + W[-3:], "TEST Walk-in Customer"
today = datetime.date.today().isoformat()
now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
track = list(P.FINAL_STOCK_DELTA) + [P.NO_STOCK]
before = {s: onhand(s, W) for s in track}
delta = lambda skus: {s: onhand(s, W) - before[s] for s in skus}

try:
    DT = call("frappe.client.get_single_value", doctype="POS Settings", field="invoice_type") or "POS Invoice"
except RuntimeError as e:
    DT = "POS Invoice"
    print("INFO erpnext POS Settings.invoice_type not readable: " + str(e)[:150])
print(f"INFO erpnext POS creates documents of type: {DT}")
MOD = "erpnext.accounts.doctype.pos_invoice.pos_invoice" if DT == "POS Invoice" else "erpnext.accounts.doctype.sales_invoice.sales_invoice"

from erp_setup import ensure_pos_masters

ensure_pos_masters(CUST)
comp = get_doc("Company", COMPANY)
insert({"doctype": "POS Profile", "__newname": PROFILE, "company": COMPANY, "customer": CUST, "warehouse": wh(W), "currency": "EGP",
        "selling_price_list": "TEST RETAIL", "write_off_account": comp["write_off_account"], "write_off_cost_center": comp["cost_center"],
        "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1,
        "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0}],
        "applicable_for_users": [{"user": "Administrator", "default": 1}]})
ACC = {m: call("erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account", mode_of_payment=m, company=COMPANY)["account"]
       for m in ("Cash", "TEST Card")}
print(f"INFO erpnext payment accounts: {ACC}")
opening = insert({"doctype": "POS Opening Entry", "period_start_date": now, "posting_date": today, "company": COMPANY,
                  "pos_profile": PROFILE, "user": "Administrator", "docstatus": 1,
                  "balance_details": [{"mode_of_payment": "Cash", "opening_amount": P.OPENING_CASH}, {"mode_of_payment": "TEST Card", "opening_amount": 0}]})
R.check("K1.1_session_opened", (opening["docstatus"], opening["status"]), (1, "Open"))
R.check("K1.1_opening_cash", [b["opening_amount"] for b in opening["balance_details"] if b["mode_of_payment"] == "Cash"], [float(P.OPENING_CASH)])
R.check("K1.1_session_linked_to_cashier", opening["user"], "Administrator")
R.lap("open_session")


# With the paris_erp app installed, a POS sale outside the PARIS cashier screen is refused unless it is a logged exception
# by an Accounts Manager / System Manager with a written reason (owner decision D-025 #1). This scenario drives ERPNext's
# own POS documents as Administrator on purpose, so every document carries that reason (ignored on a site without the app).
_EXC_NO = iter(range(1, 10**6))
_RUN = __import__("secrets").token_hex(3)       # this file runs more than once a day (feature off / on)


def exception():
    """D-027 B: one reason per document (the same reason twice in a day by one person is refused)."""
    return {"paris_exception_reason": f"TEST native ERPNext POS scenario (CI only), run {_RUN} document {next(_EXC_NO)}"}


def sale(lines, pays, docstatus=1):
    """lines: (sku, qty, price, discount%) ; pays: (mode, amount)"""
    return insert({"doctype": DT, "company": COMPANY, "customer": CUST, "is_pos": 1, "is_created_using_pos": 1, "pos_profile": PROFILE, "update_stock": 1,
                   "posting_date": today, "set_warehouse": wh(W), "selling_price_list": "TEST RETAIL", "currency": "EGP",
                   "taxes": [], "docstatus": docstatus, **exception(),
                   "items": [{"item_code": s, "qty": q, "price_list_rate": p, "discount_percentage": d, "rate": round(p * (1 - d / 100), 2),
                              "warehouse": wh(W)} for s, q, p, d in lines],
                   "account_for_change_amount": ACC["Cash"],
                   "payments": [{"mode_of_payment": m, "amount": a, "account": ACC[m]} for m, a in pays]})


def give_back(source, keep, pays):
    doc = call(MOD + ".make_sales_return", source_name=source)
    doc["items"] = [i for i in doc["items"] if i["item_code"] in keep]
    doc["payments"] = [{"mode_of_payment": m, "amount": a, "account": ACC[m]} for m, a in pays]
    doc.update({"docstatus": 1, "taxes": [], "is_created_using_pos": 1, **exception()})
    return insert({k: v for k, v in doc.items() if not k.startswith("__")})


bc = {b["parent"]: b["barcode"] for b in get_list("Item Barcode", ["barcode", "parent"], {"parent": ["in", P.QUICK]}, parent="Item")}
found = []
for k in P.QUICK:
    hit = call("erpnext.selling.page.point_of_sale.point_of_sale.search_for_serial_or_batch_or_barcode_number", search_value=bc[k])
    found.append((hit or {}).get("item_code"))
R.check("K1.2_barcode_lookup", found, P.QUICK)
o1 = sale([(k, 1, P.price(k), 0) for k in P.QUICK], [("Cash", P.QUICK_TOTAL)])
R.check("K1.2_sale_recorded_as_paid", (o1["docstatus"], o1["outstanding_amount"]), (1, 0.0))
R.check("K1.2_total", o1["grand_total"], float(P.QUICK_TOTAL))
R.check("K1.2_stock_reduced_immediately", delta(P.QUICK), {k: -1 for k in P.QUICK})
R.check("K1.2_sale_linked_to_cashier", o1["owner"], "Administrator")
R.lap("quick_sale")

o2 = sale([(k, 1, P.price(k), 0) for k in P.MIXED], [("TEST Card", P.MIXED_TOTAL)])
R.check("K1.3_mixed_variants_total", o2["grand_total"], float(P.MIXED_TOTAL))
R.check("K1.3_each_variant_reduced", delta(P.MIXED), {k: -1 for k in P.MIXED})
R.lap("mixed_variant_sale")

o3 = sale([(k, 1, P.price(k), 10) for k in P.DISC], [("Cash", 300), ("TEST Card", P.DISC_NET - 300)])
R.check("K1.4_discounted_total", o3["grand_total"], float(P.DISC_NET))
R.check("K1.4_split_payment", sorted(p["amount"] for p in o3["payments"] if p["amount"]), sorted([300.0, float(P.DISC_NET - 300)]))
R.lap("discount_split_payment")

r1 = give_back(o1["name"], [P.PARTIAL_RETURN], [("Cash", -P.price(P.PARTIAL_RETURN))])
R.check("K1.6_partial_return_amount", r1["grand_total"], -float(P.price(P.PARTIAL_RETURN)))
R.check("K1.6_partial_return_stock_back", delta([P.PARTIAL_RETURN]), {P.PARTIAL_RETURN: 0})
R.check("K1.6_return_linked_to_original_line", r1.get("return_against"), o1["name"])
R.lap("partial_return")

r2 = give_back(o2["name"], P.MIXED, [("TEST Card", -P.MIXED_TOTAL)])
R.check("K1.6b_full_return_amount", r2["grand_total"], -float(P.MIXED_TOTAL))
R.check("K1.6b_full_return_stock_back", delta(P.MIXED), {k: 0 for k in P.MIXED})
R.lap("full_return")

c = sale([(P.CANCEL, 1, P.price(P.CANCEL), 0)], [("Cash", 0)], docstatus=0)
rr = S.delete(f"{URL}/api/resource/{DT}/{c['name']}", timeout=120)
R.check("K1.5_unpaid_order_cancelled", "cancel" if rr.status_code < 300 else f"http {rr.status_code}", "cancel")
R.check("K1.5_cancel_has_no_stock_effect", delta([P.CANCEL]), {P.CANCEL: 0})
R.lap("cancel")

extra = 0
try:
    sale([(P.NO_STOCK, 1, P.price(P.NO_STOCK), 0)], [("TEST Card", P.price(P.NO_STOCK))])
    extra = P.price(P.NO_STOCK)
    outcome = f"accepted, on-hand now {before[P.NO_STOCK] + delta([P.NO_STOCK])[P.NO_STOCK]}"
except RuntimeError as e:
    outcome = "blocked"
    print("INFO erpnext no-stock sale error: " + str(e)[:300])
R.check("K1.7_sale_without_stock_blocked", outcome, "blocked")
R.lap("no_stock_sale")

# Build the closing the way the closing screen does: the server lists the session's invoices and payments
# the site runs on Cairo time while the runner clock is UTC, so take a window that is wide enough for both
end = (datetime.datetime.now() + datetime.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
sess = call("erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry.get_invoices", start=opening["period_start_date"],
            end=end, pos_profile=PROFILE, user="Administrator")
print(f"INFO erpnext session invoices found by server: {len(sess['invoices'])}; payments by mode: {sess['payments']}")
paid = {p["mode_of_payment"]: p["amount"] for p in sess["payments"]}
recon = []
for b in opening["balance_details"]:
    exp_amt = b["opening_amount"] + paid.get(b["mode_of_payment"], 0)
    close_amt = P.EXPECTED_CASH - P.COUNTED_SHORT if b["mode_of_payment"] == "Cash" else exp_amt
    # the closing screen computes the difference in the browser; the server stores what it is sent
    recon.append({"mode_of_payment": b["mode_of_payment"], "opening_amount": b["opening_amount"], "expected_amount": exp_amt,
                  "closing_amount": close_amt, "difference": close_amt - exp_amt})
cl = insert({**exception(), "doctype": "POS Closing Entry", "pos_opening_entry": opening["name"], "period_start_date": opening["period_start_date"],
             "period_end_date": end, "posting_date": today, "company": COMPANY, "pos_profile": PROFILE, "user": "Administrator",
             "grand_total": sum(i["grand_total"] for i in sess["invoices"]), "net_total": sum(i["net_total"] for i in sess["invoices"]),
             "total_quantity": sum(i["total_qty"] for i in sess["invoices"]), "payment_reconciliation": recon, "docstatus": 1,
             "sales_invoices": [{"sales_invoice": i["name"], "posting_date": i["posting_date"], "customer": i["customer"],
                                 "grand_total": i["grand_total"], "is_return": i["is_return"], "return_against": i["return_against"]}
                                for i in sess["invoices"] if i["doctype"] == "Sales Invoice"],
             "pos_invoices": [{"pos_invoice": i["name"], "posting_date": i["posting_date"], "customer": i["customer"],
                               "grand_total": i["grand_total"], "is_return": i["is_return"], "return_against": i["return_against"]}
                              for i in sess["invoices"] if i["doctype"] == "POS Invoice"]})
cl = get_doc("POS Closing Entry", cl["name"])
cashrow = [p for p in cl["payment_reconciliation"] if p["mode_of_payment"] == "Cash"][0]
print(f"INFO erpnext closing status: {cl.get('status')}")
R.check("K1.9_session_closed", (cl["docstatus"], get_doc("POS Opening Entry", opening["name"])["status"]), (1, "Closed"))
R.check("K1.9_expected_cash", cashrow["expected_amount"], float(P.EXPECTED_CASH))
R.check("K1.9_counted_cash", cashrow["closing_amount"], float(P.EXPECTED_CASH - P.COUNTED_SHORT))
R.check("K1.9_cash_difference", cashrow["difference"], -float(P.COUNTED_SHORT))
R.check("F_net_sales_of_session", cl["grand_total"], float(P.NET_SALES + extra))
R.lap("close_session")

gl = get_list("GL Entry", ["account", "debit", "credit", "voucher_type", "voucher_no"], {"is_cancelled": 0, "company": COMPANY, "posting_date": today,
                                                                                       "voucher_type": ["in", ["Sales Invoice", "POS Invoice", "Journal Entry"]]})
inc = {a["name"] for a in get_list("Account", ["name"], {"root_type": "Income", "company": COMPANY})}
R.check("F_session_journal_entry_posted", len(gl) > 0, True)
R.check("F_entry_balanced", round(sum(g["debit"] - g["credit"] for g in gl), 2), 0.0)
R.check("F_income_equals_net_sales", round(sum(g["credit"] - g["debit"] for g in gl if g["account"] in inc), 2), float(P.NET_SALES + extra))
LINK = "Journal Entry-paris_pos_closing_entry"   # custom field of the paris_erp app
if get_list("Custom Field", ["name"], {"name": LINK}):
    # Strict: exactly one submitted Journal Entry linked to THIS closing, whose ledger rows are exactly
    # {Cash Difference Dr 20, cash Cr 20}; the closing must link back to it.
    diff_acc = comp.get("paris_cash_difference_account") or get_doc("Company", COMPANY).get("paris_cash_difference_account")
    jes = get_list("Journal Entry", ["name"], {"paris_pos_closing_entry": cl["name"], "docstatus": 1})
    je_gl = get_list("GL Entry", ["account", "debit", "credit"], {"voucher_type": "Journal Entry", "is_cancelled": 0,
                                                                  "voucher_no": ["in", [j["name"] for j in jes]]}) if jes else []
    got = sorted((g["account"], g["debit"], g["credit"]) for g in je_gl)
    want = sorted([(diff_acc or "(PARIS Cash Difference Account not set)", float(P.COUNTED_SHORT), 0.0),
                   (ACC["Cash"], 0.0, float(P.COUNTED_SHORT))])
    print(f"INFO erpnext cash shortage journal entries linked to {cl['name']}: {[j['name'] for j in jes]} ledger rows: {got}")
    R.check("F_cash_shortage_booked", (len(jes), got), (1, want))
    R.check("F_cash_shortage_linked_to_closing", (len(jes) == 1 and cl.get("paris_cash_difference_je") == jes[0]["name"]), True)
else:
    # Fallback, only while the custom field does not exist (stock ERPNext): the original check, unchanged.
    short = [g for g in gl if "ifference" in g["account"] or "rite" in g["account"] or g["voucher_type"] == "Journal Entry"]
    print("INFO erpnext possible cash shortage postings: " + str([(g["account"], g["debit"], g["credit"], g["voucher_type"]) for g in short])[:400])
    R.check("F_cash_shortage_booked", len(short) > 0, True)
    R.check("F_cash_shortage_linked_to_closing", f"custom field {LINK} absent", "linked")
R.check("K1_final_stock", delta(list(P.FINAL_STOCK_DELTA)), P.FINAL_STOCK_DELTA)
R.not_tested("F_return_effect_on_profit", "cost of goods sold per order was not read in this run")
R.not_tested("K1.8_connection_loss", "needs a person on the POS screen; an API run cannot cut the cashier's connection")
R.not_tested("new_employee_usability", "needs a person; not measurable by API")
R.finish("erpnext_pos.json")
