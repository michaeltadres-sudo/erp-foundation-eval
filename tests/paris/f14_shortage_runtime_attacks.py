"""D-100 (owner decision 12 Dec 2026) supplier shortage claims on a real site, the F14 part: run by paris-features.yml as one module in
`bench --site frontend console` (fake data only, TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error
prints a FAIL line, never a traceback).
The owner's mandatory cases: T1 invoice 100 / receipt 90 / claim 10 settled by a linked debit note (balance reduced once, stock 90);
T2 the 10 arrive after the deduction (refused until the deduction is reversed, then they close the claim); T2b the 10 arrive while the claim
is open (closed "Goods received", no deduction); T3 part of the value deducted; T4 the supplier rejects; T5 the deduction cancelled;
T6 the same claim settled again (second debit note, journal, the same document twice); T7 stock stays 90 on every financial path. Plus the
F14 pack (a settled claim is inside B and never deducted again), scope and permission attacks (D-097, D-036), shares, deletes, versions.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import secrets

import frappe
import frappe.client  # noqa: F401
import frappe.share
from frappe.utils import add_days, flt, getdate, nowdate

SYS = "paris_f14_shortage"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
CLAIM = "PARIS Shortage Claim"
CHILD = "PARIS Shortage Claim Settlement"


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


def _mark():
    sp = "f14s_" + secrets.token_hex(4)
    frappe.db.savepoint(sp)
    return sp


def _undo(sp):
    """Back to the savepoint: what a refused step left in the transaction (a draft, a half-made document) goes, the rest stays."""
    try:
        frappe.db.rollback(save_point=sp)
    except Exception:  # noqa: BLE001
        pass


def check(name, fn):
    sp = _mark()
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        _undo(sp)
        _out(name, False, _err(e))
        return False


def refused(fn, code=None):
    sp = _mark()
    try:
        fn()
    except frappe.PermissionError as e:
        _undo(sp)
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        _undo(sp)
        return False, "not a PermissionError: " + _err(e)
    _undo(sp)
    return False, "not refused"


def raises(fn, code=None):
    sp = _mark()
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        _undo(sp)
        return (code is None or code in str(e)), _err(e)
    _undo(sp)
    return False, "not refused"


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def make_user(key, roles):
    email = f"f14s.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F14S {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F14S {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F14S shortage claim profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def no_tax(doc):
    doc.taxes_and_charges = None
    doc.set("taxes", [])
    return doc


def make_item(key, season):
    code = f"TEST-F14S-{key}-{TAG}"
    grp = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": grp, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": 10, "paris_season": season}).insert(ignore_permissions=True)
    return code


def make_supplier(key):
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    return frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F14S {key} {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name


def receipt(sup, wh, lines, day, season, claim=None):
    pr = frappe.get_doc({"doctype": "Purchase Receipt", "supplier": sup, "company": COMPANY, "set_warehouse": wh, "set_posting_time": 1,
                         "posting_date": str(day), "items": [{"item_code": i, "qty": q, "rate": r, "price_list_rate": r, "warehouse": wh,
                                                              "paris_season": season, "paris_shortage_claim": claim} for i, q, r in lines]})
    no_tax(pr).insert(ignore_permissions=True)
    pr.submit()
    return pr


def stock_invoice(sup, wh, lines, day, season):
    pi = frappe.get_doc({"doctype": "Purchase Invoice", "supplier": sup, "company": COMPANY, "update_stock": 1, "set_warehouse": wh, "set_posting_time": 1,
                         "posting_date": str(day), "due_date": str(day), "items": [{"item_code": i, "qty": q, "rate": r, "price_list_rate": r, "warehouse": wh,
                                                                                    "paris_season": season} for i, q, r in lines]})
    no_tax(pi).insert(ignore_permissions=True)
    pi.submit()
    return pi


def invoice_over_receipt(pr, qtys, day):
    """qtys: {item: the invoice's qty}; the receipt's other lines are left out."""
    """The supplier's invoice billed from the receipt (Purchase Receipt -> Create -> Purchase Invoice), its quantities set to the invoice's."""
    try:
        from erpnext.stock.doctype.purchase_receipt.mapper import make_purchase_invoice
    except ImportError:
        from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice
    pi = make_purchase_invoice(pr.name)
    pi.set("items", [it for it in pi.items if it.item_code in qtys])
    for it in pi.items:
        it.qty = qtys[it.item_code]
    pi.set_posting_time = 1
    pi.posting_date = str(day)
    pi.due_date = str(day)
    no_tax(pi).insert(ignore_permissions=True)
    pi.submit()
    return pi


def invoice_unlinked(sup, lines, day, season):
    pi = frappe.get_doc({"doctype": "Purchase Invoice", "supplier": sup, "company": COMPANY, "update_stock": 0, "set_posting_time": 1,
                         "posting_date": str(day), "due_date": str(day), "items": [{"item_code": i, "qty": q, "rate": r, "price_list_rate": r,
                                                                                    "paris_season": season} for i, q, r in lines]})
    no_tax(pi).insert(ignore_permissions=True)
    pi.submit()
    return pi


def debit_note(pi_name, item, qty, day, claim, update_stock=0, wh=None):
    """A debit note (return Purchase Invoice) made from the invoice (Purchase Invoice -> Create -> Return / Debit Note), linked to the claim."""
    dn = None
    try:
        from erpnext.accounts.doctype.purchase_invoice.mapper import make_debit_note
        dn = make_debit_note(pi_name)
    except ImportError:
        try:
            from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_debit_note
            dn = make_debit_note(pi_name)
        except ImportError:
            from erpnext.controllers.sales_and_purchase_return import make_return_doc
            dn = make_return_doc("Purchase Invoice", pi_name)
    dn.set("items", [it for it in dn.items if it.item_code == item])
    for it in dn.items:
        it.qty = -qty
        it.received_qty = -qty
        it.rejected_qty = 0
        if update_stock:
            it.warehouse = wh
    dn.update_stock = update_stock
    dn.paris_shortage_claim = claim
    dn.set_posting_time = 1
    dn.posting_date = str(day)
    no_tax(dn).insert(ignore_permissions=True)
    dn.submit()
    return dn


def journal(sup, amount, day, claim=None, company=COMPANY):
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    payable = frappe.get_cached_value("Company", company, "default_payable_account")
    try:
        cash = (get_bank_cash_account("Cash", company) or {}).get("account")
    except Exception:  # noqa: BLE001
        cash = None
    cash = cash or frappe.db.get_value("Account", {"company": company, "account_type": "Cash", "is_group": 0})
    je = frappe.get_doc({"doctype": "Journal Entry", "company": company, "posting_date": str(day), "voucher_type": "Journal Entry",
                         "user_remark": f"TEST F14S {TAG}", "paris_shortage_claim": claim,
                         "accounts": [{"account": payable, "party_type": "Supplier", "party": sup, "debit_in_account_currency": amount},
                                      {"account": cash, "credit_in_account_currency": amount}]})
    je.insert(ignore_permissions=True)
    je.submit()
    return je.name


def gl_balance(sup, company=COMPANY):
    r = frappe.db.sql("select ifnull(sum(credit - debit), 0) from `tabGL Entry` where party_type='Supplier' and party=%s and company=%s and is_cancelled=0",
                      (sup, company))
    return round(flt(r[0][0]), 2)


def bin_qty(item, wh):
    return flt(frappe.db.get_value("Bin", {"item_code": item, "warehouse": wh}, "actual_qty"))


def sle_count(item):
    return frappe.db.count("Stock Ledger Entry", {"item_code": item, "is_cancelled": 0})


def line_of(pi, item):
    return [it.name for it in frappe.get_doc("Purchase Invoice", pi).items if it.item_code == item][0]


def no_rows(user, dt, name, **kw):
    def go():
        try:
            return not frappe.get_list(dt, filters={"name": name}, **kw), ""
        except frappe.PermissionError as e:
            return True, "no list right: " + _err(e)[:80]
    return as_user(user, go)


def rule(owner_user, user, action, decision):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision,
                            "reason": f"TEST F14S rule for run {TAG} ({action} {decision})"})
        r.insert(ignore_permissions=True)
        return r.name
    return as_user(owner_user, mk)


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))


def tiny_pdf(text):
    """A real one-page PDF (Frappe reads an uploaded PDF with pypdf and refuses a broken one)."""
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 100] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"]
    stream = b"BT /F1 10 Tf 10 50 Td (" + text.encode() + b") Tj ET"
    objs.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = b"%PDF-1.4\n"
    offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += str(i).encode() + b" 0 obj\n" + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 " + str(len(objs) + 1).encode() + b"\n0000000000 65535 f \n"
    for o in offs:
        out += ("%010d 00000 n \n" % o).encode()
    out += b"trailer\n<< /Size " + str(len(objs) + 1).encode() + b" /Root 1 0 R >>\nstartxref\n" + str(x).encode() + b"\n%%EOF\n"
    return out


def upload(user, key):
    def mk():
        f = frappe.get_doc({"doctype": "File", "file_name": f"supplier-approval-{key}-{TAG}.pdf", "is_private": 1,
                            "content": tiny_pdf(f"TEST supplier approval {key} {TAG}")})
        f.insert(ignore_permissions=True)
        return f.name
    return as_user(user, mk)


def cl(name):
    return frappe.get_doc(CLAIM, name)


def run():
    from paris_erp import owner as OW
    from paris_erp import shortage_claim as SC
    frappe.set_user("Administrator")
    _info(f"start run {TAG}")
    rules = []
    try:
        _run(SC, OW, rules)
    finally:
        for n in rules:
            try:
                drop_rule(OW.owner_account() or "Administrator", n)
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        frappe.db.commit()


def _run(SC, OW, rules):
    from paris_erp import season_pack as SP
    from paris_erp import shortage_claim_logic as SCL
    today = getdate(nowdate())
    OWNER = OW.owner_account() or "Administrator"
    season = None
    for _i in range(40):
        y = 2050 + secrets.randbelow(49)
        if not frappe.db.exists("PARIS Season", f"Summer {y}"):
            season = frappe.get_doc({"doctype": "PARIS Season", "season_type": "Summer", "year": y, "season_name": f"Summer {y}",
                                     "start_date": str(add_days(today, -60)), "end_date": str(add_days(today, 30)), "enabled": 1}).insert(ignore_permissions=True).name
            break
    W = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F14S W {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    SUP, SUP2, SUP3 = make_supplier("S1"), make_supplier("S2"), make_supplier("S3")
    I = {k: make_item(k, season) for k in ("MS", "MW", "MT", "MU", "MV", "MX", "MY")}
    U = {"mgr": make_user("mgr", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]),
         "plain": make_user("plain", []), "acct": make_user("acct", ["Accounts Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F14S C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    make_profile("P1", W, [U["cashier"], U["mgr"]], cust)
    frappe.db.commit()
    check("setup_season_made", lambda: (bool(season), str(season)))

    # ---------------------------------------------------------------- T1 documents: invoice 100, received 90
    pr1 = receipt(SUP, W, [(I["MS"], 90, 10), (I["MW"], 20, 10)], add_days(today, -20), season)
    frappe.db.commit()
    paired = False
    try:
        pi1 = invoice_over_receipt(pr1, {I["MS"]: 100, I["MW"]: 20}, add_days(today, -19))
        piw = pi1
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"invoice of 100 from the receipt of 90 not accepted by ERPNext ({_err(e)}); the 100 on an invoice without receipt link, paired by the claim")
        piw = invoice_over_receipt(pr1, {I["MW"]: 20}, add_days(today, -19))
        pi1 = invoice_unlinked(SUP, [(I["MS"], 100, 10)], add_days(today, -19), season)
        paired = True
    frappe.db.commit()
    PIL = line_of(pi1.name, I["MS"])
    PRL = [it.name for it in pr1.items if it.item_code == I["MS"]][0]
    _info(f"supplier {SUP}; receipt {pr1.name}; invoice {pi1.name} ({'paired' if paired else 'linked to the receipt'}); owner {OWNER}")
    check("t7_receipt_put_90_in_stock", lambda: (bin_qty(I["MS"], W) == 90 and sle_count(I["MS"]) == 1, f"bin {bin_qty(I['MS'], W)} sle {sle_count(I['MS'])}"))
    B0 = gl_balance(SUP)
    check("t1_invoice_billed_100", lambda: (B0 == 1200, str(B0)))
    pack0 = as_user(OWNER, lambda: SP.preview(SUP, season, COMPANY))["pack"]
    check("pack_before_claim_no_unbilled_from_the_shortage", lambda: (pack0["totals"]["unbilled_value"] == (900 if paired else 0)
                                                                      and pack0["totals"]["received_qty"] == 110
                                                                      and [x["document"] for x in pack0["purchases"]["billed_without_receipt"]] == ([pi1.name] if paired else []),
                                                                      f"U {pack0['totals']['unbilled_value']} received {pack0['totals']['received_qty']}"))

    # ---------------------------------------------------------------- the claim
    extra = {"purchase_receipt_item": PRL} if paired else {}
    found = as_user(OWNER, lambda: SC.shortages_of_invoice(pi1.name, **({"pairs": json.dumps({PIL: PRL})} if paired else {})))
    check("shortages_of_invoice_lists_the_10", lambda: ([(x["pi_detail"], x["short_qty"], x["short_value"]) for x in found if x["short_qty"]] == [(PIL, 10, 100)],
                                                         str(found)[:300]))
    check("claim_value_above_short_value_refused", lambda: raises(lambda: as_user(OWNER, lambda: SC.create_claim(pi1.name, PIL, "counted 90 at the warehouse door",
                                                                                                              claim_value=101, **extra)), "SHC_VALUE"))
    check("claim_reason_required", lambda: raises(lambda: as_user(OWNER, lambda: SC.create_claim(pi1.name, PIL, " ", **extra)), "BAD_PAYLOAD"))
    PILW = line_of(piw.name, I["MW"])
    check("claim_without_shortage_refused", lambda: raises(lambda: as_user(OWNER, lambda: SC.create_claim(piw.name, PILW, "no shortage on this line at all")),
                                                           "SHC_NO_SHORTAGE"))
    c1 = as_user(OWNER, lambda: SC.create_claim(pi1.name, PIL, f"TEST counted 90 of 100 at the warehouse {TAG}", **extra))
    frappe.db.commit()
    C1 = c1["name"]
    check("claim_created_from_the_documents", lambda: ((c1["status"], c1["invoiced_qty"], c1["received_qty"], c1["short_qty"], c1["rate"], c1["claim_value"], c1["season"])
                                                       == ("Draft", 100, 90, 10, 10, 100, season), str(c1)[:300]))
    check("claim_linked_to_invoice_and_receipt", lambda: (cl(C1).purchase_invoice == pi1.name and cl(C1).purchase_receipt == pr1.name and cl(C1).pr_detail == PRL, ""))
    check("claim_creation_logged", lambda: (bool(frappe.db.exists("PARIS Audit Log", {"event": "shortage_claim_created", "reference_name": C1})), ""))
    check("claim_duplicate_refused", lambda: raises(lambda: as_user(OWNER, lambda: SC.create_claim(pi1.name, PIL, "the same shortage again, twice", **extra)),
                                                    "SHC_DUPLICATE"))
    PX = stock_invoice(SUP2, W, [(I["MX"], 5, 10)], add_days(today, -18), season)
    frappe.db.commit()
    check("claim_on_invoice_that_moved_stock_refused", lambda: raises(lambda: as_user(OWNER, lambda: SC.create_claim(
        PX.name, PX.items[0].name, "an update-stock invoice is its own receipt", purchase_receipt_item=PRL)), "SHC_INVOICE"))
    check("t7_claim_made_no_stock_movement", lambda: (bin_qty(I["MS"], W) == 90 and sle_count(I["MS"]) == 1, ""))
    check("settle_before_approval_refused", lambda: raises(lambda: as_user(OWNER, lambda: debit_note(pi1.name, I["MS"], 10, add_days(today, -5), C1)), "SHC_NOT_APPROVED"))
    check("settle_before_approval_balance_unchanged", lambda: (gl_balance(SUP) == B0, str(gl_balance(SUP))))
    check("submit_to_supplier", lambda: (as_user(OWNER, lambda: SC.submit_to_supplier(C1, note="sent to the supplier by WhatsApp"))["status"] == "Submitted to supplier", ""))
    frappe.db.commit()
    check("approval_without_evidence_refused", lambda: raises(lambda: as_user(OWNER, lambda: SC.record_approval(C1, "supplier agreed on the phone", None)), "BAD_PAYLOAD"))
    ev = upload(OWNER, "c1")
    frappe.db.commit()
    a1 = as_user(OWNER, lambda: SC.record_approval(C1, f"supplier agreed in writing {TAG}", ev))
    frappe.db.commit()
    check("approval_recorded", lambda: (a1["status"] == "Approved by supplier" and a1["approved_value"] == 100 and cl(C1).approved_by == OWNER, str(a1)[:200]))
    ev_rows = frappe.get_all("File", filters={"attached_to_doctype": CLAIM, "attached_to_name": C1}, fields=["name", "file_url", "file_name", "is_private"])
    ev_url = cl(C1).approval_document
    check("approval_document_private_copy_with_token", lambda: (len(ev_rows) == 2 and all(r.is_private and SCL.looks_like_claim_file(r.file_name) for r in ev_rows)
                                                                and {r.file_url for r in ev_rows} == {ev_url}, str([(r.file_name, r.file_url) for r in ev_rows])))
    _info(f"evidence url {'its own claim file name' if SCL.looks_like_claim_file(ev_url) else 'the uploaded original (Frappe keeps identical bytes once)'}")
    check("evidence_url_recognised_by_the_route_guard", lambda: (SC._touches(ev_url, {}) == "read", str(SC._touches(ev_url, {}))))
    check("ordinary_private_file_url_not_a_claim_file_control", lambda: (SC._touches(frappe.db.get_value("File", upload(OWNER, "plain"), "file_url"), {}) is None, ""))
    check("uploaded_original_delete_refused", lambda: refused(lambda: frappe.delete_doc("File", ev, ignore_permissions=True), "SHC_LOCKED")
          if not SCL.looks_like_claim_file(ev_url) else (True, "own url"))
    check("approval_logged", lambda: (bool(frappe.db.exists("PARIS Audit Log", {"event": "shortage_claim_approved", "reference_name": C1})), ""))
    packA = as_user(OWNER, lambda: SP.preview(SUP, season, COMPANY))["pack"]
    check("pack_approved_claim_shown_as_s_not_in_p", lambda: (packA["settlement"]["S"]["amount"] == 100 and packA["settlement"]["S"]["included"] is False
                                                             and packA["totals"]["proposed_settlement"] == packA["totals"]["open_balance"] == 1200
                                                             and packA["totals"]["unbilled_value"] == 0, str(packA["settlement"]["S"])))

    # ---------------------------------------------------------------- T7: a debit note that moves stock is refused
    check("t7_debit_note_with_update_stock_refused", lambda: raises(lambda: as_user(OWNER, lambda: debit_note(pi1.name, I["MS"], 10, add_days(today, -5), C1,
                                                                                                             update_stock=1, wh=W)), "SHC_STOCK"))
    check("t7_after_refused_stock_debit_note_stock_90", lambda: (bin_qty(I["MS"], W) == 90 and sle_count(I["MS"]) == 1, ""))

    # ---------------------------------------------------------------- T1: the linked debit note settles the claim once
    dn1 = as_user(OWNER, lambda: debit_note(pi1.name, I["MS"], 10, add_days(today, -4), C1))
    frappe.db.commit()
    c = cl(C1)
    check("t1_debit_note_settles_the_claim", lambda: ((c.status, flt(c.settled_value), flt(c.remaining_value)) == ("Settled", 100, 0)
                                                      and [(r.settlement_doctype, r.settlement_name, flt(r.amount), r.state) for r in c.settlements]
                                                      == [("Purchase Invoice", dn1.name, 100, "Active")], f"{c.status} {c.settled_value}"))
    check("t1_supplier_balance_reduced_once", lambda: (round(B0 - gl_balance(SUP), 2) == 100, f"{B0} -> {gl_balance(SUP)}"))
    check("t1_t7_stock_still_90", lambda: (bin_qty(I["MS"], W) == 90 and sle_count(I["MS"]) == 1, f"bin {bin_qty(I['MS'], W)}"))
    check("t1_debit_note_made_no_stock_ledger", lambda: (frappe.db.count("Stock Ledger Entry", {"voucher_no": dn1.name}) == 0, ""))
    check("t1_settlement_logged", lambda: (bool(frappe.db.exists("PARIS Audit Log", {"event": "shortage_claim_settled", "reference_name": C1})), ""))
    pack1 = as_user(OWNER, lambda: SP.preview(SUP, season, COMPANY))["pack"]
    t1 = pack1["totals"]
    _info(f"pack after T1 totals {json.dumps(t1, sort_keys=True)}")
    check("pack_t1_settled_claim_inside_b_not_deducted_again", lambda: (t1["proposed_settlement"] == t1["open_balance"] == gl_balance(SUP) == 1100,
                                                                        f"P {t1['proposed_settlement']} B {t1['open_balance']}"))
    check("pack_t1_proposal_dropped_once_by_the_deduction", lambda: (round(packA["totals"]["proposed_settlement"] - t1["proposed_settlement"], 2) == 100, ""))
    check("pack_t1_claim_debit_note_not_an_unlinked_credit", lambda: (dn1.name not in [x["document"] for x in pack1["returns"]["unlinked_credits"] + pack1["returns"]["credits"]]
                                                                      and [x["document"] for x in pack1["shortage"]["credits"]] == [dn1.name], ""))
    check("pack_t1_shortage_section", lambda: ([x["name"] for x in pack1["shortage"]["lines"]] == [C1] and t1["shortage_claim_value"] == 100
                                               and t1["shortage_settled_value"] == 100 and t1["shortage_open_value"] == 0, ""))
    check("pack_t1_shortage_controls_pass", lambda: ({x["name"]: x["ok"] for x in pack1["controls"]}.get("shortage_claims_resolved") is True
                                                     and {x["name"]: x["ok"] for x in pack1["controls"]}.get("claims_not_already_credited") is True, ""))

    # ---------------------------------------------------------------- T6: the same claim settled again
    check("t6_second_debit_note_refused", lambda: raises(lambda: as_user(OWNER, lambda: debit_note(pi1.name, I["MS"], 1, add_days(today, -3), C1)), "SHC_DOUBLE"))
    check("t6_journal_on_a_settled_claim_refused", lambda: raises(lambda: as_user(OWNER, lambda: journal(SUP, 1, add_days(today, -3), claim=C1)), "SHC_DOUBLE"))
    check("t6_same_debit_note_twice_refused", lambda: raises(lambda: as_user(OWNER, lambda: SC.on_invoice_event(frappe.get_doc("Purchase Invoice", dn1.name), "on_submit")),
                                                             "SHC_DOUBLE"))
    check("t6_balance_deducted_once", lambda: (round(B0 - gl_balance(SUP), 2) == 100 and len(cl(C1).settlements) == 1, str(gl_balance(SUP))))

    # ---------------------------------------------------------------- T2: the 10 arrive after their value was deducted
    check("t2_goods_after_the_deduction_refused", lambda: raises(lambda: receipt(SUP, W, [(I["MS"], 10, 10)], today, season, claim=C1), "SHORT_CREDITED"))
    check("t2_never_stock_100_with_the_credit_kept", lambda: (bin_qty(I["MS"], W) == 90 and cl(C1).status == "Settled", f"bin {bin_qty(I['MS'], W)}"))

    # ---------------------------------------------------------------- T5: the deduction cancelled
    as_user(OWNER, lambda: frappe.get_doc("Purchase Invoice", dn1.name).cancel())
    frappe.db.commit()
    c = cl(C1)
    check("t5_cancel_restores_approved_and_remaining", lambda: ((c.status, flt(c.settled_value), flt(c.remaining_value)) == ("Approved by supplier", 0, 100)
                                                                and c.settlements[0].state == "Reversed" and c.settlements[0].reversed_by == OWNER, f"{c.status}"))
    check("t5_reversal_logged", lambda: (bool(frappe.db.exists("PARIS Audit Log", {"event": "shortage_claim_settlement_reversed", "reference_name": C1})), ""))
    check("t5_balance_restored", lambda: (gl_balance(SUP) == B0, str(gl_balance(SUP))))
    check("t5_t7_stock_still_90", lambda: (bin_qty(I["MS"], W) == 90 and sle_count(I["MS"]) == 1, ""))
    pack5 = as_user(OWNER, lambda: SP.preview(SUP, season, COMPANY))["pack"]
    check("pack_t5_open_approved_claim_shown_as_s_and_needs_review", lambda: (pack5["settlement"]["S"]["amount"] == 100 and pack5["settlement"]["S"]["included"] is False
                                                                             and pack5["totals"]["proposed_settlement"] == 1200
                                                                             and {x["name"]: x["ok"] for x in pack5["controls"]}["shortage_claims_resolved"] is False
                                                                             and pack5["settlement"]["needs_review"] is True, str(pack5["settlement"].get("S"))))

    # ---------------------------------------------------------------- T2 continued: after the reversal the goods close the claim
    late = receipt(SUP, W, [(I["MS"], 10, 10)], today, season, claim=C1)
    frappe.db.commit()
    c = cl(C1)
    check("t2_after_reversal_goods_close_the_claim", lambda: (c.status == "Goods received" and flt(c.received_later_qty) == 10 and flt(c.claim_value) == 0, c.status))
    check("t2_stock_100_and_no_deduction", lambda: (bin_qty(I["MS"], W) == 100 and gl_balance(SUP) == B0, f"bin {bin_qty(I['MS'], W)} B {gl_balance(SUP)}"))
    check("t2_no_deduction_after_the_goods", lambda: raises(lambda: as_user(OWNER, lambda: debit_note(pi1.name, I["MS"], 10, today, C1)), "SHC_CLOSED"))
    check("t2_goods_logged", lambda: (bool(frappe.db.exists("PARIS Audit Log", {"event": "shortage_claim_goods_received", "reference_name": C1})), ""))
    pack2 = as_user(OWNER, lambda: SP.preview(SUP, season, COMPANY))["pack"]
    check("pack_t2_late_goods_not_unbilled", lambda: (pack2["totals"]["unbilled_value"] == 0 and pack2["totals"]["received_qty"] == 120
                                                      and pack2["totals"]["proposed_settlement"] == pack2["totals"]["open_balance"] == 1200,
                                                      f"U {pack2['totals']['unbilled_value']} P {pack2['totals']['proposed_settlement']}"))
    check("pack_t2_controls", lambda: ({x["name"]: x["ok"] for x in pack2["controls"]}.get("shortage_claims_resolved") is True
                                       and {x["name"]: x["ok"] for x in pack2["controls"]}.get("no_goods_after_credited_shortage") is True, ""))

    # ---------------------------------------------------------------- second supplier: T2b, T3, T4
    pr2 = receipt(SUP2, W, [(I["MT"], 90, 10), (I["MU"], 90, 10), (I["MV"], 90, 10)], add_days(today, -15), season)
    if paired:
        pi2 = invoice_unlinked(SUP2, [(I["MT"], 100, 10), (I["MU"], 100, 10), (I["MV"], 100, 10)], add_days(today, -14), season)
    else:
        pi2 = invoice_over_receipt(pr2, {I["MT"]: 100, I["MU"]: 100, I["MV"]: 100}, add_days(today, -14))
    frappe.db.commit()
    prl2 = {it.item_code: it.name for it in pr2.items}

    def mk(item, why):
        kw = {"purchase_receipt_item": prl2[item]} if paired else {}
        out = as_user(OWNER, lambda: SC.create_claim(pi2.name, line_of(pi2.name, item), why, **kw))
        frappe.db.commit()
        return out["name"]
    B2 = gl_balance(SUP2)
    CT = mk(I["MT"], f"TEST T2b the 10 are late {TAG}")
    late2 = receipt(SUP2, W, [(I["MT"], 10, 10)], today, season, claim=CT)
    frappe.db.commit()
    check("t2b_goods_while_open_close_the_claim", lambda: (cl(CT).status == "Goods received" and bin_qty(I["MT"], W) == 100 and gl_balance(SUP2) == B2,
                                                          f"{cl(CT).status} bin {bin_qty(I['MT'], W)}"))
    check("t2b_no_deduction_afterwards", lambda: raises(lambda: as_user(OWNER, lambda: journal(SUP2, 100, today, claim=CT)), "SHC_CLOSED"))

    CU = mk(I["MU"], f"TEST T3 partial deduction {TAG}")
    as_user(OWNER, lambda: SC.record_approval(CU, "supplier agreed to the full ten pieces", upload(OWNER, "cu")))
    frappe.db.commit()
    dn3 = as_user(OWNER, lambda: debit_note(pi2.name, I["MU"], 6, today, CU))
    frappe.db.commit()
    c = cl(CU)
    check("t3_partial_deduction_6_of_10", lambda: ((c.status, flt(c.settled_value), flt(c.remaining_value)) == ("Partly settled", 60, 40)
                                                   and round(B2 - gl_balance(SUP2), 2) == 60, f"{c.status} {c.settled_value}"))
    check("t3_t7_stock_still_90", lambda: (bin_qty(I["MU"], W) == 90 and sle_count(I["MU"]) == 1 and frappe.db.count("Stock Ledger Entry", {"voucher_no": dn3.name}) == 0, ""))
    check("t3_late_goods_while_partly_settled_refused", lambda: raises(lambda: receipt(SUP2, W, [(I["MU"], 4, 10)], today, season, claim=CU), "SHORT_CREDITED"))
    check("perm_accountant_by_default_cannot_settle", lambda: refused(lambda: as_user(U["acct"], lambda: journal(SUP2, 40, today, claim=CU)), "NOT_ALLOWED"))
    check("t3_journal_beyond_the_remaining_refused", lambda: raises(lambda: as_user(OWNER, lambda: journal(SUP2, 41, today, claim=CU)), "SHC_DOUBLE"))
    je3 = as_user(OWNER, lambda: journal(SUP2, 40, today, claim=CU))
    frappe.db.commit()
    c = cl(CU)
    check("t3_journal_settles_the_rest", lambda: ((c.status, flt(c.settled_value), flt(c.remaining_value)) == ("Settled", 100, 0)
                                                  and round(B2 - gl_balance(SUP2), 2) == 100, f"{c.status} {je3}"))
    check("t3_t7_stock_still_90_after_the_journal", lambda: (bin_qty(I["MU"], W) == 90 and sle_count(I["MU"]) == 1, ""))
    check("t6_journal_after_full_settlement_refused", lambda: raises(lambda: as_user(OWNER, lambda: journal(SUP2, 1, today, claim=CU)), "SHC_DOUBLE"))
    check("t6_journal_twice_refused", lambda: raises(lambda: as_user(OWNER, lambda: SC.on_journal_event(frappe.get_doc("Journal Entry", je3), "on_submit")), "SHC_DOUBLE"))

    CV = mk(I["MV"], f"TEST T4 the supplier says he sent 100 {TAG}")
    as_user(OWNER, lambda: SC.submit_to_supplier(CV))
    frappe.db.commit()
    r4 = as_user(OWNER, lambda: SC.reject_claim(CV, "supplier rejects: he says the driver delivered 100"))
    frappe.db.commit()
    check("t4_supplier_rejects", lambda: (r4["status"] == "Rejected" and cl(CV).rejected_by == OWNER, r4["status"]))
    check("t4_debit_note_on_rejected_refused", lambda: raises(lambda: as_user(OWNER, lambda: debit_note(pi2.name, I["MV"], 10, today, CV)), "SHC_REJECTED"))
    check("t4_journal_on_rejected_refused", lambda: raises(lambda: as_user(OWNER, lambda: journal(SUP2, 100, today, claim=CV)), "SHC_REJECTED"))
    check("t4_approve_after_reject_refused", lambda: raises(lambda: as_user(OWNER, lambda: SC.record_approval(CV, "approve after reject", upload(OWNER, "cv"))),
                                                            "SHC_"))
    check("t4_t7_stock_still_90", lambda: (bin_qty(I["MV"], W) == 90 and sle_count(I["MV"]) == 1, ""))
    check("t7_no_claim_path_wrote_stock_for_claimed_items", lambda: (sle_count(I["MS"]) == 2 and sle_count(I["MT"]) == 2 and sle_count(I["MU"]) == 1
                                                                     and sle_count(I["MV"]) == 1, f"{[sle_count(I[k]) for k in ('MS', 'MT', 'MU', 'MV')]}"))

    # ---------------------------------------------------------------- base documents of a live claim; withdraw
    pr3 = receipt(SUP3, W, [(I["MY"], 9, 10)], add_days(today, -10), season)
    pi3 = invoice_unlinked(SUP3, [(I["MY"], 10, 10)], add_days(today, -9), season) if paired else invoice_over_receipt(pr3, {I["MY"]: 10}, add_days(today, -9))
    frappe.db.commit()
    CY = as_user(OWNER, lambda: SC.create_claim(pi3.name, pi3.items[0].name, f"TEST one piece short {TAG}",
                                                **({"purchase_receipt_item": pr3.items[0].name} if paired else {})))["name"]
    frappe.db.commit()
    check("cancel_invoice_of_a_live_claim_refused", lambda: raises(lambda: as_user(OWNER, lambda: frappe.get_doc("Purchase Invoice", pi3.name).cancel()), "SHC_LINKED"))
    check("withdraw_claim", lambda: (as_user(OWNER, lambda: SC.withdraw_claim(CY, "entered by mistake, the piece was found"))["status"] == "Reversed", ""))
    frappe.db.commit()
    check("withdrawn_claim_is_not_settled", lambda: raises(lambda: as_user(OWNER, lambda: journal(SUP3, 10, today, claim=CY)), "SHC_CLOSED"))

    # ---------------------------------------------------------------- the F14 pack: goods after a credited claim, not linked to it
    c_cu = cl(CU)
    sus = receipt(SUP2, W, [(I["MU"], 3, 10)], today, season)
    frappe.db.commit()
    pk_s = as_user(OWNER, lambda: SP.preview(SUP2, season, COMPANY))["pack"]
    check("pack_goods_after_a_credited_claim_flagged", lambda: ({x["name"]: x["ok"] for x in pk_s["controls"]}["no_goods_after_credited_shortage"] is False
                                                                and sus.name in json.dumps(pk_s["shortage"]["suspects"]), str(pk_s["shortage"].get("suspects"))[:200]))
    # D-109 (Michael, 13 Dec): an unlinked receipt of a claimed item after the credit is ACCEPTED (goods enter stock) and the file is
    # marked for review; it is never refused.
    check("d109_unlinked_late_receipt_accepted_not_refused", lambda: (frappe.db.get_value("Purchase Receipt", sus.name, "docstatus") == 1
                                                                      and sle_count(I["MU"]) >= 2, f"docstatus={frappe.db.get_value('Purchase Receipt', sus.name, 'docstatus')}"))
    check("d109_pack_marked_needs_review", lambda: (pk_s.get("check_needed") is True
                                                    and "no_goods_after_credited_shortage" in (pk_s.get("settlement") or {}).get("review", []),
                                                    f"check_needed={pk_s.get('check_needed')} review={(pk_s.get('settlement') or {}).get('review')}"))
    check("pack_second_supplier_settled_claim_not_deducted_twice", lambda: (abs(pk_s["totals"]["open_balance"] - gl_balance(SUP2)) < 0.005
                                                                            and pk_s["totals"]["shortage_settled_value"] == 100 and c_cu.status == "Settled", ""))

    # ---------------------------------------------------------------- who may do what (D-097)
    for key in ("cashier", "mgr", "plain", "sysmgr", "acct"):
        check(f"perm_{key}_refused_get_claim", lambda k=key: refused(lambda: as_user(U[k], lambda: SC.get_claim(C1))))
        check(f"perm_{key}_refused_create", lambda k=key: refused(lambda: as_user(U[k], lambda: SC.create_claim(pi1.name, PIL, "an attack on the claim"))))
        check(f"perm_{key}_lists_no_claim", lambda k=key: no_rows(U[k], CLAIM, C1))
        check(f"perm_{key}_lists_no_settlement_row", lambda k=key: no_rows(U[k], CHILD, cl(C1).settlements[0].name, parent_doctype=CLAIM))
        check(f"perm_{key}_record_refused", lambda k=key: (not frappe.has_permission(CLAIM, "read", doc=cl(C1), user=U[k]), ""))
    check("perm_cashier_code", lambda: refused(lambda: as_user(U["cashier"], lambda: SC.get_claim(C1)), "NOT_ALLOWED"))
    check("perm_owner_control", lambda: as_user(OWNER, lambda: (SC.get_claim(C1)["name"] == C1, "")))
    rv = rule(OWNER, U["acct"], "SHC-VIEW", "Grant")
    rules.append(rv)
    frappe.db.commit()
    check("perm_grant_view_reads", lambda: as_user(U["acct"], lambda: (SC.get_claim(C1)["name"] == C1 and not no_rows(U["acct"], CLAIM, C1)[0], "")))
    check("perm_grant_view_cannot_create", lambda: refused(lambda: as_user(U["acct"], lambda: SC.create_claim(pi1.name, PIL, "view grant only, no create")), "NOT_ALLOWED"))
    check("perm_grant_view_cannot_approve", lambda: refused(lambda: as_user(U["acct"], lambda: SC.reject_claim(C1, "view grant only, no approve")), "NOT_ALLOWED"))
    check("perm_grant_view_cannot_write_the_record", lambda: refused(lambda: as_user(U["acct"], lambda: frappe.client.set_value(CLAIM, C1, "claim_value", 1))))
    ra = rule(OWNER, U["acct"], "SHC-CREATE", "Ask")
    rules.append(ra)
    frappe.db.commit()
    check("perm_ask_create", lambda: refused(lambda: as_user(U["acct"], lambda: SC.create_claim(pi1.name, PIL, "asks the owner to create")), "ASK_OWNER"))
    sp = _mark()
    try:
        rules.append(rule(OWNER, U["mgr"], "SHC-VIEW", "Grant"))
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        _undo(sp)
        _info(f"a grant to a branch-bound manager not stored ({_err(e)}); the refusal is checked without it")
    check("perm_grant_to_branch_manager_still_refused", lambda: refused(lambda: as_user(U["mgr"], lambda: SC.get_claim(C1)), "NOT_ALLOWED"))
    check("perm_rule_only_by_the_owner", lambda: refused(lambda: rule(U["sysmgr"], U["acct"], "SHC-SETTLE", "Grant"), "OWNER_ONLY"))

    # ---------------------------------------------------------------- another company's claim (the record made by the server's own code)
    other_co = None
    sp_co = _mark()
    try:
        co = frappe.get_doc({"doctype": "Company", "company_name": f"TEST F14S OTHER {TAG}", "abbr": f"S{TAG[:4].upper()}",
                             "default_currency": frappe.get_cached_value("Company", COMPANY, "default_currency"),
                             "country": frappe.get_cached_value("Company", COMPANY, "country")})
        co.insert(ignore_permissions=True)
        frappe.db.commit()
        other_co = co.name
    except Exception as e:  # noqa: BLE001
        _undo(sp_co)
        _info(f"second company not made: {_err(e)}")
    check("scope_setup_other_company", lambda: (bool(other_co), str(other_co)))
    if other_co:
        with SC._writing():
            oc = frappe.get_doc({"doctype": CLAIM, "company": other_co, "supplier": SUP, "season": season, "status": "Draft", "item_code": I["MS"],
                                 "purchase_invoice": pi1.name, "pi_detail": f"OTHER-{TAG}", "pr_detail": f"OTHER-{TAG}", "short_qty": 1, "rate": 10,
                                 "claim_value": 10, "requested_value": 10, "reason": "a claim of another company for the scope test"})
            oc.flags.ignore_links = True
            oc.insert(ignore_permissions=True)
        frappe.db.commit()
        OC = oc.name
        check("scope_granted_accountant_other_company_refused", lambda: refused(lambda: as_user(U["acct"], lambda: SC.get_claim(OC)), "NOT_YOUR_COMPANY"))
        check("scope_granted_accountant_other_company_not_listed", lambda: no_rows(U["acct"], CLAIM, OC))
        check("scope_granted_accountant_other_company_route_refused", lambda: refused(lambda: SC.refuse_request(U["acct"], f"/api/resource/{CLAIM}/{OC}", {}), "NOT_YOUR_COMPANY"))
        check("scope_granted_accountant_own_company_route_control", lambda: (SC.refuse_request(U["acct"], f"/api/resource/{CLAIM}/{C1}", {}) is None, ""))
        check("scope_owner_reads_other_company_control", lambda: as_user(OWNER, lambda: (SC.get_claim(OC)["name"] == OC, "")))

    # ---------------------------------------------------------------- the record and its files: server only, never shared or deleted
    ev_file = ev_rows[0].name
    check("record_edit_by_hand_refused", lambda: refused(lambda: frappe.client.set_value(CLAIM, C1, "claim_value", 1), "SHC_LOCKED"))
    def save_by_hand():
        d = cl(C1)
        d.status = "Draft"
        return refused(lambda: d.save(ignore_permissions=True), "SHC_LOCKED")
    check("record_save_by_hand_refused", save_by_hand)
    check("record_insert_by_hand_refused", lambda: refused(lambda: frappe.get_doc({"doctype": CLAIM, "company": COMPANY, "supplier": SUP, "status": "Settled",
                                                                                  "reason": "a claim made by hand"}).insert(ignore_permissions=True), "SHC_LOCKED"))
    check("record_delete_refused", lambda: refused(lambda: frappe.delete_doc(CLAIM, C1, ignore_permissions=True), "SHC_LOCKED"))
    check("share_claim_refused", lambda: refused(lambda: frappe.share.add(CLAIM, C1, user=U["acct"], flags={"ignore_share_permission": True}), "SHC_LOCKED"))
    check("share_evidence_file_refused", lambda: refused(lambda: frappe.share.add("File", ev_file, user=U["acct"], flags={"ignore_share_permission": True}), "SHC_LOCKED"))
    check("delete_evidence_file_refused", lambda: refused(lambda: frappe.delete_doc("File", ev_file, ignore_permissions=True), "SHC_LOCKED"))
    check("route_delete_evidence_file_refused", lambda: refused(lambda: SC.refuse_request(OWNER, f"/api/resource/File/{ev_file}", {}, method="DELETE"), "SHC_LOCKED"))
    def public_refused():
        f = frappe.get_doc("File", ev_file)
        f.is_private = 0
        return refused(lambda: f.save(ignore_permissions=True), "SHC_LOCKED")
    check("make_evidence_file_public_refused", public_refused)
    frappe.db.commit()
    check("evidence_bytes_survive", lambda: (frappe.get_doc("File", ev_file).get_content()[:8] == b"%PDF-1.4" and frappe.db.exists("File", ev_rows[1].name), ""))
    check("evidence_file_hidden_from_non_viewer", lambda: (not frappe.has_permission("File", "read", doc=frappe.get_doc("File", ev_file), user=U["sysmgr"]), ""))
    check("evidence_file_not_listed_for_non_viewer", lambda: no_rows(U["sysmgr"], "File", ev_file))
    vrow = frappe.get_doc({"doctype": "Version", "ref_doctype": CLAIM, "docname": C1, "data": json.dumps({"changed": [["claim_value", 100, 1]]})})
    vrow.insert(ignore_permissions=True)
    frappe.db.commit()
    check("version_list_hidden_from_granted_viewer", lambda: no_rows(U["acct"], "Version", vrow.name))
    check("version_list_hidden_from_system_manager", lambda: no_rows(U["sysmgr"], "Version", vrow.name))
    check("version_row_refused_by_hook", lambda: (not frappe.has_permission("Version", "read", doc=frappe.get_doc("Version", vrow.name), user=U["sysmgr"]), ""))
    check("version_route_refused", lambda: refused(lambda: SC.refuse_request(U["acct"], f"/api/resource/Version/{vrow.name}", {})))
    check("version_owner_control", lambda: as_user(OWNER, lambda: (bool(frappe.get_all("Version", filters={"name": vrow.name})), "")))
    check("claim_doctype_keeps_no_versions", lambda: (not frappe.get_meta(CLAIM).track_changes, ""))

    # ---------------------------------------------------------------- D-036: an owner designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_administrator_refused_get_claim", lambda: refused(lambda: SC.get_claim(C1), "COMPANY_FIGURES"))
        check("d036_administrator_route_resource_refused", lambda: refused(lambda: SC.refuse_request("Administrator", f"/api/resource/{CLAIM}/{C1}", {}), "COMPANY_FIGURES"))
        check("d036_administrator_route_list_refused", lambda: refused(lambda: SC.refuse_request("Administrator", "/api/method/frappe.client.get_list", {"doctype": CLAIM}),
                                                                       "COMPANY_FIGURES"))
        check("d036_administrator_route_child_refused", lambda: refused(lambda: SC.refuse_request("Administrator", "/api/method/frappe.client.get_list",
                                                                                                  {"doctype": CHILD, "parent": CLAIM}), "COMPANY_FIGURES"))
        check("d036_administrator_route_evidence_file_refused", lambda: refused(lambda: SC.refuse_request("Administrator", cl(C1).approval_document, {}), "COMPANY_FIGURES"))
        check("d036_system_manager_refused", lambda: as_user(U["sysmgr"], lambda: refused(lambda: SC.get_claim(C1), "COMPANY_FIGURES")))
        if not had_owner:
            check("d036_owner_positive_control", lambda: as_user(U["owner_t"], lambda: (SC.get_claim(C1)["name"] == C1, "")))
            check("d036_owner_route_control", lambda: (SC.refuse_request(U["owner_t"], f"/api/resource/{CLAIM}/{C1}", {}) is None, ""))
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
    _info(f"late receipts {late.name} {late2.name}; claims {C1} {CT} {CU} {CV} {CY}")


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f14_shortage_runtime", "exec"), {"__name__": "__paris_f14_shortage__"})

print("INFO paris_f14_shortage end of script", flush=True)
