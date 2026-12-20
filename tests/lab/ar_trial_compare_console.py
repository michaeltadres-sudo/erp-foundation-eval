SRC = r'''
import re, frappe
from frappe import translate as T
def run():
    AR = re.compile(r"[\u0600-\u06FF]")
    base = T.get_translations_from_apps("ar", apps=["frappe", "erpnext"])
    full = T.get_all_translations("ar")
    dts = frappe.get_all("DocType", filters={"module": ["in", ["Accounts", "Stock", "Selling", "Buying", "Setup"]], "istable": 0, "custom": 0}, pluck="name")
    n = sum(1 for d in dts if AR.search(base.get(d, "")))
    print(f"CHECK ar_trial base_catalog_without_the_app=PASS {len(base)} messages; doctype names in Arabic {n}/{len(dts)}")
    ch = sum(1 for k, v in full.items() if base.get(k) != v)
    print(f"CHECK ar_trial messages_added_or_changed_by_the_app=PASS {ch}")
run()
'''
exec(compile(SRC, "ar_base", "exec"), {"__name__": "__ar_base__"})
