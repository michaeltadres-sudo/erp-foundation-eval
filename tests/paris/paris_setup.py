"""Prepare the throwaway TEST company for the paris_erp checks (TEST data only).
  paris_setup.py                    create "TEST Cash Difference" under Indirect Expenses, set it as the company's
                                    PARIS Cash Difference Account, switch the feature on
  paris_setup.py --feature on|off   only switch PARIS Settings > enable_cash_difference_posting"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from erp_api import ABBR, COMPANY, S, URL, get_doc, get_list, insert  # noqa: E402

ACCOUNT = f"TEST Cash Difference - {ABBR}"


def set_feature(on):
    r = S.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", json={"enable_cash_difference_posting": 1 if on else 0}, timeout=120)
    print(f"INFO paris_setup feature {'on' if on else 'off'}: http {r.status_code} "
          f"stored={(r.json().get('data') or {}).get('enable_cash_difference_posting') if r.ok else r.text[:200]}", flush=True)
    r.raise_for_status()


def ensure_account():
    if not get_list("Account", ["name"], {"name": ACCOUNT}):
        parent = get_list("Account", ["name"], {"company": COMPANY, "is_group": 1, "account_name": "Indirect Expenses"})
        parent = parent or get_list("Account", ["name"], {"company": COMPANY, "is_group": 1, "root_type": "Expense"})
        insert({"doctype": "Account", "account_name": "TEST Cash Difference", "parent_account": parent[0]["name"], "company": COMPANY})
    r = S.put(f"{URL}/api/resource/Company/{COMPANY}", json={"paris_cash_difference_account": ACCOUNT}, timeout=120)
    r.raise_for_status()
    stored = get_doc("Company", COMPANY).get("paris_cash_difference_account", "(field absent)")
    print(f"INFO paris_setup company {COMPANY} PARIS Cash Difference Account = {stored}", flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--feature":
        set_feature(sys.argv[2] == "on")
    else:
        ensure_account()
        set_feature(True)
