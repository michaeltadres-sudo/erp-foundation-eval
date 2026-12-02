#!/usr/bin/env python3
"""populate_site.py <tests_dir>: add a few ordinary transactions on top of the loaded synthetic dataset, through the REST API as Administrator, so that the
backup of the upgrade test holds more than masters (stock entries and sales invoices with their stock and GL postings). TEST data only.
Best effort: a refused operation (a PARIS guard may refuse direct documents, which is its job) is printed as INFO and never fails the run; the probe
before the backup records what really exists."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(sys.argv[1]).resolve()))
from erp_api import COMPANY, get_list, insert, wh  # noqa: E402

done = {}


def attempt(name, fn):
    try:
        done[name] = fn()
        print(f"INFO paris_release populate {name}: ok {done[name]}", flush=True)
    except Exception as e:  # noqa: BLE001
        done[name] = None
        print(f"INFO paris_release populate {name}: refused or failed (not fatal): {str(e)[:300]}", flush=True)


items = [i["name"] for i in get_list("Item", ["name"], {"variant_of": ["like", "TEST-M%"]})][:6]
customers = [c["name"] for c in get_list("Customer", ["name"], {"customer_name": ["like", "TEST Wholesale Customer%"]})][:3]
if not items or not customers:
    print("INFO paris_release populate: no items or customers found, nothing added")
    sys.exit(0)


def receipt(n):
    def run():
        return insert({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": COMPANY, "docstatus": 1,
                       "items": [{"item_code": i, "qty": 5 + n, "basic_rate": 100, "t_warehouse": wh("TEST-WH-BR5")} for i in items[:3]]})["name"]
    return run


def invoice(k):
    def run():
        return insert({"doctype": "Sales Invoice", "customer": customers[k % len(customers)], "company": COMPANY, "update_stock": 1,
                       "set_warehouse": wh("TEST-WH-BR4"), "docstatus": 1,
                       "items": [{"item_code": items[k % len(items)], "qty": 1 + k, "rate": 250}]})["name"]
    return run


for n in range(2):
    attempt(f"stock_entry_{n + 1}", receipt(n))
for k in range(3):
    attempt(f"sales_invoice_{k + 1}", invoice(k))
print(f"INFO paris_release populate summary: {sum(1 for v in done.values() if v)} of {len(done)} documents created")
