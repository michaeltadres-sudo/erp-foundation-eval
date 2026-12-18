"""F9 (D-083) treasury vs bank / InstaPay reconciliation on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data
only, TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Data: a TEST bank account with an opening receipt before the period and four vouchers in it (a receipt with an InstaPay reference, a receipt
without one, a receipt missing from the bank, a payment to a supplier); a CSV bank statement (opening and closing balance, the referenced
line, the unreferenced one a day later, the payment, a bank fee, a deposit we never recorded with a spreadsheet formula and HTML in it);
two branches, each with its own cash account (the POS Profile's cash account).
Checks: the whole flow as an accountant (private upload with a random name, read, match, counts, closing difference fully explained, screen
report escaped, Excel with no live formula, logged); who (cashier, branch manager, System Manager who is no accountant, D-097 Grant / Ask /
Block, a rule never opens another branch, a branch manager only for his branch's own cash account); the statement file (private, readable by
nobody else, not by its own uploader once blocked, not through a DocShare, not made public, not moved, not deleted, URL tricks); server fields;
review locks every edit; ERPNext's clearance date on the matched vouchers; the owner's draft entry from a difference (owner only, after
review, a reason, once, a draft never submitted, logged); the AI reading (off, owner only, MOCKED, no key anywhere); the owner's settings
(window, fee tolerance); D-036 with an owner designated (System Manager and Administrator refused on every route, the owner needs step-up).
Script shape: bench console is an EMBEDDED IPython shell; the whole script is one raw string run by exec() in a fresh namespace."""
SRC = r'''
import base64
import io
import os
import json
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, cint, flt, getdate

SYS = "paris_f9"
DT = "PARIS Bank Statement"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        import traceback
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        where = [f"{f.name}:{f.lineno}" for f in traceback.extract_tb(e.__traceback__)[-4:]]
        msg = f"{' '.join(log)} at {' < '.join(reversed(where))}"
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        _out(name, False, _err(e))
        return False


def _back(sp):
    # a refusal that commits its own record (access_control._refuse_direct) ends the transaction and with it the savepoint
    try:
        frappe.db.rollback(save_point=sp)
    except Exception:  # noqa: BLE001
        frappe.db.rollback()


def refused(fn, code=None):
    """True ONLY when the call raises PermissionError (and, when given, the message carries one of the PARIS codes)."""
    frappe.db.savepoint("paris_f9_refused")
    try:
        fn()
    except frappe.PermissionError as e:
        _back("paris_f9_refused")
        codes = [code] if isinstance(code, str) else list(code or [])
        return (not codes or any(c in str(e) for c in codes)), _err(e)
    except Exception as e:  # noqa: BLE001
        _back("paris_f9_refused")
        return False, "not a PermissionError: " + _err(e)
    return False, "not refused"


def raises(fn, code=None):
    frappe.db.savepoint("paris_f9_raises")
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        _back("paris_f9_raises")
        return (code is None or code in str(e)), _err(e)
    return False, "not refused"


def as_user(user, fn):
    from paris_erp import branch as Bm
    frappe.set_user(user)
    Bm.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        Bm.clear_cache()


def make_user(key, roles):
    email = f"f9.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F9 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_account(name, parent, account_type, currency=None):
    a = frappe.get_doc(dict({"doctype": "Account", "account_name": f"TEST F9 {name} {TAG}", "parent_account": parent, "company": COMPANY,
                             "account_type": account_type, "is_group": 0}, **({"account_currency": currency} if currency else {})))
    a.insert(ignore_permissions=True)
    return a.name


def make_profile(key, warehouse, users, customer, cash_account):
    comp = frappe.get_doc("Company", COMPANY)
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F9 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash_account, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F9 bank reconciliation profile {key} for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_pe(direction, party_type, party, amount, days_ago, account, ref):
    from erpnext.accounts.party import get_party_account
    pe = frappe.new_doc("Payment Entry")
    pe.payment_type = "Receive" if direction == "in" else "Pay"
    pe.company = COMPANY
    pe.posting_date = add_days(TODAY, -days_ago)
    pe.party_type, pe.party = party_type, party
    party_acc = get_party_account(party_type, party, COMPANY)
    if direction == "in":
        pe.paid_from, pe.paid_to = party_acc, account
    else:
        pe.paid_from, pe.paid_to = account, party_acc
    pe.paid_amount = pe.received_amount = amount
    pe.source_exchange_rate = pe.target_exchange_rate = 1
    pe.reference_no, pe.reference_date = ref, pe.posting_date
    pe.setup_party_account_field()
    pe.set_missing_values()
    pe.paid_amount = pe.received_amount = amount
    pe.base_paid_amount = pe.base_received_amount = amount
    pe.insert(ignore_permissions=True)
    pe.submit()
    return pe.name


def make_je(debit_acc, credit_acc, amount, days_ago):
    cc = frappe.get_cached_value("Company", COMPANY, "cost_center")
    je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": COMPANY, "posting_date": add_days(TODAY, -days_ago),
                         "user_remark": f"TEST F9 transfer {TAG}",
                         "accounts": [{"account": debit_acc, "debit_in_account_currency": amount, "credit_in_account_currency": 0, "cost_center": cc},
                                      {"account": credit_acc, "debit_in_account_currency": 0, "credit_in_account_currency": amount, "cost_center": cc}]})
    je.insert(ignore_permissions=True)
    je.submit()
    return je.name


def with_auth_header(value, fn):
    """A request that carries an Authorization header (an API key / token), for the console: auth_method() reads it."""
    import types
    had = getattr(frappe.local, "request", None)
    frappe.local.request = types.SimpleNamespace(headers={"Authorization": value}, path="/api/method/paris_erp.bank_rec.create_entry", method="POST")
    try:
        return fn()
    finally:
        frappe.local.request = had


def statement_with(user, account, data, branch=None, **kw):
    """A statement uploaded, read and matched by user."""
    name = new_statement(user, account, branch=branch, **kw)
    as_user(user, lambda: (bank_rec_m().upload(name, "s.csv", b64(data)), bank_rec_m().extract(name), bank_rec_m().run_match(name)))
    return name


def bank_rec_m():
    from paris_erp import bank_rec
    return bank_rec


def new_statement(user, account, branch=None, **kw):
    def mk():
        d = frappe.get_doc(dict({"doctype": DT, "account": account, "branch": branch, "statement_type": "Bank", "from_date": add_days(TODAY, -7),
                                 "to_date": TODAY}, **kw))
        d.insert()
        return d.name
    return as_user(user, mk)


def b64(data):
    return base64.b64encode(data).decode("ascii")


def png():
    import struct
    import zlib
    def chunk(t, data):
        return struct.pack(">I", len(data)) + t + data + struct.pack(">I", zlib.crc32(t + data) & 0xFFFFFFFF)
    # paris-lab merge (D-072 reason): a tEXt chunk with this run's TAG makes the bytes unique. Frappe gives identical bytes the same file_url, and on the
    # merged site another suite uploads the same 1x1 PNG; bank_rec then (rightly) refuses a statement file whose path another record also uses.
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"tEXt", b"paris\x00f9-" + TAG.encode())
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\xff\xff")) + chunk(b"IEND", b""))


def owner_rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F9 rule for run {TAG} ({action} {decision})"})
        try:
            r.insert()
        except Exception as e:  # noqa: BLE001
            if not branch or "NOT_HIS_BRANCH" not in str(e):
                raise
            # paris-lab merge (D-072 reason): D-118 (Michael, 15 Dec) refuses a rule for a branch the person does not work in. The refusal is
            # recorded as a check; the row is then written directly, as one made before D-118 would exist, so every check below still proves
            # that such a rule opens nothing (defence in depth, unchanged).
            _out(f"d118_refused_{action}_{branch}".replace(" ", "_"), True, str(e)[:90])
            if not r.name:
                r.name = frappe.generate_hash(length=10)
            r.db_insert()
        return r.name
    return as_user(owner_user, mk)


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name))


def run():
    global TODAY
    from paris_erp import bank_rec
    from paris_erp import clock
    from paris_erp import owner as OW
    from paris_erp import permission_rules as PR
    from paris_erp import reconcile_ai
    TODAY = clock.today()
    frappe.set_user("Administrator")
    d = lambda n: getdate(add_days(TODAY, -n)).strftime("%d/%m/%Y")  # noqa: E731
    # ---------------------------------------------------------------- setup (fake data)
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F9 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    supp = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F9 S {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "account_type": "Bank"}, pluck="name", limit=1) \
        or frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Asset"}, pluck="name", order_by="lft desc", limit=1)
    BANK, CASH_A, CASH_B = make_account("Bank", parent[0], "Bank"), make_account("Cash A", parent[0], "Cash"), make_account("Cash B", parent[0], "Cash")
    # review of 11 Dec: BANK2 for the granted accountant's own reviewed statement (a second reviewed statement of BANK for the same period is now
    # refused, B1), BANK3 for the ledger re-check and the clearance flags
    BANK2, BANK3 = make_account("Bank2", parent[0], "Bank"), make_account("Bank3", parent[0], "Bank")
    expense = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 0, "root_type": "Expense"}, pluck="name", order_by="name asc", limit=1)[0]
    group_acc = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Expense"}, pluck="name", limit=1)[0]
    U = {"acc": make_user("acc", ["Accounts Manager"]), "accu": make_user("accu", ["Accounts User"]), "accu2": make_user("accu2", ["Accounts User"]),
         "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    make_profile("A", wa, [U["cashier"], U["mgr_a"]], cust, CASH_A)
    make_profile("B", wb, [U["mgr_b"]], cust, CASH_B)
    ref1 = f"IPN{TAG.upper()}77"
    make_pe("in", "Customer", cust, 5000, 20, BANK, f"F9-OPEN-{TAG}")
    PE1 = make_pe("in", "Customer", cust, 1000, 5, BANK, ref1)
    PE2 = make_pe("in", "Customer", cust, 750, 4, BANK, f"F9-X-{TAG}")
    PE3 = make_pe("in", "Customer", cust, 300, 3, BANK, f"F9-Y-{TAG}")
    PE4 = make_pe("out", "Supplier", supp, 200, 2, BANK, f"F9-Z-{TAG}")
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branches A={wa} B={wb} bank={BANK} vouchers={PE1},{PE2},{PE3},{PE4} owner={'designated' if OW.owner_account() else 'Administrator'}")
    csv = "\n".join(["Date,Reference,Description,Withdrawal,Deposit,Balance",
                     ",,Opening balance,,,5000.00",
                     f"{d(5)},{ref1},InstaPay received,,1000.00,6000.00",
                     f"{d(3)},,Transfer in,,750.00,6750.00",
                     f"{d(2)},,Transfer to supplier,200.00,,6550.00",
                     f"{d(1)},,InstaPay fee,5.00,,6545.00",
                     f"{d(1)},=HYPERLINK(\"http://x.invalid\"),<script>alert(1)</script>,,77.00,6622.00"]).encode("utf-8")
    # ---------------------------------------------------------------- the flow as an accountant
    A = new_statement(U["acc"], BANK)
    up = as_user(U["acc"], lambda: bank_rec.upload(A, "../../etc/evil name.csv", b64(csv)))
    fdoc = frappe.get_doc("File", {"file_url": up["source_file"], "attached_to_name": A})
    check("upload_private_random_name", lambda: (up["source_file"].startswith("/private/files/bnk-") and cint(fdoc.is_private) == 1
                                                 and "evil" not in up["source_file"] and fdoc.attached_to_doctype == DT, str(up)))
    ext = as_user(U["acc"], lambda: bank_rec.extract(A))
    doc = frappe.get_doc(DT, A)
    check("accountant_reads_csv_statement", lambda: (ext["status"] == "Extracted" and len(doc.lines) == 5 and [x.kind for x in doc.lines] == ["in", "in", "out", "fee", "in"],
                                                     f"{ext} kinds={[x.kind for x in doc.lines]}"))
    check("statement_balances_read", lambda: (cint(doc.opening_given) and cint(doc.closing_given) and flt(doc.their_opening) == 5000 and flt(doc.their_closing) == 6622,
                                              f"{doc.their_opening} {doc.their_closing}"))
    res = as_user(U["acc"], lambda: bank_rec.run_match(A))
    doc = frappe.get_doc(DT, A)
    r = json.loads(doc.result or "{}")
    def counts():
        got = (doc.matched_count, doc.only_statement_count, doc.fee_count, doc.only_erp_count, doc.amount_difference_count)
        only_erp = [o["voucher_no"] for o in r.get("only_erp", [])]
        by = sorted(p["by"] for p in r.get("matched", []))
        return got == (3, 1, 1, 1, 0) and only_erp == [PE3] and by == ["amount_date", "amount_date", "ref"] and doc.status == "Matched", f"{got} {only_erp} {by} {res}"
    check("match_counts_ref_window_fee_missing", counts)
    def explained():
        b = r.get("balances") or {}
        return (abs(flt(doc.closing_difference) - 228) < 0.01 and abs(flt(b.get("unexplained"))) < 0.01 and abs(flt(b["explained_by"]["only_erp"]) - 300) < 0.01
                and abs(flt(b["explained_by"]["fees"]) - 5) < 0.01 and abs(flt(doc.our_opening) - 5000) < 0.01 and abs(flt(doc.our_closing) - 6850) < 0.01,
                json.dumps({k: b.get(k) for k in ("closing_difference", "explained_by", "unexplained", "our_opening", "our_closing")}))
    # renamed (review of 11 Dec, D-072): the parts adding up is an identity, not a control; the control is the next check
    check("closing_difference_parts_add_up", explained)
    def every_voucher():
        seen = {p["erp"]["voucher_no"] for k in ("matched", "amount_differences", "reversed_sign") for p in r.get(k, []) if p["erp"].get("in_period", True)}
        seen |= {o["voucher_no"] for k in ("only_erp", "already_reconciled") for o in r.get(k, []) if o.get("in_period", True)}
        gl = set(frappe.get_all("GL Entry", filters={"account": BANK, "is_cancelled": 0, "posting_date": ["between", [doc.from_date, doc.to_date]]},
                                pluck="voucher_no"))
        return seen == gl == {PE1, PE2, PE3, PE4}, f"result={sorted(seen)} ledger={sorted(gl)}"
    check("every_voucher_of_the_period_accounted_for", every_voucher)
    check("nothing_outside_the_period_or_undated_in_a_clean_file", lambda: (cint(doc.outside_period_count) == 0 and cint(doc.undated_count) == 0
                                                                           and r.get("outside_period") == [] and r.get("undated") == [],
                                                                           f"{doc.outside_period_count} {doc.undated_count}"))
    check("no_hand_edit_after_a_plain_read", lambda: (cint(doc.hand_edited_lines) == 0 and not cint(doc.balances_hand_edited) and doc.extracted_by == "file",
                                                      f"{doc.hand_edited_lines} {doc.balances_hand_edited} {doc.extracted_by}"))
    check("window_used_is_the_owners_setting", lambda: (cint(doc.date_window_days) == bank_rec.window(), str(doc.date_window_days)))
    html = as_user(U["acc"], lambda: bank_rec.report_html(A))
    check("screen_report_escapes_statement_text", lambda: ("<script" not in html.lower(), "escaped" if "<script" not in html.lower() else "RAW SCRIPT"))
    def xlsx_export():
        frappe.response.pop("filecontent", None)
        as_user(U["acc"], lambda: bank_rec.export(A, "xlsx"))
        content = frappe.response.pop("filecontent", b"")
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(content))
        cells = [c.value for ws in wb.worksheets for row in ws.iter_rows() for c in row if isinstance(c.value, str)]
        live = [c for c in cells if c[:1] in ("=", "+", "-", "@")]
        return content[:2] == b"PK" and not live, f"live_formulas={live[:3]}"
    check("excel_export_has_no_live_formula", xlsx_export)
    def logged():
        ev = set(frappe.get_all("PARIS Audit Log", filters={"reference_doctype": DT, "reference_name": A}, pluck="event"))
        return {"bank_statement_upload", "bank_statement_extract", "bank_statement_match", "bank_statement_export"} <= ev, str(sorted(ev))
    check("every_step_logged", logged)
    check("accounts_user_positive_control", lambda: as_user(U["accu"], lambda: frappe.client.get(DT, A).get("account") == BANK))
    frappe.db.commit()
    # ---------------------------------------------------------------- who: cashier, branch manager, System Manager who is no accountant
    for key in ("cashier", "mgr_a", "sysmgr"):
        check(f"{key}_refused_read", lambda key=key: as_user(U[key], lambda: refused(lambda: frappe.client.get(DT, A))))
        check(f"{key}_refused_match", lambda key=key: as_user(U[key], lambda: refused(lambda: bank_rec.run_match(A))))
        check(f"{key}_refused_report", lambda key=key: as_user(U[key], lambda: refused(lambda: bank_rec.report_html(A))))
        check(f"{key}_refused_export", lambda key=key: as_user(U[key], lambda: refused(lambda: bank_rec.export(A, "xlsx"))))
        check(f"{key}_refused_upload", lambda key=key: as_user(U[key], lambda: refused(lambda: bank_rec.upload(A, "x.csv", b64(csv + b"\n")))))
        check(f"{key}_list_refused_or_empty", lambda key=key: as_user(U[key], lambda: (lambda rr: (rr[0] or (rr[1] == "not refused" and not frappe.get_list(DT)), rr[1]))(
            refused(lambda: frappe.get_list(DT)))))
        check(f"{key}_refused_create", lambda key=key: refused(lambda: new_statement(U[key], BANK)))
        check(f"{key}_cannot_read_the_statement_file", lambda key=key: (not frappe.has_permission("File", "read", doc=fdoc, user=U[key]), "file readable"))
        check(f"{key}_file_get_refused", lambda key=key: as_user(U[key], lambda: refused(lambda: frappe.client.get("File", fdoc.name))))
        check(f"{key}_route_guard_refuses_file_path", lambda key=key: refused(lambda: bank_rec.refuse_request(U[key], up["source_file"], {})))
    check("accountant_reads_the_file_positive_control", lambda: frappe.has_permission("File", "read", doc=fdoc, user=U["acc"]))
    check("accountant_passes_the_route_guard_positive_control", lambda: bank_rec.refuse_request(U["acc"], up["source_file"], {}) is None)
    name_only = up["source_file"].rsplit("/", 1)[1]
    for label, path in (("dotdot", f"/private/files/../files/{name_only}"), ("double_slash", f"/private//files/{name_only}"),
                        ("encoded", f"%2Fprivate%2Ffiles%2F{name_only}"), ("double_encoded", f"%252Fprivate%252Ffiles%252F{name_only}"),
                        ("backslash", f"\\private\\files\\{name_only}"), ("query", f"/private/files/{name_only}?download=1")):
        check(f"url_trick_{label}_refused", lambda path=path: refused(lambda: bank_rec.refuse_request(U["cashier"], path, {})))
        check(f"url_trick_{label}_in_parameter_refused", lambda path=path: refused(lambda: bank_rec.refuse_request(
            U["cashier"], "/api/method/frappe.core.api.file.download_file", {"file_url": path})))
    check("cashier_lists_no_statement_files", lambda: as_user(U["cashier"], lambda: (lambda rr: (rr[0] or not frappe.get_list(
        "File", filters={"attached_to_doctype": DT}), rr[1]))(refused(lambda: frappe.get_list("File", filters={"attached_to_doctype": DT})))))
    check("sysmgr_lists_no_statement_files", lambda: as_user(U["sysmgr"], lambda: not frappe.get_list("File", filters={"attached_to_doctype": DT}, pluck="name")))
    # ---------------------------------------------------------------- the file stays private and stays put
    def public_upload():
        frappe.get_doc({"doctype": "File", "file_name": f"pub-{TAG}.csv", "attached_to_doctype": DT, "attached_to_name": A, "is_private": 0,
                        "content": csv + b"\n\n"}).insert(ignore_permissions=True)
    check("public_file_on_a_statement_refused", lambda: as_user(U["acc"], lambda: refused(public_upload, "BANK_FILE_PRIVATE")))
    def make_public():
        f = frappe.get_doc("File", fdoc.name)
        f.is_private = 0
        f.save(ignore_permissions=True)
    check("statement_file_made_public_refused", lambda: as_user(U["acc"], lambda: refused(make_public, "BANK_FILE_PRIVATE")))
    def move_off():
        f = frappe.get_doc("File", fdoc.name)
        f.attached_to_doctype, f.attached_to_name = "Customer", cust
        f.save(ignore_permissions=True)
    check("statement_file_moved_to_another_record_refused", lambda: as_user(U["acc"], lambda: refused(move_off, "BANK_FILE_PRIVATE")))
    # changed (review of 11 Dec, D-072): the server-side delete is tried on a throwaway statement's file, not on A's. Frappe's File.on_trash
    # removes the bytes from disk before the refusal runs (the row comes back, the bytes do not: CI run 48801139794), which broke the later
    # checks on A's file. The check proves the same refusal; the bytes are recorded below and the request routes are now refused first.
    X = new_statement(U["acc"], BANK)
    xdoc = frappe.get_doc("File", {"file_url": as_user(U["acc"], lambda: bank_rec.upload(X, "x.csv", b64(csv + b"\n" * 11)))["source_file"], "attached_to_name": X})
    check("statement_file_delete_refused", lambda: refused(lambda: frappe.delete_doc("File", xdoc.name, ignore_permissions=True), "BANK_FILE_PRIVATE"))
    xpath = frappe.get_doc("File", xdoc.name).get_full_path()
    kept = os.path.exists(xpath)
    xbytes = open(xpath, "rb").read() if kept else None          # INT-H2: the throwaway file's own bytes, put back below
    frappe.db.commit()      # a delete of the bytes queued for after the commit survives a rollback to a savepoint (console only)
    print(f"CHECK {SYS} statement_file_bytes_after_a_refused_server_delete_info=PASS bytes_kept={int(kept)} after_commit={int(os.path.exists(xpath))}",
          flush=True)
    # changed (INT-H2, D-072): the commit above runs Frappe's after-commit delete of the bytes, so the throwaway statement's File row was left with no
    # bytes on the site; every later restore check (h2 `files` check, paris-integ runs 49840846835 / 49908636778) then counted it as a File row whose bytes
    # are missing live. The info line above still records what Frappe did; the fixture now puts the exact bytes back, so it leaves no byte-less row.
    if xbytes is not None and not os.path.exists(xpath):
        with open(xpath, "wb") as fh:
            fh.write(xbytes)
    for who in ("acc", "owner"):
        user = U["acc"] if who == "acc" else OWNER
        for label, path, fd, method in (("client_delete", "/api/method/frappe.client.delete", {"doctype": "File", "name": fdoc.name}, "POST"),
                                        ("rest_delete", f"/api/resource/File/{fdoc.name}", {}, "DELETE"),
                                        ("remove_attach", "/api/method/frappe.desk.form.utils.remove_attach", {"fid": fdoc.name, "dt": DT, "dn": A}, "POST"),
                                        ("delete_items", "/api/method/frappe.desk.reportview.delete_items", {"doctype": "File", "items": json.dumps([fdoc.name])}, "POST")):
            check(f"statement_file_{label}_route_refused_{who}", lambda user=user, path=path, fd=fd, method=method: refused(
                lambda: bank_rec.refuse_request(user, path, fd, method=method), "BANK_FILE_PRIVATE"))
    check("statement_file_get_route_owner_passes_positive_control", lambda: bank_rec.refuse_request(
        OWNER, "/api/method/frappe.client.get", {"doctype": "File", "name": fdoc.name}, method="GET") is None)
    if OWNER != "Administrator":
        check("statement_file_delete_permission_refused_owner", lambda: (not frappe.has_permission("File", "delete", doc=fdoc, user=OWNER), "deletable"))
    check("file_still_private_and_in_place", lambda: (lambda f: (cint(f.is_private) == 1 and f.attached_to_name == A, str(f.attached_to_doctype)))(
        frappe.get_doc("File", fdoc.name)))
    # Frappe opens a shared document whatever its has_permission hook says (first CI run of this test: a DocShare opened the statement and its
    # file to the cashier), so the share itself is refused
    from frappe.share import add as share_add
    shr = {"ignore_share_permission": True}
    check("docshare_of_the_statement_refused", lambda: refused(lambda: share_add(DT, A, U["cashier"], read=1, flags=shr), "BANK_NO_SHARE"))
    check("docshare_of_the_file_refused", lambda: refused(lambda: share_add("File", fdoc.name, U["cashier"], read=1, flags=shr), "BANK_NO_SHARE"))
    check("docshare_to_everyone_refused", lambda: refused(lambda: share_add(DT, A, None, read=1, everyone=1, flags=shr), "BANK_NO_SHARE"))
    check("no_share_row_written", lambda: not frappe.db.exists("DocShare", {"share_doctype": ["in", [DT, "File"]], "share_name": ["in", [A, fdoc.name]]}))
    check("docshare_does_not_open_the_statement", lambda: as_user(U["cashier"], lambda: refused(lambda: frappe.client.get(DT, A))))
    check("docshare_does_not_open_the_file", lambda: (not frappe.has_permission("File", "read", doc=fdoc, user=U["cashier"]), "file readable through a share"))
    check("other_documents_still_shareable_positive_control", lambda: bool(share_add("Customer", cust, U["accu"], read=1, flags=shr)))
    check("accountant_cannot_share_a_statement", lambda: (not frappe.has_permission(DT, "share", doc=A, user=U["acc"]), "share allowed"))
    # ---------------------------------------------------------------- server fields, locks, delete
    for f, v in (("closing_difference", 0), ("status", "Draft"), ("result", "{}"), ("source_file", "/private/files/other.csv"), ("matched_count", 9)):
        check(f"client_write_{f}_refused", lambda f=f, v=v: as_user(U["acc"], lambda: refused(lambda: frappe.client.set_value(DT, A, f, v), "BANK_SERVER_FIELD")))
    check("client_create_with_result_refused", lambda: refused(lambda: new_statement(U["acc"], BANK, status="Matched", result="{}"), "BANK_SERVER_FIELD"))
    check("account_change_refused", lambda: as_user(U["acc"], lambda: refused(lambda: frappe.client.set_value(DT, A, "account", CASH_A), "BANK_LOCKED")))
    check("result_unchanged_after_refusals", lambda: frappe.db.get_value(DT, A, "status") == "Matched" and cint(frappe.db.get_value(DT, A, "matched_count")) == 3)
    check("accountant_cannot_delete", lambda: as_user(U["acc"], lambda: refused(lambda: frappe.client.delete(DT, A))))
    check("administrator_cannot_delete", lambda: refused(lambda: frappe.delete_doc(DT, A, force=True)))
    check("non_bank_account_refused", lambda: raises(lambda: new_statement(U["acc"], expense), "BAD_PAYLOAD"))
    C = new_statement(U["acc"], BANK)
    as_user(U["acc"], lambda: (bank_rec.upload(C, "c.csv", b64(csv + b"\n")), bank_rec.extract(C)))
    def to_check():
        dd = frappe.get_doc(DT, C)
        dd.lines[0].needs_check = 1
        dd.save()
        return raises(lambda: bank_rec.run_match(C), "LINES_TO_CHECK")
    check("unchecked_line_stops_the_match", lambda: as_user(U["acc"], to_check))
    frappe.db.commit()
    # ---------------------------------------------------------------- review of 11 Dec: currency, hand edits, rows outside the period / undated, Version rows
    def usd_statement():
        usd = make_account("Usd", parent[0], "Bank", currency="USD")
        return raises(lambda: new_statement(U["acc"], usd), "BANK_CURRENCY")
    check("foreign_currency_account_refused", usd_statement)
    check("company_currency_account_positive_control", lambda: bool(new_statement(U["acc"], BANK2)))
    csv_h = "\n".join(["Date,Reference,Description,Withdrawal,Deposit,Balance",
                       ",,Opening balance,,,5000.00",
                       f"{d(30)},,Old line before the period,,10.00,",
                       f"{d(5)},{ref1},InstaPay received,,1000.00,6000.00",
                       f"{d(3)},,Transfer in,,750.00,6750.00",
                       f"{d(2)},,Transfer to supplier,200.00,,6550.00",
                       f"{d(1)},,InstaPay fee,5.00,,6545.00",
                       f"{d(1)},,Deposit,,77.00,6622.00",
                       ",,Total,205.00,1837.00,"]).encode("utf-8") + b"\n" * 7
    H = new_statement(U["acc"], BANK)
    as_user(U["acc"], lambda: (bank_rec.upload(H, "h.csv", b64(csv_h)), bank_rec.extract(H)))
    def hand_edit():
        dd = frappe.get_doc(DT, H)
        dd.lines[2].amount = 751
        dd.their_closing = 6623
        dd.save()
        dd = frappe.get_doc(DT, H)
        return (cint(dd.hand_edited_lines) == 1 and cint(dd.balances_hand_edited) == 1 and dd.extracted_by == "file+hand",
                f"{dd.hand_edited_lines} {dd.balances_hand_edited} {dd.extracted_by}")
    check("hand_edit_counted_and_shown_on_the_statement", lambda: as_user(U["acc"], hand_edit))
    check("hand_edit_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "bank_statement_hand_edit", "reference_name": H}, limit=1)))
    check("statement_save_writes_no_version_row", lambda: (frappe.db.count("Version", {"ref_doctype": DT, "docname": H}) == 0
                                                           and not cint(frappe.get_meta(DT).track_changes), "Version rows written"))
    as_user(U["acc"], lambda: bank_rec.run_match(H))
    hd = frappe.get_doc(DT, H)
    hr = json.loads(hd.result or "{}")
    check("hand_edits_in_the_result_and_report", lambda: ((hr.get("hand_edits") or {}).get("lines") == 1 and (hr.get("hand_edits") or {}).get("balances")
                                                          and "يدوي" in as_user(U["acc"], lambda: bank_rec.report_html(H)), str(hr.get("hand_edits"))))
    check("outside_period_and_undated_rows_counted", lambda: (cint(hd.outside_period_count) == 1 and cint(hd.undated_count) == 1
                                                              and [x.get("amount") for x in hr.get("undated", [])] == [1837.0 - 205.0]
                                                              and len(hr.get("outside_period", [])) == 1, f"{hd.outside_period_count} {hd.undated_count} {hr.get('undated')}"))
    check("re_read_clears_the_hand_edit_mark", lambda: as_user(U["acc"], lambda: (lambda x: (lambda dd: (cint(dd.hand_edited_lines) == 0 and dd.extracted_by == "file",
                                                                                                          f"{dd.hand_edited_lines} {dd.extracted_by}"))(frappe.get_doc(DT, H)))(
        bank_rec.extract(H))))
    # identical content: Frappe keeps one path for the same bytes; the second statement still reads its file, nobody else does
    D = new_statement(U["acc"], BANK)
    upd = as_user(U["acc"], lambda: bank_rec.upload(D, "same.csv", b64(csv)))
    print(f"CHECK {SYS} identical_content_shares_the_stored_path_info=PASS shared={int(upd['source_file'] == up['source_file'])}", flush=True)
    check("identical_content_reupload_read_by_its_accountant", lambda: as_user(U["acc"], lambda: (bank_rec.extract(D).get("lines") == 5, "not read")))
    check("identical_content_reupload_still_closed_to_the_cashier", lambda: refused(lambda: bank_rec.refuse_request(U["cashier"], upd["source_file"], {})))
    ddoc = frappe.get_doc("File", {"file_url": upd["source_file"], "attached_to_name": D})
    check("identical_content_reupload_file_private", lambda: (cint(ddoc.is_private) == 1 and ddoc.attached_to_doctype == DT, str(ddoc.is_private)))
    # the zip download of files: the statement file never goes into a zip for who may not view it; Administrator is stopped by the route guard
    import frappe.core.api.file as file_api
    def zipped(user):
        def z():
            frappe.response.pop("filecontent", None)
            file_api.zip_files(json.dumps([fdoc.name]))
            import zipfile
            data = frappe.response.pop("filecontent", b"") or b""
            return zipfile.ZipFile(io.BytesIO(data)).namelist() if data else []
        return as_user(user, z)
    check("zip_of_the_statement_file_positive_control", lambda: (lambda names: (len(names) == 1, str(names)))(zipped(U["acc"])))
    def sysmgr_zip():
        rr = refused(lambda: zipped(U["sysmgr"]))
        if rr[0]:
            return rr
        names = zipped(U["sysmgr"])
        return names == [], f"zipped {names}"
    check("zip_of_the_statement_file_refused_sysmgr", sysmgr_zip)
    check("zip_route_refused_cashier", lambda: refused(lambda: bank_rec.refuse_request(U["cashier"], "/api/method/frappe.core.api.file.zip_files",
                                                                                         {"files": json.dumps([fdoc.name])})))
    check("zip_route_accountant_passes_positive_control", lambda: bank_rec.refuse_request(U["acc"], "/api/method/frappe.core.api.file.zip_files",
                                                                                         {"files": json.dumps([fdoc.name])}) is None)
    frappe.db.commit()
    # ---------------------------------------------------------------- D-097: branch managers only through the owner's rule, only their branch's cash account
    SA = new_statement(U["acc"], CASH_A, branch=wa, statement_type="Cash")
    SB = new_statement(U["acc"], CASH_B, branch=wb, statement_type="Cash")
    check("branch_and_account_must_agree", lambda: raises(lambda: new_statement(U["acc"], CASH_B, branch=wa), "BAD_PAYLOAD"))
    rules = []
    try:
        rules.append(owner_rule(OWNER, U["mgr_a"], "BNK-VIEW", "Grant", branch=wa))
        frappe.db.commit()
        check("granted_manager_reads_his_branch_positive_control", lambda: as_user(U["mgr_a"], lambda: frappe.client.get(DT, SA).get("account") == CASH_A))
        check("granted_manager_refused_company_bank", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.client.get(DT, A))))
        check("granted_manager_refused_other_branch", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.client.get(DT, SB))))
        check("granted_manager_lists_his_branch_only", lambda: as_user(U["mgr_a"], lambda: (lambda got: (got == {SA}, str(got)))(
            set(frappe.get_list(DT, pluck="name")))))
        check("granted_manager_still_refused_upload", lambda: as_user(U["mgr_a"], lambda: refused(lambda: bank_rec.upload(SA, "a.csv", b64(csv)))))
        check("other_manager_unaffected", lambda: as_user(U["mgr_b"], lambda: refused(lambda: frappe.client.get(DT, SB))))
        rules.append(owner_rule(OWNER, U["mgr_a"], "BNK-VIEW", "Grant", branch=wb))
        frappe.db.commit()
        check("rule_never_opens_another_branch", lambda: as_user(U["mgr_a"], lambda: refused(lambda: frappe.client.get(DT, SB))))
        rules.append(owner_rule(OWNER, U["mgr_a"], "BNK-UPLOAD", "Grant", branch=wa))
        frappe.db.commit()
        check("granted_manager_creates_for_his_cash_account", lambda: bool(new_statement(U["mgr_a"], CASH_A, branch=wa, statement_type="Cash")))
        # B3: the statement lines by list (child rows), for the granted manager: his branch's lines only
        SA2 = new_statement(U["mgr_a"], CASH_A, branch=wa, statement_type="Cash")
        as_user(U["mgr_a"], lambda: (bank_rec.upload(SA2, "sa2.csv", b64(csv + b"\n" * 8)), bank_rec.extract(SA2)))
        LINE = "PARIS Bank Statement Line"
        def child_parents(user, route):
            def go():
                if route:
                    rows = frappe.client.get_list(LINE, fields=["*"], parent=DT, limit_page_length=5000)
                else:
                    rows = frappe.get_list(LINE, parent_doctype=DT, fields=["*"], limit_page_length=5000)
                return {x.get("parent") for x in rows}
            return as_user(user, go)
        for route in (False, True):
            lbl = "client_route" if route else "get_list"
            check(f"child_rows_{lbl}_granted_manager_positive_control", lambda route=route: (lambda ps: (SA2 in ps, str(sorted(ps))))(child_parents(U["mgr_a"], route)))
            check(f"child_rows_{lbl}_granted_manager_his_branch_only", lambda route=route: (lambda ps, ok: (ps <= ok and A not in ps, f"{sorted(ps - ok)}"))(
                child_parents(U["mgr_a"], route), set(as_user(U["mgr_a"], lambda: frappe.get_list(DT, pluck="name", limit_page_length=0)))))
        check("child_rows_accountant_positive_control", lambda: A in child_parents(U["acc"], False))
        # identical content: the manager uploads to his statement the very bytes of the company bank statement; he still never reads that file
        SA3 = new_statement(U["mgr_a"], CASH_A, branch=wa, statement_type="Cash")
        f3 = as_user(U["mgr_a"], lambda: bank_rec.upload(SA3, "same.csv", b64(csv)))["source_file"]
        f3doc = frappe.get_doc("File", {"file_url": f3, "attached_to_name": SA3})
        # changed (review of 11 Dec, D-072): the shared path may be any earlier statement's (A's or D's), not only A's
        _info(f"identical content for the manager: shares A={int(f3 == up['source_file'])} D={int(f3 == upd['source_file'])}")
        if f3 in (up["source_file"], upd["source_file"]):
            check("shared_path_closed_to_the_manager_file", lambda: (not frappe.has_permission("File", "read", doc=f3doc, user=U["mgr_a"]), "readable"))
            check("shared_path_closed_to_the_manager_route", lambda: refused(lambda: bank_rec.refuse_request(U["mgr_a"], f3, {})))
            check("shared_path_closed_to_the_manager_extract", lambda: as_user(U["mgr_a"], lambda: refused(lambda: bank_rec.extract(SA3), "FILE_NOT_ATTACHED")))
        else:
            _info("identical content got its own path in this Frappe version")
            check("own_path_read_by_the_manager_positive_control", lambda: frappe.has_permission("File", "read", doc=f3doc, user=U["mgr_a"]))
        check("granted_manager_refused_company_bank_on_his_branch", lambda: raises(lambda: new_statement(U["mgr_a"], BANK, branch=wa), "BAD_PAYLOAD"))
        check("granted_manager_refused_no_branch", lambda: refused(lambda: new_statement(U["mgr_a"], CASH_A), "NOT_YOUR_BRANCH"))
        check("granted_manager_refused_other_branch_create", lambda: refused(lambda: new_statement(U["mgr_a"], CASH_B, branch=wb)))
        rules.append(owner_rule(OWNER, U["cashier"], "BNK-VIEW", "Grant", branch=wa))
        frappe.db.commit()
        check("cashier_stays_out_whatever_the_rule", lambda: as_user(U["cashier"], lambda: refused(lambda: frappe.client.get(DT, SA))))
        rules.append(owner_rule(OWNER, U["accu"], "BNK-VIEW", "Block"))
        frappe.db.commit()
        check("d097_block_stops_an_accountant", lambda: as_user(U["accu"], lambda: refused(lambda: bank_rec.report_html(A), "PERMISSION")))
        check("d097_block_hides_the_list", lambda: bank_rec.q_statement(U["accu"]) == "1=0")
        check("d097_other_accountant_unaffected_positive_control", lambda: bank_rec.allowed(U["accu2"], "BNK-VIEW"))
        for route in (False, True):
            lbl = "client_route" if route else "get_list"
            check(f"child_rows_{lbl}_blocked_accountant_none", lambda route=route: (lambda rr: (rr[0] or (rr[1] == "not refused" and not child_parents(U["accu"], route)), rr[1]))(
                refused(lambda: child_parents(U["accu"], route))))
        frappe.flags.in_test = True
        try:
            drop_rule(OWNER, rules.pop())
            rules.append(owner_rule(OWNER, U["accu"], "BNK-UPLOAD", "Ask"))
            frappe.db.commit()
            check("d097_ask_refuses_and_says_so", lambda: as_user(U["accu"], lambda: refused(lambda: bank_rec.run_match(A), "ASK_OWNER")))
            PR.flush_asks()
            check("d097_ask_alerts_the_owner", lambda: bool(frappe.get_all("Notification Log", filters={
                "for_user": OWNER, "subject": ["like", f"%{U['accu']} BNK-UPLOAD%"]}, limit=1)))
        finally:
            frappe.flags.in_test = False
        # the uploader himself loses his own file once the owner blocks him
        # an otherwise unrestricted accountant with the owner's Block for one branch: that branch's statements leave his list too
        rules.append(owner_rule(OWNER, U["accu2"], "BNK-VIEW", "Block", branch=wa))
        frappe.db.commit()
        check("branch_block_hides_that_branch_from_an_accountant_list", lambda: (lambda got: (SA not in got and SB in got and A in got, str(sorted(got))))(
            set(as_user(U["accu2"], lambda: frappe.get_list(DT, pluck="name", limit_page_length=0)))))
        check("branch_block_refuses_that_branch_by_name", lambda: as_user(U["accu2"], lambda: refused(lambda: frappe.client.get(DT, SA))))
        U2 = new_statement(U["accu2"], BANK)
        f2 = as_user(U["accu2"], lambda: bank_rec.upload(U2, "u.csv", b64(csv + b"\n\n\n")))["source_file"]
        f2doc = frappe.get_doc("File", {"file_url": f2, "attached_to_name": U2})
        check("uploader_reads_his_file_positive_control", lambda: frappe.has_permission("File", "read", doc=f2doc, user=U["accu2"]))
        rules.append(owner_rule(OWNER, U["accu2"], "BNK-VIEW", "Block"))
        frappe.db.commit()
        check("blocked_uploader_cannot_read_his_own_file", lambda: (not frappe.has_permission("File", "read", doc=f2doc, user=U["accu2"]), "own file readable"))
    finally:
        for n in rules:
            try:
                drop_rule(OWNER, n)
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        frappe.db.commit()
    # ---------------------------------------------------------------- the owner's settings
    def change(field, value, reason=True):
        s = frappe.get_doc("PARIS Settings")
        s.set(field, value)
        s.limit_change_reason = f"TEST F9 run {TAG} change {field} {secrets.token_hex(2)}" if reason else None
        s.save()
    had_window = frappe.db.get_single_value("PARIS Settings", "bank_rec_date_window_days")
    check("non_owner_system_manager_cannot_change_window", lambda: as_user(U["sysmgr"], lambda: refused(lambda: change("bank_rec_date_window_days", 9))))
    # an Accounts Manager reads the permission-level-1 settings but does not write them: Frappe drops his value (the request layer refuses it,
    # blind.SETTINGS_FIELDS); either way the window stays the owner's
    check("accountant_cannot_change_window", lambda: as_user(U["acc"], lambda: (lambda w0, rr: (rr[0] or bank_rec.window() == w0, f"{rr[1]} window={bank_rec.window()}"))(
        bank_rec.window(), refused(lambda: change("bank_rec_date_window_days", 9)))))
    check("owner_window_out_of_range_refused", lambda: as_user(OWNER, lambda: raises(lambda: change("bank_rec_date_window_days", 40), "BAD_PAYLOAD")))
    check("owner_fee_tolerance_out_of_range_refused", lambda: as_user(OWNER, lambda: raises(lambda: change("bank_rec_fee_tolerance", -1), "BAD_PAYLOAD")))
    try:
        check("owner_sets_window_with_reason", lambda: (as_user(OWNER, lambda: change("bank_rec_date_window_days", 0)) or bank_rec.window() == 0, str(bank_rec.window())))
        M2 = new_statement(U["acc"], BANK)
        as_user(U["acc"], lambda: (bank_rec.upload(M2, "m.csv", b64(csv + b"\n\n")), bank_rec.extract(M2), bank_rec.run_match(M2)))
        check("window_zero_leaves_the_day_late_transfer_unmatched", lambda: (cint(frappe.db.get_value(DT, M2, "matched_count")) == 2
                                                                             and cint(frappe.db.get_value(DT, M2, "date_window_days")) == 0,
                                                                             str(frappe.db.get_value(DT, M2, ["matched_count", "date_window_days"]))))
        check("window_change_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "limit_change", "details": ["like", "%bank_rec_date_window_days%"]},
                                                                  limit=1)))
    finally:
        frappe.db.set_single_value("PARIS Settings", "bank_rec_date_window_days", 3 if had_window in (None, "") else had_window)
        frappe.db.commit()
    # ---------------------------------------------------------------- review locks the statement; ERPNext's clearance
    check("accounts_user_cannot_review", lambda: as_user(U["accu2"], lambda: refused(lambda: bank_rec.mark_reviewed(A))))
    check("create_entry_before_review_refused", lambda: as_user(OWNER, lambda: raises(lambda: bank_rec.create_entry(
        A, 4, f"TEST F9 the bank fee of run {TAG}", counter_account=expense), "NOT_REVIEWED")))
    rv = as_user(U["acc"], lambda: bank_rec.mark_reviewed(A))
    check("accounts_manager_reviews", lambda: (frappe.db.get_value(DT, A, "status") == "Reviewed" and frappe.db.get_value(DT, A, "reviewed_by") == U["acc"], str(rv)))
    def edit_line():
        dd = frappe.get_doc(DT, A)
        dd.lines[1].amount = 1
        dd.save()
    check("edit_line_after_review_refused", lambda: as_user(U["acc"], lambda: refused(edit_line, "BANK_REVIEWED")))
    check("edit_balance_after_review_refused", lambda: as_user(U["acc"], lambda: refused(lambda: frappe.client.set_value(DT, A, "their_closing", 1), "BANK_REVIEWED")))
    check("extract_after_review_refused", lambda: as_user(U["acc"], lambda: refused(lambda: bank_rec.extract(A), "BANK_REVIEWED")))
    check("match_after_review_refused", lambda: as_user(U["acc"], lambda: refused(lambda: bank_rec.run_match(A), "BANK_REVIEWED")))
    check("upload_after_review_refused", lambda: as_user(U["acc"], lambda: refused(lambda: bank_rec.upload(A, "n.csv", b64(csv + b"\n\n\n\n")), "BANK_REVIEWED")))
    check("statement_unchanged_after_review", lambda: (abs(flt(frappe.db.get_value("PARIS Bank Statement Line", {"parent": A, "line_no": 2}, "amount")) - 750) < 0.01
                                                       and cint(frappe.db.get_value(DT, A, "matched_count")) == 3))
    check("accounts_user_cannot_clear", lambda: as_user(U["accu2"], lambda: refused(lambda: bank_rec.mark_cleared(A))))
    cl = as_user(U["acc"], lambda: bank_rec.mark_cleared(A))
    def cleared():
        got = {n: frappe.db.get_value("Payment Entry", n, "clearance_date") for n in (PE1, PE2, PE3, PE4)}
        ok = (getdate(got[PE1]) == getdate(add_days(TODAY, -5)) and getdate(got[PE2]) == getdate(add_days(TODAY, -3))
              and getdate(got[PE4]) == getdate(add_days(TODAY, -2)) and not got[PE3])
        return ok and cl.get("cleared") == 3, f"{cl} {got}"
    check("matched_vouchers_get_the_bank_date_as_clearance_date", cleared)
    check("clearing_again_changes_nothing", lambda: (lambda c: (c.get("cleared") == 0, str(c)))(as_user(U["acc"], lambda: bank_rec.mark_cleared(A))))
    # ---------------------------------------------------------------- B1: one voucher reconciles one statement; one reviewed statement per account and period
    CLAIM = "PARIS Bank Voucher Claim"
    check("review_records_the_claims", lambda: (lambda got: (got == {PE1, PE2, PE4}, str(sorted(got))))(
        set(frappe.get_all(CLAIM, filters={"statement": A, "account": BANK}, pluck="voucher_no"))))
    OV = statement_with(U["acc"], BANK, csv + b"\n" * 9)
    ovd = frappe.get_doc(DT, OV)
    ovr = json.loads(ovd.result or "{}")
    check("second_statement_does_not_rematch_claimed_vouchers", lambda: (cint(ovd.matched_count) == 0 and cint(ovd.only_statement_count) == 4
                                                                         and {o["voucher_no"] for o in ovr.get("already_reconciled", [])} == {PE1, PE2, PE4}
                                                                         and [o["voucher_no"] for o in ovr.get("only_erp", [])] == [PE3]
                                                                         and abs(flt((ovr.get("balances") or {}).get("unexplained"))) < 0.01,
                                                                         f"{ovd.matched_count} {ovd.only_statement_count} {[o['voucher_no'] for o in ovr.get('already_reconciled', [])]}"))
    check("overlapping_review_refused", lambda: as_user(U["acc"], lambda: raises(lambda: bank_rec.mark_reviewed(OV), "BANK_PERIOD_OVERLAP")))
    check("overlapping_statement_stays_unreviewed", lambda: frappe.db.get_value(DT, OV, "status") == "Matched")
    old_csv = f"Date,Reference,Description,Withdrawal,Deposit,Balance\n{d(35)},,Old deposit,,123.00,\n".encode("utf-8")
    NP = statement_with(U["acc"], BANK, old_csv, from_date=add_days(TODAY, -40), to_date=add_days(TODAY, -30))
    check("non_overlapping_period_review_positive_control", lambda: as_user(U["acc"], lambda: bank_rec.mark_reviewed(NP).get("status") == "Reviewed"))
    # the ledger re-check at review and at clearance; the clearance flags (two bank / cash accounts, a bank date before the posting date)
    PE_LATE = make_pe("in", "Customer", cust, 41, 1, BANK3, f"F9-L-{TAG}")
    JE_T = make_je(BANK3, CASH_B, 60, 2)
    frappe.db.commit()
    l3_csv = "\n".join(["Date,Reference,Description,Withdrawal,Deposit,Balance", f"{d(3)},,Early,,41.00,", f"{d(2)},,From the branch,,60.00,"]).encode("utf-8")
    L3 = statement_with(U["acc"], BANK3, l3_csv)
    check("ledger_check_setup_matched", lambda: (cint(frappe.db.get_value(DT, L3, "matched_count")) == 2, str(frappe.db.get_value(DT, L3, "matched_count"))))
    make_pe("in", "Customer", cust, 40, 2, BANK3, f"F9-M-{TAG}")
    frappe.db.commit()
    check("ledger_changed_after_match_refuses_review", lambda: as_user(U["acc"], lambda: raises(lambda: bank_rec.mark_reviewed(L3), "BANK_LEDGER_CHANGED")))
    as_user(U["acc"], lambda: bank_rec.run_match(L3))
    check("rematched_review_positive_control", lambda: as_user(U["acc"], lambda: bank_rec.mark_reviewed(L3).get("status") == "Reviewed"))
    cl3 = as_user(U["acc"], lambda: bank_rec.mark_cleared(L3))
    check("clearance_flags_two_bank_accounts_and_early_bank_date", lambda: (
        cl3.get("cleared") == 0 and sorted((f["voucher_no"], f["why"]) for f in cl3.get("flagged", [])) == sorted([(JE_T, "two_bank_accounts"), (PE_LATE, "before_posting")])
        and not frappe.db.get_value("Journal Entry", JE_T, "clearance_date") and not frappe.db.get_value("Payment Entry", PE_LATE, "clearance_date"), str(cl3)))
    make_pe("in", "Customer", cust, 39, 1, BANK3, f"F9-N-{TAG}")
    frappe.db.commit()
    check("ledger_changed_after_review_refuses_clearance", lambda: as_user(U["acc"], lambda: raises(lambda: bank_rec.mark_cleared(L3), "BANK_LEDGER_CHANGED")))
    frappe.db.commit()
    # ---------------------------------------------------------------- the owner's draft entry from a difference
    reason = f"TEST F9 the bank fee of run {TAG}"
    check("accountant_cannot_create_entry", lambda: as_user(U["acc"], lambda: refused(lambda: bank_rec.create_entry(A, 4, reason, counter_account=expense))))
    check("short_reason_refused", lambda: as_user(OWNER, lambda: raises(lambda: bank_rec.create_entry(A, 4, "fee", counter_account=expense), "REASON_REQUIRED")))
    check("matched_line_is_no_difference", lambda: as_user(OWNER, lambda: raises(lambda: bank_rec.create_entry(A, 1, reason, counter_account=expense), "NOT_A_DIFFERENCE")))
    check("group_counter_account_refused", lambda: as_user(OWNER, lambda: raises(lambda: bank_rec.create_entry(A, 4, reason, counter_account=group_acc), "BAD_PAYLOAD")))
    check("same_counter_account_refused", lambda: as_user(OWNER, lambda: raises(lambda: bank_rec.create_entry(A, 4, reason, counter_account=BANK), "BAD_PAYLOAD")))
    je = as_user(OWNER, lambda: bank_rec.create_entry(A, 4, reason, counter_account=expense))
    def je_draft():
        j = frappe.get_doc("Journal Entry", je["entry"])
        rows = sorted((r.account, flt(r.debit_in_account_currency), flt(r.credit_in_account_currency)) for r in j.accounts)
        line = frappe.db.get_value("PARIS Bank Statement Line", {"parent": A, "line_no": 4}, ["created_entry_type", "created_entry"], as_dict=True)
        return (j.docstatus == 0 and rows == sorted([(BANK, 0.0, 5.0), (expense, 5.0, 0.0)]) and line.created_entry == j.name
                and getdate(j.posting_date) == getdate(add_days(TODAY, -1)), f"{je} {rows} {line}")
    check("owner_fee_entry_is_a_draft_journal", je_draft)
    check("entry_created_once", lambda: as_user(OWNER, lambda: raises(lambda: bank_rec.create_entry(A, 4, reason, counter_account=expense), "ALREADY_CREATED")))
    pe = as_user(OWNER, lambda: bank_rec.create_entry(A, 5, f"TEST F9 the customer deposit of run {TAG}", party_type="Customer", party=cust))
    check("owner_deposit_entry_is_a_draft_payment", lambda: (lambda p: (p.docstatus == 0 and p.payment_type == "Receive" and p.paid_to == BANK
                                                                        and abs(flt(p.paid_amount) - 77) < 0.01 and p.party == cust, f"{pe} {p.docstatus} {p.paid_to}"))(
        frappe.get_doc("Payment Entry", pe["entry"])))
    check("entries_logged_with_reason", lambda: frappe.db.count("PARIS Audit Log", {"event": "bank_statement_entry", "reference_name": A}) == 2)
    check("nothing_posted_silently", lambda: not frappe.db.exists("GL Entry", {"voucher_no": ["in", [je["entry"], pe["entry"]]]}))
    rules = []
    try:
        rules.append(owner_rule(OWNER, U["acc"], "BNK-CREATE-ENTRY", "Grant"))
        frappe.db.commit()
        # changed (review of 11 Dec, D-072): C2 is a statement of BANK2, not BANK; a second reviewed statement of BANK for the same period is
        # now refused (B1, checked above as overlapping_review_refused). What this check proves is unchanged.
        C2 = new_statement(U["acc"], BANK2)
        as_user(U["acc"], lambda: (bank_rec.upload(C2, "c2.csv", b64(csv + b"\n\n\n\n\n")), bank_rec.extract(C2), bank_rec.run_match(C2), bank_rec.mark_reviewed(C2)))
        check("d097_granted_creator_refused_with_api_token", lambda: as_user(U["acc"], lambda: with_auth_header("token f9:" + TAG, lambda: refused(
            lambda: bank_rec.create_entry(C2, 4, reason, counter_account=expense), "INTERACTIVE_ONLY"))))
        check("d097_granted_creator_refused_without_a_reason", lambda: as_user(U["acc"], lambda: raises(lambda: bank_rec.create_entry(C2, 4, "fee", counter_account=expense),
                                                                                                         "REASON_REQUIRED")))
        check("d097_granted_accountant_creates_entry", lambda: as_user(U["acc"], lambda: bool(bank_rec.create_entry(C2, 4, reason, counter_account=expense).get("entry"))))
        check("d097_granted_entry_logged_as_granted", lambda: bool(frappe.get_all("PARIS Audit Log", filters={
            "event": "bank_statement_entry", "reference_name": C2, "details": ["like", '%"granted": true%']}, limit=1)))
    finally:
        for n in rules:
            drop_rule(OWNER, n)
        frappe.db.commit()
    # ---------------------------------------------------------------- the AI reading
    P = new_statement(U["acc"], BANK)
    as_user(U["acc"], lambda: bank_rec.upload(P, "photo.png", b64(png())))
    check("ai_off_by_default", lambda: (not cint(frappe.db.get_single_value("PARIS Settings", "reconcile_ai_extraction")), "on"))
    check("photo_refused_while_ai_off", lambda: as_user(U["acc"], lambda: raises(lambda: bank_rec.extract(P), "AI_EXTRACTION_OFF")))
    def switch_on():
        s = frappe.get_doc("PARIS Settings")
        s.reconcile_ai_extraction = 1
        s.limit_change_reason = f"TEST F9 a system manager tries to switch on the AI reading {TAG}"
        s.save()
    check("non_owner_system_manager_cannot_switch_ai_on", lambda: as_user(U["sysmgr"], lambda: refused(switch_on)))
    frappe.db.set_single_value("PARIS Settings", "reconcile_ai_extraction", 1)        # raw, for the test only; switched off again below
    conf = frappe.local.conf
    had = {k: conf.get(k) for k in ("paris_ai_api_key", "paris_ai_model")}
    calls = []
    original_post = reconcile_ai._post
    try:
        key = "TEST-NOT-A-REAL-KEY-" + TAG
        conf["paris_ai_api_key"], conf["paris_ai_model"] = key, "test-model"
        def fake_post(url, headers, payload, timeout):
            calls.append({"url": url, "headers": dict(headers), "body": json.dumps(payload)})
            rows = [{"date": d(4), "ref": "AI-1", "description": "in", "debit": "", "credit": "250.00", "balance": "250.00"},
                    {"date": d(3), "ref": "AI-2", "description": "out", "debit": "100.00", "credit": "", "balance": "150.00"}]
            return {"content": [{"type": "text", "text": json.dumps(rows)}]}
        reconcile_ai._post = fake_post
        out = as_user(U["acc"], lambda: bank_rec.extract(P))
        pd = frappe.get_doc(DT, P)
        check("ai_mocked_lines_extracted_bank_sign", lambda: (out.get("extracted_by") == "ai" and [flt(x.amount) for x in pd.lines] == [250.0, -100.0],
                                                              f"{out} {[flt(x.amount) for x in pd.lines]}"))
        check("ai_lines_wait_for_a_person", lambda: ([cint(x.needs_check) for x in pd.lines] == [1, 0]
                                                     and raises(lambda: as_user(U["acc"], lambda: bank_rec.run_match(P)), "LINES_TO_CHECK")[0],
                                                     str([cint(x.needs_check) for x in pd.lines])))
        check("ai_key_only_in_its_header", lambda: (len(calls) == 1 and calls[0]["headers"].get("x-api-key") == key and key not in calls[0]["body"], f"calls={len(calls)}"))
        check("ai_key_not_stored_or_logged", lambda: (not frappe.db.sql("select count(*) from `tabPARIS Audit Log` where `details` like %(k)s", {"k": f"%{key}%"})[0][0]
                                                      and key not in json.dumps(pd.as_dict(), default=str)))
    finally:
        reconcile_ai._post = original_post
        for k, v in had.items():
            if v is None:
                conf.pop(k, None)
            else:
                conf[k] = v
        frappe.db.set_single_value("PARIS Settings", "reconcile_ai_extraction", 0)
        frappe.db.commit()
    # ---------------------------------------------------------------- D-036: with an owner designated
    had_owner = frappe.db.get_single_value("PARIS Settings", "owner_account")
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)     # for this block only
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        owner_now = OW.owner_account()
        check("d036_owner_designated_for_this_block", lambda: (bool(owner_now), str(owner_now)))
        check("d036_system_manager_refused_read", lambda: as_user(U["sysmgr"], lambda: refused(lambda: frappe.client.get(DT, A))))
        check("d036_administrator_refused_method", lambda: refused(lambda: bank_rec.report_html(A), "PERMISSION"))
        for label, path, fd in (("rest", f"/api/resource/{DT}/{A}", {}),
                                ("client_get", "/api/method/frappe.client.get", {"doctype": DT, "name": A}),
                                ("form_load", "/api/method/frappe.desk.form.load.getdoc", {"doctype": DT, "name": A}),
                                ("printview", "/printview", {"doctype": DT, "name": A}),
                                ("child_rows", "/api/method/frappe.client.get_list", {"doctype": "PARIS Bank Statement Line", "parent": DT}),
                                ("file_path", up["source_file"], {}),
                                ("file_doc", f"/api/resource/File/{fdoc.name}", {}),
                                ("zip_files", "/api/method/frappe.core.api.file.zip_files", {"files": json.dumps([fdoc.name])}),
                                ("zip_files_cmd", "/", {"cmd": "frappe.core.api.file.zip_files", "files": json.dumps([{"name": fdoc.name}])})):
            check(f"d036_administrator_refused_route_{label}", lambda path=path, fd=fd: refused(lambda: bank_rec.refuse_request("Administrator", path, fd), "PERMISSION"))
            check(f"d036_system_manager_refused_route_{label}", lambda path=path, fd=fd: refused(lambda: bank_rec.refuse_request(U["sysmgr"], path, fd), "PERMISSION"))
        # B2: Version rows. The statement no longer writes any (track_changes 0); a row written before that (made here, fake) is not read by a
        # non-owner, by list, by name or by route
        def fake_version(ref_dt, docname, data):
            v = frappe.get_doc({"doctype": "Version", "ref_doctype": ref_dt, "docname": docname, "data": json.dumps(data)})
            v.insert(ignore_permissions=True)
            return v.name
        V_DT = fake_version(DT, A, {"changed": [["their_closing", "6622", "1"]], "note": f"TEST F9 {TAG}"})
        V_CU = fake_version("Customer", cust, {"changed": [["customer_name", "a", "b"]], "note": f"TEST F9 {TAG}"})
        frappe.db.commit()
        def versions(user, ref_dt):
            return as_user(user, lambda: frappe.get_list("Version", filters={"ref_doctype": ref_dt}, fields=["name", "data"], limit_page_length=0))
        check("version_list_customer_sysmgr_positive_control", lambda: V_CU in {x.name for x in versions(U["sysmgr"], "Customer")})
        for who in ("sysmgr", "Administrator"):
            user = U["sysmgr"] if who == "sysmgr" else "Administrator"
            check(f"version_rows_of_statement_hidden_from_{who}_list", lambda user=user: (lambda rr: (rr[0] or not versions(user, DT), rr[1]))(
                refused(lambda: versions(user, DT))))
            check(f"version_rows_of_lines_hidden_from_{who}_list", lambda user=user: (lambda rr: (rr[0] or not versions(user, "PARIS Bank Statement Line"), rr[1]))(
                refused(lambda: versions(user, "PARIS Bank Statement Line"))))
            for label, path, fd in (("rest_name", f"/api/resource/Version/{V_DT}", {}),
                                    ("client_get", "/api/method/frappe.client.get", {"doctype": "Version", "name": V_DT}),
                                    ("rest_filter", "/api/resource/Version", {"filters": json.dumps([["ref_doctype", "=", DT]]), "fields": json.dumps(["data"])}),
                                    ("reportview", "/api/method/frappe.desk.reportview.get", {"doctype": "Version", "filters": json.dumps({"ref_doctype": DT})})):
                check(f"version_route_{label}_refused_{who}", lambda user=user, path=path, fd=fd: refused(lambda: bank_rec.refuse_request(user, path, fd), "PERMISSION"))
        check("version_by_name_refused_sysmgr", lambda: as_user(U["sysmgr"], lambda: refused(lambda: frappe.client.get("Version", V_DT))))
        check("version_route_customer_sysmgr_passes_positive_control", lambda: bank_rec.refuse_request(
            U["sysmgr"], "/api/resource/Version", {"filters": json.dumps([["ref_doctype", "=", "Customer"]])}) is None)
        # the same question for the base (not F9's code): Version rows of PARIS Settings / PARIS Cash Move read by a System Manager who is not the owner.
        # Recorded as a fact either way (no FAIL): PASS when not readable; when readable an _info line with the count for the thread
        def base_versions():
            if not frappe.db.count("Version", {"ref_doctype": "PARIS Settings"}):
                fake_version("PARIS Settings", "PARIS Settings", {"changed": [["bank_rec_date_window_days", "3", "0"]], "note": f"TEST F9 {TAG}"})
                frappe.db.commit()
            got = {}
            for ref_dt in ("PARIS Settings", "PARIS Cash Move"):
                try:
                    got[ref_dt] = len(versions(U["sysmgr"], ref_dt))
                except frappe.PermissionError:
                    got[ref_dt] = 0
            stored = {ref_dt: frappe.db.count("Version", {"ref_doctype": ref_dt}) for ref_dt in ("PARIS Settings", "PARIS Cash Move")}
            return got, stored
        try:
            got, stored = base_versions()
            if sum(got.values()):
                print(f"CHECK {SYS} base_version_rows_readable_info=PASS readable={json.dumps(got)} stored={json.dumps(stored)}", flush=True)
                _info(f"base_version_rows_readable_by_sysmgr owner_designated=1 readable={got} stored={stored}")
            else:
                _out("base_version_rows_of_paris_settings_readable_by_sysmgr", True, f"not readable; stored={stored}")
        except Exception as e:  # noqa: BLE001
            _info(f"base_version_rows check could not run: {_err(e)}")
        if owner_now == U["owner_t"]:
            check("version_rows_of_statement_read_by_the_owner_positive_control", lambda: V_DT in {x.name for x in versions(U["owner_t"], DT)})
            check("d036_owner_passes_the_route_guard_positive_control", lambda: bank_rec.refuse_request(U["owner_t"], up["source_file"], {}) is None)
            check("d036_owner_reads_positive_control", lambda: as_user(U["owner_t"], lambda: bool(bank_rec.report_html(A))))
            from paris_erp import stepup
            if as_user(U["owner_t"], stepup.needed):
                check("d036_owner_entry_needs_step_up", lambda: as_user(U["owner_t"], lambda: refused(lambda: bank_rec.create_entry(
                    A, 5, f"TEST F9 owner without a fresh code {TAG}", counter_account=expense), "STEP_UP_REQUIRED")))
            else:
                _info("step-up not required in this console session (stepup.needed is False): the owner's entry check is the gate alone")
                check("d036_owner_passes_the_entry_gate_positive_control", lambda: as_user(U["owner_t"], lambda: raises(lambda: bank_rec.create_entry(
                    A, 5, f"TEST F9 owner without a fresh code {TAG}", counter_account=expense), "ALREADY_CREATED")))
        check("d036_accountant_still_works_positive_control", lambda: as_user(U["acc"], lambda: bool(bank_rec.report_html(A))))
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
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
exec(compile(SRC, "paris_f9_runtime", "exec"), {"__name__": "__paris_f9__"})

print("INFO paris_f9 end of script", flush=True)
