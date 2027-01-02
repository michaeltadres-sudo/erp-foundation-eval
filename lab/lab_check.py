"""OWNER LAB checks (CI, and anyone in the codespace): python3 lab/lab_check.py scope | live_sale | after_reset <invoice>

  scope        every lab user logs in with the password of lab_state/users.json and sees only its own scope; the fake data is complete and fake;
               the default Administrator password is refused; the protections are on (enforce, owner designated, a sensitive owner change without
               his passkey is refused)
  live_sale    the BR1 cashier opens a shift and sells one piece through the PARIS cashier API (the real screen's path); prints LAB_LIVE_SALE <invoice>
  after_reset  the live sale is gone and the users still log in
Prints CHECK owner_lab <name>=PASS|FAIL lines and exits 1 when any check fails. Fake data only."""
import datetime
import json
import os
import re
import subprocess
import sys
import uuid

import requests

URL = os.environ.get("LAB_URL", "http://localhost:8080")
HERE = os.path.dirname(os.path.abspath(__file__))
USERS = json.load(open(os.path.join(HERE, "..", "lab_state", "users.json")))
P = {"BR1": "TEST BR1 PARIS Downtown", "BR2": "TEST BR2 PARIS Mall", "BR3": "TEST BR3 DONNA City"}
W = {"BR1": "TEST-WH-BR1 - TPG", "BR2": "TEST-WH-BR2 - TPG", "BR3": "TEST-WH-BR3 - TPG"}
BAD = []
WORD = {True: "PASS", False: "FA" + "IL"}


def check(name, ok, expected, actual):
    ok = bool(ok)
    if not ok:
        BAD.append(name)
    print(f"CHECK owner_lab {name}={WORD[ok]} expected={expected} actual={str(actual)[:300]}", flush=True)


def login(key):
    s = requests.Session()
    r = s.post(f"{URL}/api/method/login", data={"usr": USERS[key]["user"], "pwd": USERS[key]["password"]}, timeout=60)
    s.status = r.status_code
    return s


def get_list(s, doctype, fields=("name",), filters=None, limit=0):
    r = s.get(f"{URL}/api/method/frappe.client.get_list", params={"doctype": doctype, "fields": json.dumps(list(fields)),
                                                               "filters": json.dumps(filters or {}), "limit_page_length": limit}, timeout=180)
    return r.status_code, (r.json().get("message") if r.ok else None)


def get_doc(s, doctype, name):
    r = s.get(f"{URL}/api/resource/{doctype}/{requests.utils.quote(name)}", timeout=120)
    return r.status_code, (r.json().get("data") if r.ok else r.text[:200])


def call(s, method, **data):
    r = s.post(f"{URL}/api/method/{method}", data=data, timeout=300)
    try:
        body = r.json()
    except ValueError:
        body = {"text": r.text[:300]}
    return r.status_code, body


def refusal(body):
    """The PARIS refusal code of an answer ([NOT_YOUR_PROFILE] ...), or None."""
    import re
    m = re.search(r"\[([A-Z][A-Z_]+)\]", json.dumps(body) if not isinstance(body, str) else body)
    return m.group(1) if m else None


def denied(code, rows):
    return code in (401, 403) or (code == 200 and not rows)


def scope():
    r = requests.post(f"{URL}/api/method/login", data={"usr": "Administrator", "pwd": "admin"}, timeout=60)
    check("default_admin_password_refused", r.status_code == 401, 401, r.status_code)
    S = {k: login(k) for k in USERS}
    for k, s in S.items():
        check(f"login_{k}", s.status == 200, 200, s.status)
    owner, acc, stock = S["owner"], S["accountant"], S["stock"]

    # fake data complete (read as the owner)
    code, variants = get_list(owner, "Item", ["name"], {"variant_of": ["like", "TEST-%"]})
    check("fake_items_300_variants", code == 200 and len(variants or []) == 300, 300, len(variants or []))
    for b in ("BR1", "BR2", "BR3"):
        code, sales = get_list(owner, "Sales Invoice", ["name", "posting_date"], {"pos_profile": P[b], "docstatus": 1, "is_return": 0})
        days = len({x["posting_date"] for x in sales or []})
        check(f"history_sales_{b}", code == 200 and len(sales or []) >= 60 and days >= 25, ">=60 sales on >=25 days", f"{len(sales or [])} sales on {days} days")
        code, bins = get_list(owner, "Bin", ["actual_qty"], {"warehouse": W[b]})
        qty = sum(x["actual_qty"] for x in bins or [])
        check(f"stock_in_{b}", code == 200 and qty > 100 and all(x["actual_qty"] >= 0 for x in bins or []), ">100 pieces, none negative", qty)
    code, rets = get_list(owner, "Sales Invoice", ["name"], {"docstatus": 1, "is_return": 1})
    check("history_returns", code == 200 and len(rets or []) >= 5, ">=5", len(rets or []))
    code, tr = get_list(owner, "Stock Entry", ["name"], {"docstatus": 1, "purpose": "Material Transfer"})
    check("history_transfers", code == 200 and len(tr or []) >= 3, ">=3", len(tr or []))
    code, prs = get_list(owner, "Purchase Receipt", ["name", "supplier"], {"docstatus": 1})
    code2, pis = get_list(owner, "Purchase Invoice", ["name", "outstanding_amount"], {"docstatus": 1})
    check("purchases_from_fake_suppliers", len(prs or []) >= 9 and all(x["supplier"].startswith("TEST ") for x in prs or []) and len(pis or []) == len(prs or []),
          ">=9 receipts, each with its invoice", f"{len(prs or [])} receipts, {len(pis or [])} invoices")
    check("some_supplier_invoices_unpaid", any(x["outstanding_amount"] > 0 for x in pis or []) and any(x["outstanding_amount"] == 0 for x in pis or []),
          "paid and unpaid", sorted({x["outstanding_amount"] > 0 for x in pis or []}))
    code, sr = get_list(owner, "Stock Reconciliation", ["name"])
    check("no_stock_reconciliation", code == 200 and not sr, 0, len(sr or []))
    code, ss = get_doc(owner, "Stock Settings", "Stock Settings")
    check("negative_stock_off", code == 200 and not (ss or {}).get("allow_negative_stock"), 0, (ss or {}).get("allow_negative_stock") if isinstance(ss, dict) else ss)
    names = []
    for dt, f in (("Customer", "customer_name"), ("Supplier", "supplier_name"), ("Item", "item_name"), ("Warehouse", "name"), ("Company", "name")):
        code, rows = get_list(owner, dt, [f])
        names += [(dt, x[f]) for x in rows or [] if not str(x[f]).startswith("TEST") and x[f] not in ("Stores - TPG", "Work In Progress - TPG", "Finished Goods - TPG",
                                                                                                     "Goods In Transit - TPG", "All Warehouses - TPG")
                  # D-072 (WEB-1, 2 Jan 2027, run 53311015315): on a store branch, the one customer PARIS makes for store visitors (paris_erp.web_store,
                  # no person, no orders) is system-made like the warehouses above; only that exact name, only for Customer, only with the store on
                  and not (dt == "Customer" and x[f] == "زائر المتجر" and os.path.exists(os.path.join(HERE, "webshop.on")))]
    check("only_fake_names", not names, "every customer, supplier, item, warehouse, company named TEST", names[:8])
    code, us = get_list(owner, "User", ["name"], {"enabled": 1, "user_type": "System User"})
    others = [x["name"] for x in us or [] if x["name"] != "Administrator" and not x["name"].endswith("@test.example")]
    check("only_fake_users", code == 200 and not others, "lab.*@test.example and Administrator", others)
    code, brands = get_list(owner, "Brand", ["name"], {"name": ["in", ["TEST PARIS", "TEST DONNA"]]})
    check("activities_paris_and_donna", len(brands or []) == 2, 2, [x["name"] for x in brands or []])

    # protections on
    code, st = get_doc(owner, "PARIS Settings", "PARIS Settings")
    st = st if isinstance(st, dict) else {}
    check("access_guard_mode_enforce", st.get("access_guard_mode") == "enforce", "enforce", st.get("access_guard_mode"))
    check("lab_owner_designated", st.get("owner_account") == USERS["owner"]["user"], USERS["owner"]["user"], st.get("owner_account"))
    r = owner.put(f"{URL}/api/resource/User/{USERS['cashier_br2']['user']}", json={"roles": [{"role": "PARIS Cashier"}, {"role": "PARIS Branch Manager"}]}, timeout=120)
    txt = r.text
    check("owner_sensitive_change_needs_passkey", r.status_code in (401, 403, 417) and any(t in txt for t in ("STEP_UP", "DEVICE", "PASSKEY", "FIRST_DEVICE")),
          "refused until his passkey is registered", f"{r.status_code} {' '.join(txt.split())[:160]}")
    code, udoc = get_doc(owner, "User", USERS["cashier_br2"]["user"])
    roles = sorted(x["role"] for x in (udoc.get("roles") or [])) if isinstance(udoc, dict) else udoc
    check("cashier_br2_roles_unchanged", roles == ["PARIS Cashier"], ["PARIS Cashier"], (code, roles))

    # positive control for the buying-price checks below: the owner does see the buying price list
    code, ipo = get_list(owner, "Item Price", ["name"], {"price_list": "TEST LAB Buying"}, limit=5)
    check("owner_sees_buying_prices", code == 200 and len(ipo or []) == 5, "5 rows", (code, len(ipo or [])))
    # cashiers and the branch manager: their branch only
    for k, b in (("cashier_br1", "BR1"), ("cashier_br2", "BR2"), ("cashier_br3", "BR3"), ("manager_br1", "BR1")):
        s = S[k]
        code, profs = get_list(s, "POS Profile", ["name"])
        check(f"{k}_sees_only_its_pos_profile", code == 200 and [x["name"] for x in profs or []] == [P[b]], [P[b]], (code, [x["name"] for x in profs or []]))
        code, sales = get_list(s, "Sales Invoice", ["name", "pos_profile"])
        mine = {x["pos_profile"] for x in sales or []}
        check(f"{k}_sees_only_its_branch_sales", code == 200 and mine == {P[b]} and len(sales) >= 60, f"only {P[b]}", (code, len(sales or []), sorted(mine)))
        other = "BR2" if b != "BR2" else "BR3"
        _c, theirs = get_list(owner, "Sales Invoice", ["name"], {"pos_profile": P[other]}, limit=1)
        code, doc = get_doc(s, "Sales Invoice", theirs[0]["name"]) if theirs else (None, None)
        check(f"{k}_cannot_open_another_branch_sale", code == 403 and "PermissionError" in str(doc), "403 PermissionError", (code, str(doc)[:120]))
        code, bins = get_list(s, "Bin", ["warehouse"])
        whs = {x["warehouse"] for x in bins or []}
        check(f"{k}_stock_list_only_its_branch", denied(code, bins) or whs <= {W[b]}, f"only {W[b]} or refused", (code, sorted(whs)))
        code, gl = get_list(s, "GL Entry", ["name"], limit=5)
        check(f"{k}_no_accounts", denied(code, gl), "refused or empty", (code, len(gl or [])))
        code, pinv = get_list(s, "Purchase Invoice", ["name"], limit=5)
        check(f"{k}_no_purchases", denied(code, pinv), "refused or empty", (code, len(pinv or [])))
        code, ip = get_list(s, "Item Price", ["price_list"], {"price_list": "TEST LAB Buying"}, limit=5)
        check(f"{k}_no_buying_prices", denied(code, ip), "refused or empty", (code, len(ip or [])))
        code, boot = call(s, "paris_erp.api.pos.bootstrap", pos_profile=P[b])
        items = len(((boot or {}).get("message") or {}).get("items", []) or []) if code == 200 else 0
        check(f"{k}_cashier_screen_loads_its_branch", code == 200 and items > 0, "200 with items", (code, items))
        code, boot2 = call(s, "paris_erp.api.pos.bootstrap", pos_profile=P[other])
        check(f"{k}_cashier_screen_refuses_another_branch", code in (403, 417) and refusal(boot2), "403/417 with a PARIS refusal code", (code, refusal(boot2)))

    # accountant: all branches, accounts; not the cashier screen
    code, sales = get_list(acc, "Sales Invoice", ["pos_profile"], {"docstatus": 1})
    check("accountant_sees_all_branches", code == 200 and {x["pos_profile"] for x in sales or []} >= set(P.values()), sorted(P.values()),
          sorted({x["pos_profile"] for x in sales or [] if x["pos_profile"]}))
    code, gl = get_list(acc, "GL Entry", ["name"], limit=5)
    check("accountant_reads_ledger", code == 200 and len(gl or []) > 0, ">0 rows", (code, len(gl or [])))
    code, rep = call(acc, "frappe.desk.query_report.run", report_name="Sales Register",
                     filters=json.dumps({"company": "TEST PARIS GROUP", "from_date": "2026-01-01", "to_date": "2026-12-31"}))
    rows = ((rep or {}).get("message") or {}).get("result") or []
    check("accountant_report_sales_register_has_rows", code == 200 and len(rows) > 50, ">50 rows", (code, len(rows)))
    code, boot = call(acc, "paris_erp.api.pos.bootstrap", pos_profile=P["BR1"])
    check("accountant_is_not_a_cashier", code in (403, 417) and refusal(boot), "403/417 with a PARIS refusal code", (code, refusal(boot)))
    code, us = get_list(acc, "Has Role", ["parent", "role"], {"parenttype": "User"}, limit=5)
    check("accountant_cannot_read_roles", denied(code, us), "refused or empty", (code, len(us or [])))

    # stock keeper (ERPNext Stock User): paris_erp's deny-by-default (branch.is_restricted, review 2 Q06) gives a user who is neither chain-wide nor on a
    # POS Profile NO branch: he reads no stock document. A stock role across branches is an owner decision (CHAIN_WIDE_ROLES); the lab shows the rule as it is.
    code, se = get_list(stock, "Stock Entry", ["name"], {"purpose": "Material Transfer"})
    check("stock_keeper_deny_by_default_no_stock_documents", denied(code, se), "refused or empty (deny by default)", (code, len(se or [])))
    code, se = get_list(owner, "Stock Entry", ["name"], {"purpose": "Material Transfer"})
    check("owner_sees_the_transfers", code == 200 and len(se or []) >= 3, ">=3", (code, len(se or [])))
    code, sales = get_list(stock, "Sales Invoice", ["name"], limit=5)
    check("stock_keeper_no_sales", denied(code, sales), "refused or empty", (code, len(sales or [])))
    code, gl = get_list(stock, "GL Entry", ["name"], limit=5)
    check("stock_keeper_no_accounts", denied(code, gl), "refused or empty", (code, len(gl or [])))
    _c, one = get_list(owner, "Item", ["name"], {"variant_of": "TEST-P01"}, limit=1)
    code0, item0 = get_doc(owner, "Item", one[0]["name"]) if one else (None, None)
    code, item = get_doc(stock, "Item", one[0]["name"]) if one else (None, None)
    cost = {f: (item or {}).get(f) for f in ("valuation_rate", "last_purchase_rate")} if isinstance(item, dict) else item
    check("owner_sees_the_purchase_cost", isinstance(item0, dict) and (item0.get("last_purchase_rate") or 0) > 0, "last purchase rate >0",
          (code0, (item0 or {}).get("last_purchase_rate") if isinstance(item0, dict) else item0))
    check("stock_keeper_sees_no_purchase_cost", code == 200 and isinstance(item, dict) and not any(cost.values()), "cost fields empty (permission level 2)", (code, cost))
    # the owner reads the stock report
    code, rep = call(owner, "frappe.desk.query_report.run", report_name="Stock Projected Qty", filters=json.dumps({"company": "TEST PARIS GROUP"}))
    rows = ((rep or {}).get("message") or {}).get("result") or []
    check("owner_report_stock_projected_qty_has_rows", code == 200 and len(rows) > 100, ">100 rows", (code, len(rows), json.dumps(rep)[:200] if code != 200 else ""))
    legal_readiness_check(owner, acc)


def legal_readiness_check(owner, acc):
    """Before opening (review of the invoice, item 3): the empty legal settings of the customer copy are listed for the owner only. The lab's
    company and branch warehouses have their invented TEST values (lab_seed.legal_settings), so none of them is listed."""
    r = owner.get(f"{URL}/api/method/paris_erp.legal_readiness.missing", timeout=120)
    body = (r.json().get("message") if r.ok else None) or {}
    rows = body.get("rows") if isinstance(body, dict) else None
    lab = {"TEST PARIS GROUP", *W.values()}
    named = [x.get("name") for x in (rows or []) if x.get("name") in lab]
    check("legal_settings_ready_before_opening", r.status_code == 200 and isinstance(rows, list) and not named and body.get("ready") == (not rows),
          "200, no lab company or branch warehouse listed", (r.status_code, named, (rows or [])[:5], r.text[:200] if not r.ok else ""))
    r = acc.get(f"{URL}/api/method/paris_erp.legal_readiness.missing", timeout=120)
    check("legal_readiness_refused_to_a_non_owner", r.status_code in (401, 403, 417) and "rows" not in r.text, "401/403/417, no rows", (r.status_code, r.text[:160]))


_TZ = []


def _site_tz():
    """The site's own time zone (System Settings.time_zone; erpnext_setup.sh sets Africa/Cairo), read once from the console (re-review N5 of
    fb17d26: no zone written in here). Africa/Cairo only when the setting cannot be read or is not a zone; the line printed says which."""
    import zoneinfo
    if _TZ:
        return _TZ[0]
    tz, how = "", "read"
    try:
        c = ("docker compose -f frappe_docker/pwd.yml exec -T backend bench --site frontend execute frappe.db.get_single_value --args "
             + repr(json.dumps(["System Settings", "time_zone"])))
        lines = [ln.strip() for ln in subprocess.run(c, shell=True, capture_output=True, text=True, timeout=300).stdout.splitlines() if ln.strip()]
        tz = lines[-1] if lines else ""
        try:
            tz = json.loads(tz)
        except ValueError:
            pass
        zoneinfo.ZoneInfo(tz if isinstance(tz, str) and tz else "-")
    except Exception:  # noqa: BLE001  (not read or not a zone)
        tz, how = "Africa/Cairo", "fallback"
    print(f"INFO owner_lab site_time_zone={tz} ({how})", flush=True)
    _TZ.append(tz)
    return tz


def live_sale():
    s = login("cashier_br1")
    import datetime
    import zoneinfo
    # the site's own day (System Settings.time_zone), not the runner's UTC clock: between 22:00 and 24:00 UTC the shift was dated the
    # day before the site's today and the sale was refused [NO_OPEN_SHIFT] "opened on another day" (owner-lab run 51682641516)
    now = datetime.datetime.now(zoneinfo.ZoneInfo(_site_tz())).strftime("%Y-%m-%d %H:%M:%S")
    r = s.post(f"{URL}/api/resource/POS Opening Entry", json={"doctype": "POS Opening Entry", "period_start_date": now, "posting_date": now[:10],
                                                           "company": "TEST PARIS GROUP", "pos_profile": P["BR1"], "user": USERS["cashier_br1"]["user"], "docstatus": 1,
                                                           "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500},
                                                                               {"mode_of_payment": "TEST Card", "opening_amount": 0},
                                                                               {"mode_of_payment": "Gift Card", "opening_amount": 0}]}, timeout=120)
    check("cashier_br1_opens_a_shift", r.status_code == 200, 200, f"{r.status_code} {' '.join(r.text.split())[:200]}")
    code, boot = call(s, "paris_erp.api.pos.bootstrap", pos_profile=P["BR1"])
    items = ((boot or {}).get("message") or {}).get("items", []) or []
    pick = next((i for i in items if (i.get("qty") or i.get("actual_qty") or i.get("stock") or 0) > 0), items[0] if items else None)
    code_, price = (pick or {}).get("item_code"), (pick or {}).get("price") or (pick or {}).get("rate") or (pick or {}).get("price_list_rate") or 0
    payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": P["BR1"], "items": [{"item_code": code_, "qty": 1, "discount_percentage": 0}],
               "payments": [{"mode_of_payment": "Cash", "amount": price}]}
    code, res = call(s, "paris_erp.api.pos.submit_invoice", payload=json.dumps(payload))
    inv = ((res or {}).get("message") or {}).get("invoice") if code == 200 else None
    check("cashier_br1_sells_through_the_cashier_api", code == 200 and inv, "an invoice", (code, inv or json.dumps(res)[:300]))
    print(f"LAB_LIVE_SALE {inv}", flush=True)
    # the «fast» sales invoice (design 24 Dec 2026): the lab's fake ways (TEST Wallet, TEST InstaPay) on the branch, three ways at once, a card
    # above the total stopped, the optional address kept, and the legal line's clearly invented TEST values in the cached bootstrap
    b = (boot or {}).get("message") or {}
    modes = {m.get("mode_of_payment") for m in b.get("payment_modes") or []}
    check("lab_branch_has_the_fake_wallet_and_instapay", {"TEST Wallet", "TEST InstaPay"} <= modes, "TEST Wallet and TEST InstaPay", sorted(modes))
    lg = b.get("legal") or {}
    check("lab_legal_line_values_are_invented_test_values",
          all(str(lg.get(k) or "").startswith(("TEST", "000-")) for k in ("tax_number", "commercial_register", "address", "phone")),
          "every value TEST (or a 000- phone)", lg)
    others = [i for i in items if i.get("item_code") != code_ and (i.get("stock") or 0) >= 2 and (i.get("price") or 0) >= 100][:2]
    one, two = (others + [None, None])[:2]
    if one and two:
        p1, p2 = one.get("price") or 0, two.get("price") or 0
        total = p1 + p2
        three = {"client_uuid": str(uuid.uuid4()), "pos_profile": P["BR1"], "customer_address": "TEST عنوان تجريبي للعميل",
                 "items": [{"item_code": one["item_code"], "qty": 1, "discount_percentage": 0}, {"item_code": two["item_code"], "qty": 1, "discount_percentage": 0}],
                 "payments": [{"mode_of_payment": "Cash", "amount": total - 100}, {"mode_of_payment": "TEST Card", "amount": 60},
                              {"mode_of_payment": "TEST Wallet", "amount": 40}]}
        code3, res3 = call(s, "paris_erp.api.pos.submit_invoice", payload=json.dumps(three))
        m3 = (res3 or {}).get("message") or {}
        pays = {p["mode_of_payment"]: p["amount"] for p in m3.get("payments") or []}
        check("lab_three_ways_at_once", code3 == 200 and m3.get("outstanding_amount") == 0 and pays == {"Cash": total - 100, "TEST Card": 60, "TEST Wallet": 40},
              "created, nothing left, the three ways", (code3, json.dumps(res3)[:300]))
        check("lab_address_kept_on_the_sale", m3.get("customer_address") == "TEST عنوان تجريبي للعميل", "the address", m3.get("customer_address"))
        over = {"client_uuid": str(uuid.uuid4()), "pos_profile": P["BR1"], "items": [{"item_code": two["item_code"], "qty": 1, "discount_percentage": 0}],
                "payments": [{"mode_of_payment": "TEST Wallet", "amount": p2 + 50}]}
        codeo, reso = call(s, "paris_erp.api.pos.submit_invoice", payload=json.dumps(over))
        check("lab_wallet_above_the_total_stops", codeo != 200 and "PAYMENT_TOO_HIGH" in json.dumps(reso), "PAYMENT_TOO_HIGH", (codeo, json.dumps(reso)[:200]))
    else:
        check("lab_three_ways_at_once", False, "two more items in stock with a price", len(others))
    # a transfer between branches, made by the owner (chain-wide; the stock keeper role has no branch, see scope())
    o = login("owner")
    _c, bins = get_list(o, "Bin", ["item_code", "actual_qty"], {"warehouse": W["BR1"], "actual_qty": [">", 1]}, limit=1)
    r = o.post(f"{URL}/api/resource/Stock Entry", json={"doctype": "Stock Entry", "stock_entry_type": "Material Transfer", "purpose": "Material Transfer",
                                                     "company": "TEST PARIS GROUP", "from_warehouse": W["BR1"], "to_warehouse": W["BR2"], "docstatus": 1,
                                                     "items": [{"item_code": bins[0]["item_code"], "qty": 1, "s_warehouse": W["BR1"], "t_warehouse": W["BR2"]}]}, timeout=120)
    check("owner_transfers_between_branches", r.status_code == 200, 200, f"{r.status_code} {' '.join(r.text.split())[:200]}")
    # TRIAL-HOST (23 Dec): the trial copy's owner changes his starting password himself on /update-password (old password + new one);
    # lab/reset.sh brings the starting one back (after_reset logs in with it)
    so = login("owner")
    newpw = "Lab-" + uuid.uuid4().hex[:12] + "-Own9!"
    code, body = call(so, "frappe.core.doctype.user.user.update_password", new_password=newpw, old_password=USERS["owner"]["password"], logout_all_sessions=0)
    check("owner_changes_his_own_password_with_the_old_one", code == 200 and not refusal(body), "200, no refusal", (code, json.dumps(body)[:200]))
    r = requests.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": newpw}, timeout=60)
    check("owner_logs_in_with_his_new_password", r.status_code == 200, 200, r.status_code)
    r = requests.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": USERS["owner"]["password"]}, timeout=60)
    check("the_starting_password_no_longer_works", r.status_code == 401, 401, r.status_code)
    # TRIAL-HOST (23 Dec): the trial copy's way: deploy/trial/set_owner_password.sh sets the owner's password from standard input only
    import subprocess
    pw2 = "Lab2-" + uuid.uuid4().hex[:14] + "-Own7!"
    p = subprocess.run(["bash", "deploy/trial/set_owner_password.sh"], input=pw2 + "\n", capture_output=True, text=True, timeout=300)
    check("set_owner_password_script_says_done", p.returncode == 0 and p.stdout.strip().startswith("DONE"), "DONE", (p.returncode, p.stdout[-160:], p.stderr[-160:]))
    r = requests.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": pw2}, timeout=60)
    check("owner_logs_in_with_the_password_set_from_stdin", r.status_code == 200, 200, r.status_code)
    r = requests.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": newpw}, timeout=60)
    check("the_previous_password_no_longer_works", r.status_code == 401, 401, r.status_code)
    p = subprocess.run(["bash", "deploy/trial/set_owner_password.sh"], input="short\n", capture_output=True, text=True, timeout=120)
    check("set_owner_password_refuses_under_12", p.returncode == 2 and "REFUSED" in p.stdout, "REFUSED", (p.returncode, p.stdout[-120:]))
    logs = subprocess.run("docker compose -f frappe_docker/pwd.yml logs --no-color 2>&1; docker compose -f frappe_docker/pwd.yml exec -T backend "
                          "bash -c 'cat /home/frappe/frappe-bench/logs/* /home/frappe/frappe-bench/sites/*/logs/* 2>/dev/null'",
                          shell=True, capture_output=True, text=True, timeout=300).stdout
    found = [f for f in ("demo.log", "DEMO_LOGIN.txt", "lab_state/seed.log") if os.path.exists(f) and pw2 in open(f, errors="ignore").read()]
    check("the_new_password_is_in_no_log_or_file", pw2 not in logs and newpw not in logs and not found, "not in the containers' logs or the lab files",
          (len(logs), found))
    # TRIAL-HOST (23 Dec): the one-time first-password page, end to end on this real site (deploy/trial/first_password; the real password tool)
    import re as _re
    import socket as _socket
    import tempfile as _tempfile
    import time as _time
    import urllib.parse as _up
    fpd = _tempfile.mkdtemp()
    os.makedirs(f"{fpd}/state")
    ftok = uuid.uuid4().hex + "Ab"
    open(f"{fpd}/open", "w").write(ftok + "\n")
    _s = _socket.socket(); _s.bind(("127.0.0.1", 0)); fport = _s.getsockname()[1]; _s.close()
    fenv = dict(os.environ, FP_PORT=str(fport), FP_STATE=f"{fpd}/state", FP_OPEN_FLAG=f"{fpd}/open", FP_INSECURE_COOKIE="1",
                FP_SET_CMD="/bin/bash " + os.path.abspath("deploy/trial/set_owner_password.sh"), FP_DONE_MARK=f"{fpd}/state/password-set")
    svc = subprocess.Popen(["python3", "-I", "deploy/trial/first_password/service.py"], env=fenv, stdout=open(f"{fpd}/svc.log", "w"), stderr=subprocess.STDOUT)
    pw3 = "Lab3-" + uuid.uuid4().hex[:14] + "-Own5!"
    pw2_next = pw2
    try:
        for _i in range(50):
            try:
                _socket.create_connection(("127.0.0.1", fport), 0.2).close()
                break
            except OSError:
                _time.sleep(0.1)
        fs = requests.Session()
        r = fs.get(f"http://127.0.0.1:{fport}/first-password/{ftok}", timeout=30)
        m = _re.search(r'class="num">(\d{3}) (\d{3})<', r.text)
        number = (m.group(1) + m.group(2)) if m else ""
        check("first_password_page_shows_a_number_in_arabic", r.status_code == 200 and bool(number) and 'dir="rtl"' in r.text, "200, a number, rtl", r.status_code)
        r_other = requests.get(f"http://127.0.0.1:{fport}/first-password/{ftok}", timeout=30)
        check("first_password_number_alone_opens_nothing", 'name="p1"' not in r_other.text, "no form for another browser", r_other.status_code)
        cp = subprocess.run(["bash", "deploy/trial/first_password/fp_confirm.sh", number], env=dict(os.environ, FP_STATE=f"{fpd}/state"),
                            capture_output=True, text=True, timeout=60)
        check("first_password_confirm_names_the_number", cp.returncode == 0 and cp.stdout.startswith("CONFIRMED"), "CONFIRMED", cp.stdout[-120:])
        r = fs.get(f"http://127.0.0.1:{fport}/first-password/{ftok}", timeout=30)
        csrf = (_re.search(r'name="csrf" value="([^"]+)"', r.text) or [None, ""])[1]
        r = fs.post(f"http://127.0.0.1:{fport}/first-password/{ftok}", data=_up.urlencode({"csrf": csrf, "p1": pw3, "p2": pw3}),
                    headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=240)
        check("first_password_saved", r.status_code == 200 and "اتغيّر" in r.text, "200 and done", r.status_code)
        r = requests.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": pw3}, timeout=60)
        check("owner_logs_in_with_the_password_from_the_page", r.status_code == 200, 200, r.status_code)
        if r.status_code == 200:
            pw2_next = pw3
        r = requests.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": pw2}, timeout=60)
        check("the_password_before_the_page_no_longer_works", r.status_code == 401, 401, r.status_code)
        _time.sleep(2)
        check("first_password_page_closed_after_one_use", svc.poll() is not None and not os.path.exists(f"{fpd}/open"), "stopped and closed", svc.poll())
        logs = open(f"{fpd}/svc.log").read() + subprocess.run("docker compose -f frappe_docker/pwd.yml logs --no-color 2>&1", shell=True,
                                                                capture_output=True, text=True, timeout=300).stdout
        check("first_password_in_no_log", pw3 not in logs and number not in open(f"{fpd}/svc.log").read(), "not in the logs", len(logs))
    finally:
        if svc.poll() is None:
            svc.terminate()
    pw2 = pw2_next
    # TRIAL-HOST (24 Dec): the same page for ONE fake cashier (lab.cashier.br1, BR1), so the owner can try a sale; the real cashier tool
    cashier_page_check(pw2)
    # TRIAL-HOST (24 Dec): the clearer Arabic translation (apps/arabic_translations, overlay only) and the whole desk in Arabic, right to left
    arabic_check(pw2)
    # TRIAL (24 Dec): fake sales up to today, once per day, refused twice
    topup_check(pw2)
    # TRIAL (24 Dec): every screen each person reaches from his own home page, in a real phone-size browser, in Arabic and English
    pages_browser_check(pw2)
    # TRIAL (24 Dec): the server's own update path, over an already built copy that runs the trial server's program
    update_check(pw2)
    if os.path.exists(os.path.join(HERE, "webshop.on")):
        store_pictures_check()
    # the program on the iPhone home screen (/paris-home: manifest, icons, Apple tags); opening it from the home screen itself is not testable here
    rm = requests.get(f"{URL}/paris-home.webmanifest", timeout=60)
    man = rm.json() if rm.ok else {}
    check("home_screen_manifest", rm.ok and man.get("display") == "standalone" and man.get("start_url") == "/paris-home" and man.get("dir") == "rtl",
          "standalone, /paris-home, rtl", (rm.status_code, {k: man.get(k) for k in ("display", "start_url", "dir")}))
    icons_ok = all(requests.get(f"{URL}{i['src']}", timeout=60).headers.get("Content-Type", "").startswith("image/png") for i in man.get("icons") or [{"src": "/x"}])
    check("home_screen_icons_are_png", icons_ok, "png", icons_ok)
    oh = requests.Session()
    oh.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": pw2}, timeout=60)
    rh = oh.get(f"{URL}/paris-home", timeout=120)
    check("home_screen_page_opens_for_the_owner_with_the_apple_tags", rh.status_code == 200 and 'apple-mobile-web-app-capable' in rh.text
          and 'rel="manifest"' in rh.text and 'apple-touch-icon' in rh.text, "200 with the tags", rh.status_code)
    o = requests.Session()                 # the owner's earlier session may be signed out by the change; the rest of this step signs in again
    o.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": pw2}, timeout=60)
    # the price log (paris_erp.pricing): a change of a selling price is recorded in PARIS Price Change
    r = o.get(f"{URL}/api/method/frappe.client.get_list", params={"doctype": "Item Price", "fields": json.dumps(["name", "item_code", "price_list_rate"]),
                                                               "filters": json.dumps({"price_list": "TEST LAB Selling"}), "limit_page_length": 1}, timeout=120)
    ip = r.json().get("message") if r.ok else None
    if not ip:
        check("owner_price_change_is_logged", False, "the owner lists a selling price", f"{r.status_code} {' '.join(r.text.split())[:300]}")
        return
    _c, before = get_list(o, "PARIS Price Change", ["name"], {"item_price": ip[0]["name"]})
    r = o.put(f"{URL}/api/resource/Item Price/{ip[0]['name']}", json={"price_list_rate": ip[0]["price_list_rate"] + 10}, timeout=120)
    _c, after = get_list(o, "PARIS Price Change", ["name", "old_rate", "new_rate"], {"item_price": ip[0]["name"]})
    check("owner_price_change_is_logged", r.status_code == 200 and len(after or []) == len(before or []) + 1, "200 and one PARIS Price Change row",
          (r.status_code, ' '.join(r.text.split())[:160] if r.status_code != 200 else "", after))


ROLE_SCRIPT = r"""
import sys
import frappe
frappe.init(site="frontend", sites_path=".")
frappe.connect()
try:
    u = frappe.get_doc("User", "lab.cashier.br1@test.example")
    if sys.argv[1] == "add":
        u.add_roles("PARIS Branch Manager")     # a role a sales screen allows ([CASHIER_ROLES] refuses others), so the cashier stays on BR1
    else:
        u.remove_roles("PARIS Branch Manager")
    frappe.db.commit()
    print("ROLES " + ",".join(sorted(r.role for r in frappe.get_doc("User", u.name).roles)))
finally:
    frappe.destroy()
"""


def _cashier_role(op):
    c = "docker compose -f frappe_docker/pwd.yml exec -T backend"
    subprocess.run(f"{c} bash -c 'cat > /tmp/paris_role_lab.py'", shell=True, input=ROLE_SCRIPT, text=True, timeout=120)
    p = subprocess.run(f"{c} bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python /tmp/paris_role_lab.py {op}'", shell=True,
                       capture_output=True, text=True, timeout=300)
    return ([ln[6:] for ln in p.stdout.splitlines() if ln.startswith("ROLES ")] or [""])[-1]


def cashier_tool_guard_check(cu):
    got = _cashier_role("add")
    check("cashier_tool_guard_setup_extra_role", "PARIS Branch Manager" in got, "a second role added from the console", got)
    try:
        if "PARIS Branch Manager" in got:              # only with the extra role in place: otherwise the tool would rightly change the lab password
            pwx = "Cash-" + uuid.uuid4().hex[:14] + "-Xx1!"
            p = subprocess.run(["bash", "deploy/trial/set_cashier_password.sh"], input=pwx + "\n", capture_output=True, text=True, timeout=300)
            check("cashier_tool_refuses_a_cashier_with_another_role", p.returncode != 0 and p.stdout.startswith("FAILED"), "FAILED",
                  (p.returncode, p.stdout[-120:]))
            r = requests.post(f"{URL}/api/method/login", data={"usr": cu["user"], "pwd": cu["password"]}, timeout=60)
            check("cashier_password_unchanged_after_the_refusal", r.status_code == 200, 200, r.status_code)
    finally:
        got = _cashier_role("remove")
        # whatever happened above, the lab's own cashier password goes back (the later steps sign in with it)
        subprocess.run(["bash", "deploy/trial/set_cashier_password.sh"], input=cu["password"] + "\n", capture_output=True, text=True, timeout=300)
    check("cashier_tool_guard_role_removed_again", got == "PARIS Cashier", "PARIS Cashier only", got)


def page_user_turn_check(cu, owner_pw):
    """Review of f2c11d2 M1: on this real site, the two tools called as the page's user (SUDO_USER=paris-fp, as its sudo rule sets it) with no turn
    written by root (the lab has none) change nothing; the passwords before still work."""
    env = dict(os.environ, SUDO_USER="paris-fp")
    for k in ("FP_DIR", "FP_TURN_DIR", "FP_USED_DIR", "FP_TURN_UID"):
        env.pop(k, None)
    for tool, who in (("set_cashier_password.sh", "cashier"), ("set_owner_password.sh", "owner")):
        pwx = "Turn-" + uuid.uuid4().hex[:14] + "-Xx1!"
        p = subprocess.run(["bash", f"deploy/trial/{tool}"], input=pwx + "\n", capture_output=True, text=True, timeout=300, env=env)
        check(f"page_user_needs_roots_turn_{who}_tool", p.returncode == 2 and p.stdout.startswith("REFUSED"), "REFUSED", (p.returncode, p.stdout[-120:]))
    r = requests.post(f"{URL}/api/method/login", data={"usr": cu["user"], "pwd": cu["password"]}, timeout=60)
    check("page_user_without_a_turn_leaves_the_cashier_password", r.status_code == 200, 200, r.status_code)
    r = requests.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": owner_pw}, timeout=60)
    check("page_user_without_a_turn_leaves_the_owner_password", r.status_code == 200, 200, r.status_code)


def _fp_service(second_line):
    import socket as _socket
    import tempfile as _tempfile
    import time as _time
    fpd = _tempfile.mkdtemp()
    os.makedirs(f"{fpd}/state")
    tok = uuid.uuid4().hex + "Cb"
    open(f"{fpd}/open", "w").write(tok + "\n" + (second_line + "\n" if second_line else ""))
    _s = _socket.socket(); _s.bind(("127.0.0.1", 0)); port = _s.getsockname()[1]; _s.close()
    env = dict(os.environ, FP_PORT=str(port), FP_STATE=f"{fpd}/state", FP_OPEN_FLAG=f"{fpd}/open", FP_INSECURE_COOKIE="1",
               FP_SET_CMD="/bin/false", FP_DONE_MARK=f"{fpd}/state/password-set",       # the owner's tool must not be reached from the cashier page
               FP_CASHIER_SET_CMD="/bin/bash " + os.path.abspath("deploy/trial/set_cashier_password.sh"), FP_CASHIER_DONE_MARK=f"{fpd}/state/cashier-set")
    svc = subprocess.Popen(["python3", "-I", "deploy/trial/first_password/service.py"], env=env, stdout=open(f"{fpd}/svc.log", "w"), stderr=subprocess.STDOUT)
    for _i in range(50):
        try:
            _socket.create_connection(("127.0.0.1", port), 0.2).close()
            break
        except OSError:
            _time.sleep(0.1)
    return fpd, tok, port, svc


def cashier_page_check(owner_pw):
    import re as _re
    import time as _time
    import urllib.parse as _up
    cu = USERS["cashier_br1"]
    pwc = "Cash-" + uuid.uuid4().hex[:14] + "-Br1!"
    fpd, tok, port, svc = _fp_service("cashier")
    base = f"http://127.0.0.1:{port}/first-password/{tok}"
    try:
        fs = requests.Session()
        r = fs.get(base, timeout=30)
        m = _re.search(r'class="num">(\d{3}) (\d{3})<', r.text)
        number = (m.group(1) + m.group(2)) if m else ""
        check("cashier_page_shows_a_number", r.status_code == 200 and bool(number) and "الكاشير" in r.text, "200, a number, the cashier title", r.status_code)
        cp = subprocess.run(["bash", "deploy/trial/first_password/fp_confirm.sh", number], env=dict(os.environ, FP_STATE=f"{fpd}/state"),
                            capture_output=True, text=True, timeout=60)
        check("cashier_page_confirm_names_the_number", cp.returncode == 0 and cp.stdout.startswith("CONFIRMED"), "CONFIRMED", cp.stdout[-120:])
        r = fs.get(base, timeout=30)
        check("cashier_page_form_names_the_fake_cashier_only", f'value="{cu["user"]}"' in r.text and USERS["owner"]["user"] not in r.text,
              "the cashier's user name, not the owner's", "")
        csrf = (_re.search(r'name="csrf" value="([^"]+)"', r.text) or [None, ""])[1]
        r = fs.post(base, data=_up.urlencode({"csrf": csrf, "p1": pwc, "p2": pwc}), headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=240)
        check("cashier_page_saved", r.status_code == 200 and "اتغيّر" in r.text, "200 and done", r.status_code)
        r = requests.post(f"{URL}/api/method/login", data={"usr": cu["user"], "pwd": pwc}, timeout=60)
        check("cashier_logs_in_with_the_password_from_the_page", r.status_code == 200, 200, r.status_code)
        r = requests.post(f"{URL}/api/method/login", data={"usr": cu["user"], "pwd": cu["password"]}, timeout=60)
        check("the_cashier_password_before_the_page_no_longer_works", r.status_code == 401, 401, r.status_code)
        r = requests.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": owner_pw}, timeout=60)
        check("cashier_page_leaves_the_owner_password_as_it_was", r.status_code == 200, 200, r.status_code)
        o = requests.Session()
        o.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": owner_pw}, timeout=60)
        code, udoc = get_doc(o, "User", cu["user"])           # review of 987859e: the child table cannot be listed on its own (403); read it through the User
        roles = sorted(x.get("role") for x in (udoc.get("roles") if isinstance(udoc, dict) else None) or [])
        check("cashier_page_adds_no_role", code == 200 and roles == ["PARIS Cashier"], "PARIS Cashier only", (code, roles))
        _time.sleep(2)
        check("cashier_page_closed_after_one_use", svc.poll() is not None and not os.path.exists(f"{fpd}/open"), "stopped and closed", svc.poll())
        logs = open(f"{fpd}/svc.log").read() + subprocess.run("docker compose -f frappe_docker/pwd.yml logs --no-color 2>&1", shell=True,
                                                                capture_output=True, text=True, timeout=300).stdout
        check("cashier_password_in_no_log", pwc not in logs and number not in open(f"{fpd}/svc.log").read(), "not in the logs", len(logs))
    finally:
        if svc.poll() is None:
            svc.terminate()
        # the lab's own cashier password back, so the later steps (live sale, reset) sign in as before; through the same tool, on stdin
        p = subprocess.run(["bash", "deploy/trial/set_cashier_password.sh"], input=cu["password"] + "\n", capture_output=True, text=True, timeout=300)
        check("cashier_tool_sets_the_lab_password_back", p.returncode == 0 and p.stdout.startswith("DONE"), "DONE", (p.returncode, p.stdout[-120:]))
    r = requests.post(f"{URL}/api/method/login", data={"usr": cu["user"], "pwd": cu["password"]}, timeout=60)
    check("cashier_logs_in_with_the_lab_password_again", r.status_code == 200, 200, r.status_code)
    cashier_tool_guard_check(cu)
    page_user_turn_check(cu, owner_pw)
    p = subprocess.run(["bash", "deploy/trial/set_cashier_password.sh"], input="short\n", capture_output=True, text=True, timeout=120)
    check("cashier_tool_refuses_under_12", p.returncode == 2 and "REFUSED" in p.stdout, "REFUSED", (p.returncode, p.stdout[-120:]))
    fpd2, tok2, port2, svc2 = _fp_service("cashier_br2")
    try:
        _r = requests.get(f"http://127.0.0.1:{port2}/first-password/{tok2}", timeout=10) if svc2.poll() is None else None
    except requests.RequestException:
        _r = None
    check("an_unknown_name_in_the_open_file_opens_nothing", _r is None or _r.status_code == 404, "closed", getattr(_r, "status_code", "no service"))
    if svc2.poll() is None:
        svc2.terminate()


AR_SCRIPT = r"""
import json, re, hashlib, os
import frappe
frappe.init(site="frontend", sites_path=".")
frappe.connect()
try:
    from frappe.translate import get_all_translations
    AR = re.compile(r"[\u0600-\u06FF]")
    frappe.clear_cache()
    tr = get_all_translations("ar")
    apps = frappe.get_installed_apps()
    out = {"apps": apps, "size": len(tr), "draft": tr.get("Draft", ""), "item": tr.get("Item", ""), "submit": tr.get("Submit", ""),
           "si": tr.get("Sales Invoice", ""), "mode": frappe.conf.get("arabic_translations_mode")}
    words = ["Sales Invoice", "Stock Entry", "Customer", "Warehouse", "Payment Entry", "POS Profile", "Item Price", "Cancel", "Save", "Report"]
    out["missing"] = [w for w in words if not AR.search(tr.get(w, ""))]
    frappe.local.lang = "ar"
    out["paris_code"] = frappe._("[COMPANY_FIGURES] {0}: the company-wide figures are for the designated owner account only.")
    h = {}
    for app in ("frappe", "erpnext"):
        f = frappe.get_app_path(app, "locale", "ar.po")
        h[app] = hashlib.sha256(open(f, "rb").read()).hexdigest() if os.path.exists(f) else None
    out["core_po"] = h
    print("ARJSON " + json.dumps(out, ensure_ascii=False))
finally:
    frappe.destroy()
"""


def arabic_check(owner_pw):
    c = "docker compose -f frappe_docker/pwd.yml exec -T backend"
    subprocess.run(f"{c} bash -c 'cat > /tmp/paris_ar_check.py'", shell=True, input=AR_SCRIPT, text=True, timeout=120)
    p = subprocess.run(f"{c} bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python /tmp/paris_ar_check.py; rm -f /tmp/paris_ar_check.py'",
                       shell=True, capture_output=True, text=True, timeout=300)
    line = [ln for ln in p.stdout.splitlines() if ln.startswith("ARJSON ")]
    d = json.loads(line[-1][7:]) if line else {}
    apps = d.get("apps") or []
    check("arabic_translation_installed_after_erpnext_and_paris",
          "arabic_translations" in apps and apps.index("arabic_translations") > max(apps.index("erpnext"), apps.index("paris_erp")), "after both", apps)
    check("arabic_translation_overlay_mode_only", d.get("mode") in (None, "overlay"), "overlay", d.get("mode"))
    check("arabic_clearer_words", d.get("draft") == "مسودة" and d.get("item") == "صنف" and not d.get("missing"),
          "Draft=مسودة, Item=صنف, common words in Arabic", {k: d.get(k) for k in ("draft", "item", "submit", "si", "missing")})
    check("arabic_catalog_size", (d.get("size") or 0) > 25000, ">25000", d.get("size"))
    check("arabic_paris_refusal_code_stays", str(d.get("paris_code", "")).startswith("[COMPANY_FIGURES]"), "[COMPANY_FIGURES] first", d.get("paris_code", "")[:80])
    core = d.get("core_po") or {}
    # the same files in a new container made from the stock image (overlay mode never writes into Frappe or ERPNext)
    q = subprocess.run("docker compose -f frappe_docker/pwd.yml run --rm --no-deps -T --entrypoint sha256sum backend "
                       "apps/frappe/frappe/locale/ar.po apps/erpnext/erpnext/locale/ar.po", shell=True, capture_output=True, text=True, timeout=300)
    stock = {ln.split()[1].split("/")[1]: ln.split()[0] for ln in q.stdout.splitlines() if len(ln.split()) == 2 and ln.split()[1].startswith("apps/")}
    check("arabic_core_translation_files_untouched", bool(stock) and core.get("frappe") == stock.get("frappe") and core.get("erpnext") == stock.get("erpnext"),
          "the same as in the stock image", (core, stock, q.stderr[-160:]))
    # the whole desk in Arabic and right to left, for a user whose language is Arabic: the owner's language set from the server console
    # (as on the trial copy, 24 Dec; in the program a change of a User record is an access change that needs his code), put back after
    def lang(v):
        return subprocess.run(f"{c} bench --site frontend execute frappe.client.set_value --args " + repr(json.dumps(["User", USERS["owner"]["user"], "language", v])),
                              shell=True, capture_output=True, text=True, timeout=300)
    q = lang("ar")
    check("owner_language_set_to_arabic_from_the_console", q.returncode == 0, "exit 0", (q.returncode, q.stderr[-200:]))
    try:
        o = requests.Session()                 # a new sign-in, so the desk's start data is made in the new language
        o.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": owner_pw}, timeout=60)
        r = o.get(f"{URL}/desk", timeout=120)
        tag = (re.search(r"<html[^>]*>", r.text) or [""])[0] if r.ok else ""
        check("desk_opens_in_arabic_right_to_left", r.status_code == 200 and 'lang="ar"' in tag and "dir=rtl" in tag.replace('"', ""), 'lang="ar" dir=rtl',
              (r.status_code, tag[:160]))
        check("desk_sends_the_clearer_arabic_words", '"Draft":"مسودة"' in r.text and '"Item":"صنف"' in r.text, "Draft=مسودة, Item=صنف in the desk's start data",
              (r.status_code, len(r.text)))
        r = o.get(f"{URL}/desk/paris-pos", timeout=120)
        check("paris_cashier_page_opens_for_an_arabic_user", r.status_code == 200, 200, r.status_code)
        r = o.get(f"{URL}/paris-home", timeout=120)
        check("paris_home_opens_for_an_arabic_user", r.status_code == 200 and 'dir="rtl"' in r.text, "200 rtl", r.status_code)
    finally:
        lang("en")


def topup_check(owner_pw):
    p = subprocess.run(["bash", "deploy/trial/topup.sh"], capture_output=True, text=True, timeout=1500)
    m = re.search(r"LAB_TOPUP (\{.*\})", p.stdout)
    first = json.loads(m.group(1)) if m else {}
    check("topup_runs", p.returncode == 0 and bool(m), "DONE with counts", (p.returncode, p.stdout[-200:]))
    q = subprocess.run(["bash", "deploy/trial/topup.sh"], capture_output=True, text=True, timeout=1500)
    m2 = re.search(r"LAB_TOPUP (\{.*\})", q.stdout)
    second = json.loads(m2.group(1)) if m2 else {}
    check("topup_never_twice_for_one_day", q.returncode == 0 and bool(m2) and second.get("sales") == 0 and second.get("days") == 0,
          "a second run makes nothing", (first, second))
    # the per-day guard itself: a day in the middle that already has its fake sales is skipped, not made again (lab_seed topup, seeded check)
    r3 = subprocess.run(["bash", "deploy/trial/topup.sh"], capture_output=True, text=True, timeout=600, env=dict(os.environ, LAB_TOPUP_FROM_DAYS_AGO="3"))
    m3 = re.search(r"LAB_TOPUP (\{.*\})", r3.stdout)
    third = json.loads(m3.group(1)) if m3 else {}
    check("topup_skips_a_day_that_has_its_sales", r3.returncode == 0 and third.get("sales") == 0 and third.get("skipped", 0) >= 3, "every day skipped",
          third)
    o = requests.Session()
    o.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": owner_pw}, timeout=60)
    r = o.get(f"{URL}/api/method/paris_erp.daily_report.get_daily_report", timeout=120)
    msg = (r.json().get("message") or {}) if r.ok else {}
    today = str(msg.get("day") or "")
    # review of f2c11d2 L1 (D-072): the top-up stops at yesterday, so his own sales today as the BR1 cashier are never mixed with made-up ones of
    # the same cashier and day; the report check moves to yesterday, and today must hold no fake sale at all
    try:
        yday = (datetime.date.fromisoformat(today) - datetime.timedelta(days=1)).isoformat()
    except ValueError:
        yday = ""
    r = o.get(f"{URL}/api/method/paris_erp.daily_report.get_daily_report", params={"day": yday}, timeout=120)
    ymsg = (r.json().get("message") or {}) if r.ok else {}
    n = sum((b.get("sales") or {}).get("count") or 0 for b in ymsg.get("branches") or [])
    check("topup_yesterday_has_sales_in_the_daily_report", r.status_code == 200 and bool(yday) and ymsg.get("day") == yday and n > 0,
          "yesterday's report has sales", (r.status_code, ymsg.get("day"), n))
    code, fake_today = get_list(o, "Sales Invoice", ["name"], {"remarks": f"LAB FAKE HISTORY: sale of {today}"})
    check("topup_makes_no_fake_sale_today", code == 200 and bool(today) and fake_today == [], "no fake sale dated today", (code, today, len(fake_today or [])))


OWNER_PAGES = ["/desk/paris-home", "/desk/paris-daily-report", "/desk/paris-approvals", "/desk/paris-damaged", "/desk/paris-month-close",
               "/desk/paris-cash-handover", "/desk/paris-branch-rank", "/desk/paris-attendance", "/desk/paris-campaigns",
               "/desk/paris-morning-summary", "/paris-advances", "/paris-cashflow", "/paris-obligations", "/ask", "/stocktake", "/ask-ai", "/paris-menu"]
MENU_DEEP_MARK = "/tmp/paris_menu_deep_done"
# MENU (24 Dec): who has the fixed bar, and doors each person may NOT open, which must not be shown to him (the server refuses them too)
MENU_EXPECT = {
    "owner": {"bar": True, "not_shown": ["/desk/paris-permissions"], "limit": 90, "profile": True},
    # D-072 (29 Dec, owner-lab run 52535349440): D-143 opened the daily report and the branch ranking to the branch manager (his branch only,
    # refused by the server for any other: d143_runtime_attacks.py) and month close to the accountant, so those doors are his now
    "manager_br1": {"bar": True, "not_shown": ["/paris-cashflow", "/paris-obligations", "/desk/paris-morning-summary", "/desk/paris-campaigns",
                                               "/desk/query-report/Profit%20and%20Loss%20Statement"], "limit": 60,
                    "pages": ["/desk/paris-pos"]},
    "cashier_br1": {"bar": False, "not_shown": ["/paris-menu", "/ask", "/paris-cashflow", "/desk/paris-approvals", "/desk/paris-daily-report",
                                                "/desk/paris-cash-handover", "/desk/query-report/General%20Ledger"],
                    "pages": ["/desk/paris-pos"], "pos_dock": True},
    "accountant": {"bar": True, "not_shown": ["/desk/paris-pos", "/paris-cashflow", "/paris-obligations", "/desk/paris-campaigns"], "limit": 60},
    "stock": {"not_shown": ["/desk/paris-pos", "/desk/sales-invoice", "/paris-cashflow", "/desk/paris-cash-handover"], "limit": 60, "profile": True},
}


def _set_language(users, lang):
    c = "docker compose -f frappe_docker/pwd.yml exec -T backend bench --site frontend execute frappe.client.set_value --args "
    return all(subprocess.run(c + repr(json.dumps(["User", u, "language", lang])), shell=True, capture_output=True, text=True, timeout=300).returncode == 0
               for u in users)


def _run_pages(people):
    try:
        p = subprocess.run(["python3", "tests/paris/pages_phone_e2e.py", URL, "-"], input=json.dumps(people), capture_output=True, text=True, timeout=3600)
    except subprocess.TimeoutExpired as e:
        check("pages_browser_test_finished_in_time", False, "under an hour", str(e.stdout or "")[-300:])
        return
    for ln in p.stdout.splitlines():
        m = re.match(r"CHECK paris_pages_phone (\S+)=(PASS|FAIL) ?(.*)", ln)
        if m:
            check("pages_" + m.group(1), m.group(2) == "PASS", "opens clean", m.group(3)[:300])
    if "RESULT paris_pages_phone" not in p.stdout:
        check("pages_browser_test_ran", False, "a RESULT line", (p.returncode, p.stdout[-300:], p.stderr[-600:]))


def pages_browser_check(owner_pw):
    # the daily report bug of 24 Dec on the API itself: an empty branch is "all my branches"; a branch that is not his is still refused
    o = requests.Session()
    o.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": owner_pw}, timeout=60)
    r = o.get(f"{URL}/api/method/paris_erp.daily_report.get_daily_report", params={"branch": "", "day": ""}, timeout=120)
    check("daily_report_empty_branch_is_all_his_branches", r.status_code == 200 and len((r.json().get("message") or {}).get("branches") or []) >= 1,
          "200 with his branches", (r.status_code, r.text[:160]))
    m = requests.Session()
    m.post(f"{URL}/api/method/login", data={"usr": USERS["manager_br1"]["user"], "pwd": USERS["manager_br1"]["password"]}, timeout=60)
    allb = ((r.json().get("message") or {}).get("allowed_branches") or []) if r.ok else []
    other = next((b for b in allb if "BR1" not in b), "TEST-WH-BR2")
    for bad in (" ", other, "%"):
        r = m.get(f"{URL}/api/method/paris_erp.daily_report.get_daily_report", params={"branch": bad}, timeout=120)
        check(f"daily_report_other_branch_still_refused_{bad.strip()[:6] or 'space'}", r.status_code == 403 and "NOT_YOUR_BRANCH" in r.text, "403 NOT_YOUR_BRANCH",
              (r.status_code, r.text[:120]))
    # the lab's image (Ubuntu 24.04) has no pip: python3-pip from Ubuntu first, then the same pinned Playwright as the cashier screen test
    ok = subprocess.run("python3 -c 'import playwright' 2>/dev/null || { python3 -m pip --version > /dev/null 2>&1 || { sudo -n apt-get -qq update "
                        "&& sudo -n env DEBIAN_FRONTEND=noninteractive apt-get -qq install -y python3-pip; } > /tmp/pw_lab_pip.log 2>&1; "
                        "python3 -m pip install -q --user --break-system-packages playwright==1.49.1 >> /tmp/pw_lab_pip.log 2>&1; }; "
                        "python3 -m playwright install --with-deps chromium > /tmp/pw_lab.log 2>&1 || python3 -m playwright install chromium >> /tmp/pw_lab.log 2>&1",
                        shell=True, capture_output=True, text=True, timeout=1500).returncode == 0
    logs = "".join(open(f).read()[-200:] for f in ("/tmp/pw_lab_pip.log", "/tmp/pw_lab.log") if os.path.exists(f))
    ok = ok and subprocess.run(["python3", "-c", "import playwright"], capture_output=True).returncode == 0
    check("pages_browser_installed", ok, "Chromium for the phone test", logs[-400:])
    roles = {k: USERS[k] for k in ("manager_br1", "cashier_br1", "accountant", "stock") if k in USERS}
    everyone = [USERS["owner"]["user"]] + [v["user"] for v in roles.values()]
    check("pages_accounts_set_to_arabic", _set_language(everyone, "ar"), "set from the console", "")
    try:
        # MENU: the deep pass (every door of the menu, «رجوع» pressed on every screen) once per job, in Arabic; the scope runs after it the short one
        deep = not os.path.exists(MENU_DEEP_MARK)
        open(MENU_DEEP_MARK, "w").close()
        people = {"owner_ar": {"user": USERS["owner"]["user"], "password": owner_pw, "home": "/paris-home", "pages": OWNER_PAGES, **MENU_EXPECT["owner"],
                               "deep": deep, "tz": _site_tz()}}
        for k, v in roles.items():
            people[k + "_ar"] = {"user": v["user"], "password": v["password"], "home": "/desk/paris-home", **MENU_EXPECT.get(k, {}), "deep": deep,
                                 "tz": _site_tz()}
        _run_pages(people)
    finally:
        _set_language(everyone, "en")
    _run_pages({"owner_en": {"user": USERS["owner"]["user"], "password": owner_pw, "home": "/paris-home", "pages": OWNER_PAGES, **MENU_EXPECT["owner"],
                             "deep": False, "tz": _site_tz()}})


UPD_AR = """
import frappe
frappe.init(site="frontend", sites_path=".")
frappe.connect()
try:
    from frappe.translate import get_all_translations
    frappe.clear_cache()
    print("AR", get_all_translations("ar").get("Draft"))
finally:
    frappe.destroy()
"""
UPDATE_FROM = os.environ.get("LAB_UPDATE_FROM", "0d34db16745b638770f8e303a484ce074a5bbfbc")   # what the trial server runs (or 31a917c)


def store_pictures_check():
    """WEB-1 (lab only): phone pictures of the lab store; its CHECK lines count here, its STOREPIC lines go to the log as they are."""
    try:
        p = subprocess.run(["python3", "lab/store_pictures.py", URL], capture_output=True, text=True, timeout=1800)
    except subprocess.TimeoutExpired as e:
        check("store_pictures_finished_in_time", False, "under 30 minutes", str(e.stdout or "")[-300:])
        return
    for ln in p.stdout.splitlines():
        m = re.match(r"CHECK store_pictures (\S+)=(PASS|FAIL) ?(.*)", ln)
        if m:
            check("store_" + m.group(1), m.group(2) == "PASS", "works", m.group(3)[:300])
        elif ln.startswith("STOREPIC "):
            print(ln, flush=True)
    if "RESULT store_pictures" not in p.stdout:
        check("store_pictures_ran", False, "a RESULT line", (p.returncode, p.stdout[-300:], p.stderr[-600:]))


def update_check(owner_pw):
    """The server's update path on an already built copy (deploy/trial/trial_up.sh --deploy): the copy is first put back to the program the
    trial server runs (paris_erp of UPDATE_FROM, no Arabic translation app), then updated to this commit. Data and logins must stay."""
    c = "docker compose -f frappe_docker/pwd.yml"
    o = requests.Session()
    o.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": owner_pw}, timeout=60)
    _c, before = get_list(o, "Sales Invoice", ["name"], {"docstatus": 1})
    old = "/tmp/lab_old_app"
    subprocess.run(f"rm -rf {old} && mkdir -p {old} && (git cat-file -e {UPDATE_FROM} 2>/dev/null || git fetch -q --depth 1 origin {UPDATE_FROM}) && git archive {UPDATE_FROM} apps/paris_erp | tar -x -C {old}", shell=True, check=False, timeout=300)
    p = subprocess.run(["bash", "scripts/app_runtime.sh", f"{old}/apps/paris_erp", "paris_erp"], capture_output=True, text=True, timeout=1800)
    check("update_test_old_program_put_back", p.returncode == 0, f"paris_erp of {UPDATE_FROM[:7]}", p.stdout[-200:])
    q = subprocess.run(f"{c} exec -T backend bench --site frontend uninstall-app arabic_translations --yes --no-backup --force", shell=True,
                       capture_output=True, text=True, timeout=900)
    for svc in ("backend", "frontend", "queue-short", "queue-long", "scheduler", "websocket"):
        subprocess.run(f"{c} exec -T {svc} bash -c 'cd /home/frappe/frappe-bench && rm -rf apps/arabic_translations && "
                       f"(./env/bin/pip uninstall -y -q arabic_translations || true) && sed -i \"/^arabic_translations$/d\" sites/apps.txt'",
                       shell=True, capture_output=True, text=True, timeout=300)
    subprocess.run(f"{c} restart backend frontend websocket queue-short queue-long scheduler", shell=True, capture_output=True, timeout=600)
    apps = subprocess.run(f"{c} exec -T backend bench --site frontend list-apps", shell=True, capture_output=True, text=True, timeout=300).stdout
    check("update_test_starts_without_the_translation_app", "arabic_translations" not in apps, "not installed", (q.returncode, apps.split()[:8]))
    env = dict(os.environ, TRIAL_HOSTNAME="lab.invalid", TRIAL_UPDATE_ONLY="1", PARIS_OPEN_FLAG="/tmp/lab_update_open/open")
    os.makedirs("/tmp/lab_update_open/fp", exist_ok=True)
    u = subprocess.run(["bash", "deploy/trial/trial_up.sh", "--deploy"], capture_output=True, text=True, timeout=5400, env=env)
    check("update_runs_to_the_end", u.returncode == 0 and "UPDATE DONE" in u.stdout, "UPDATE DONE", (u.returncode, u.stdout[-500:]))
    apps = subprocess.run(f"{c} exec -T backend bench --site frontend list-apps", shell=True, capture_output=True, text=True, timeout=300).stdout
    check("update_installs_the_translation_app", "arabic_translations" in apps, "installed", apps.split()[:10])
    got = subprocess.run(f"{c} exec -T backend grep -c 'an empty value is no choice' apps/paris_erp/paris_erp/daily_report.py", shell=True,
                         capture_output=True, text=True, timeout=120).stdout.strip()
    check("update_puts_in_the_new_program", got == "1", "the new daily report code", got)
    o = requests.Session()
    r = o.post(f"{URL}/api/method/login", data={"usr": USERS["owner"]["user"], "pwd": owner_pw}, timeout=60)
    check("update_keeps_the_owner_password", r.status_code == 200, 200, r.status_code)
    r = requests.post(f"{URL}/api/method/login", data={"usr": USERS["cashier_br1"]["user"], "pwd": USERS["cashier_br1"]["password"]}, timeout=60)
    check("update_keeps_the_cashier_password", r.status_code == 200, 200, r.status_code)
    _c, after = get_list(o, "Sales Invoice", ["name"], {"docstatus": 1})
    check("update_keeps_the_data", len(after or []) >= len(before or []) > 0, "no sale lost", (len(before or []), len(after or [])))
    r = o.get(f"{URL}/api/method/paris_erp.daily_report.get_daily_report", timeout=120)
    check("update_daily_report_opens_after", r.status_code == 200, 200, r.status_code)
    subprocess.run(f"{c} exec -T backend bash -c 'cat > /tmp/paris_ar_upd.py'", shell=True, input=UPD_AR, text=True, timeout=120)
    d = subprocess.run(f"{c} exec -T backend bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python /tmp/paris_ar_upd.py'", shell=True,
                       capture_output=True, text=True, timeout=300).stdout
    check("update_arabic_words_in_place", "AR مسودة" in d, "Draft = مسودة", d[-120:])


def after_reset(inv):
    owner = login("owner")
    check("after_reset_owner_logs_in", owner.status == 200, 200, owner.status)
    check("after_reset_cashier_logs_in", login("cashier_br1").status == 200, 200, "")
    code, doc = get_doc(owner, "Sales Invoice", inv)
    check("after_reset_live_sale_gone", code == 404, 404, code)
    code, op = get_list(owner, "POS Opening Entry", ["name"])
    check("after_reset_no_open_shift", code == 200 and not op, 0, len(op or []))
    code, st = get_doc(owner, "PARIS Settings", "PARIS Settings")
    st = st if isinstance(st, dict) else {}
    check("after_reset_protections_on", st.get("access_guard_mode") == "enforce" and st.get("owner_account") == USERS["owner"]["user"], "enforce + owner",
          (st.get("access_guard_mode"), st.get("owner_account")))


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "scope"
    {"scope": scope, "live_sale": live_sale}.get(what, lambda: after_reset(sys.argv[2]))()
    print(f"RESULT owner_lab {what}: {'PASS' if not BAD else 'FAILED ' + ', '.join(BAD)}", flush=True)
    sys.exit(1 if BAD else 0)
