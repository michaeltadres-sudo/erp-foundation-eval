"""Load the synthetic dataset into Odoo Community through its external API (JSON-RPC) and verify it."""
import collections
import json
import urllib.request

from common import Report, expected, rows

URL, DB, USER, PWD = "http://localhost:8069", "evaldb", "admin", "admin"  # throwaway CI instance, not reachable from outside


def rpc(service, method, *args):
    """JSON-RPC call. XML-RPC cannot return None, which several Odoo actions do."""
    body = json.dumps({"jsonrpc": "2.0", "method": "call", "id": 1,
                       "params": {"service": service, "method": method, "args": list(args)}}).encode()
    req = urllib.request.Request(URL + "/jsonrpc", body, {"Content-Type": "application/json"})
    res = json.loads(urllib.request.urlopen(req, timeout=900).read())
    if res.get("error"):
        raise RuntimeError(json.dumps(res["error"].get("data", res["error"]))[:1500])
    return res.get("result")


uid = rpc("common", "authenticate", DB, USER, PWD, {})
assert uid, "login failed"


def x(model, method, *args, **kw):
    return rpc("object", "execute_kw", DB, uid, PWD, model, method, list(args), kw)


R = Report("odoo")
exp = expected()
models, variants, stock = rows("models.csv"), rows("variants.csv"), rows("opening_stock.csv")
colors = sorted({v["color"] for v in variants})
sizes = sorted({v["size"] for v in variants})

x("res.company", "write", [1], {"name": exp["company"]})

# Attributes
attr = {}
for name, vals in (("TEST Color", colors), ("TEST Size", sizes)):
    aid = x("product.attribute", "create", {"name": name, "create_variant": "always",
                                            "value_ids": [(0, 0, {"name": v}) for v in vals]})
    attr[name] = (aid, {v["name"]: v["id"] for v in x("product.attribute.value", "search_read",
                                                     [["attribute_id", "=", aid]], fields=["name"])})
R.lap("attributes")

# Templates and variants
tags = {s: x("product.tag", "create", {"name": s}) for s in sorted({m["season"] for m in models})}
by_sku = {v["sku"]: v for v in variants}
tmpl = {}
prod = {}
for m in models:
    tid = x("product.template", "create", {
        "name": m["name"], "type": "consu", "is_storable": True, "available_in_pos": True,
        "list_price": float(m["retail"]), "product_tag_ids": [(6, 0, [tags[m["season"]]])],
        "attribute_line_ids": [
            (0, 0, {"attribute_id": attr["TEST Color"][0], "value_ids": [(6, 0, list(attr["TEST Color"][1].values()))]}),
            (0, 0, {"attribute_id": attr["TEST Size"][0], "value_ids": [(6, 0, list(attr["TEST Size"][1].values()))]}),
        ]})
    tmpl[m["model"]] = tid
    pvs = x("product.product", "search_read", [["product_tmpl_id", "=", tid]], fields=["product_template_attribute_value_ids"])
    ptav_ids = sorted({i for p in pvs for i in p["product_template_attribute_value_ids"]})
    ptav = {r["id"]: (r["attribute_id"][1], r["name"]) for r in
            x("product.template.attribute.value", "read", ptav_ids, fields=["name", "attribute_id"])}
    for p in pvs:
        d = dict(ptav[i] for i in p["product_template_attribute_value_ids"])
        sku = f"{m['model']}-{d['TEST Color']}-{d['TEST Size']}"
        v = by_sku[sku]
        x("product.product", "write", [p["id"]], {"default_code": sku, "barcode": v["barcode"], "standard_price": float(v["cost"])})
        prod[sku] = p["id"]
R.lap("products_and_variants")

# Warehouses (the default one becomes the main warehouse)
wh_names = [w["warehouse"] for w in rows("warehouses.csv")]
loc = {}
first = x("stock.warehouse", "search", [], limit=1)[0]
for i, name in enumerate(wh_names):
    code = "TMAIN" if i == 0 else "T" + name[-3:]
    if i == 0:
        x("stock.warehouse", "write", [first], {"name": name, "code": code})
        wid = first
    else:
        wid = x("stock.warehouse", "create", {"name": name, "code": code})
    loc[name] = x("stock.warehouse", "read", [wid], fields=["lot_stock_id"])[0]["lot_stock_id"][0]
R.lap("warehouses")

# Opening stock through inventory adjustments
vals = [{"product_id": prod[s["sku"]], "location_id": loc[s["warehouse"]], "inventory_quantity": float(s["qty"])}
        for s in stock if int(s["qty"]) > 0]
qids = []
for i in range(0, len(vals), 200):
    qids += x("stock.quant", "create", vals[i:i + 200], context={"inventory_mode": True})
for i in range(0, len(qids), 200):
    x("stock.quant", "action_apply_inventory", qids[i:i + 200])
R.lap("opening_stock")

# Partners, supplier prices, price lists
cust = {c["code"]: x("res.partner", "create", {"name": c["name"], "ref": c["code"], "customer_rank": 1, "is_company": True})
        for c in rows("customers.csv")}
sup = {s["code"]: x("res.partner", "create", {"name": s["name"], "ref": s["code"], "supplier_rank": 1, "is_company": True})
       for s in rows("suppliers.csv")}
for sp in rows("supplier_prices.csv"):
    x("product.supplierinfo", "create", {"partner_id": sup[sp["supplier"]], "product_tmpl_id": tmpl[sp["model"]],
                                         "price": float(sp["price"]), "min_qty": 1})
pl_rows = collections.defaultdict(dict)  # list -> (model, min_qty) -> price ; prices are identical for all variants of a model
for p in rows("price_lists.csv"):
    pl_rows[p["list"]][(by_sku[p["sku"]]["model"], int(p["min_qty"]))] = float(p["price"])
for name, items in pl_rows.items():
    x("product.pricelist", "create", {"name": "TEST " + name, "item_ids": [
        (0, 0, {"applied_on": "1_product", "product_tmpl_id": tmpl[mdl], "compute_price": "fixed",
                "fixed_price": price, "min_quantity": q}) for (mdl, q), price in items.items()]})
R.lap("partners_and_prices")

# ---- Verification, read back from the system ----
pp = x("product.product", "search_read", [["default_code", "=like", "TEST-M%"]],
       fields=["default_code", "barcode", "standard_price", "lst_price", "qty_available"])
R.check("variant_count", len(pp), 300)
R.check("sku_unique", len({p["default_code"] for p in pp}), 300)
R.check("barcode_set_matches_dataset", sorted(p["barcode"] for p in pp), sorted(v["barcode"] for v in variants))
R.check("cost_matches_dataset", sum(1 for p in pp if p["standard_price"] == float(by_sku[p["default_code"]]["cost"])), 300)
R.check("retail_price_matches_dataset", sum(1 for p in pp if p["lst_price"] == float(by_sku[p["default_code"]]["retail"])), 300)
R.check("color_values", len(attr["TEST Color"][1]), 5)
R.check("size_values", len(attr["TEST Size"][1]), 6)
R.check("supplier_count", x("res.partner", "search_count", [["ref", "=like", "TEST-SUP-%"]]), 5)
R.check("customer_count", x("res.partner", "search_count", [["ref", "=like", "TEST-CUST-%"]]), 10)
R.check("supplier_price_rows", x("product.supplierinfo", "search_count", [["product_tmpl_id", "in", list(tmpl.values())]]), 20)

quants = x("stock.quant", "search_read", [["location_id", "in", list(loc.values())]], fields=["location_id", "product_id", "quantity"])
inv_loc = {v: k for k, v in loc.items()}
per_wh = collections.Counter()
for q in quants:
    per_wh[inv_loc[q["location_id"][0]]] += int(q["quantity"])
want_wh = collections.Counter()
for s in stock:
    want_wh[s["warehouse"]] += int(s["qty"])
R.check("stock_units_total", sum(per_wh.values()), exp["opening_stock_units"])
R.check("stock_units_per_warehouse", dict(sorted(per_wh.items())), dict(sorted(want_wh.items())))
cost_of = {prod[s]: float(v["cost"]) for s, v in by_sku.items()}
R.check("stock_value_qty_x_cost", int(sum(q["quantity"] * cost_of[q["product_id"][0]] for q in quants)), exp["opening_stock_value"])
try:
    tv = x("product.product", "read", list(prod.values()), fields=["total_value"])
    R.check("stock_value_system_valuation", int(round(sum(r["total_value"] for r in tv))), exp["opening_stock_value"])
except Exception as e:  # field not available on this version
    R.not_tested("stock_value_system_valuation", f"total_value not readable: {str(e)[:120]}")

R.summary = {"variants": len(pp), "barcodes": len({p['barcode'] for p in pp}), "stock_units": sum(per_wh.values()),
             "per_warehouse": dict(sorted(per_wh.items())), "suppliers": 5, "customers": 10}
R.finish("odoo_load.json")
