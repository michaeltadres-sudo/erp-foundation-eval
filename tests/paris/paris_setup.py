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
    import secrets      # review 3 F3: an owner control; each change carries a new reason (logged for the owner's report)
    r = S.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", timeout=120, json={
        "enable_cash_difference_posting": 1 if on else 0,
        "limit_change_reason": f"TEST setup switches the cash difference posting {'on' if on else 'off'}, run {secrets.token_hex(3)}"})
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


def drop_default_profile(name):
    """ERPNext allows one default POS Profile per user and company. tests/erpnext_pos.py makes its profile the
    Administrator's default, so a second run on another branch needs the first profile's default flag cleared."""
    prof = get_doc("POS Profile", name)
    for u in prof.get("applicable_for_users", []):
        u["default"] = 0
    r = S.put(f"{URL}/api/resource/POS Profile/{name}", json={"applicable_for_users": prof["applicable_for_users"]}, timeout=120)
    r.raise_for_status()
    print(f"INFO paris_setup POS Profile {name}: default flag cleared for {[u['user'] for u in prof['applicable_for_users']]}", flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--feature":
        set_feature(sys.argv[2] == "on")
    elif len(sys.argv) == 3 and sys.argv[1] == "--no-default-profile":
        drop_default_profile(sys.argv[2])
    else:
        ensure_account()
        set_feature(True)
