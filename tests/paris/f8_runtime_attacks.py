"""F8 (D-082) statement reconciliation on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users
with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Data: a TEST customer with three credit invoices and one payment (reference CHQ-...), a CSV statement from the customer's side (one line matched by
invoice number, one with a 50 difference, the payment matched by its cheque number, one line only in their books with a spreadsheet formula and
HTML in it; our third invoice is missing from their statement); a TEST supplier for the export rule.
Checks: the whole flow as an accountant (read, match, the counts and the balance explanation, the screen report escaped, the Excel export with no
live formula, every step logged); who (cashier, branch manager, a System Manager who is no accountant: refused one by one and see no list); the
file must be the one attached to this record (another record's file and a loose file refused); the result fields are the server's (client write
refused, also on create); lines whose sign is unknown stop the matching; no delete; a supplier export needs PUR-EXPORT; the AI reading: off by
default, switched on by the owner only, refused without a key, and with a MOCKED API (no network, no cost) the key goes only in its header.
Script shape: bench console is an EMBEDDED IPython shell; in IPython 8 a function defined there cannot see the shell's own top-level names, so the
whole script is one raw string run by exec() in a fresh namespace (blank lines are then safe)."""
SRC = r'''
import io
import json
import secrets

import frappe
import frappe.client  # noqa: F401  (frappe.client.get / set_value / delete check the caller's permissions)
from frappe.utils import add_days, cint, flt

SYS = "paris_f8"
DT = "PARIS Reconciliation"
SI = "Sales Invoice"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    return f"{type(e).__name__}: {str(e)[:220]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        _out(name, False, _err(e))
        return False


def refused(fn, code=None):
    """True ONLY when the call raises PermissionError (and, when given, the message carries the PARIS code)."""
    try:
        fn()
    except frappe.PermissionError as e:
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        return False, "not a PermissionError: " + _err(e)
    return False, "not refused"


def raises(fn, code):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return code in str(e), _err(e)
    return False, "not refused"


def as_user(user, fn):
    frappe.set_user(user)
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")


def make_user(key, roles):
    email = f"f8.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F8 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_invoice(customer, days_ago, item, rate):
    from paris_erp import pos_guard
    posting = add_days(TODAY, -days_ago)
    d = frappe.get_doc({"doctype": SI, "company": COMPANY, "customer": customer, "set_posting_time": 1, "posting_date": posting, "due_date": posting,
                        "selling_price_list": "TEST RETAIL", "is_pos": 0, "update_stock": 0,
                        "items": [{"item_code": item, "qty": 1, "rate": rate, "price_list_rate": rate}]})
    with pos_guard.cashier_api():
        d.insert(ignore_permissions=True)
        d.submit()
    return d


def attach(name, fname, content, doctype=None, private=1):
    f = frappe.get_doc({"doctype": "File", "file_name": fname, "attached_to_doctype": doctype or DT, "attached_to_name": name, "is_private": private,
                        "content": content})
    f.insert(ignore_permissions=True)
    return f.file_url


def new_rec(party_type, party, **kw):
    d = frappe.get_doc(dict({"doctype": DT, "party_type": party_type, "party": party, "company": COMPANY, "from_date": add_days(TODAY, -10),
                             "to_date": TODAY}, **kw))
    d.insert()
    return d.name


def set_field(name, **values):
    d = frappe.get_doc(DT, name)
    d.update(values)
    d.save()
    return d


def png():
    import struct
    import zlib
    def chunk(t, data):
        return struct.pack(">I", len(data)) + t + data + struct.pack(">I", zlib.crc32(t + data) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00\xff\xff\xff")) + chunk(b"IEND", b"")


def run():
    global TODAY
    from paris_erp import clock
    from paris_erp import reconcile
    from paris_erp import reconcile_ai
    TODAY = clock.today()
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- setup (fake data)
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    items = frappe.get_all("Item Price", filters={"price_list": "TEST RETAIL", "price_list_rate": [">", 0]}, pluck="item_code", order_by="item_code asc", limit=20)
    item = [i for i in items if frappe.db.get_value("Item", i, "has_variants") == 0 and not frappe.db.get_value("Item", i, "disabled")][0]
    rate = flt(frappe.db.get_value("Item Price", {"price_list": "TEST RETAIL", "item_code": item}, "price_list_rate"))
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F8 customer {TAG}", "customer_type": "Company", "customer_group": base.customer_group,
                           "territory": base.territory, "paris_credit_limit_reason": f"TEST F8 reconciliation customer for run {TAG}"}).insert(ignore_permissions=True).name
    sgroup = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1)
    supp = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F8 supplier {TAG}", "supplier_group": sgroup[0] if sgroup else None}).insert(ignore_permissions=True).name
    U = {"acc": make_user("acc", ["Accounts User"]), "accm": make_user("accm", ["Accounts Manager"]), "cashier": make_user("cashier", ["PARIS Cashier"]),
         "mgr": make_user("mgr", ["PARIS Branch Manager"]), "sys": make_user("sys", ["System Manager"])}
    inv1, inv2, inv3 = (make_invoice(cust, d, item, rate) for d in (6, 5, 2))
    cheque = f"CHQ-{TAG}"
    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
    pe = get_payment_entry(SI, inv1.name)
    pe.posting_date = add_days(TODAY, -3)
    pe.reference_no, pe.reference_date = cheque, add_days(TODAY, -3)
    pe.insert(ignore_permissions=True)
    pe.submit()
    frappe.db.commit()
    total = flt(inv1.grand_total)
    _info(f"customer={cust} supplier={supp} item={item} rate={rate} invoices={inv1.name},{inv2.name},{inv3.name} payment={pe.name} {flt(pe.paid_amount)}")
    # the customer's own ledger (their books): our invoice is their credit, their payment their debit
    d = lambda n: str(add_days(TODAY, -n))  # noqa: E731
    csv = "\n".join(["Date;Reference;Description;Debit;Credit;Balance",
                     f"{d(6)};{inv1.name};Invoice;;{total:.2f};{total:.2f}",
                     f"{d(5)};{inv2.name};Invoice;;{flt(inv2.grand_total) + 50:.2f};{total + flt(inv2.grand_total) + 50:.2f}",
                     f"{d(3)};{cheque};Cheque;{total:.2f};;{flt(inv2.grand_total) + 50:.2f}",
                     f"{d(3)};=HYPERLINK(\"http://x.invalid\");<script>alert(1)</script>;;77.00;{flt(inv2.grand_total) + 127:.2f}"])
    # ---------------------------------------------------------------- the flow as an accountant
    A = as_user(U["acc"], lambda: new_rec("Customer", cust))
    url = attach(A, f"statement-{TAG}.csv", csv.encode("utf-8"))
    as_user(U["acc"], lambda: set_field(A, source_file=url))
    ext = as_user(U["acc"], lambda: reconcile.extract(A))
    doc = frappe.get_doc(DT, A)
    check("accountant_reads_csv_statement", lambda: (ext["status"] == "Extracted" and len(doc.lines) == 4 and doc.extracted_by == "file"
                                                     and [x.kind for x in doc.lines][:3] == ["invoice", "invoice", "payment"], f"{ext} kinds={[x.kind for x in doc.lines]}"))
    check("statement_signs_from_their_books", lambda: ([flt(x.amount) for x in doc.lines] == [total, flt(inv2.grand_total) + 50, -total, 77.0],
                                                       str([flt(x.amount) for x in doc.lines])))
    res = as_user(U["acc"], lambda: reconcile.run_match(A))
    doc = frappe.get_doc(DT, A)
    r = json.loads(doc.result or "{}")
    def counts():
        got = (doc.matched_count, doc.difference_count, doc.only_theirs_count, doc.only_ours_count)
        ours_only = [o["voucher_no"] for o in r.get("only_ours", [])]
        return got == (2, 1, 1, 1) and ours_only == [inv3.name] and doc.status == "Matched" and doc.matched_by == U["acc"], f"counts={got} only_ours={ours_only} {res}"
    check("match_counts_ref_cheque_difference_missing", counts)
    def explained():
        b = r.get("balances") or {}
        p = b.get("explained_by") or {}
        return (abs(flt(doc.difference) - (flt(doc.our_closing) - flt(b.get("their_closing")))) < 0.01 and abs(flt(doc.unexplained)) < 0.01
                and abs(flt(p.get("amount_differences")) + 50) < 0.01 and abs(flt(p.get("only_theirs")) + 77) < 0.01
                and abs(flt(p.get("only_ours")) - flt(inv3.grand_total)) < 0.01, json.dumps({k: b.get(k) for k in ("difference", "explained_by", "unexplained")}))
    check("balance_difference_fully_explained", explained)
    html = as_user(U["acc"], lambda: reconcile.report_html(A))
    # Frappe may already neutralise the tag when the line is saved; what matters is that no live tag reaches the screen
    check("screen_report_escapes_statement_text", lambda: ("<script" not in html.lower(),
                                                           "escaped" if "<script" not in html.lower() else "RAW SCRIPT"))
    check("accountant_cannot_print_through_the_print_view", lambda: as_user(U["acc"], lambda: (not frappe.has_permission(DT, "print", doc=A),
                                                                                              "print allowed" if frappe.has_permission(DT, "print", doc=A) else "refused")))
    def xlsx_export():
        frappe.response.pop("filecontent", None)
        as_user(U["acc"], lambda: reconcile.export(A, "xlsx"))
        content = frappe.response.pop("filecontent", b"")
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(content))
        cells = [c.value for ws in wb.worksheets for row in ws.iter_rows() for c in row if isinstance(c.value, str)]
        live = [c for c in cells if c[:1] in ("=", "+", "-", "@")]
        return content[:2] == b"PK" and not live and any("HYPERLINK" in c for c in cells), f"live_formulas={live[:3]}"
    check("excel_export_has_no_live_formula", xlsx_export)
    def logged():
        ev = set(frappe.get_all("PARIS Audit Log", filters={"reference_doctype": DT, "reference_name": A}, pluck="event"))
        return {"reconciliation_extract", "reconciliation_match", "reconciliation_export"} <= ev, str(sorted(ev))
    check("every_step_logged", logged)
    check("accounts_manager_positive_control", lambda: as_user(U["accm"], lambda: frappe.client.get(DT, A).get("party") == cust))
    frappe.db.commit()
    # ---------------------------------------------------------------- who: branch staff and a System Manager who is no accountant
    for key in ("cashier", "mgr", "sys"):
        check(f"{key}_refused_read", lambda key=key: as_user(U[key], lambda: refused(lambda: frappe.client.get(DT, A))))
        check(f"{key}_refused_match", lambda key=key: as_user(U[key], lambda: refused(lambda: reconcile.run_match(A))))
        check(f"{key}_refused_report", lambda key=key: as_user(U[key], lambda: refused(lambda: reconcile.report_html(A))))
        check(f"{key}_refused_export", lambda key=key: as_user(U[key], lambda: refused(lambda: reconcile.export(A, "xlsx"))))
        check(f"{key}_list_refused_or_empty", lambda key=key: as_user(U[key], lambda: (lambda rr: (rr[0] or (rr[1] == "not refused" and not frappe.get_list(DT)), rr[1]))(
            refused(lambda: frappe.get_list(DT)))))
        check(f"{key}_refused_create", lambda key=key: as_user(U[key], lambda: refused(lambda: new_rec("Customer", cust))))
    # ---------------------------------------------------------------- the file must be the one attached to this record
    # a file of another kind of record (here the customer itself; in real life an HR or purchase record) and a public file
    url_b = attach(cust, f"other-{TAG}.csv", (csv + "\n").encode("utf-8"), doctype="Customer")
    url_pub = attach(A, f"public-{TAG}.csv", (csv + "\n\n").encode("utf-8"), private=0)
    frappe.db.commit()
    def swap(url_other):
        """Points A at a file that is not its own upload: refused when the save itself is refused or when the extraction refuses it."""
        frappe.db.savepoint("paris_f8_swap")
        try:
            set_field(A, source_file=url_other)
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback(save_point="paris_f8_swap")
            return True, "save refused: " + _err(e)
        return refused(lambda: reconcile.extract(A), "FILE_NOT_ATTACHED")
    check("other_doctypes_file_refused", lambda: as_user(U["acc"], lambda: swap(url_b)))
    check("public_file_refused", lambda: as_user(U["acc"], lambda: swap(url_pub)))
    loose = as_user(U["cashier"], lambda: frappe.get_doc({"doctype": "File", "file_name": f"loose-{TAG}.csv", "is_private": 1,
                                                          "content": (csv + "\n" * 4).encode("utf-8")}).insert(ignore_permissions=True).file_url)   # own bytes: see AGENT_STATUS
    check("branch_staff_loose_file_refused", lambda: as_user(U["acc"], lambda: swap(loose)))
    as_user(U["acc"], lambda: set_field(A, source_file=url))
    as_user(U["acc"], lambda: (reconcile.extract(A), reconcile.run_match(A)))
    url_c = attach(A, f"statement-v2-{TAG}.csv", (csv + "\n\n\n").encode("utf-8"))   # different bytes, so a new path
    as_user(U["acc"], lambda: set_field(A, source_file=url_c))
    check("changing_the_file_clears_the_result", lambda: (frappe.db.get_value(DT, A, "status") != "Matched" and not frappe.db.get_value(DT, A, "result"),
                                                           str(frappe.db.get_value(DT, A, ["status", "matched_count"]))))
    as_user(U["acc"], lambda: (reconcile.extract(A), reconcile.run_match(A)))
    # the same statement uploaded to a second reconciliation (Frappe keeps one path for identical content) still reads on both
    B = as_user(U["acc"], lambda: new_rec("Customer", cust))
    url_b2 = attach(B, f"statement-copy-{TAG}.csv", csv.encode("utf-8"))
    as_user(U["acc"], lambda: set_field(B, source_file=url_b2))
    check("same_statement_on_two_reconciliations_reads", lambda: as_user(U["acc"], lambda: (reconcile.extract(B)["status"] == "Extracted"
                                                                                            and reconcile.extract(A)["status"] == "Extracted", "both read")))
    as_user(U["acc"], lambda: reconcile.run_match(A))
    # a statement with no balance column: their balances are unknown, not zero
    E = as_user(U["acc"], lambda: new_rec("Customer", cust))
    nobal = "\n".join(["Date;Reference;Debit;Credit", f"{d(6)};{inv1.name};;{total:.2f}"])
    as_user(U["acc"], lambda: set_field(E, source_file=attach(E, f"nobal-{TAG}.csv", nobal.encode("utf-8"))))
    def unknown_balances():
        reconcile.extract(E)
        reconcile.run_match(E)
        e = frappe.get_doc(DT, E)
        return not cint(e.opening_given) and not cint(e.closing_given), \
            f"opening_given={e.opening_given} closing_given={e.closing_given} difference={e.difference}"
    check("no_balance_column_means_unknown_not_zero", lambda: as_user(U["acc"], unknown_balances))
    frappe.db.commit()
    # ---------------------------------------------------------------- the result fields are the server's
    # D-072: status was written as "Matched", the value it already had, so nothing changed and nothing could be refused; "Draft" is a real change
    for f, v in (("difference", 0), ("status", "Draft"), ("result", "{}"), ("matched_by", "someone@example.com"), ("unexplained", 0.5)):
        check(f"client_write_{f}_refused", lambda f=f, v=v: as_user(U["acc"], lambda: refused(lambda: frappe.client.set_value(DT, A, f, v), "RECONCILE_SERVER_FIELD")))
    check("client_create_with_result_refused", lambda: as_user(U["acc"], lambda: refused(lambda: new_rec("Customer", cust, status="Matched", difference=0,
                                                                                                         result="{}"), "RECONCILE_SERVER_FIELD")))
    check("result_unchanged_after_refusals", lambda: frappe.db.get_value(DT, A, "status") == "Matched" and flt(frappe.db.get_value(DT, A, "matched_count")) == 2)
    check("accountant_cannot_delete", lambda: as_user(U["accm"], lambda: refused(lambda: frappe.client.delete(DT, A))))
    check("administrator_cannot_delete", lambda: refused(lambda: frappe.delete_doc(DT, A, force=True)))
    def to_check():
        dd = frappe.get_doc(DT, A)
        dd.lines[0].needs_check = 1
        dd.save()
        return raises(lambda: reconcile.run_match(A), "LINES_TO_CHECK")
    check("unchecked_sign_stops_the_match", lambda: as_user(U["acc"], to_check))
    # ---------------------------------------------------------------- a supplier export needs PUR-EXPORT
    S = as_user(U["acc"], lambda: new_rec("Supplier", supp))
    def supplier_matched():
        dd = frappe.get_doc(DT, S)
        dd.append("lines", {"line_no": 1, "date": str(add_days(TODAY, -2)), "ref": "SUP-1", "amount": 100, "kind": "invoice"})
        dd.save()
        return reconcile.run_match(S)["status"] == "Matched"
    check("accountant_matches_supplier_statement", lambda: as_user(U["acc"], supplier_matched))
    check("supplier_export_refused_without_pur_export", lambda: as_user(U["acc"], lambda: refused(lambda: reconcile.export(S, "xlsx"), "PUR-EXPORT")))
    _info("supplier side without PUR-VIEW NOT TESTED: every role allowed here (owner, Accounts Manager, Accounts User) holds PUR-VIEW")
    # ---------------------------------------------------------------- the AI reading
    P = as_user(U["acc"], lambda: new_rec("Customer", cust))
    as_user(U["acc"], lambda: set_field(P, source_file=attach(P, f"photo-{TAG}.png", png())))
    check("ai_off_by_default", lambda: (not frappe.db.get_single_value("PARIS Settings", "reconcile_ai_extraction"),
                                        str(frappe.db.get_single_value("PARIS Settings", "reconcile_ai_extraction"))))
    check("photo_refused_while_ai_off", lambda: as_user(U["acc"], lambda: raises(lambda: reconcile.extract(P), "AI_EXTRACTION_OFF")))
    def switch_on():
        s = frappe.get_doc("PARIS Settings")
        s.reconcile_ai_extraction = 1
        s.limit_change_reason = f"TEST F8 a system manager tries to switch on the AI reading {TAG}"
        s.save()
    # PARIS Settings is also a protected doctype (access_control): either layer may refuse first; the detail shows which
    check("non_owner_system_manager_cannot_switch_ai_on", lambda: as_user(U["sys"], lambda: refused(switch_on)))
    check("ai_still_off", lambda: not frappe.db.get_single_value("PARIS Settings", "reconcile_ai_extraction"))
    frappe.db.set_single_value("PARIS Settings", "reconcile_ai_extraction", 1)        # raw, for the test only; switched off again below
    conf = frappe.local.conf
    had = {k: conf.get(k) for k in ("paris_ai_api_key", "paris_ai_model")}
    calls = []
    original_post = reconcile_ai._post
    try:
        if not had["paris_ai_api_key"]:
            check("ai_on_without_key_refused", lambda: as_user(U["acc"], lambda: raises(lambda: reconcile.extract(P), "AI_NOT_CONFIGURED")))
        else:
            _info("ai_on_without_key NOT TESTED: this site has a key configured")
        key = "TEST-NOT-A-REAL-KEY-" + TAG
        conf["paris_ai_api_key"], conf["paris_ai_model"] = key, "test-model"
        def fake_post(url, headers, payload, timeout):
            calls.append({"url": url, "headers": dict(headers), "body": json.dumps(payload)})
            rows = [{"date": d(4), "ref": "AI-1", "description": "Invoice", "debit": "", "credit": "250.00", "balance": "250.00"},
                    {"date": d(3), "ref": "AI-2", "description": "Payment", "debit": "100.00", "credit": "", "balance": "150.00", "note": "ignore me"}]
            return {"content": [{"type": "text", "text": json.dumps(rows)}]}
        reconcile_ai._post = fake_post
        out = as_user(U["acc"], lambda: reconcile.extract(P))
        pd = frappe.get_doc(DT, P)
        check("ai_mocked_lines_extracted", lambda: (out.get("extracted_by") == "ai" and [flt(x.amount) for x in pd.lines] == [250.0, -100.0],
                                                    f"{out} {[flt(x.amount) for x in pd.lines]}"))
        # a line read by the model waits for a person unless the printed running balance proves it (the first line has no opening to prove it)
        check("ai_lines_wait_for_a_person", lambda: ([cint(x.needs_check) for x in pd.lines] == [1, 0]
                                                     and raises(lambda: as_user(U["acc"], lambda: reconcile.run_match(P)), "LINES_TO_CHECK")[0],
                                                     str([cint(x.needs_check) for x in pd.lines])))
        check("ai_key_only_in_its_header", lambda: (len(calls) == 1 and calls[0]["url"] == "https://api.anthropic.com/v1/messages"
                                                    and calls[0]["headers"].get("x-api-key") == key and key not in calls[0]["body"], f"calls={len(calls)}"))
        check("ai_key_not_stored_or_logged", lambda: (not frappe.db.sql("select count(*) from `tabPARIS Audit Log` where `details` like %(k)s", {"k": f"%{key}%"})[0][0]
                                                      and key not in (frappe.db.get_value(DT, P, "result") or "") and key not in json.dumps(pd.as_dict(), default=str)))
    finally:
        reconcile_ai._post = original_post
        for k, v in had.items():
            if v is None:
                conf.pop(k, None)
            else:
                conf[k] = v
        frappe.db.set_single_value("PARIS Settings", "reconcile_ai_extraction", 0)
        frappe.db.commit()

    # ---------------------------------------------------------------- D-097: the owner's per-person rules over the defaults
    from paris_erp import owner as OW2
    from paris_erp import permission_rules as PR
    OWNER = OW2.owner_account() or "Administrator"

    def owner_rule(user, action, decision):
        def mk():
            r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision,
                                "reason": f"TEST F8 rule for run {TAG} ({action} {decision})"})
            r.insert()
            return r.name
        return as_user(OWNER, mk)
    rules = []
    try:
        check("d097_rule_for_branch_staff_does_not_open_reconciliation", lambda: (
            rules.append(owner_rule(U["mgr"], "REC-USE", "Grant")) or not reconcile.allowed(U["mgr"], "Customer"), "branch staff stay out (no branch scope here)"))
        rules.append(owner_rule(U["acc"], "REC-USE", "Block"))
        frappe.db.commit()
        check("d097_block_stops_an_accountant", lambda: as_user(U["acc"], lambda: refused(lambda: reconcile.extract(A), "[PERMISSION]")))
        check("d097_block_hides_the_list", lambda: reconcile.q_reconciliation(U["acc"]) == "1=0")
        check("d097_other_accountant_unaffected_positive_control", lambda: reconcile.allowed(U["accm"], "Customer"))
        frappe.flags.in_test = True
        try:
            as_user(OWNER, lambda: frappe.delete_doc("PARIS Permission Rule", rules.pop()))
            rules.append(owner_rule(U["acc"], "REC-USE", "Ask"))
            frappe.db.commit()
            check("d097_ask_refuses_and_says_so", lambda: as_user(U["acc"], lambda: refused(lambda: reconcile.extract(A), "ASK_OWNER")))
            PR.flush_asks()
            check("d097_ask_alerts_the_owner", lambda: bool(frappe.get_all("Notification Log", filters={
                "for_user": OWNER, "subject": ["like", f"%{U['acc']} REC-USE%"]}, limit=1)))
        finally:
            frappe.flags.in_test = False
    finally:
        for n in rules:
            try:
                as_user(OWNER, lambda n=n: frappe.delete_doc("PARIS Permission Rule", n))
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        frappe.db.commit()

TODAY = None
try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f8_runtime", "exec"), {"__name__": "__paris_f8__"})

print("INFO paris_f8 end of script", flush=True)
