"""Arabic translation app (github.com/ibrahim317/erpnext-arabic-full-translation, MIT) lab trial: overlay mode, ERPNext's own words in Arabic,
PARIS's own Arabic screens and its error codes unchanged. TEST only. Piped into bench --site frontend console."""
SRC = r'''
import re

import frappe
from frappe.translate import get_all_translations

SYS = "ar_trial"


def out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


AR = re.compile(r"[\u0600-\u06FF]")
out("installed", "arabic_translations" in frappe.get_installed_apps())
out("overlay_mode", (frappe.conf.get("arabic_translations_mode") or "overlay") == "overlay", str(frappe.conf.get("arabic_translations_mode")))
apps = frappe.get_installed_apps()
out("installed_after_frappe_erpnext_paris", apps.index("arabic_translations") > max(apps.index("erpnext"), apps.index("paris_erp")), str(apps))
frappe.clear_cache()
tr = get_all_translations("ar")
out("catalog_size", len(tr) > 25000, f"{len(tr)} messages")
SAMPLE = ["Sales Invoice", "Stock Entry", "Submit", "Cancel", "Customer", "Warehouse", "Purchase Receipt", "Item Price", "Payment Entry",
          "Journal Entry", "Stock Reconciliation", "Material Receipt", "Supplier", "Opening Stock", "Valuation Rate", "Outstanding Amount",
          "Mode of Payment", "POS Profile", "Price List", "Accounts Receivable"]
miss = [s for s in SAMPLE if not AR.search(tr.get(s, ""))]
out("common_erpnext_words_in_arabic", not miss, f"{len(SAMPLE) - len(miss)}/{len(SAMPLE)} missing={miss}")
dts = frappe.get_all("DocType", filters={"module": ["in", ["Accounts", "Stock", "Selling", "Buying", "Setup"]], "istable": 0, "custom": 0}, pluck="name")
untr = [d for d in dts if not AR.search(tr.get(d, ""))]
out("erpnext_doctype_names_in_arabic", len(untr) <= len(dts) * 0.05, f"{len(dts) - len(untr)}/{len(dts)} untranslated e.g. {untr[:6]}")
frappe.local.lang = "ar"
s = frappe._("Sales Invoice")
out("translate_call_gives_arabic", bool(AR.search(s)), s)
code = frappe._("[COMPANY_FIGURES] {0}: the company-wide figures are for the designated owner account only.")
out("paris_error_codes_stay", code.startswith("[COMPANY_FIGURES]"), code[:80])
frappe.local.lang = "en"
'''
exec(compile(SRC, "ar_trial", "exec"), {"__name__": "__ar_trial__"})
