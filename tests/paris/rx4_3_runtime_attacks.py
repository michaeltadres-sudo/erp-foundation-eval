"""RX4_3 (independent review of OFF-1 after X4_3, D-072, against owner decision D-098). Reviewer's probe: tests only, no product code.
Question: after X4_3, can a cashier still get the customer id / mobile of a sale he did not make in his own open shift (and of a customer he did not
look up) through ANY route: the R4r2 routes I1-I4 / I_H1 / I_H2 again (now with the prober holding his OWN open shift on the same branch), export,
print formats, report builder / report view, group-by counts, global search, linked documents (Payment Entry, Loyalty Point Entry, Version),
Contact / Address / Dynamic Link? And does the new Sales Invoice has_permission hook keep branch separation (D-025 #2) for a branch manager of
ANOTHER branch (PARIS Cashier + PARIS Branch Manager, the documented manager set-up)?
Run in `bench --site frontend console` (D-092). Fake data only. Prints CHECK rx43 <name>=PASS|FAIL.
PASS = the route does NOT give the data; FAIL = still open. An error in a probe never passes."""
import json
import secrets

import frappe
from frappe.utils import now_datetime, nowdate

TAG = secrets.token_hex(3)
PW = "RX43-" + secrets.token_urlsafe(18)
LAST = {}
REFUSALS = ("PermissionError", "ValidationError", "DoesNotExistError", "PARISPOSError")


def check(name, ok, detail=""):
    print(f"CHECK rx43 {name}={'PASS' if ok else 'FAIL'} {str(detail)[:300]}".rstrip(), flush=True)


def info(msg):
    print(f"INFO rx43 {str(msg)[:400]}", flush=True)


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


frappe.set_user("Administrator")
company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.get_all("Company", pluck="name")[0]
abbr = frappe.db.get_value("Company", company, "abbr")
F = {}
try:
    cg = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
    terr = frappe.db.get_value("Territory", {"is_group": 0}, "name")

    def warehouse(label):
        wh = f"RX43 {label} {TAG} - {abbr}"
        if not frappe.db.exists("Warehouse", wh):
            frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"RX43 {label} {TAG}", "company": company}).insert(ignore_permissions=True)
        return wh

    WH1, WH2 = warehouse("BR1"), warehouse("BR2")

    def customer(name, mob):
        return frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": "Individual", "customer_group": cg,
                               "territory": terr, "paris_mobile": mob, "mobile_no": mob}).insert(ignore_permissions=True).name

    def contact_of(cust, mob):
        c = frappe.db.get_value("Dynamic Link", {"parenttype": "Contact", "link_doctype": "Customer", "link_name": cust}, "parent")
        if not c:
            c = frappe.get_doc({"doctype": "Contact", "first_name": f"RX43 {cust}", "mobile_no": mob, "phone_nos": [{"phone": mob, "is_primary_mobile_no": 1}],
                                "links": [{"link_doctype": "Customer", "link_name": cust}]}).insert(ignore_permissions=True).name
        return c

    from frappe.utils.password import update_password

    def user(n, *roles):
        email = f"rx43.{n}.{TAG}@test.example".lower()     # Frappe stores user ids in lower case (run 48913035199: NO_OPEN_SHIFT)
        u = frappe.get_doc({"doctype": "User", "email": email, "first_name": "RX43", "last_name": n, "send_welcome_email": 0, "enabled": 1})
        u.insert(ignore_permissions=True)
        u.add_roles("Desk User", *roles)
        update_password(email, PW)
        return email

    A = user("cashierA", "PARIS Cashier")                              # BR1 cashier, his own open shift on P1A; never looks Bravo/Charlie up
    B2 = user("cashierB", "PARIS Cashier")                             # BR1 cashier on P1, looks up Bravo and Charlie and sells to them
    M2 = user("managerBR2", "PARIS Cashier", "PARIS Branch Manager")   # branch manager of BR2 (audit_pos AM1 set-up)
    MW, MW2, MB, MC = mobile(), mobile(), mobile(), mobile()
    walk = customer(f"RX43 Walk {TAG}", MW)
    walk2 = customer(f"RX43 Walk2 {TAG}", MW2)
    NB, NC = f"RX43 Bravo {TAG}", f"RX43 Charlie {TAG}"
    CB, CC = customer(NB, MB), customer(NC, MC)
    contact_of(walk, MW), contact_of(CB, MB), contact_of(CC, MC)
    try:   # an Address of Bravo (Dynamic Link to Customer) for the Address / Dynamic Link probes
        frappe.get_doc({"doctype": "Address", "address_title": f"RX43 {CB}", "address_type": "Billing", "address_line1": "1 Fake St", "city": "Cairo",
                        "country": frappe.db.get_value("Company", company, "country") or "Egypt", "phone": MB,
                        "links": [{"link_doctype": "Customer", "link_name": CB}]}).insert(ignore_permissions=True)
    except Exception as e:  # noqa: BLE001
        info(f"address fixture skipped: {type(e).__name__}")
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

    P1, P1A, P2 = profile(f"RX43 POS1 {TAG}", WH1, walk, [B2]), profile(f"RX43 POS1A {TAG}", WH1, walk, [A]), profile(f"RX43 POS2 {TAG}", WH2, walk2, [M2])
    item = frappe.get_doc({"doctype": "Item", "item_code": f"RX43-SVC-{TAG}", "item_name": "RX43 service", "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
                           "is_stock_item": 0, "stock_uom": "Nos"}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "item_code": item.name, "price_list": pl, "price_list_rate": 100}).insert(ignore_permissions=True)
    for who, prof in ((B2, P1), (A, P1A), (M2, P2)):      # each has his own open shift (one per profile)
        frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": now_datetime(), "posting_date": nowdate(), "company": company, "pos_profile": prof,
                        "user": who, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]}).insert(ignore_permissions=True).submit()
    frappe.db.commit()
    F["ok"] = True
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    frappe.db.rollback()
    check("00_fixture", False, repr(e))


def sale(prof, **extra):
    p = {"client_uuid": secrets.token_hex(8), "pos_profile": prof, "items": [{"item_code": item.name, "qty": 1, "discount_percentage": 0}],
         "payments": [{"mode_of_payment": "Cash", "amount": 100}]}
    p.update(extra)
    return json.dumps(p)


if F.get("ok"):
    from paris_erp import branch as BR
    from paris_erp.api import pos
    import frappe.client as FC

    frappe.set_user(B2)
    c1, _ = call(pos.customer_lookup, P1, MB)
    c2, _ = call(pos.submit_invoice, sale(P1, customer_phone=MB))
    e2 = LAST.get("err") if c2 != "ok" else ""
    c2b, _ = ("skip", None) if c2 == "ok" else call(pos.submit_invoice, sale(P1, customer=CB))     # Bravo by id (Bravo has an Address)
    c3, _ = call(pos.customer_lookup, P1, MC)
    c4, _ = call(pos.submit_invoice, sale(P1, customer=CC))
    c4b, _ = call(pos.submit_invoice, sale(P1, customer_phone=MC))                                 # Charlie (no Address) by phone
    frappe.db.commit()
    frappe.set_user(A)
    c5, _ = call(pos.submit_invoice, sale(P1A))          # A's own walk-in sale in his own shift (the list must keep working for him)
    frappe.db.commit()
    # run 48913931017: the sale by phone to Bravo was refused (PermissionError), so the branch checks below had no target; they now use any B2 sale
    check("00_fixture", c1 == c3 == c4 == c5 == "ok", f"B2 lookup/sale: {c1} {c3} {c4}; A own sale: {c5}")
    check("F1_sale_to_a_looked_up_customer_with_an_address_works", c2 == "ok" or c2b == "ok",
          f"bravo(address) by phone={c2} {e2[:80]!r} by id={c2b}; charlie(no address) by id={c4} by phone={c4b}")
    frappe.set_user("Administrator")
    SB = frappe.db.get_value("Sales Invoice", {"customer": CB, "docstatus": 1}, "name")
    SC = frappe.db.get_value("Sales Invoice", {"customer": CC, "docstatus": 1}, "name")
    if not SB and SC:      # the probes below need one B2 sale of a looked-up customer; Charlie's serves the same purpose
        SB, NB, MB, CB = SC, NC, MC, CC
    info(f"B2 sales found: bravo={bool(SB)} charlie={bool(SC)}")
    # a draft Payment Entry from Bravo (a "linked Payment Entry" of the customer)
    try:
        debtors = frappe.db.get_value("Company", company, "default_receivable_account")
        cash_acc = frappe.db.get_value("Account", {"account_type": "Cash", "is_group": 0, "company": company}, "name")
        frappe.get_doc({"doctype": "Payment Entry", "payment_type": "Receive", "company": company, "party_type": "Customer", "party": CB, "posting_date": nowdate(),
                        "paid_from": debtors, "paid_to": cash_acc, "paid_amount": 10, "received_amount": 10, "mode_of_payment": "Cash",
                        "reference_no": f"RX43-{TAG}", "reference_date": nowdate()}).insert(ignore_permissions=True, ignore_mandatory=True)
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        info(f"payment entry fixture skipped: {type(e).__name__}")

    def leaks(obj):
        blob = json.dumps(obj if obj is not None else [], default=str)
        return MB in blob or MC in blob or CB in blob or CC in blob

    def leaks_doc(obj):        # for branch separation any content of the other branch's sale is a leak
        blob = json.dumps(obj if obj is not None else [], default=str)
        return leaks(obj) or NB in blob or (SB or "~none~") in blob

    # ---------------- cashier A (same branch, own open shift, never looked Bravo/Charlie up)
    frappe.set_user(A)
    code, rows = call(FC.get_list, "Sales Invoice", fields=["name", "customer"], limit_page_length=0)
    check("A00_control_cashier_lists_his_own_shift_sale", code == "ok" and len(rows or []) >= 1 and not leaks(rows), f"{code} rows={len(rows or [])}")
    code, rows = call(FC.get_list, "Sales Invoice", fields=["name", "customer", "customer_name", "paris_customer_phone", "contact_mobile", "contact_display"], limit_page_length=0)
    check("I1_list_with_own_shift_gives_no_mobile_of_other_sales", closed(code, leaks(rows)), f"{code} rows={len(rows or [])}")
    code, res = call(pos.find_invoice_for_return, P1A, date=nowdate())
    check("I2_find_by_date_is_refused_and_gives_nothing", closed(code, leaks(res)) and code != "ok", code)
    if SB:
        code, d = call(FC.get, "Sales Invoice", SB)
        check("I3_document_of_another_cashiers_sale_gives_nothing", closed(code, leaks(d)), code)
        code, v = call(FC.get_value, "Sales Invoice", ["customer", "paris_customer_phone", "contact_mobile"], {"name": SB})
        check("A01_get_value_by_name_gives_nothing", closed(code, leaks(v)), code)
        code, res = call(pos.find_invoice_for_return, P1A, invoice=SB)
        check("A02_find_by_full_number_masks_the_mobile_and_hides_the_id", closed(code, leaks(res)), f"{code} {json.dumps(res, default=str)[:160] if res else ''}")
    code, rows = call(FC.get_list, "Sales Invoice", filters=[["paris_customer_phone", "like", "0102%"]], fields=["customer", "paris_customer_phone"], limit_page_length=0)
    check("I4_partial_phone_search_finds_nobody", closed(code, leaks(rows)), f"{code} rows={len(rows or [])}")
    code, n = call(FC.get_count, "Sales Invoice", filters=[["paris_customer_phone", "like", MB[:7] + "%"]])
    check("A03_count_by_partial_phone_is_no_oracle", closed(code, bool(n)), f"{code} {n}")
    code, res = call(pos.find_invoice_for_return, P1A, invoice="%")
    check("A04_find_by_wildcard_number_finds_nothing", closed(code, leaks(res) or bool((res or {}).get("invoices"))), code)
    code, res = call(pos.find_invoice_for_return, P1A, phone=MB[:7])
    check("A05_find_by_partial_phone_is_refused", code.startswith("refused:") and not leaks(res), code)
    code, res = call(pos.find_invoice_for_return, P1A, phone=MB)
    check("A06_find_by_exact_phone_not_looked_up_is_refused", code.startswith("refused:") and not leaks(res), code)
    # linked documents of the customer
    for dt, fields in (("Payment Entry", ["name", "party", "party_name", "contact_person"]), ("Loyalty Point Entry", ["name", "customer", "invoice_type"]),
                       ("GL Entry", ["name", "party", "voucher_no"]), ("Payment Ledger Entry", ["name", "party", "voucher_no"]),
                       ("Version", ["name", "docname", "data"]), ("PARIS WhatsApp Message", ["name", "phone", "customer_name"]),
                       ("Address", ["name", "phone", "address_title"]), ("Communication", ["name", "phone_no", "reference_name"])):
        code, rows = call(FC.get_list, dt, fields=fields, limit_page_length=0)
        check(f"L_{dt.replace(' ', '_')}_list_gives_nothing_of_bravo_or_charlie", closed(code, leaks(rows)), f"{code} rows={len(rows or [])}")
    for dt, parent in (("Dynamic Link", "Address"), ("Dynamic Link", "Contact"), ("Contact Phone", "Contact")):
        code, rows = call(FC.get_list, dt, fields=["*"], parent=parent, limit_page_length=0)
        check(f"L_{dt.replace(' ', '_')}_of_{parent}_child_list_gives_nothing", closed(code, leaks(rows)), f"{code} rows={len(rows or [])}")
    code, rows = call(FC.get_list, "Contact", filters=[["mobile_no", "like", "0102%"]], fields=["name", "mobile_no"], limit_page_length=0)
    check("L_contact_partial_mobile_search_gives_nothing", closed(code, leaks(rows)), f"{code} rows={len(rows or [])}")
    try:
        from frappe.utils.global_search import search as gsearch
        for label, txt in (("mobile", MB), ("name", NB), ("invoice", SB or "~")):
            code, rows = call(gsearch, txt, 0, 50)
            check(f"A07_global_search_by_{label}_gives_nothing", closed(code, leaks(rows)), f"{code} rows={len(rows or [])}")
    except Exception as e:  # noqa: BLE001
        check("A07_global_search", False, f"did not run: {type(e).__name__}")

    # ---------------- branch manager of BR2 (D-025 #2: another branch's sale is not readable, list or document)
    frappe.set_user(M2)
    code, rows = call(FC.get_list, "Sales Invoice", fields=["name", "customer", "paris_customer_phone"], limit_page_length=0)
    check("B0_manager_of_another_branch_lists_no_br1_sale", closed(code, leaks_doc(rows)), f"{code} rows={len(rows or [])}")
    if SB:
        doc = frappe.get_doc("Sales Invoice", SB)
        info(f"branch.has_permission(read) for the BR2 manager on the BR1 sale = {BR.has_permission(doc, 'read', M2)} (the pre-X4_3 hook)")
        code, d = call(FC.get, "Sales Invoice", SB)
        check("B1_manager_of_another_branch_cannot_open_a_br1_sale", closed(code, leaks_doc(d)), code)
        code, ok_ = call(frappe.has_permission, "Sales Invoice", "print", doc=SB, user=M2)
        check("B2_manager_of_another_branch_cannot_print_a_br1_sale", closed(code, bool(ok_)), f"{code} {ok_}")
        code, res = call(pos.find_invoice_for_return, P2, invoice=SB)
        check("B3_manager_find_for_return_gives_no_br1_sale", closed(code, leaks_doc(res)), code)
    frappe.set_user("Administrator")

    # ---------------- HTTP (the real routes)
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

        def no_leak(r, doc_level=False):
            t = r.text
            bad = MB in t or MC in t or CB in t or CC in t or (doc_level and NB in t)
            return r.status_code < 500 and not bad

        s, BASE = session(A)
        if not s:
            check("H0_http_session_cashier", False, "no HTTP session: the HTTP checks did not run")
        else:
            si_fields = json.dumps(["name", "customer", "customer_name", "paris_customer_phone", "contact_mobile", "contact_display"])
            r = s.get(BASE + "/api/resource/Sales Invoice", params={"fields": si_fields, "limit_page_length": 0}, timeout=60)
            check("I_H1_http_list_gives_no_mobile", no_leak(r), f"HTTP {r.status_code}")
            r = s.post(BASE + "/api/method/paris_erp.api.pos.find_invoice_for_return", data={"pos_profile": P1A, "date": nowdate()}, timeout=60)
            check("I_H2_http_find_by_date_gives_no_mobile", no_leak(r) and r.status_code != 200, f"HTTP {r.status_code}")
            r = s.post(BASE + "/api/method/paris_erp.api.pos.find_invoice_for_return", data={"pos_profile": P1A, "invoice": json.dumps(["like", "%"])}, timeout=60)
            check("H_find_with_a_like_list_as_number_gives_nothing", no_leak(r) and "invoices\":[{" not in r.text.replace(" ", ""), f"HTTP {r.status_code}")
            if SB:
                r = s.post(BASE + "/api/method/paris_erp.api.pos.find_invoice_for_return", data={"pos_profile": P1A, "invoice": SB}, timeout=60)
                check("H_find_by_full_number_masks_mobile", no_leak(r), f"HTTP {r.status_code}")
                r = s.get(BASE + f"/api/resource/Sales Invoice/{SB}", timeout=60)
                check("H_document_refused", r.status_code in (403, 404) and no_leak(r), f"HTTP {r.status_code}")
                r = s.get(BASE + "/api/method/frappe.desk.form.load.getdoc", params={"doctype": "Sales Invoice", "name": SB}, timeout=60)
                check("H_desk_getdoc_refused", r.status_code in (403, 404) and no_leak(r), f"HTTP {r.status_code}")
                r = s.get(BASE + "/printview", params={"doctype": "Sales Invoice", "name": SB, "format": "Standard"}, timeout=60)
                check("H_print_view_gives_nothing", no_leak(r, True), f"HTTP {r.status_code}")
                r = s.post(BASE + "/api/method/frappe.www.printview.get_html_and_style", data={"doc": "Sales Invoice", "name": SB, "print_format": "Standard"}, timeout=60)
                check("H_print_html_gives_nothing", no_leak(r, True), f"HTTP {r.status_code}")
                r = s.get(BASE + "/api/method/frappe.desk.form.linked_with.get", params={"doctype": "Sales Invoice", "docname": SB}, timeout=60)
                check("H_linked_docs_of_the_sale_give_nothing", no_leak(r), f"HTTP {r.status_code}")
                r = s.post(BASE + "/api/method/frappe.client.validate_link", data={"doctype": "Sales Invoice", "docname": SB,
                                                                                   "fields": json.dumps(["customer", "paris_customer_phone"])}, timeout=60)
                check("H_validate_link_gives_nothing", no_leak(r), f"HTTP {r.status_code}")
            r = s.get(BASE + "/api/method/frappe.desk.form.linked_with.get", params={"doctype": "Customer", "docname": CB}, timeout=60)
            check("H_linked_docs_of_the_customer_give_nothing", no_leak(r) or (r.status_code == 403 and MB not in r.text), f"HTTP {r.status_code}")
            r = s.post(BASE + "/api/method/frappe.desk.reportview.get", data={"doctype": "Sales Invoice", "fields": si_fields, "filters": "[]", "start": 0,
                                                                             "page_length": 500, "with_comment_count": 0}, timeout=60)
            check("H_report_builder_view_gives_nothing", no_leak(r), f"HTTP {r.status_code}")
            r = s.post(BASE + "/api/method/frappe.desk.reportview.get", data={"doctype": "Sales Invoice", "fields": json.dumps(["count(*) as n"]),
                                                                             "filters": json.dumps([["paris_customer_phone", "like", MB[:8] + "%"]]), "start": 0, "page_length": 5}, timeout=60)
            compact = r.text.replace(" ", "")
            check("H_report_view_count_by_partial_phone_is_no_oracle", r.status_code < 500 and (r.status_code >= 400 or '"values":[[0]]' in compact or '"values":[]' in compact),
                  f"HTTP {r.status_code} {r.text[:120]}")
            r = s.post(BASE + "/api/method/frappe.desk.reportview.export_query", data={"doctype": "Sales Invoice", "file_format_type": "CSV", "title": "x",
                                                                                      "fields": json.dumps(["`tabSales Invoice`.`name`", "`tabSales Invoice`.`customer`",
                                                                                                            "`tabSales Invoice`.`paris_customer_phone`"]),
                                                                                      "filters": "[]"}, timeout=60)
            check("H_export_gives_nothing", no_leak(r), f"HTTP {r.status_code}")
            r = s.post(BASE + "/api/method/frappe.desk.listview.get_group_by_count", data={"doctype": "Sales Invoice", "current_filters": "[]", "field": "customer"}, timeout=60)
            check("H_group_by_count_on_customer_gives_nothing", no_leak(r), f"HTTP {r.status_code}")
            r = s.post(BASE + "/api/method/frappe.desk.search.search_link", data={"doctype": "Sales Invoice", "txt": NB.split()[1], "page_length": 50}, timeout=60)
            check("H_search_link_on_sales_invoice_gives_nothing", no_leak(r), f"HTTP {r.status_code}")
            for label, txt in (("mobile", MB), ("name", NB)):
                r = s.post(BASE + "/api/method/frappe.utils.global_search.search", data={"text": txt, "start": 0, "limit": 50}, timeout=60)
                check(f"H_global_search_by_{label}_gives_nothing", no_leak(r), f"HTTP {r.status_code}")
            for dt in ("Payment Entry", "Loyalty Point Entry", "Address", "Version", "Communication"):
                r = s.get(BASE + f"/api/resource/{dt}", params={"fields": json.dumps(["*"]), "limit_page_length": 0}, timeout=60)
                check(f"H_{dt.replace(' ', '_')}_list_gives_nothing", no_leak(r), f"HTTP {r.status_code}")
            r = s.get(BASE + "/api/method/frappe.client.get_list", params={"doctype": "Dynamic Link", "parent": "Address", "fields": json.dumps(["parent", "link_name"]),
                                                                          "filters": json.dumps({"link_doctype": "Customer"}), "limit_page_length": 0}, timeout=60)
            check("H_dynamic_link_of_address_gives_nothing", no_leak(r), f"HTTP {r.status_code}")
            r = s.get(BASE + "/api/method/frappe.client.get_list", params={"doctype": "Dynamic Link", "parent": "Contact", "fields": json.dumps(["parent", "link_name"]),
                                                                          "filters": json.dumps({"link_doctype": "Customer"}), "limit_page_length": 0}, timeout=60)
            check("H_dynamic_link_of_contact_gives_nothing", no_leak(r), f"HTTP {r.status_code}")
            r = s.get(BASE + "/api/resource/Contact", params={"fields": json.dumps(["name", "mobile_no", "phone"]), "filters": json.dumps([["mobile_no", "like", "0102%"]]),
                                                             "limit_page_length": 0}, timeout=60)
            check("H_contact_partial_mobile_gives_nothing", no_leak(r), f"HTTP {r.status_code}")

        s, BASE = session(M2)
        if not s:
            check("H0_http_session_manager", False, "no HTTP session: the HTTP checks did not run")
        elif SB:
            r = s.get(BASE + "/api/resource/Sales Invoice", params={"fields": json.dumps(["name", "customer", "paris_customer_phone"]), "limit_page_length": 0}, timeout=60)
            check("B_H0_manager_br2_list_gives_no_br1_sale", no_leak(r, True), f"HTTP {r.status_code}")
            r = s.get(BASE + f"/api/resource/Sales Invoice/{SB}", timeout=60)
            check("B_H1_manager_br2_cannot_open_br1_sale_by_name", r.status_code in (403, 404) and no_leak(r, True), f"HTTP {r.status_code}")
            r = s.get(BASE + "/api/method/frappe.desk.form.load.getdoc", params={"doctype": "Sales Invoice", "name": SB}, timeout=60)
            check("B_H2_manager_br2_desk_getdoc_refused", r.status_code in (403, 404) and no_leak(r, True), f"HTTP {r.status_code}")
            r = s.get(BASE + "/printview", params={"doctype": "Sales Invoice", "name": SB, "format": "Standard"}, timeout=60)
            check("B_H3_manager_br2_print_view_gives_nothing", no_leak(r, True), f"HTTP {r.status_code}")
            r = s.post(BASE + "/api/method/frappe.client.validate_link", data={"doctype": "Sales Invoice", "docname": SB,
                                                                               "fields": json.dumps(["customer", "paris_customer_phone"])}, timeout=60)
            check("B_H4_manager_br2_validate_link_gives_nothing", no_leak(r, True), f"HTTP {r.status_code}")
    except Exception as e:  # noqa: BLE001
        check("H0_http_section", False, f"did not run: {type(e).__name__}: {str(e)[:120]}")
    frappe.set_user("Administrator")
