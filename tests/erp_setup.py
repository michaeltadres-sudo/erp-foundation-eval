"""Masters every ERPNext cashier test needs. Safe to call more than once on the same site."""
from erp_api import COMPANY, S, URL, get_doc, get_list, insert


def ensure_pos_masters(customer):
    if not get_list("Customer", ["name"], {"customer_name": customer}):
        cg = get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"]
        terr = get_list("Territory", ["name"], {"is_group": 0})[0]["name"]
        insert({"doctype": "Customer", "customer_name": customer, "customer_type": "Individual", "customer_group": cg, "territory": terr})
    if not get_list("Mode of Payment", ["name"], {"name": "TEST Card"}):
        bank_parent = get_list("Account", ["name"], {"account_type": "Bank", "is_group": 1, "company": COMPANY})[0]["name"]
        card_acc = insert({"doctype": "Account", "account_name": "TEST Card Clearing", "parent_account": bank_parent,
                           "company": COMPANY, "account_type": "Bank"})["name"]
        insert({"doctype": "Mode of Payment", "mode_of_payment": "TEST Card", "type": "Bank",
                "accounts": [{"company": COMPANY, "default_account": card_acc}]})
    cash = get_doc("Mode of Payment", "Cash")
    if not any(a["company"] == COMPANY for a in cash.get("accounts", [])):
        cash_acc = get_list("Account", ["name"], {"account_type": "Cash", "is_group": 0, "company": COMPANY})[0]["name"]
        cash["accounts"] = cash.get("accounts", []) + [{"company": COMPANY, "default_account": cash_acc}]
        S.put(f"{URL}/api/resource/Mode of Payment/Cash", json=cash, timeout=120).raise_for_status()
