"""Load the synthetic dataset into ERPNext through its REST API and verify it."""
import collections
import datetime
import json

import requests

from common import Report, expected, rows

URL = "http://localhost:8080"
ABBR = "TPG"
S = requests.Session()
r = S.post(URL + "/api/method/login", data={"usr": "Administrator", "pwd": "admin"}, timeout=60)  # throwaway CI instance
r.raise_for_status()


def call(method, **data):
    r = S.post(f"{URL}/api/method/{method}", data=data, timeout=900)
    if r.status_code >= 400:
        raise RuntimeError(f"{method} -> {r.status_code}: {r.text[:1500]}")
    return r.json().get("message")


def insert(doc):
    r = S.post(f"{URL}/api/resource/{doc['doctype']}", json=doc, timeout=900)
    if r.status_code >= 400:
        raise RuntimeError(f"insert {doc['doctype']} -> {r.status_code}: {r.text[:1500]}")
    return r.json()["data"]


def insert_many(docs, size=50):
    for i in range(0, len(docs), size):
        call("frappe.client.insert_many", docs=json.dumps(docs[i:i + size]))


def get_list(doctype, fields, filters=None, parent=None):
    args = {"doctype": doctype, "fields": json.dumps(fields), "limit_page_length": 0}
    if filters:
        args["filters"] = json.dumps(filters)
    if parent:
        args["parent"] = parent
    return call("frappe.client.get_list", **args)


R = Report("erpnext")
exp = expected()
COMPANY = exp["company"]
models, variants, stock = rows("models.csv"), rows("variants.csv"), rows("opening_stock.csv")
by_sku = {v["sku"]: v for v in variants}
colors = sorted({v["color"] for v in variants})
sizes = sorted({v["size"] for v in variants})
wh = lambda name: f"{name} - {ABBR}"  # ERPNext appends the company abbreviation

# Attributes
for name, vals in (("TEST Color", colors), ("TEST Size", sizes)):
    insert({"doctype": "Item Attribute", "attribute_name": name,
            "item_attribute_values": [{"attribute_value": v, "abbr": v} for v in vals]})
R.lap("attributes")

# Templates then variants
group = "Products"
for m in models:
    insert({"doctype": "Item", "item_code": m["model"], "item_name": m["name"], "item_group": group, "stock_uom": "Nos",
            "is_stock_item": 1, "has_variants": 1, "variant_based_on": "Item Attribute", "description": f"Season: {m['season']}",
            "valuation_rate": float(m["cost"]), "standard_rate": float(m["retail"]),
            "attributes": [{"attribute": "TEST Color"}, {"attribute": "TEST Size"}]})
insert_many([{"doctype": "Item", "item_code": v["sku"], "item_name": v["sku"], "variant_of": v["model"], "item_group": group,
              "stock_uom": "Nos", "is_stock_item": 1, "valuation_rate": float(v["cost"]),
              "attributes": [{"attribute": "TEST Color", "attribute_value": v["color"]},
                             {"attribute": "TEST Size", "attribute_value": v["size"]}],
              "barcodes": [{"barcode": v["barcode"]}]} for v in variants])
R.lap("products_and_variants")

# Warehouses
for w in rows("warehouses.csv"):
    insert({"doctype": "Warehouse", "warehouse_name": w["warehouse"], "company": COMPANY})
R.lap("warehouses")

# Opening stock: one Stock Reconciliation per warehouse, submitted
today = datetime.date.today().isoformat()
by_wh = collections.defaultdict(list)
for s in stock:
    if int(s["qty"]) > 0:
        by_wh[s["warehouse"]].append({"item_code": s["sku"], "warehouse": wh(s["warehouse"]), "qty": float(s["qty"]),
                                      "valuation_rate": float(s["unit_cost"])})
for name, items in by_wh.items():
    insert({"doctype": "Stock Reconciliation", "purpose": "Opening Stock", "company": COMPANY, "posting_date": today,
            "expense_account": f"Temporary Opening - {ABBR}", "items": items, "docstatus": 1})
R.lap("opening_stock")

# Partners and prices
cg = get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"]
terr = get_list("Territory", ["name"], {"is_group": 0})[0]["name"]
sg = get_list("Supplier Group", ["name"], {"is_group": 0})[0]["name"]
insert_many([{"doctype": "Customer", "customer_name": c["name"], "customer_type": "Company", "customer_group": cg,
              "territory": terr, "credit_limits": [{"company": COMPANY, "credit_limit": float(c["credit_limit"])}]}
             for c in rows("customers.csv")])
sup_name = {s["code"]: s["name"] for s in rows("suppliers.csv")}
insert_many([{"doctype": "Supplier", "supplier_name": n, "supplier_group": sg} for n in sup_name.values()])
for pl in ("TEST RETAIL", "TEST WHOLESALE"):
    insert({"doctype": "Price List", "price_list_name": pl, "selling": 1, "currency": "EGP", "enabled": 1})
insert_many([{"doctype": "Item Price", "item_code": p["sku"], "price_list": "TEST " + p["list"], "price_list_rate": float(p["price"])}
             for p in rows("price_lists.csv") if p["list"] in ("RETAIL", "WHOLESALE")], size=100)
model_skus = collections.defaultdict(list)
for v in variants:
    model_skus[v["model"]].append(v["sku"])
insert_many([{"doctype": "Item Price", "item_code": sku, "price_list": "Standard Buying", "supplier": sup_name[sp["supplier"]],
              "price_list_rate": float(sp["price"])} for sp in rows("supplier_prices.csv") for sku in model_skus[sp["model"]]], size=100)
R.lap("partners_and_prices")

# ---- Verification, read back from the system ----
items = get_list("Item", ["name", "variant_of", "valuation_rate"], {"variant_of": ["like", "TEST-M%"]})
R.check("variant_count", len(items), 300)
R.check("sku_unique", len({i["name"] for i in items}), 300)
bc = get_list("Item Barcode", ["barcode", "parent"], parent="Item")
R.check("barcode_set_matches_dataset", sorted(b["barcode"] for b in bc), sorted(v["barcode"] for v in variants))
retail = {p["item_code"]: p["price_list_rate"] for p in get_list("Item Price", ["item_code", "price_list_rate"], {"price_list": "TEST RETAIL"})}
R.check("retail_price_matches_dataset", sum(1 for s, v in by_sku.items() if retail.get(s) == float(v["retail"])), 300)
R.check("color_values", len(get_list("Item Attribute Value", ["attribute_value"], {"parent": "TEST Color"}, parent="Item Attribute")), 5)
R.check("size_values", len(get_list("Item Attribute Value", ["attribute_value"], {"parent": "TEST Size"}, parent="Item Attribute")), 6)
R.check("supplier_count", len(get_list("Supplier", ["name"], {"supplier_name": ["like", "TEST Supplier%"]})), 5)
R.check("customer_count", len(get_list("Customer", ["name"], {"customer_name": ["like", "TEST Wholesale Customer%"]})), 10)
R.check("supplier_price_rows", len(get_list("Item Price", ["name"], {"price_list": "Standard Buying"})), 600)

bins = get_list("Bin", ["item_code", "warehouse", "actual_qty", "valuation_rate", "stock_value"])
per_wh = collections.Counter()
for b in bins:
    per_wh[b["warehouse"].replace(f" - {ABBR}", "")] += int(b["actual_qty"])
per_wh = collections.Counter({k: v for k, v in per_wh.items() if k.startswith("TEST-")})
want_wh = collections.Counter()
for s in stock:
    want_wh[s["warehouse"]] += int(s["qty"])
R.check("stock_units_total", sum(per_wh.values()), exp["opening_stock_units"])
R.check("stock_units_per_warehouse", dict(sorted(per_wh.items())), dict(sorted(want_wh.items())))
R.check("cost_matches_dataset", sum(1 for b in bins if b["actual_qty"] > 0 and b["valuation_rate"] == float(by_sku[b["item_code"]]["cost"])),
        sum(1 for s in stock if int(s["qty"]) > 0))
R.check("stock_value_system_valuation", int(round(sum(b["stock_value"] for b in bins))), exp["opening_stock_value"])

R.summary = {"variants": len(items), "barcodes": len({b['barcode'] for b in bc}), "stock_units": sum(per_wh.values()),
             "per_warehouse": dict(sorted(per_wh.items())), "suppliers": 5, "customers": 10}
R.finish("erpnext_load.json")
