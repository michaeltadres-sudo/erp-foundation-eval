"""Read-only fingerprint of the test site, run INSIDE the backend container (cwd = the bench's sites folder, python = the bench env):
    cd /home/frappe/frappe-bench/sites && ../env/bin/python - frontend < site_probe.py
Prints ONE line "PROBE {json}". Nothing is written to the site.
  counts      row counts of the core business tables (must survive an upgrade unchanged)
  checksums   MariaDB CHECKSUM TABLE of a few core tables (must be identical after a restore)
  paris       row counts of every tabPARIS* table (informational: an upgrade may add rows)
  patches     paris_erp rows of the Patch Log, patch -> number of rows (each must be 1)
  settings    mode of PARIS Settings read raw from tabSingles, and a hash of all its raw fields
  apps        installed apps and their versions"""
import hashlib
import json
import sys

import frappe

site = sys.argv[1] if len(sys.argv) > 1 else "frontend"
frappe.init(site=site, sites_path=".")
frappe.connect()
sql = frappe.db.sql

CORE = ["Item", "Item Price", "Bin", "Stock Ledger Entry", "GL Entry", "Customer", "Supplier", "Sales Invoice", "Purchase Invoice",
        "Stock Entry", "Stock Reconciliation", "Journal Entry", "Payment Entry", "POS Profile", "POS Opening Entry", "POS Closing Entry",
        "Warehouse", "Account", "Company", "User", "Role", "Custom Field", "Property Setter"]
CHECKSUM = ["Item", "Item Price", "Stock Ledger Entry", "GL Entry"]


def count(table):
    try:
        return int(sql(f"select count(*) from `tab{table}`")[0][0])
    except Exception as e:  # noqa: BLE001
        return f"error: {type(e).__name__}"


out = {"site": site, "counts": {t: count(t) for t in CORE}}
cs = {}
for t in CHECKSUM:
    try:
        cs[t] = str(sql(f"checksum table `tab{t}`")[0][1])
    except Exception as e:  # noqa: BLE001
        cs[t] = f"error: {type(e).__name__}"
out["checksums"] = cs
tables = [r[0] for r in sql("show tables like 'tabPARIS%'")]
out["paris"] = {t[3:]: count(t[3:]) for t in sorted(tables)}
try:
    rows = sql("select patch, count(*) from `tabPatch Log` where patch like 'paris_erp.%' group by patch")
    out["patches"] = {r[0]: int(r[1]) for r in rows}
except Exception as e:  # noqa: BLE001
    out["patches"] = f"error: {type(e).__name__}"
try:
    raw = sql("select field, value from `tabSingles` where doctype='PARIS Settings' order by field")
    out["settings"] = {"mode": next((v for f, v in raw if f in ("access_guard_mode", "mode")), None), "fields": len(raw),
                       "hash": hashlib.sha256(json.dumps([[f, v] for f, v in raw], default=str).encode()).hexdigest()[:16]}
except Exception as e:  # noqa: BLE001
    out["settings"] = f"error: {type(e).__name__}"
apps = {}
for a in frappe.get_installed_apps():
    try:
        apps[a] = frappe.get_attr(a + ".__version__")
    except Exception:  # noqa: BLE001
        apps[a] = "?"
out["apps"] = apps
print("PROBE " + json.dumps(out, default=str, sort_keys=True))
frappe.destroy()
