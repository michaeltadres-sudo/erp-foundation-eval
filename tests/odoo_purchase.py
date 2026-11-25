"""Purchasing and receiving in Odoo Community: PO, partial receipt, full receipt, over-receipt."""
from common import Report
from odoo_api import onhand, pid, warehouse, x

R = Report("odoo")
W = "TEST-WH-BR2"
wh = warehouse(W)
skus, qty, price = ["TEST-M05-BLK-M", "TEST-M05-RED-XL", "TEST-M05-WHT-S"], [10, 6, 4], 150.0
sup = x("res.partner", "search", [["ref", "=", "TEST-SUP-1"]])[0]
sku_of = {pid(s): s for s in skus}
before = {s: onhand(s, W) for s in skus}


def stock_delta():
    return {s: onhand(s, W) - before[s] for s in skus}


def receive(picking, quantities):
    for m in x("stock.move", "search_read", [["picking_id", "=", picking]], fields=["product_id"]):
        q = quantities.get(sku_of[m["product_id"][0]], 0)
        x("stock.move", "write", [m["id"]], {"quantity": q, "picked": q > 0})
    x("stock.picking", "button_validate", [picking], context={"skip_backorder": True})


po = x("purchase.order", "create", {"partner_id": sup, "picking_type_id": wh["in_type_id"][0], "order_line": [
    (0, 0, {"product_id": pid(s), "product_qty": q, "price_unit": price}) for s, q in zip(skus, qty)]})
x("purchase.order", "button_confirm", [po])
d = x("purchase.order", "read", [po], fields=["state", "picking_ids", "amount_untaxed", "amount_total"])[0]
R.check("P1_po_confirmed", d["state"], "purchase")
R.check("P1_po_total", d["amount_total"], 3000.0)
R.check("P1_stock_unchanged_by_po", stock_delta(), dict(zip(skus, [0, 0, 0])))
R.lap("purchase_order")

pick = d["picking_ids"][0]
receive(pick, {skus[0]: 4, skus[1]: 6})
R.check("P2_partial_receipt_stock", stock_delta(), dict(zip(skus, [4, 6, 0])))
lines = x("purchase.order.line", "search_read", [["order_id", "=", po]], fields=["product_id", "qty_received"])
R.check("P2_partial_received_on_po", {sku_of[l["product_id"][0]]: int(l["qty_received"]) for l in lines}, dict(zip(skus, [4, 6, 0])))
back = x("stock.picking", "search", [["backorder_id", "=", pick]])
R.check("P2_remaining_kept_open", len(back), 1)
R.lap("partial_receipt")

receive(back[0], {skus[0]: 6, skus[2]: 4})
R.check("P3_full_receipt_stock", stock_delta(), dict(zip(skus, qty)))
lines = x("purchase.order.line", "search_read", [["order_id", "=", po]], fields=["product_id", "qty_received"])
R.check("P3_fully_received_on_po", {sku_of[l["product_id"][0]]: int(l["qty_received"]) for l in lines}, dict(zip(skus, qty)))
R.check("P3_no_open_receipts", x("stock.picking", "search_count", [["purchase_id", "=", po], ["state", "not in", ["done", "cancel"]]]), 0)
R.lap("full_receipt")

# Receiving more than ordered must be blocked or need an explicit approval
po2 = x("purchase.order", "create", {"partner_id": sup, "picking_type_id": wh["in_type_id"][0], "order_line": [
    (0, 0, {"product_id": pid(skus[0]), "product_qty": 5, "price_unit": price})]})
x("purchase.order", "button_confirm", [po2])
pick2 = x("purchase.order", "read", [po2], fields=["picking_ids"])[0]["picking_ids"][0]
try:
    receive(pick2, {skus[0]: 7})
    got = int(x("purchase.order.line", "search_read", [["order_id", "=", po2]], fields=["qty_received"])[0]["qty_received"])
    outcome = f"accepted {got} of 5 without error"
except RuntimeError as e:
    outcome = "blocked"
    print("INFO odoo over-receipt error: " + str(e)[:200])
R.check("P4_over_receipt_blocked", outcome, "blocked")
print(f"INFO odoo stock after over-receipt test: {stock_delta()}")
R.lap("over_receipt")
R.finish("odoo_purchase.json")
