"""OFF-1 / D-090 runtime proof + attack tests, run in `bench --site frontend console` (D-092). Fake data only.
Prints CHECK off1 <name>=PASS|FAIL. A* = the leak on the unfixed bootstrap, B* = the D-090 lookup, C* = attacks.
Attack tests are never weakened (D-072). Every cashier is a fresh user so rate-limit counters do not mix."""
import json
import secrets

import frappe
from frappe.utils import add_days, nowdate

from paris_erp.api import pos

TAG = secrets.token_hex(3)


def check(name, ok, detail=""):
    print(f"CHECK off1 {name}={'PASS' if ok else 'FAIL'} {str(detail)[:240]}".rstrip(), flush=True)


def code_of(fn, *a, **kw):
    """(code, result): code is 'ok', the [CODE] of a refusal, or 'ERR:<type>'."""
    try:
        return "ok", fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        if "[" in msg and "]" in msg:
            return msg.split("[", 1)[1].split("]", 1)[0], None
        return "ERR:" + type(e).__name__, None


def mobile():
    return "0101" + "".join(str(secrets.randbelow(10)) for _ in range(7))


frappe.set_user("Administrator")
company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
abbr = frappe.db.get_value("Company", company, "abbr")
F = {}
try:
    def wh(n):
        name = f"OFF1 {n} {TAG} - {abbr}"
        if not frappe.db.exists("Warehouse", name):
            frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"OFF1 {n} {TAG}", "company": company}).insert(ignore_permissions=True)
        return name

    BR1, BR2 = wh("BR1"), wh("BR2")
    cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
    terr = frappe.db.get_value("Territory", {"is_group": 0}, "name")

    def customer(name, mob):
        return frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": "Individual", "customer_group": cg,
                               "territory": terr, "paris_mobile": mob, "mobile_no": mob}).insert(ignore_permissions=True).name

    def user(n):
        email = f"off1.{n}.{TAG}@test.example"
        u = frappe.get_doc({"doctype": "User", "email": email, "first_name": "OFF1", "last_name": n, "send_welcome_email": 0, "enabled": 1})
        u.insert(ignore_permissions=True)
        for r in ("Desk User", "PARIS Cashier"):
            if frappe.db.exists("Role", r):
                u.add_roles(r)
        return email

    CASHIERS = {n: user(n) for n in ("c1", "c2", "c3", "c4", "c5", "c6", "other")}
    walk = customer(f"OFF1 Walk-in {TAG}", mobile())

    cash = frappe.get_doc("Mode of Payment", "Cash")
    if not any(a.company == company for a in cash.accounts):
        cash.append("accounts", {"company": company, "default_account": frappe.db.get_value("Account", {"account_type": "Cash", "is_group": 0, "company": company}, "name")})
        cash.save(ignore_permissions=True)

    def profile(n, warehouse, users):
        name = f"OFF1 POS {n} {TAG}"
        frappe.get_doc({"doctype": "POS Profile", "__newname": name, "name": name, "company": company, "customer": walk, "warehouse": warehouse,
                        "currency": frappe.db.get_value("Company", company, "default_currency"),
                        "payments": [{"mode_of_payment": "Cash", "default": 1}], "applicable_for_users": [{"user": u, "default": 0} for u in users]}).insert(ignore_permissions=True, ignore_mandatory=True)
        return name

    P1 = profile("BR1", BR1, [CASHIERS[k] for k in ("c1", "c2", "c3", "c4", "c5", "c6")])
    P2 = profile("BR2", BR2, [CASHIERS["other"]])

    # customer A: a debt 40 days old, due 10 days ago, 50 loyalty points; customer B: another branch's customer with a credit limit
    MA, MB = mobile(), mobile()
    CA, CB = customer(f"OFF1 Alpha {TAG}", MA), customer(f"OFF1 Bravo {TAG}", MB)
    item = frappe.get_doc({"doctype": "Item", "item_code": f"OFF1-SVC-{TAG}", "item_name": "OFF1 service", "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
                           "is_stock_item": 0, "stock_uom": "Nos"}).insert(ignore_permissions=True)

    def debt(cust, amount, days_old, due_days_ago):
        si = frappe.get_doc({"doctype": "Sales Invoice", "customer": cust, "company": company, "set_posting_time": 1,
                             "posting_date": add_days(nowdate(), -days_old), "due_date": add_days(nowdate(), -due_days_ago),
                             "items": [{"item_code": item.name, "qty": 1, "rate": amount}]})
        si.insert(ignore_permissions=True)
        si.submit()
        return si.name

    debt(CA, 100, 40, 10)
    debt(CB, 777, 5, -20)
    lp = frappe.get_doc({"doctype": "Loyalty Program", "loyalty_program_name": f"OFF1 LP {TAG}", "loyalty_program_type": "Single Tier Program", "company": company,
                         "conversion_factor": 0.5, "from_date": add_days(nowdate(), -100),
                         "collection_rules": [{"tier_name": "T", "collection_factor": 10, "min_spent": 0}]}).insert(ignore_permissions=True)
    for c, pts in ((CA, 50), (CB, 900)):
        frappe.db.set_value("Customer", c, "loyalty_program", lp.name)
        frappe.get_doc({"doctype": "Loyalty Point Entry", "loyalty_program": lp.name, "customer": c, "loyalty_points": pts, "purchase_amount": pts * 10,
                        "company": company, "posting_date": nowdate(), "expiry_date": add_days(nowdate(), 300),
                        "invoice_type": "Sales Invoice", "invoice": frappe.db.get_value("Sales Invoice", {"customer": c}, "name")}).insert(ignore_permissions=True)
    cb = frappe.get_doc("Customer", CB)
    cb.append("credit_limits", {"company": company, "credit_limit": 5000})
    cb.paris_credit_limit_reason = "OFF1 fixture: credit limit for the other branch customer"
    cb.save(ignore_permissions=True)
    frappe.db.commit()
    F["ok"] = True
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    check("00_fixture", False, repr(e))

if F.get("ok"):
    check("00_fixture", True, f"{P1} {P2} {CA} {CB}")
    lookup = getattr(pos, "customer_lookup", None)

    # ---------------- A. the OFF-1 claim, measured: a BR1 cashier calls bootstrap
    frappe.set_user(CASHIERS["c1"])
    code, boot = code_of(pos.bootstrap, pos_profile=P1)
    blob = json.dumps(boot or {}, default=str)
    rows = (boot or {}).get("customers") or []
    check("A1_bootstrap_has_no_customer_list", code == "ok" and not rows, f"code={code} customers_returned={len(rows)}")
    check("A2_bootstrap_has_no_mobile_of_any_customer", MA not in blob and MB not in blob, "mobile numbers present" if (MA in blob or MB in blob) else "")
    check("A3_bootstrap_has_no_financial_fields", not any(k in blob for k in ('"outstanding"', '"credit_limit"', '"loyalty_points"')),
          "financial keys present" if any(k in blob for k in ('"outstanding"', '"credit_limit"', '"loyalty_points"')) else "no financial keys")
    check("A4_bootstrap_still_serves_the_screen", code == "ok" and all(k in boot for k in ("items", "profile", "payment_modes")), code)
    frappe.set_user("Administrator")

    # ---------------- B. D-090: exact mobile finds ONE customer
    frappe.set_user(CASHIERS["c1"])
    check("B0_lookup_exists", callable(lookup), "customer_lookup missing" if not lookup else "")
    if lookup:
        code, r = code_of(lookup, pos_profile=P1, mobile=MA)
        want_keys = {"customer", "customer_name", "mobile", "outstanding", "oldest_unpaid_days", "overdue", "overdue_days",
                     "loyalty_program", "loyalty_points", "loyalty_value"}
        check("B1_exact_mobile_returns_only_the_d090_fields", code == "ok" and set(r) == want_keys, f"{code} {sorted(r or {})}")
        check("B2_values", code == "ok" and (r["customer"], r["customer_name"], r["mobile"], r["outstanding"], r["oldest_unpaid_days"], r["overdue"],
                                             r["overdue_days"], r["loyalty_points"], r["loyalty_value"])
              == (CA, f"OFF1 Alpha {TAG}", MA, 100.0, 40, True, 10, 50, 25.0), r)
        code, rb = code_of(lookup, pos_profile=P1, mobile=MB)   # another branch's customer: still only the same minimal fields, nothing else
        check("B3_other_branch_customer_gets_no_credit_limit_or_invoice_data", code == "ok" and set(rb) == want_keys and "5000" not in json.dumps(rb)
              and "SINV" not in json.dumps(rb) and "ACC-" not in json.dumps(rb), f"{code} {sorted(rb or {})}")
        unknown = mobile()
        code, rn = code_of(lookup, pos_profile=P1, mobile=unknown)
        check("B4_unknown_number_is_a_clean_not_found", code == "CUSTOMER_NOT_FOUND", code)
        frappe.set_user("Administrator")
        logs = frappe.get_all("PARIS Audit Log", filters={"event": "pos_customer_lookup", "user": CASHIERS["c1"]},
                              fields=["user", "branch", "reference_name", "logged_at", "pos_profile", "details"])
        got = {(x.reference_name, x.branch, x.pos_profile) for x in logs}
        check("B5_each_lookup_is_logged_user_branch_customer_time", {(CA, BR1, P1), (CB, BR1, P1)} <= got and all(x.logged_at and x.user for x in logs)
              and any("miss" in (x.details or "") for x in logs), f"{len(logs)} rows")
        check("B6_log_of_a_miss_never_holds_the_full_number", all(unknown not in (x.details or "") for x in logs), "")

    # ---------------- C. attacks
    def attacks(who, label_prefix, fn, args_list, expect_codes):
        frappe.set_user(CASHIERS[who])
        return [code_of(fn, pos_profile=P1, **a)[0] for a in args_list]

    if lookup:
        bad = [{"mobile": "0101"}, {"mobile": MA[:-1]}, {"mobile": MA[:-2] + "%"}, {"mobile": "%"}, {"mobile": "_" * 11}, {"mobile": MA + " OR 1=1"},
               {"mobile": "OFF1 Alpha"}, {"mobile": ""}, {"mobile": None}, {"mobile": [MA]}, {"mobile": {"a": MA}}, {"mobile": "*"}, {"mobile": MA[:-1] + "*"}]
        codes = attacks("c2", "C1", lookup, bad, None)
        check("C1_partial_wildcard_name_and_list_searches_return_nothing", all(c == "BAD_PAYLOAD" for c in codes), codes)
        frappe.set_user(CASHIERS["c2"])
        check("C2_no_listing_function_returns_customers", not any(hasattr(pos, n) for n in ("search_customers", "list_customers", "customer_search")),
              "a listing function exists" if any(hasattr(pos, n) for n in ("search_customers", "list_customers", "customer_search")) else "no listing function")

        # enumeration: 40 distinct numbers in a row (one a real customer in the middle) -> blocked quickly, and a real number is then refused too
        frappe.set_user(CASHIERS["c3"])
        seq = [mobile() for _ in range(20)] + [MA] + [mobile() for _ in range(20)]
        res = [code_of(lookup, pos_profile=P1, mobile=m)[0] for m in seq]
        answered = [c for c in res if c in ("ok", "CUSTOMER_NOT_FOUND")]
        check("C3_enumeration_is_rate_limited_within_a_minute", len(answered) <= 6 and "RATE_LIMIT" in res, f"answered={len(answered)} of {len(res)}")
        check("C4_after_the_limit_a_real_number_is_refused_too", code_of(lookup, pos_profile=P1, mobile=MB)[0] == "RATE_LIMIT", "")
        frappe.set_user("Administrator")
        refusals = frappe.get_all("PARIS Audit Log", filters={"event": "pos_customer_lookup_refused", "user": CASHIERS["c3"]}, pluck="name")
        check("C5_refused_lookups_are_logged", len(refusals) >= 1, len(refusals))

        # a cashier of another branch's profile cannot use BR1's profile
        frappe.set_user(CASHIERS["other"])
        check("C6_cashier_not_on_the_profile_is_refused", code_of(lookup, pos_profile=P1, mobile=MA)[0] == "PERMISSION", "")
        frappe.set_user("Administrator")
        check("C7_guest_is_refused", (frappe.set_user("Guest") or True) and code_of(lookup, pos_profile=P1, mobile=MA)[0] != "ok", "")
        frappe.set_user("Administrator")

        # the other customer-keyed endpoints only answer for a customer THIS cashier looked up (no id guessing, no other branch's credit)
        frappe.set_user(CASHIERS["c4"])
        c_cb = code_of(pos.customer_balance, customer=CB, pos_profile=P1)[0]
        c_lb = code_of(pos.loyalty_balance, customer=CB)[0]
        check("C8_customer_balance_and_loyalty_refused_for_a_customer_not_looked_up", c_cb == "CUSTOMER_NOT_SELECTED" and c_lb == "CUSTOMER_NOT_SELECTED", (c_cb, c_lb))
        code_of(lookup, pos_profile=P1, mobile=MA)
        a_cb = code_of(pos.customer_balance, customer=CA, pos_profile=P1)
        a_lb = code_of(pos.loyalty_balance, customer=CA)
        check("C9_after_the_lookup_the_selected_customer_works", a_cb[0] == "ok" and a_cb[1]["outstanding"] == 100.0 and a_lb[0] == "ok" and a_lb[1]["points"] == 50,
              (a_cb[0], a_lb[0]))
        check("C10_the_grant_covers_only_that_customer", code_of(pos.customer_balance, customer=CB, pos_profile=P1)[0] == "CUSTOMER_NOT_SELECTED", "")
        frappe.set_user(CASHIERS["c5"])
        check("C11_the_grant_is_per_cashier", code_of(pos.customer_balance, customer=CA, pos_profile=P1)[0] == "CUSTOMER_NOT_SELECTED", "")
        check("C12_walk_in_customer_balance_still_works", code_of(pos.customer_balance, customer=walk, pos_profile=P1)[0] == "ok", "")
        frappe.set_user("Administrator")
    frappe.set_user("Administrator")
