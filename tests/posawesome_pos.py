"""The same cashier scenario, driven through POS Awesome's own server calls (the ones its screen uses)."""
import datetime
import json
import uuid

import pos_scenario as P
from common import Report
from erp_api import COMPANY, S, URL, call, get_doc, get_list, insert, onhand, wh
from erp_setup import ensure_pos_masters

R = Report("posawesome")
W = P.BRANCH_WH
PROFILE, CUST = "TEST PA " + W[-3:], "TEST Walk-in Customer"
today = datetime.date.today().isoformat()
track = list(P.FINAL_STOCK_DELTA) + [P.NO_STOCK]
before = {s: onhand(s, W) for s in track}
delta = lambda skus: {s: onhand(s, W) - before[s] for s in skus}
A = "posawesome.posawesome.api."

ensure_pos_masters(CUST)
comp = get_doc("Company", COMPANY)
insert({"doctype": "POS Profile", "__newname": PROFILE, "company": COMPANY, "customer": CUST, "warehouse": wh(W), "currency": "EGP",
        "selling_price_list": "TEST RETAIL", "write_off_account": comp["write_off_account"], "write_off_cost_center": comp["cost_center"],
        "validate_stock_on_save": 1, "allow_rate_change": 0, "allow_discount_change": 1,
        "posa_allow_return": 1, "posa_cash_mode_of_payment": "Cash", "posa_allow_delete": 1,
        "posa_allow_user_to_edit_item_discount": 1, "posa_max_discount_allowed": 100,
        "payments": [{"mode_of_payment": "Cash", "default": 1}, {"mode_of_payment": "TEST Card", "default": 0}],
        "applicable_for_users": [{"user": "Administrator", "default": 0}]})
ACC = {m: call("erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account", mode_of_payment=m, company=COMPANY)["account"]
       for m in ("Cash", "TEST Card")}

op = call(A + "shifts.create_opening_voucher", pos_profile=PROFILE, company=COMPANY,
          balance_details=json.dumps([{"mode_of_payment": "Cash", "amount": P.OPENING_CASH}, {"mode_of_payment": "TEST Card", "amount": 0}]))
shift = op["pos_opening_shift"]
R.check("K1.1_session_opened", (shift["docstatus"], shift["status"]), (1, "Open"))
R.check("K1.1_opening_cash", [b["amount"] for b in shift["balance_details"] if b["mode_of_payment"] == "Cash"], [float(P.OPENING_CASH)])
R.check("K1.1_session_linked_to_cashier", shift["user"], "Administrator")
R.lap("open_session")


def draft(lines, pays, extra=None):
    """lines: (sku, qty, price, discount%) ; pays: (mode, amount). Saves a draft the way the POS screen does."""
    d = {"doctype": "Sales Invoice", "company": COMPANY, "customer": CUST, "is_pos": 1, "pos_profile": PROFILE, "update_stock": 1,
         "posa_pos_opening_shift": shift["name"], "posting_date": today, "set_warehouse": wh(W), "selling_price_list": "TEST RETAIL",
         "currency": "EGP", "conversion_rate": 1, "taxes": [], "posa_client_request_id": str(uuid.uuid4()),
         "items": [{"item_code": s, "qty": q, "uom": "Nos", "conversion_factor": 1, "price_list_rate": p, "discount_percentage": dsc,
                    "rate": round(p * (1 - dsc / 100), 2), "warehouse": wh(W)} for s, q, p, dsc in lines],
         "payments": [{"mode_of_payment": m, "amount": a, "account": ACC[m]} for m, a in pays]}
    d.update(extra or {})
    return call(A + "invoices.update_invoice", data=json.dumps(d))


def sale(lines, pays, extra=None):
    doc = draft(lines, pays, extra)
    want = dict(pays)
    for p in doc.get("payments", []):
        p["amount"] = want.get(p["mode_of_payment"], 0)
        p["base_amount"] = p["amount"]
    data = {"total_change": 0, "paid_change": 0, "credit_change": 0, "is_credit_sale": 0, "redeemed_customer_credit": 0,
            "customer_credit_dict": [], "is_cashback": True, "client_request_id": doc.get("posa_client_request_id")}
    res = call(A + "invoices.submit_invoice", invoice=json.dumps(doc, default=str), data=json.dumps(data), submit_in_background=0)
    name = (res or {}).get("name") or doc["name"]
    return get_doc("Sales Invoice", name)


# POS Awesome keeps the terminal locked until a cashier PIN is verified. These X_ checks are extra to the shared
# scenario (the native POS has no such step); the PIN is a made-up test value.
try:
    draft([(P.QUICK[0], 1, P.price(P.QUICK[0]), 0)], [("Cash", P.price(P.QUICK[0]))])
    pre = "accepted"
except RuntimeError as e:
    pre = "refused"
    print("INFO posawesome sale attempt before PIN: " + str(e)[:160])
R.check("X_sale_before_cashier_pin_refused", pre, "refused")
pin = call(A + "employees.save_cashier_pin", pos_profile=PROFILE, user="Administrator", new_pin="4826")
print(f"INFO posawesome test cashier PIN saved through POS Awesome's own call: has_pin={pin.get('has_pin')}")
try:
    call(A + "employees.verify_terminal_employee_pin", pos_profile=PROFILE, user="Administrator", pin="1111")
    wrong = "accepted"
except RuntimeError:
    wrong = "refused"
R.check("X_wrong_cashier_pin_refused", wrong, "refused")
v = call(A + "employees.verify_terminal_employee_pin", pos_profile=PROFILE, user="Administrator", pin="4826")
R.check("X_cashier_pin_unlocks_terminal", ((v.get("terminal_state") or {}).get("locked"), (v.get("terminal_state") or {}).get("active_cashier")), (False, "Administrator"))
R.lap("cashier_pin")

found = []
for k in P.QUICK:
    code = get_list("Item Barcode", ["barcode"], {"parent": k}, parent="Item")[0]["barcode"]
    hit = call(A + "items.get_items_from_barcode", selling_price_list="TEST RETAIL", currency="EGP", barcode=code)
    found.append((hit or {}).get("item_code") if isinstance(hit, dict) else str(hit)[:40])
R.check("K1.2_barcode_lookup", found, P.QUICK)
try:
    hits = call(A + "items.get_items", pos_profile=json.dumps(get_doc("POS Profile", PROFILE)), price_list="TEST RETAIL", search_value="TEST-M06")
    R.check("K1.2b_item_search_finds_model_variants", len([h for h in (hits or []) if str(h.get("item_code", "")).startswith("TEST-M06")]) > 0, True)
except RuntimeError as e:
    print("INFO posawesome item search error: " + str(e)[:300])
    R.check("K1.2b_item_search_finds_model_variants", "error", True)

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


def give_back(orig, keep, pays):
    lines = [(i["item_code"], -abs(i["qty"]), i["price_list_rate"] or i["rate"], 0) for i in orig["items"] if i["item_code"] in keep]
    return sale(lines, pays, {"is_return": 1, "return_against": orig["name"]})


r1 = give_back(o1, [P.PARTIAL_RETURN], [("Cash", -P.price(P.PARTIAL_RETURN))])
R.check("K1.6_partial_return_amount", r1["grand_total"], -float(P.price(P.PARTIAL_RETURN)))
R.check("K1.6_partial_return_stock_back", delta([P.PARTIAL_RETURN]), {P.PARTIAL_RETURN: 0})
R.check("K1.6_return_linked_to_original_line", r1.get("return_against"), o1["name"])
R.lap("partial_return")

r2 = give_back(o2, P.MIXED, [("TEST Card", -P.MIXED_TOTAL)])
R.check("K1.6b_full_return_amount", r2["grand_total"], -float(P.MIXED_TOTAL))
R.check("K1.6b_full_return_stock_back", delta(P.MIXED), {k: 0 for k in P.MIXED})
R.lap("full_return")

c = draft([(P.CANCEL, 1, P.price(P.CANCEL), 0)], [("Cash", 0)])
try:
    call(A + "invoices.delete_invoice", invoice=c["name"])
    gone = not get_list("Sales Invoice", ["name"], {"name": c["name"]})
    R.check("K1.5_unpaid_order_cancelled", "cancel" if gone else "still exists", "cancel")
except RuntimeError as e:
    print("INFO posawesome delete draft error: " + str(e)[:300])
    R.check("K1.5_unpaid_order_cancelled", "error", "cancel")
R.check("K1.5_cancel_has_no_stock_effect", delta([P.CANCEL]), {P.CANCEL: 0})
R.lap("cancel")

extra = 0
try:
    sale([(P.NO_STOCK, 1, P.price(P.NO_STOCK), 0)], [("TEST Card", P.price(P.NO_STOCK))])
    extra = P.price(P.NO_STOCK)
    outcome = f"accepted, on-hand now {before[P.NO_STOCK] + delta([P.NO_STOCK])[P.NO_STOCK]}"
except RuntimeError as e:
    outcome = "blocked"
    print("INFO posawesome no-stock sale error: " + str(e)[:300])
R.check("K1.7_sale_without_stock_blocked", outcome, "blocked")
R.lap("no_stock_sale")

M = "posawesome.posawesome.doctype.pos_closing_shift.pos_closing_shift."
closing = call(M + "make_closing_shift_from_opening", opening_shift=json.dumps(get_doc("POS Opening Shift", shift["name"]), default=str))
print("INFO posawesome closing reply keys: " + str(sorted(closing.keys()))[:200] + " skipped=" + str(closing.get("skipped_printed_invoices"))[:120])
closing = closing.get("closing_shift", closing)
cashrow = [p for p in closing["payment_reconciliation"] if p["mode_of_payment"] == "Cash"][0]
R.check("K1.9_expected_cash", cashrow["expected_amount"], float(P.EXPECTED_CASH))
print(f"INFO posawesome closing as proposed by server: grand_total={closing.get('grand_total')} reconciliation="
      + str([(p['mode_of_payment'], p['opening_amount'], p['expected_amount']) for p in closing['payment_reconciliation']]))
for p in closing["payment_reconciliation"]:
    # The closing screen types the counted amount into closing_amount_in_currency; the server derives the rest.
    p["closing_amount_in_currency"] = P.EXPECTED_CASH - P.COUNTED_SHORT if p["mode_of_payment"] == "Cash" else p["expected_amount"]
    p["closing_amount"] = p["closing_amount_in_currency"]
cname = call(M + "submit_closing_shift", closing_shift=json.dumps(closing, default=str))
cl = get_doc("POS Closing Shift", cname if isinstance(cname, str) else cname.get("name"))
cashrow = [p for p in cl["payment_reconciliation"] if p["mode_of_payment"] == "Cash"][0]
R.check("K1.9_session_closed", (cl["docstatus"], get_doc("POS Opening Shift", shift["name"])["status"]), (1, "Closed"))
R.check("K1.9_counted_cash", cashrow["closing_amount"], float(P.EXPECTED_CASH - P.COUNTED_SHORT))
R.check("K1.9_cash_difference", cashrow["difference"], -float(P.COUNTED_SHORT))
R.check("F_net_sales_of_session", cl["grand_total"], float(P.NET_SALES + extra))
R.lap("close_session")

mine = [o["name"] for o in (o1, o2, o3, r1, r2)]
gl = get_list("GL Entry", ["account", "debit", "credit", "voucher_type", "voucher_no"], {"is_cancelled": 0, "company": COMPANY, "voucher_no": ["in", mine]})
inc = {a["name"] for a in get_list("Account", ["name"], {"root_type": "Income", "company": COMPANY})}
R.check("F_session_journal_entry_posted", len(gl) > 0, True)
R.check("F_entry_balanced", round(sum(g["debit"] - g["credit"] for g in gl), 2), 0.0)
R.check("F_income_equals_net_sales", round(sum(g["credit"] - g["debit"] for g in gl if g["account"] in inc), 2), float(P.NET_SALES + extra))
je = get_list("GL Entry", ["account", "debit", "credit", "voucher_type", "voucher_no", "remarks"],
              {"is_cancelled": 0, "company": COMPANY, "voucher_type": ["in", ["Journal Entry", "POS Closing Shift", "Payment Entry"]]})
print("INFO posawesome non-invoice ledger postings on this site: " + str([(g["account"], g["debit"], g["credit"], g["voucher_type"]) for g in je])[:500])
R.check("F_cash_shortage_booked", any(abs(g["debit"] - g["credit"]) == P.COUNTED_SHORT for g in je), True)
R.check("K1_final_stock", delta(list(P.FINAL_STOCK_DELTA)), P.FINAL_STOCK_DELTA)

# Extra: a second shift with 20 one-line sales in a row, to see whether the add-on stays consistent under repetition.
try:
    op2 = call(A + "shifts.create_opening_voucher", pos_profile=PROFILE, company=COMPANY,
               balance_details=json.dumps([{"mode_of_payment": "Cash", "amount": 0}, {"mode_of_payment": "TEST Card", "amount": 0}]))
    shift = op2["pos_opening_shift"]
    call(A + "employees.verify_terminal_employee_pin", pos_profile=PROFILE, user="Administrator", pin="4826")
    bins = get_list("Bin", ["item_code", "actual_qty"], {"warehouse": wh(W), "actual_qty": [">", 1]})
    pool = sorted(b["item_code"] for b in bins if b["item_code"] not in track)[:20]
    rate = {r["item_code"]: r["price_list_rate"] for r in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL", "item_code": ["in", pool]})}
    b4 = {s: onhand(s, W) for s in pool}
    ok, total = 0, 0.0
    for s in pool:
        o = sale([(s, 1, rate[s], 0)], [("Cash", rate[s])])
        ok += int(o["docstatus"] == 1 and o["outstanding_amount"] == 0)
        total += o["grand_total"]
    R.lap("twenty_sales_in_a_row")
    R.check("X_repeat_20_sales_all_recorded", ok, 20)
    R.check("X_repeat_stock_reduced_once_each", sum(b4[s] - onhand(s, W) for s in pool), 20)
    c2 = call(M + "make_closing_shift_from_opening", opening_shift=json.dumps(get_doc("POS Opening Shift", shift["name"]), default=str))
    c2 = c2.get("closing_shift", c2)
    R.check("X_repeat_shift_expected_cash_equals_sales", [p["expected_amount"] for p in c2["payment_reconciliation"] if p["mode_of_payment"] == "Cash"], [round(total, 2)])
    for p in c2["payment_reconciliation"]:
        p["closing_amount_in_currency"] = p["closing_amount"] = p["expected_amount"]
    n2 = call(M + "submit_closing_shift", closing_shift=json.dumps(c2, default=str))
    R.check("X_repeat_shift_closed", get_doc("POS Opening Shift", shift["name"])["status"], "Closed")
except Exception as e:  # noqa: BLE001
    print("INFO posawesome repeat block stopped: " + str(e)[:500])
    R.check("X_repeat_block_completed", "error", "completed")
R.not_tested("F_return_effect_on_profit", "cost of goods sold per order was not read in this run")
R.not_tested("K1.8_connection_loss", "needs a person on the POS screen")
R.not_tested("new_employee_usability", "needs a person; not measurable by API")
R.not_tested("browser_console_errors", "no browser is driven in this run")
R.finish("posawesome_pos.json")
