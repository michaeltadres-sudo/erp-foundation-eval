"""RX4_4 (independent review of OFF-1 after X4_4, D-072). Reviewer's probe: tests only, no product code.
Question: after X4_4 (both Sales Invoice has_permission hooks registered, Payment Entry branch rule, cashier Address read), can a branch manager of
ANOTHER branch (PARIS Cashier + PARIS Branch Manager, BR2) read a document of BR1 by name, list or print, over real HTTP, on EVERY doctype that
branch.has_permission / has_permission_by_warehouse guarded on paris-audit before OFF-1 (hooks.py lines 117-140) plus Payment Entry (new in X4_4)
and a non-POS Sales Invoice? Control: a branch manager of BR1 (M1) reads the same BR1 documents, so a refusal of M2 is the branch rule and not a
broken fixture. The cashier (D-098) routes are re-run by rx4_3 / x4_3 / r4r2 in the same CI job.
Run in `bench --site frontend console` (D-092). Fake data only. Prints CHECK rx44 <name>=PASS|FAIL. PASS = BR1 data not given to M2."""
import json
import secrets
from urllib.parse import quote

import frappe
from frappe.utils import now_datetime, nowdate

TAG = secrets.token_hex(3)
PW = "RX44-" + secrets.token_urlsafe(18)
LAST = {}
REFUSALS = ("PermissionError", "ValidationError", "DoesNotExistError", "PARISPOSError")


def check(name, ok, detail=""):
    print(f"CHECK rx44 {name}={'PASS' if ok else 'FAIL'} {str(detail)[:300]}".rstrip(), flush=True)


def info(msg):
    print(f"INFO rx44 {str(msg)[:400]}", flush=True)


def call(fn, *a, **kw):
    try:
        return "ok", fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        LAST["err"] = str(e)[:160]
        return ("refused:" if type(e).__name__ in REFUSALS else "error:") + type(e).__name__, None


def closed(code, leaked):
    return not code.startswith("error:") and not (code == "ok" and leaked)


def mobile():
    return "0102" + "".join(str(secrets.randbelow(10)) for _ in range(7))


def slug(dt):
    return "".join(w[0] for w in dt.split()).upper()


frappe.set_user("Administrator")
company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
abbr = frappe.db.get_value("Company", company, "abbr")
F = {}
DOCS = {}          # doctype -> name of a BR1 document
try:
    cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
    terr = frappe.db.get_value("Territory", {"is_group": 0}, "name")

    def warehouse(label):
        wh = f"RX44 {label} {TAG} - {abbr}"
        if not frappe.db.exists("Warehouse", wh):
            frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"RX44 {label} {TAG}", "company": company}).insert(ignore_permissions=True)
        return wh

    WH1, WH2 = warehouse("BR1"), warehouse("BR2")

    def customer(name, mob):
        return frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": "Individual", "customer_group": cg,
                               "territory": terr, "paris_mobile": mob, "mobile_no": mob}).insert(ignore_permissions=True).name

    from frappe.utils.password import update_password

    def user(n, *roles):
        email = f"rx44.{n}.{TAG}@test.example".lower()
        u = frappe.get_doc({"doctype": "User", "email": email, "first_name": "RX44", "last_name": n, "send_welcome_email": 0, "enabled": 1})
        u.insert(ignore_permissions=True)
        u.add_roles("Desk User", *roles)
        update_password(email, PW)
        return email

    B1 = user("cashierBR1", "PARIS Cashier")                          # BR1 cashier, sells to Bravo after a lookup
    M1 = user("managerBR1", "PARIS Cashier", "PARIS Branch Manager")  # control: manager of BR1
    M2 = user("managerBR2", "PARIS Cashier", "PARIS Branch Manager")  # attacker: manager of BR2 (audit_pos AM1 set-up)
    MW, MW2, MB = mobile(), mobile(), mobile()
    walk, walk2 = customer(f"RX44 Walk {TAG}", MW), customer(f"RX44 Walk2 {TAG}", MW2)
    NB = f"RX44 Bravo {TAG}"
    CB = customer(NB, MB)
    cash = frappe.get_doc("Mode of Payment", "Cash")
    if not any(a.company == company for a in cash.accounts):
        cash.append("accounts", {"company": company, "default_account": frappe.db.get_value("Account", {"account_type": "Cash", "is_group": 0, "company": company}, "name")})
        cash.save(ignore_permissions=True)
    pl = frappe.db.get_value("Price List", {"selling": 1, "enabled": 1}, "name")
    cur = frappe.db.get_value("Company", company, "default_currency")

    def profile(name, wh, cust, users):
        frappe.get_doc({"doctype": "POS Profile", "__newname": name, "name": name, "company": company, "customer": cust, "warehouse": wh, "allow_partial_payment": 1,
                        "currency": cur, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1} for u in users]}).insert(ignore_permissions=True, ignore_mandatory=True)
        frappe.db.set_value("POS Profile", name, "selling_price_list", pl)
        return name

    P1, P2 = profile(f"RX44 POS1 {TAG}", WH1, walk, [B1, M1]), profile(f"RX44 POS2 {TAG}", WH2, walk2, [M2])
    igroup = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
    item = frappe.get_doc({"doctype": "Item", "item_code": f"RX44-SVC-{TAG}", "item_name": "RX44 service", "item_group": igroup,
                           "is_stock_item": 0, "stock_uom": "Nos"}).insert(ignore_permissions=True)
    stk = frappe.get_doc({"doctype": "Item", "item_code": f"RX44-STK-{TAG}", "item_name": "RX44 stock item", "item_group": igroup,
                          "is_stock_item": 1, "stock_uom": "Nos"}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "item_code": item.name, "price_list": pl, "price_list_rate": 100}).insert(ignore_permissions=True)
    for who, prof in ((B1, P1), (M2, P2)):
        op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": now_datetime(), "posting_date": nowdate(), "company": company, "pos_profile": prof,
                             "user": who, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]}).insert(ignore_permissions=True)
        op.submit()
        if prof == P1:
            DOCS["POS Opening Entry"] = op.name
    DOCS["POS Profile"] = P1
    frappe.db.commit()
    F["ok"] = True
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    frappe.db.rollback()
    check("00_fixture", False, repr(e))


def raw(dt, fields, children=None):
    """A BR1 document written straight to the table (no validation): only its branch field matters to the permission hooks."""
    d = frappe.new_doc(dt)
    d.update(fields)
    d.name = f"RX44-{slug(dt)}-{TAG}"
    d.owner = d.modified_by = "Administrator"
    d.creation = d.modified = now_datetime()
    for field, rows in (children or {}).items():
        for r in rows:
            d.append(field, r)
    d.db_insert()
    for c in d.get_all_children():
        c.parent, c.parenttype = d.name, dt
        c.name = c.name or frappe.generate_hash(length=12)
        c.db_insert()
    return d.name


if F.get("ok"):
    import frappe.client as FC
    from paris_erp.api import pos

    frappe.set_user(B1)
    c1, _ = call(pos.customer_lookup, P1, MB)
    c2, _ = call(pos.submit_invoice, json.dumps({"client_uuid": secrets.token_hex(8), "pos_profile": P1, "customer": CB,
                                                 "items": [{"item_code": item.name, "qty": 1, "discount_percentage": 0}],
                                                 "payments": [{"mode_of_payment": "Cash", "amount": 100}]}))
    e2 = LAST.get("err", "") if c2 != "ok" else ""
    frappe.db.commit()
    frappe.set_user(M2)                  # M2's own BR2 sale (control: the guard does not simply refuse everything)
    c3, _ = call(pos.submit_invoice, json.dumps({"client_uuid": secrets.token_hex(8), "pos_profile": P2,
                                                 "items": [{"item_code": item.name, "qty": 1, "discount_percentage": 0}],
                                                 "payments": [{"mode_of_payment": "Cash", "amount": 100}]}))
    frappe.db.commit()
    frappe.set_user("Administrator")
    SB = frappe.db.get_value("Sales Invoice", {"pos_profile": P1, "docstatus": 1}, "name")
    S2 = frappe.db.get_value("Sales Invoice", {"pos_profile": P2, "docstatus": 1}, "name")
    check("00_fixture_sales", bool(SB) and bool(S2), f"lookup={c1} br1 sale={c2} {e2[:80]!r} br2 sale={c3}")
    DOCS["Sales Invoice"] = SB
    built = []
    for dt, fields, children in (
        ("Sales Invoice#nonpos", {"company": company, "customer": CB, "customer_name": NB, "posting_date": nowdate(), "is_pos": 0, "remarks": MB}, None),
        ("POS Invoice", {"company": company, "customer": CB, "customer_name": NB, "pos_profile": P1, "posting_date": nowdate(), "contact_mobile": MB}, None),
        ("POS Closing Entry", {"company": company, "pos_profile": P1, "user": B1, "posting_date": nowdate(), "period_start_date": now_datetime(),
                               "period_end_date": now_datetime(), "pos_opening_entry": DOCS.get("POS Opening Entry")}, None),
        ("PARIS Cash Move", {"company": company, "pos_profile": P1, "direction": "Out", "amount": 50, "posting_date": nowdate(), "mode_of_payment": "Cash",
                             "pos_opening_entry": DOCS.get("POS Opening Entry")}, None),
        ("PARIS Sync Issue", {"pos_profile": P1, "issue_type": "Error"}, None),
        ("PARIS Gift Card", {"card_code": f"RX44-GC-{TAG}", "company": company}, None),
        ("PARIS WhatsApp Message", {"sales_invoice": SB, "phone": MB}, None),
        ("PARIS Return Approval", {"status": "Pending", "original_invoice": SB, "receiving_pos_profile": P1, "receiving_branch": WH1, "reason": "RX44 fake"}, None),
        ("Stock Entry", {"company": company, "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "to_warehouse": WH1, "posting_date": nowdate()},
         {"items": [{"item_code": stk.name, "t_warehouse": WH1, "qty": 1, "uom": "Nos", "stock_uom": "Nos", "conversion_factor": 1, "transfer_qty": 1}]}),
        ("Delivery Note", {"company": company, "customer": CB, "set_warehouse": WH1, "posting_date": nowdate()},
         {"items": [{"item_code": stk.name, "item_name": "RX44", "warehouse": WH1, "qty": 1, "uom": "Nos", "conversion_factor": 1}]}),
        ("Sales Order", {"company": company, "customer": CB, "set_warehouse": WH1, "transaction_date": nowdate(), "delivery_date": nowdate()},
         {"items": [{"item_code": stk.name, "item_name": "RX44", "warehouse": WH1, "qty": 1, "uom": "Nos", "conversion_factor": 1, "delivery_date": nowdate()}]}),
        ("Stock Reconciliation", {"company": company, "purpose": "Stock Reconciliation", "set_warehouse": WH1, "posting_date": nowdate()},
         {"items": [{"item_code": stk.name, "warehouse": WH1, "qty": 1, "valuation_rate": 1}]}),
        ("Bin", {"item_code": stk.name, "warehouse": WH1, "stock_uom": "Nos"}, None),
        ("Stock Ledger Entry", {"item_code": stk.name, "warehouse": WH1, "posting_date": nowdate(), "actual_qty": 0, "is_cancelled": 1,
                                "voucher_type": "Stock Entry", "voucher_no": f"RX44-SE-{TAG}", "company": company}, None),
    ):
        real = dt.split("#")[0]
        try:
            name = raw(real, fields, children)
            if real == "Sales Invoice":
                DOCS["Sales Invoice (no POS Profile)"] = name
            else:
                DOCS[real] = name
            if real == "PARIS Gift Card":
                DOCS["PARIS Gift Card Entry"] = raw("PARIS Gift Card Entry", {"gift_card": name, "entry_type": "Issue", "amount": 100, "posting_date": nowdate(),
                                                                             "pos_profile": P1, "company": company})
            frappe.db.commit()
            built.append(dt)
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            check(f"00_fixture_{slug(real)}", False, f"{type(e).__name__}: {str(e)[:150]}")
    try:
        from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
        pe = get_payment_entry("Sales Invoice", SB)
        pe.reference_no, pe.reference_date = f"RX44-{TAG}", nowdate()
        pe.paid_amount = pe.received_amount = (pe.references[0].allocated_amount if pe.references else 100) or 100
        DOCS["Payment Entry"] = pe.insert(ignore_permissions=True).name
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        info(f"payment entry from the sale not built ({type(e).__name__}); raw one instead")
        try:
            DOCS["Payment Entry"] = raw("Payment Entry", {"company": company, "payment_type": "Receive", "party_type": "Customer", "party": CB, "paid_amount": 100,
                                                          "posting_date": nowdate()},
                                        {"references": [{"reference_doctype": "Sales Invoice", "reference_name": SB, "allocated_amount": 100}]})
            frappe.db.commit()
        except Exception as e2:  # noqa: BLE001
            frappe.db.rollback()
            check("00_fixture_PE", False, f"{type(e2).__name__}: {str(e2)[:150]}")
    info(f"BR1 documents: {json.dumps(DOCS, default=str)[:380]}")

    def dt_of(label):
        return label.split(" (")[0]

    # ---------------- in-process: has_permission(read / print) for M2 (attacker) and M1 (control) on the same BR1 document
    for label, name in DOCS.items():
        if not name:
            continue
        dt = dt_of(label)
        key = slug(label) if label != "Sales Invoice (no POS Profile)" else "SI_NOPOS"
        frappe.set_user(M2)
        code, ok_ = call(frappe.has_permission, dt, "read", doc=name, user=M2)
        check(f"X_{key}_manager_br2_cannot_read_br1_{dt.replace(' ', '_')}", closed(code, bool(ok_)), f"{code} {ok_}")
        if dt in ("Sales Invoice", "POS Invoice", "Payment Entry", "Delivery Note", "Sales Order"):
            code, ok_ = call(frappe.has_permission, dt, "print", doc=name, user=M2)
            check(f"X_{key}_manager_br2_cannot_print_br1_doc", closed(code, bool(ok_)), f"{code} {ok_}")
        code, d = call(FC.get, dt, name)
        check(f"X_{key}_manager_br2_client_get_refused", code != "ok" and not code.startswith("error:"), code)
        frappe.set_user(M1)
        code, ok_ = call(frappe.has_permission, dt, "read", doc=name, user=M1)
        info(f"control M1 (manager BR1) read {label}: {code} {ok_}")
        if dt in ("Sales Invoice", "POS Profile") and label == dt:
            check(f"C_{key}_control_manager_br1_reads_his_branch_doc", code == "ok" and bool(ok_), f"{code} {ok_}")
    frappe.set_user(M2)
    code, ok_ = call(frappe.has_permission, "Sales Invoice", "read", doc=S2, user=M2) if S2 else ("skip", None)
    check("C_SI2_control_manager_br2_reads_his_own_sale", code == "ok" and bool(ok_), f"{code} {ok_}")
    frappe.set_user("Administrator")

    # ---------------- HTTP: M2 by name (REST, desk getdoc), list, print; M1 control
    try:
        import requests

        def session(usr):
            for base in ("http://frontend:8080", "http://localhost:8000"):
                try:
                    t = requests.Session()
                    t.headers["Host"] = "frontend"
                    if t.post(base + "/api/method/login", data={"usr": usr, "pwd": PW}, timeout=30).status_code == 200:
                        return t, base
                except Exception:  # noqa: BLE001
                    pass
            return None, None

        def leak(r, name):
            # a 403 / 404 may echo the name the prober typed himself; the customer id / mobile / name of BR1 is a leak anywhere
            t = r.text
            return r.status_code >= 500 or MB in t or CB in t or NB in t or (r.status_code == 200 and name in t)

        s, BASE = session(M2)
        s1, _ = session(M1)
        if not s:
            check("H0_http_session_manager_br2", False, "no HTTP session: the HTTP checks did not run")
        else:
            for label, name in DOCS.items():
                if not name:
                    continue
                dt = dt_of(label)
                key = slug(label) if label != "Sales Invoice (no POS Profile)" else "SI_NOPOS"
                r = s.get(BASE + f"/api/resource/{quote(dt)}/{quote(name)}", timeout=60)
                check(f"H_{key}_rest_document_refused", r.status_code in (403, 404) and not leak(r, name), f"HTTP {r.status_code}")
                r = s.get(BASE + "/api/method/frappe.desk.form.load.getdoc", params={"doctype": dt, "name": name}, timeout=60)
                check(f"H_{key}_desk_getdoc_refused", r.status_code in (403, 404, 417) and not leak(r, name), f"HTTP {r.status_code}")
                r = s.get(BASE + f"/api/resource/{quote(dt)}", params={"fields": json.dumps(["name"]), "limit_page_length": 0}, timeout=60)
                check(f"H_{key}_rest_list_has_no_br1_doc", r.status_code < 500 and name not in r.text and MB not in r.text, f"HTTP {r.status_code}")
                if dt in ("Sales Invoice", "POS Invoice", "Payment Entry", "Delivery Note", "Sales Order"):
                    r = s.get(BASE + "/printview", params={"doctype": dt, "name": name, "format": "Standard"}, timeout=60)
                    check(f"H_{key}_print_view_gives_nothing", r.status_code < 500 and MB not in r.text and NB not in r.text and CB not in r.text,
                          f"HTTP {r.status_code}")
                if s1 and dt in ("Sales Invoice", "POS Profile") and label == dt:
                    r = s1.get(BASE + f"/api/resource/{quote(dt)}/{quote(name)}", timeout=60)
                    check(f"H_C_{key}_control_manager_br1_opens_it", r.status_code == 200 and name in r.text, f"HTTP {r.status_code}")
            if SB:
                r = s.post(BASE + "/api/method/frappe.client.get_value", data={"doctype": "Sales Invoice", "fieldname": json.dumps(["customer", "paris_customer_phone"]),
                                                                              "filters": json.dumps({"name": SB})}, timeout=60)
                check("H_SI_get_value_gives_nothing", r.status_code < 500 and MB not in r.text and CB not in r.text, f"HTTP {r.status_code}")
                r = s.post(BASE + "/api/method/frappe.www.printview.get_html_and_style", data={"doc": "Sales Invoice", "name": SB, "print_format": "Standard"}, timeout=60)
                check("H_SI_print_html_gives_nothing", r.status_code < 500 and MB not in r.text and NB not in r.text, f"HTTP {r.status_code}")
                r = s.post(BASE + "/api/method/frappe.desk.reportview.get", data={"doctype": "Sales Invoice", "fields": json.dumps(["name", "customer"]),
                                                                                 "filters": "[]", "start": 0, "page_length": 500}, timeout=60)
                check("H_SI_report_view_has_no_br1_sale", r.status_code < 500 and SB not in r.text and CB not in r.text, f"HTTP {r.status_code}")
                r = s.post(BASE + "/api/method/paris_erp.api.pos.find_invoice_for_return", data={"pos_profile": P2, "invoice": SB}, timeout=60)
                check("H_SI_find_for_return_from_br2_gives_nothing", r.status_code < 500 and CB not in r.text and MB not in r.text, f"HTTP {r.status_code}")
        s, BASE = session(B1)            # D-025 #2 for a cashier too: BR1 cashier vs BR2's sale
        if not s:
            check("H0_http_session_cashier_br1", False, "no HTTP session")
        elif S2:
            r = s.get(BASE + f"/api/resource/Sales%20Invoice/{quote(S2)}", timeout=60)
            check("H_cashier_br1_cannot_open_br2_sale", r.status_code in (403, 404), f"HTTP {r.status_code}")
    except Exception as e:  # noqa: BLE001
        check("H0_http_section", False, f"did not run: {type(e).__name__}: {str(e)[:120]}")
    frappe.set_user("Administrator")
