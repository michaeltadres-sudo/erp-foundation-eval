"""Purchasing and receiving in ERPNext: PO, partial receipt, full receipt, over-receipt."""
import datetime

from common import Report
from erp_api import COMPANY, call, get_doc, insert, onhand, wh

R = Report("erpnext")
W = "TEST-WH-BR2"
skus, qty, price = ["TEST-M05-BLK-M", "TEST-M05-RED-XL", "TEST-M05-WHT-S"], [10, 6, 4], 150.0
today = datetime.date.today().isoformat()
before = {s: onhand(s, W) for s in skus}


def stock_delta():
    return {s: onhand(s, W) - before[s] for s in skus}


def make_po(items):
    return insert({"doctype": "Purchase Order", "supplier": "TEST Supplier 1", "company": COMPANY, "transaction_date": today,
                   "schedule_date": today, "set_warehouse": wh(W), "taxes": [], "docstatus": 1,
                   "items": [{"item_code": s, "qty": q, "rate": price, "schedule_date": today, "warehouse": wh(W)} for s, q in items]})


def receive(po_name, quantities):
    doc = call("erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_receipt", source_name=po_name)
    rows = []
    for it in doc["items"]:
        q = quantities.get(it["item_code"], 0)
        if q:
            it.update({"qty": q, "received_qty": q, "stock_qty": q})
            rows.append(it)
    doc["items"] = rows
    doc.update({"docstatus": 1, "posting_date": today, "taxes": []})
    return insert({k: v for k, v in doc.items() if not k.startswith("__")})


po = make_po(zip(skus, qty))
R.check("P1_po_confirmed", po["docstatus"], 1)
R.check("P1_po_total", po["grand_total"], 3000.0)
R.check("P1_stock_unchanged_by_po", stock_delta(), dict(zip(skus, [0, 0, 0])))
R.lap("purchase_order")

receive(po["name"], {skus[0]: 4, skus[1]: 6})
R.check("P2_partial_receipt_stock", stock_delta(), dict(zip(skus, [4, 6, 0])))
d = get_doc("Purchase Order", po["name"])
R.check("P2_partial_received_on_po", {i["item_code"]: int(i["received_qty"]) for i in d["items"]}, dict(zip(skus, [4, 6, 0])))
R.check("P2_remaining_kept_open", 1 if 0 < d["per_received"] < 100 else 0, 1)
R.lap("partial_receipt")

receive(po["name"], {skus[0]: 6, skus[2]: 4})
R.check("P3_full_receipt_stock", stock_delta(), dict(zip(skus, qty)))
d = get_doc("Purchase Order", po["name"])
R.check("P3_fully_received_on_po", {i["item_code"]: int(i["received_qty"]) for i in d["items"]}, dict(zip(skus, qty)))
R.check("P3_no_open_receipts", 0 if d["per_received"] == 100 else 1, 0)
R.lap("full_receipt")

po2 = make_po([(skus[0], 5)])
try:
    receive(po2["name"], {skus[0]: 7})
    got = int(get_doc("Purchase Order", po2["name"])["items"][0]["received_qty"])
    outcome = f"accepted {got} of 5 without error"
except RuntimeError as e:
    outcome = "blocked"
    print("INFO erpnext over-receipt error: " + str(e)[:300])
R.check("P4_over_receipt_blocked", outcome, "blocked")
print(f"INFO erpnext stock after over-receipt test: {stock_delta()}")
R.lap("over_receipt")
R.finish("erpnext_purchase.json")
