"""F14 (D-083) season-end settlement pack per supplier on a real site: run by paris-features.yml as one module in `bench --site frontend console`
(fake data only, TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: every figure of the pack against real ERPNext documents (receipt, invoice billing part of it, a cancelled invoice and its amendment, an
invoice with Update Stock, two returns to the supplier, a debit note made from one of them, an allowance debit note, sales below and above cost,
payments in and out of the window, a cancelled payment, a journal entry against the payable, another supplier, another company when one can be
made); the open balance from the GL; P = B + U - A - K; generating writes the pack and its private files only (no GL, stock, payment, journal or
WhatsApp); files private with a token, never shared, never deleted on any route (the bytes survive a refused delete); Version rows hidden;
nothing changes after approval; stale / repeated approvals refused; scope (cashier, plain user, branch manager even with a Grant, System Manager
and accounts manager by default, the owner's Grant / Ask / Block); owner-only settings; D-036 with an owner designated.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import re
import secrets

import frappe
import frappe.client  # noqa: F401
import frappe.share
from frappe.utils import add_days, flt, getdate, nowdate

SYS = "paris_f14"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PACK = "PARIS Season Pack"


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


def refused(fn, code=None):
    try:
        fn()
    except frappe.PermissionError as e:
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        return False, "not a PermissionError: " + _err(e)
    return False, "not refused"


def raises(fn, code=None):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return (code is None or code in str(e)), _err(e)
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
    email = f"f14.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F14 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key, company=COMPANY):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"F14 {key} {TAG}", "company": company})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F14 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F14 season pack profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def no_tax(doc):
    doc.taxes_and_charges = None
    doc.set("taxes", [])
    return doc


def receipt(sup, wh, lines, day, season):
    pr = frappe.get_doc({"doctype": "Purchase Receipt", "supplier": sup, "company": COMPANY, "set_warehouse": wh, "set_posting_time": 1,
                         "posting_date": str(day), "items": [{"item_code": i, "qty": q, "rate": r, "price_list_rate": r, "warehouse": wh,
                                                              "paris_season": season} for i, q, r in lines]})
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


def invoice_from_receipt(pr_name, qty, day):
    try:
        from erpnext.stock.doctype.purchase_receipt.mapper import make_purchase_invoice
    except ImportError:
        from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice
    pi = make_purchase_invoice(pr_name)
    for it in pi.items:
        it.qty = qty
    pi.set_posting_time = 1
    pi.posting_date = str(day)
    pi.due_date = str(day)
    return no_tax(pi)


def return_receipt(pr_name, qty, day):
    from erpnext.controllers.sales_and_purchase_return import make_return_doc
    r = make_return_doc("Purchase Receipt", pr_name)
    for it in r.items:
        it.qty = -qty
        it.received_qty = -qty
        it.rejected_qty = 0
    r.set_posting_time = 1
    r.posting_date = str(day)
    no_tax(r).insert(ignore_permissions=True)
    r.submit()
    return r


def sell(wh, lines, customer, day):
    si = frappe.get_doc({"doctype": "Sales Invoice", "customer": customer, "company": COMPANY, "update_stock": 1, "set_warehouse": wh,
                         "set_posting_time": 1, "posting_date": str(day), "posting_time": "12:00:00", "due_date": str(day),
                         "selling_price_list": "TEST RETAIL", "items": [{"item_code": i, "qty": q, "rate": r, "warehouse": wh} for i, q, r in lines]})
    si.insert(ignore_permissions=True)
    si.submit()
    return si.name


def payment(sup, pi_name, amount, day, submit=True):
    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
    pe = get_payment_entry("Purchase Invoice", pi_name, party_amount=amount)
    pe.set("references", [])
    pe.paid_amount = amount
    pe.received_amount = amount
    pe.posting_date = str(day)
    pe.reference_no = f"F14-{TAG}-{secrets.token_hex(2)}"
    pe.reference_date = str(day)
    pe.insert(ignore_permissions=True)
    if submit:
        pe.submit()
    return pe


def journal(sup, amount, day, company=COMPANY):
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    payable = frappe.get_cached_value("Company", company, "default_payable_account")
    try:
        cash = (get_bank_cash_account("Cash", company) or {}).get("account")
    except Exception:  # noqa: BLE001
        cash = None
    cash = cash or frappe.db.get_value("Account", {"company": company, "account_type": "Cash", "is_group": 0})
    je = frappe.get_doc({"doctype": "Journal Entry", "company": company, "posting_date": str(day), "voucher_type": "Journal Entry",
                         "user_remark": f"TEST F14 {TAG}",
                         "accounts": [{"account": payable, "party_type": "Supplier", "party": sup, "debit_in_account_currency": amount},
                                      {"account": cash, "credit_in_account_currency": amount}]})
    je.insert(ignore_permissions=True)
    je.submit()
    return je.name


def gl_balance(sup, company=COMPANY):
    r = frappe.db.sql("select ifnull(sum(credit - debit), 0) from `tabGL Entry` where party_type='Supplier' and party=%s and company=%s and is_cancelled=0",
                      (sup, company))
    return round(flt(r[0][0]), 2)


def no_rows(user, dt, name):
    """The user lists no such row: an empty list, or no list at all (no read right on the doctype)."""
    def go():
        try:
            return not frappe.get_list(dt, filters={"name": name}), ""
        except frappe.PermissionError as e:
            return True, "no list right: " + _err(e)[:80]
    return as_user(user, go)


def total(dt, name):
    v = frappe.db.get_value(dt, name, ["base_rounded_total", "base_grand_total", "disable_rounded_total"], as_dict=True)
    return flt(v.base_grand_total if (v.disable_rounded_total or not v.base_rounded_total) else v.base_rounded_total)


def rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F14 rule for run {TAG} ({action} {decision})"})
        r.insert(ignore_permissions=True)
        return r.name
    return as_user(owner_user, mk)


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))


REASON_N = [0]


def save_settings(user, **values):
    def mk():
        REASON_N[0] += 1
        doc = frappe.get_doc("PARIS Settings")
        for k, v in values.items():
            doc.set(k, v)
        doc.limit_change_reason = f"TEST F14 season pack settings change number {REASON_N[0]} for run {TAG}"
        doc.save()
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        return True
    return as_user(user, mk)


SPK_FIELDS = ("spk_add_unbilled", "spk_deduct_awaiting", "spk_deduct_claims")
COUNTED = ("GL Entry", "Stock Ledger Entry", "Payment Entry", "Journal Entry", "PARIS WhatsApp Message", "Purchase Invoice", "Purchase Receipt")


def counts():
    return {dt: frappe.db.count(dt) for dt in COUNTED}


def make_item(key, season):
    code = f"TEST-F14-{key}-{TAG}"
    grp = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": grp, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": 10, "paris_season": season}).insert(ignore_permissions=True)
    return code


def make_supplier(key):
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    return frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F14 {key} {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name


def debit_note_from_invoice(pi_name, qty, day):
    """The usual ERPNext path: Purchase Invoice -> Create -> Return / Debit Note (make_debit_note -> make_return_doc)."""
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
    for it in dn.items:
        it.qty = -qty
        it.received_qty = -qty
        it.rejected_qty = 0
    dn.set_posting_time = 1
    dn.posting_date = str(day)
    no_tax(dn).insert(ignore_permissions=True)
    dn.submit()
    return dn


def tax_account():
    a = frappe.db.get_value("Account", {"company": COMPANY, "account_type": "Tax", "is_group": 0}, "name")
    if a:
        return a
    parent = frappe.db.get_value("Account", {"company": COMPANY, "is_group": 1, "root_type": "Liability"}, "name")
    return frappe.get_doc({"doctype": "Account", "account_name": f"TEST F14 VAT {TAG}", "parent_account": parent, "company": COMPANY,
                           "account_type": "Tax", "is_group": 0}).insert(ignore_permissions=True).name


def taxed_receipt(sup, wh, lines, day, season):
    cc = frappe.get_cached_value("Company", COMPANY, "cost_center")
    pr = frappe.get_doc({"doctype": "Purchase Receipt", "supplier": sup, "company": COMPANY, "set_warehouse": wh, "set_posting_time": 1,
                         "posting_date": str(day), "items": [{"item_code": i, "qty": q, "rate": r, "price_list_rate": r, "warehouse": wh,
                                                              "paris_season": season} for i, q, r in lines]})
    pr.taxes_and_charges = None
    pr.set("taxes", [{"charge_type": "On Net Total", "account_head": tax_account(), "rate": 14, "description": f"TEST VAT 14 {TAG}",
                      "category": "Total", "add_deduct_tax": "Add", "cost_center": cc}])
    pr.insert(ignore_permissions=True)
    pr.submit()
    return pr


def ctl_of(pack):
    return {c["name"]: c["ok"] for c in pack["controls"]}


def run():
    from paris_erp import owner as OW
    from paris_erp import season_pack as SP
    frappe.set_user("Administrator")
    _info(f"start run {TAG}")
    raw_had = {f: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,)) for f in SPK_FIELDS}
    rules = []
    try:
        _run(SP, OW, rules)
    finally:
        for n in rules:
            try:
                drop_rule(OW.owner_account() or "Administrator", n)
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        for f in SPK_FIELDS:
            if raw_had[f]:
                frappe.db.set_single_value("PARIS Settings", f, raw_had[f][0][0], update_modified=False)
            else:
                frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        _info("settings restored")


def _run(SP, OW, rules):
    today = getdate(nowdate())
    OWNER = OW.owner_account() or "Administrator"
    # ---------------------------------------------------------------- setup
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F14 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    sg = frappe.get_all("Supplier Group", filters={"is_group": 0}, pluck="name", limit=1) or frappe.get_all("Supplier Group", pluck="name", limit=1)
    SUP = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F14 S {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    SUPB = frappe.get_doc({"doctype": "Supplier", "supplier_name": f"TEST F14 SB {TAG}", "supplier_group": sg[0]}).insert(ignore_permissions=True).name
    season = None
    for _i in range(40):
        y = 2050 + secrets.randbelow(49)
        if not frappe.db.exists("PARIS Season", f"Summer {y}"):
            season = frappe.get_doc({"doctype": "PARIS Season", "season_type": "Summer", "year": y, "season_name": f"Summer {y}",
                                     "start_date": str(add_days(today, -60)), "end_date": str(add_days(today, 30)), "enabled": 1}).insert(ignore_permissions=True).name
            break
    grp = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    I = {}
    for k in ("M1", "M2", "M3"):
        code = f"TEST-F14-{k}-{TAG}"
        frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": grp, "stock_uom": "Nos", "is_stock_item": 1,
                        "valuation_rate": 100, "paris_season": season}).insert(ignore_permissions=True)
        I[k] = code
    W, W2 = make_warehouse("W"), make_warehouse("W2")
    U = {"mgr1": make_user("mgr1", ["PARIS Branch Manager"]), "mgr2": make_user("mgr2", ["PARIS Branch Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]), "plain": make_user("plain", []),
         "acct": make_user("acct", ["Accounts Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    make_profile("P1", W, [U["cashier"], U["mgr1"]], cust)
    make_profile("P2", W2, [U["mgr2"]], cust)
    frappe.db.commit()
    check("setup_season_made", lambda: (bool(season), str(season)))

    # ---------------------------------------------------------------- the documents
    pr1 = receipt(SUP, W, [(I["M1"], 10, 100)], add_days(today, -50), season)
    pi1a = invoice_from_receipt(pr1.name, 8, add_days(today, -48))
    pi1a.insert(ignore_permissions=True)
    pi1a.submit()
    pi1a.cancel()
    pi1 = frappe.copy_doc(pi1a)
    pi1.amended_from = pi1a.name
    pi1.docstatus = 0
    no_tax(pi1).insert(ignore_permissions=True)
    pi1.submit()
    pi2 = stock_invoice(SUP, W, [(I["M2"], 5, 60)], add_days(today, -45), season)
    r1 = return_receipt(pr1.name, 2, add_days(today, -30))
    r2 = return_receipt(pr1.name, 1, add_days(today, -29))
    dn1 = None
    try:
        dn1 = invoice_from_receipt(r1.name, -2, add_days(today, -28))
        dn1.insert(ignore_permissions=True)
        dn1.submit()
        dn1_how = "mapper"
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"debit note from the return receipt not made by the mapper: {_err(e)}")
        dn1 = frappe.get_doc({"doctype": "Purchase Invoice", "supplier": SUP, "company": COMPANY, "is_return": 1, "set_posting_time": 1,
                              "posting_date": str(add_days(today, -28)), "items": [{"item_code": I["M1"], "qty": -2, "rate": 100, "paris_season": season,
                                                                                    "purchase_receipt": r1.name, "pr_detail": r1.items[0].name}]})
        no_tax(dn1).insert(ignore_permissions=True)
        dn1.submit()
        dn1_how = "by hand"
    dn2 = frappe.get_doc({"doctype": "Purchase Invoice", "supplier": SUP, "company": COMPANY, "is_return": 1, "set_posting_time": 1,
                          "posting_date": str(add_days(today, -27)), "items": [{"item_code": I["M1"], "qty": -1, "rate": 50, "paris_season": season}]})
    no_tax(dn2).insert(ignore_permissions=True)
    dn2.submit()
    sell(W, [(I["M1"], 4, 80)], cust, add_days(today, -20))
    sell(W, [(I["M1"], 2, 150), (I["M2"], 3, 90)], cust, add_days(today, -19))
    pe1 = payment(SUP, pi1.name, 500, add_days(today, -10))
    pe0 = payment(SUP, pi2.name, 100, add_days(today, -90))
    pec = payment(SUP, pi2.name, 999, add_days(today, -9))
    pec.cancel()
    je1 = journal(SUP, 30, add_days(today, -5))
    pib = stock_invoice(SUPB, W, [(I["M3"], 4, 70)], add_days(today, -40), season)
    frappe.db.commit()
    _info(f"supplier {SUP}; season {season}; PR {pr1.name}; PI {pi1a.name} cancelled, {pi1.name} amended; PI stock {pi2.name}; returns {r1.name} {r2.name}; "
          f"debit notes {dn1.name} ({dn1_how}) {dn2.name}; PE {pe1.name} {pe0.name} (old) {pec.name} (cancelled); JE {je1}; owner={'designated' if OW.owner_account() else 'Administrator'}")
    check("setup_debit_note_linked_to_its_return_line", lambda: (frappe.db.get_value("Purchase Invoice Item", {"parent": dn1.name}, "pr_detail") == r1.items[0].name,
                                                                 str(frappe.db.get_value("Purchase Invoice Item", {"parent": dn1.name}, "pr_detail"))))

    # ---------------------------------------------------------------- generate, as the owner
    other_co = None
    try:
        co = frappe.get_doc({"doctype": "Company", "company_name": f"TEST F14 OTHER {TAG}", "abbr": f"F{TAG[:4].upper()}",
                             "default_currency": frappe.get_cached_value("Company", COMPANY, "default_currency"),
                             "country": frappe.get_cached_value("Company", COMPANY, "country")})
        co.insert(ignore_permissions=True)
        journal(SUP, 40, add_days(today, -3), company=co.name)
        frappe.db.commit()
        other_co = co.name
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"second company / its journal entry not made: {_err(e)}")
    before = counts()
    files_before = frappe.db.count("File")
    out = as_user(OWNER, lambda: SP.generate_pack(SUP, season, COMPANY))
    frappe.db.commit()
    after = counts()
    NAME = out["name"]
    doc = frappe.get_doc(PACK, NAME)
    pk = json.loads(doc.data_json)
    t = pk["totals"]
    _info(f"pack {NAME} totals {json.dumps(t, sort_keys=True)}")
    _info(f"controls {[(c['name'], c['ok'], c['detail']) for c in pk['controls']]}")
    check("generate_writes_no_gl_stock_payment_journal_or_message", lambda: (before == after, f"{before} {after}"))
    check("generate_writes_the_pack_and_its_files_only", lambda: (frappe.db.count("File") - files_before == 4 and doc.status == "Draft", str(frappe.db.count("File") - files_before)))
    check("figure_received_qty", lambda: (t["received_qty"] == 15, str(t["received_qty"])))
    check("figure_billed_value_amendment_once_cancelled_never", lambda: (t["billed_value"] == 1100, str(t["billed_value"])))
    check("figure_billed_lines", lambda: (sorted(b["document"] for b in pk["purchases"]["billed"]) == sorted([pi1.name, pi2.name]),
                                          str([b["document"] for b in pk["purchases"]["billed"]])))
    check("figure_unbilled_value", lambda: (t["unbilled_value"] == 200, str(t["unbilled_value"])))
    check("figure_purchases_value", lambda: (t["purchases_value"] == 1300, str(t["purchases_value"])))
    check("figure_returned_qty", lambda: (t["returned_qty"] == 3, str(t["returned_qty"])))
    check("figure_credited_value", lambda: (t["credited_value"] == 250, str(t["credited_value"])))
    check("awaiting_only_the_unmatched_return", lambda: ([(a["document"], a["qty"], a["value"]) for a in pk["returns"]["awaiting"]] == [(r2.name, 1, 100)],
                                                        str(pk["returns"]["awaiting"])[:300]))
    check("credited_return_not_awaiting", lambda: (r1.name not in [a["document"] for a in pk["returns"]["awaiting"]], ""))
    check("figure_sold_fifo", lambda: ((t["sold_qty"], t["sold_value"], t["sold_cost"]) == (9, 890, 780), f"{t['sold_qty']} {t['sold_value']} {t['sold_cost']}"))
    check("figure_remaining_stock_at_fifo_cost", lambda: ((t["remaining_qty"], t["remaining_cost"]) == (3, 220), f"{t['remaining_qty']} {t['remaining_cost']}"))
    check("figure_sup_pl_claims", lambda: (t["claim_total"] == 80 and [(c["invoice"], c["qty"]) for c in pk["claims"]["lines"]] == [(pr1.name, 4)],
                                           str(pk["claims"]["lines"])[:200]))
    check("figure_payments_in_window", lambda: (t["payments_total"] == 500 and [x["voucher_no"] for x in pk["payments"]["lines"] if x["voucher_type"] == "Payment Entry"] == [pe1.name],
                                                str(pk["payments"]["lines"])[:300]))
    check("cancelled_payment_never_counts", lambda: (pec.name not in json.dumps(pk), ""))
    check("payment_outside_window_left_out_of_payments", lambda: (pe0.name not in [x["voucher_no"] for x in pk["payments"]["lines"]], ""))
    check("figure_journal_against_payable", lambda: (t["journal_total"] == 30, str(t["journal_total"])))
    check("open_balance_is_the_gl_party_balance", lambda: (abs(t["open_balance"] - gl_balance(SUP)) < 0.005, f"{t['open_balance']} gl {gl_balance(SUP)}"))
    expected_b = total("Purchase Invoice", pi1.name) + total("Purchase Invoice", pi2.name) + total("Purchase Invoice", dn1.name) + total("Purchase Invoice", dn2.name) - 500 - 100 - 30
    check("open_balance_from_the_documents_and_payments", lambda: (abs(t["open_balance"] - expected_b) < 0.005, f"{t['open_balance']} expected {expected_b}"))
    check("proposed_settlement_formula", lambda: (abs(t["proposed_settlement"] - (t["open_balance"] + 200 - 100 - 80)) < 0.005
                                                  and pk["settlement"]["formula"] == "P = B + U - A - K", str(t["proposed_settlement"])))
    # D-072 change (review 11 Dec): this check reads the document-vs-ledger controls only (kind "ledger", the same four as before). The new
    # settlement controls (kind "settlement") are checked on their own just below; the worked example rightly trips claims_not_already_credited.
    check("controls_documents_match_the_ledger", lambda: (len([c for c in pk["controls"] if c.get("kind") == "ledger"]) == 4
                                                          and all(c["ok"] for c in pk["controls"] if c.get("kind") == "ledger" and c["name"] != "no_stock_revaluation_running"),
                                                          str([c for c in pk["controls"] if not c["ok"]])[:300]))
    check("review_claims_possibly_credited_flags_the_worked_example",
          lambda: ({c["name"]: c["ok"] for c in pk["controls"]}.get("claims_not_already_credited") is False and pk["settlement"].get("needs_review") is True
                   and doc.check_needed == 1, str([c for c in pk["controls"] if c.get("kind") == "settlement"])[:300]))
    check("review_other_settlement_controls_pass_on_the_worked_example",
          lambda: ({c["name"]: c["ok"] for c in pk["controls"]}.get("no_invoice_without_receipt_link") is True
                   and {c["name"]: c["ok"] for c in pk["controls"]}.get("no_tax_mixing") is True, ""))
    check("another_supplier_never_counts", lambda: (pib.name not in json.dumps(pk), ""))
    check("another_supplier_control", lambda: (as_user(OWNER, lambda: SP.preview(SUPB, season, COMPANY))["pack"]["totals"]["received_qty"] == 4, ""))
    check("cancelled_invoice_never_counts", lambda: (pi1a.name not in [b["document"] for k in ("billed", "received") for b in pk["purchases"][k]], ""))
    if other_co:
        check("another_company_never_counts", lambda: (abs(t["open_balance"] - gl_balance(SUP, COMPANY)) < 0.005 and gl_balance(SUP, other_co) == -40, ""))
        check("another_company_control", lambda: (as_user(OWNER, lambda: SP.preview(SUP, season, other_co))["pack"]["totals"]["open_balance"] == -40, ""))
    check("hash_matches_the_figures", lambda: (doc.pack_hash == SP.L.pack_hash(pk) and len(doc.pack_hash) == 64, ""))

    # ---------------------------------------------------------------- the files
    rows = frappe.get_all("File", filters={"attached_to_doctype": PACK, "attached_to_name": NAME}, fields=["name", "file_url", "file_name", "is_private", "owner"])
    tok = re.compile(r"^season-pack-[a-z0-9-]+-[0-9a-f]{32}\.(pdf|xlsx|csv)$")
    check("files_private_with_token", lambda: (len(rows) == 4 and all(r.is_private and r.file_url.startswith("/private/files/") and tok.match(r.file_name) for r in rows),
                                               str([(r.file_name, r.is_private) for r in rows])[:300]))
    check("files_owned_by_administrator", lambda: (all(r.owner == "Administrator" for r in rows), ""))
    pdf_row = [r for r in rows if r.file_url == doc.pdf][0]
    xls_row = [r for r in rows if r.file_url == doc.xlsx][0]
    check("pdf_is_a_pdf", lambda: (frappe.get_doc("File", pdf_row.name).get_content()[:4] == b"%PDF", doc.pdf_renderer))
    def excel_ok():
        b = frappe.get_doc("File", xls_row.name).get_content()
        if isinstance(b, str):
            b = b.encode()
        return (doc.excel_format == "xlsx" and b[:2] == b"PK") or (doc.excel_format == "csv" and b[:3] == b"\xef\xbb\xbf"), doc.excel_format
    check("excel_file_made", excel_ok)
    _info(f"excel format {doc.excel_format}; pdf renderer {doc.pdf_renderer}")

    # ---------------------------------------------------------------- shares and deletes: never (Administrator / the owner included)
    check("share_pack_refused", lambda: refused(lambda: frappe.share.add(PACK, NAME, user=U["acct"], flags={"ignore_share_permission": True}), "SPK_LOCKED"))
    check("share_pack_file_refused", lambda: refused(lambda: frappe.share.add("File", pdf_row.name, user=U["acct"], flags={"ignore_share_permission": True}), "SPK_LOCKED"))
    def share_control():
        frappe.share.add("Supplier", SUP, user=U["acct"], flags={"ignore_share_permission": True})
        ok = bool(frappe.db.exists("DocShare", {"share_doctype": "Supplier", "share_name": SUP, "user": U["acct"]}))
        frappe.share.remove("Supplier", SUP, U["acct"], flags={"ignore_share_permission": True})
        return ok, ""
    check("share_control_other_document", share_control)
    check("delete_pack_refused", lambda: refused(lambda: frappe.delete_doc(PACK, NAME, ignore_permissions=True), "SPK_LOCKED"))
    check("delete_pack_file_refused", lambda: refused(lambda: frappe.delete_doc("File", pdf_row.name, ignore_permissions=True), "SPK_LOCKED"))
    check("client_delete_pack_file_refused", lambda: as_user(OWNER, lambda: refused(lambda: frappe.client.delete("File", pdf_row.name))))
    check("route_rest_delete_refused", lambda: refused(lambda: SP.refuse_request(OWNER, f"/api/resource/File/{pdf_row.name}", {}, method="DELETE"), "SPK_LOCKED"))
    check("route_remove_attach_refused", lambda: refused(lambda: SP.refuse_request(OWNER, "/api/method/frappe.desk.form.utils.remove_attach",
                                                                                   {"cmd": "frappe.desk.form.utils.remove_attach", "fid": pdf_row.name, "dt": PACK, "dn": NAME}, method="POST"), "SPK_LOCKED"))
    check("route_delete_items_refused", lambda: refused(lambda: SP.refuse_request(OWNER, "/api/method/frappe.desk.reportview.delete_items",
                                                                                  {"doctype": "File", "items": json.dumps([xls_row.name])}, method="POST"), "SPK_LOCKED"))
    check("route_delete_by_url_refused", lambda: refused(lambda: SP.refuse_request(OWNER, "/api/method/frappe.client.delete",
                                                                                  {"doctype": "File", "name": pdf_row.name}, method="POST"), "SPK_LOCKED"))
    check("route_ordinary_delete_not_touched", lambda: (SP.refuse_request(OWNER, "/api/resource/File/some-other-file.pdf", {}, method="DELETE") is None, ""))
    def public_refused():
        f = frappe.get_doc("File", pdf_row.name)
        f.is_private = 0
        return refused(lambda: f.save(ignore_permissions=True), "SPK_LOCKED")
    check("make_pack_file_public_refused", public_refused)
    def move_refused():
        f = frappe.get_doc("File", pdf_row.name)
        f.attached_to_doctype, f.attached_to_name = "Supplier", SUP
        return refused(lambda: f.save(ignore_permissions=True), "SPK_LOCKED")
    check("move_pack_file_refused", move_refused)
    def attach_refused():
        f = frappe.get_doc({"doctype": "File", "file_name": f"f14-{TAG}.txt", "content": b"x", "is_private": 1, "attached_to_doctype": PACK, "attached_to_name": NAME})
        return refused(lambda: f.insert(ignore_permissions=True), "SPK_LOCKED")
    check("attach_other_file_to_pack_refused", attach_refused)
    def ordinary_file_control():
        f = frappe.get_doc({"doctype": "File", "file_name": f"f14-ctl-{TAG}.txt", "content": b"x", "is_private": 1, "attached_to_doctype": "Supplier", "attached_to_name": SUP})
        f.insert(ignore_permissions=True)
        frappe.delete_doc("File", f.name, ignore_permissions=True)
        return not frappe.db.exists("File", f.name), ""
    check("ordinary_file_delete_control", ordinary_file_control)
    frappe.db.commit()
    check("bytes_survive_refused_deletes", lambda: (frappe.get_doc("File", pdf_row.name).get_content()[:4] == b"%PDF" and frappe.db.exists("File", xls_row.name), ""))

    # ---------------------------------------------------------------- Version rows
    v_pack = frappe.get_doc({"doctype": "Version", "ref_doctype": PACK, "docname": NAME, "data": json.dumps({"changed": [["proposed_settlement", 1, 2]]})})
    v_pack.insert(ignore_permissions=True)
    v_sup = frappe.get_doc({"doctype": "Version", "ref_doctype": "Supplier", "docname": SUP, "data": json.dumps({"changed": [["supplier_name", "a", "b"]]})})
    v_sup.insert(ignore_permissions=True)
    frappe.db.commit()
    check("version_list_hidden_from_non_owner", lambda: as_user(U["sysmgr"], lambda: (not frappe.get_list("Version", filters={"ref_doctype": PACK, "docname": NAME}), "")))
    check("version_list_control_other_doctype", lambda: as_user(U["sysmgr"], lambda: (bool(frappe.get_list("Version", filters={"name": v_sup.name})), "")))
    check("version_row_refused_by_hook", lambda: as_user(U["sysmgr"], lambda: (not frappe.has_permission("Version", "read", doc=frappe.get_doc("Version", v_pack.name), user=U["sysmgr"]), "")))
    check("version_route_refused", lambda: refused(lambda: SP.refuse_request(U["sysmgr"], f"/api/resource/Version/{v_pack.name}", {})))
    check("version_route_filter_refused", lambda: refused(lambda: SP.refuse_request(U["sysmgr"], "/api/resource/Version", {"filters": json.dumps({"ref_doctype": PACK})})))
    check("version_owner_control", lambda: as_user(OWNER, lambda: (bool(frappe.get_all("Version", filters={"name": v_pack.name})), "")))
    check("pack_doctype_keeps_no_versions", lambda: (not frappe.get_meta(PACK).track_changes, ""))

    # ---------------------------------------------------------------- edits, before and after approval
    check("edit_draft_refused", lambda: refused(lambda: frappe.client.set_value(PACK, NAME, "proposed_settlement", 1), "SPK_LOCKED"))
    def insert_by_hand():
        d = frappe.get_doc({"doctype": PACK, "supplier": SUP, "season": season, "company": COMPANY, "status": "Approved", "proposed_settlement": 1})
        return refused(lambda: d.insert(ignore_permissions=True), "SPK_LOCKED")
    check("pack_by_hand_refused", insert_by_hand)
    check("approve_wrong_hash_refused", lambda: raises(lambda: as_user(OWNER, lambda: SP.approve_pack(NAME, "0" * 64)), "SPK_STALE"))
    check("approve_bad_hash_shape_refused", lambda: raises(lambda: as_user(OWNER, lambda: SP.approve_pack(NAME, "x")), "BAD_PAYLOAD"))
    def approve():
        r = as_user(OWNER, lambda: SP.approve_pack(NAME, doc.pack_hash, note=f"TEST F14 {TAG}"))
        frappe.db.commit()
        d = frappe.get_doc(PACK, NAME)
        return r["status"] == "Approved" and d.status == "Approved" and d.approved_by == OWNER, f"{r['status']} {d.approved_by}"
    check("owner_approves", approve)
    check("approval_logged", lambda: bool(frappe.db.exists("PARIS Audit Log", {"event": "season_pack_approved", "reference_name": NAME})))
    check("approve_twice_refused", lambda: raises(lambda: as_user(OWNER, lambda: SP.approve_pack(NAME, doc.pack_hash)), "SPK_DONE"))
    check("edit_after_approval_refused_client", lambda: refused(lambda: frappe.client.set_value(PACK, NAME, "proposed_settlement", 1), "SPK_LOCKED"))
    def edit_doc():
        d = frappe.get_doc(PACK, NAME)
        d.status = "Draft"
        return refused(lambda: d.save(ignore_permissions=True), "SPK_LOCKED")
    check("edit_after_approval_refused_save", edit_doc)
    def edit_in_server_flag():
        d = frappe.get_doc(PACK, NAME)
        d.open_balance = 1
        with SP._writing():
            return refused(lambda: d.save(ignore_permissions=True), "SPK_LOCKED")
    check("edit_after_approval_refused_even_inside_the_server_block", edit_in_server_flag)
    check("rename_pack_refused", lambda: raises(lambda: frappe.rename_doc(PACK, NAME, f"SPK-X{TAG}", force=True)))
    check("delete_approved_pack_refused", lambda: refused(lambda: frappe.delete_doc(PACK, NAME, ignore_permissions=True), "SPK_LOCKED"))
    frappe.db.rollback()
    check("approved_pack_unchanged", lambda: (frappe.db.get_value(PACK, NAME, ["status", "proposed_settlement"]) == ("Approved", doc.proposed_settlement), ""))
    def stale():
        p2 = as_user(OWNER, lambda: SP.generate_pack(SUP, season, COMPANY))
        frappe.db.commit()
        journal(SUP, 10, today)
        frappe.db.commit()
        ok, d = raises(lambda: as_user(OWNER, lambda: SP.approve_pack(p2["name"], p2["pack_hash"])), "SPK_STALE")
        return ok and frappe.db.get_value(PACK, p2["name"], "status") == "Draft", d
    check("approve_after_the_ledger_moved_refused", stale)
    p3 = as_user(OWNER, lambda: SP.generate_pack(SUP, season, COMPANY))
    frappe.db.commit()
    check("new_pack_shows_the_new_journal", lambda: (frappe.db.get_value(PACK, p3["name"], "journal_total") == 40, str(frappe.db.get_value(PACK, p3["name"], "journal_total"))))
    check("preview_writes_nothing", lambda: (lambda n: (as_user(OWNER, lambda: SP.preview(SUP, season, COMPANY)), frappe.db.count(PACK) == n)[1])(frappe.db.count(PACK)))
    def post_only():
        m = getattr(frappe, "allowed_http_methods_for_whitelisted_func", {})
        return list(m.get(SP.generate_pack) or []) == ["POST"] and list(m.get(SP.approve_pack) or []) == ["POST"], ""
    check("generate_and_approve_are_post_only", post_only)

    # ---------------------------------------------------------------- the owner's settings
    check("system_manager_cannot_change_settings", lambda: refused(lambda: save_settings(U["sysmgr"], spk_deduct_claims=0)))
    def sysmgr_direct():
        d = frappe.get_doc("PARIS Settings")
        d.spk_deduct_claims = 0
        return as_user(U["sysmgr"], lambda: refused(lambda: SP.validate_settings(d), "OWNER_ONLY"))
    check("system_manager_refused_by_the_guard_itself", sysmgr_direct)
    check("owner_leaves_claims_out", lambda: save_settings(OWNER, spk_deduct_claims=0))
    frappe.db.commit()
    check("settings_change_logged_with_reason", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "limit_change", "details": ["like", "%spk_deduct_claims%"],
                                                                                                         "reason": ["like", f"%{TAG}%"]}, limit=1)))
    pv = as_user(OWNER, lambda: SP.preview(SUP, season, COMPANY))["pack"]
    check("setting_changes_the_proposal", lambda: (abs(pv["totals"]["proposed_settlement"] - (pv["totals"]["open_balance"] + 200 - 100)) < 0.005
                                                   and pv["settlement"]["formula_used"] == "B + U - A", str(pv["settlement"]["formula_used"])))
    check("owner_restores_the_setting", lambda: save_settings(OWNER, spk_deduct_claims=1))
    frappe.db.commit()

    # ---------------------------------------------------------------- who sees what
    for key, code in (("cashier", "NOT_ALLOWED"), ("plain", "NOT_ALLOWED"), ("mgr1", "NOT_ALLOWED"), ("sysmgr", "NOT_ALLOWED"), ("acct", "NOT_ALLOWED")):
        check(f"{key}_refused_preview", lambda k=key, c=code: as_user(U[k], lambda: refused(lambda: SP.preview(SUP, season, COMPANY), c)))
        check(f"{key}_refused_get_pack", lambda k=key, c=code: as_user(U[k], lambda: refused(lambda: SP.get_pack(NAME), c)))
        check(f"{key}_refused_generate", lambda k=key, c=code: as_user(U[k], lambda: refused(lambda: SP.generate_pack(SUP, season, COMPANY), c)))
        check(f"{key}_list_has_no_pack", lambda k=key: no_rows(U[k], PACK, NAME))
        check(f"{key}_pack_file_closed", lambda k=key: (not frappe.has_permission("File", "read", doc=frappe.get_doc("File", pdf_row.name), user=U[k]), ""))
        check(f"{key}_file_list_has_no_pack_file", lambda k=key: no_rows(U[k], "File", pdf_row.name))
        check(f"{key}_route_file_url_refused", lambda k=key: refused(lambda: SP.refuse_request(U[k], doc.pdf, {})))
    check("acct_refused_client_get", lambda: as_user(U["acct"], lambda: refused(lambda: frappe.client.get(PACK, NAME))))
    check("owner_reads_the_pack_control", lambda: as_user(OWNER, lambda: (SP.get_pack(NAME)["status"] == "Approved" and bool(frappe.get_list(PACK, filters={"name": NAME})), "")))
    check("owner_reads_the_file_control", lambda: (frappe.has_permission("File", "read", doc=frappe.get_doc("File", pdf_row.name), user=OWNER), ""))
    rg = rule(OWNER, U["mgr1"], "SPK-VIEW", "Grant")
    rules.append(rg)
    check("branch_manager_refused_even_with_a_grant", lambda: as_user(U["mgr1"], lambda: refused(lambda: SP.get_pack(NAME), "NOT_ALLOWED")))
    check("branch_manager_with_grant_list_still_empty", lambda: no_rows(U["mgr1"], PACK, NAME))
    check("branch_manager_with_grant_route_refused", lambda: refused(lambda: SP.refuse_request(U["mgr1"], f"/api/resource/{PACK}/{NAME}", {})))
    rc = rule(OWNER, U["cashier"], "SPK-VIEW", "Grant")
    rules.append(rc)
    check("cashier_refused_even_with_a_grant", lambda: as_user(U["cashier"], lambda: refused(lambda: SP.get_pack(NAME), "NOT_ALLOWED")))
    ra = rule(OWNER, U["acct"], "SPK-VIEW", "Grant")
    rules.append(ra)
    check("owner_grants_view_to_an_accountant", lambda: as_user(U["acct"], lambda: (SP.get_pack(NAME)["name"] == NAME and bool(frappe.get_list(PACK, filters={"name": NAME})), "")))
    check("granted_accountant_reads_the_file", lambda: (frappe.has_permission("File", "read", doc=frappe.get_doc("File", pdf_row.name), user=U["acct"]), ""))
    check("granted_accountant_cannot_delete_the_file", lambda: (not frappe.has_permission("File", "delete", doc=frappe.get_doc("File", pdf_row.name), user=U["acct"]), ""))
    check("granted_view_is_not_generate", lambda: as_user(U["acct"], lambda: refused(lambda: SP.generate_pack(SUP, season, COMPANY), "NOT_ALLOWED")))
    check("granted_view_is_not_approve", lambda: as_user(U["acct"], lambda: refused(lambda: SP.approve_pack(p3["name"], p3["pack_hash"]), "NOT_ALLOWED")))
    check("granted_accountant_cannot_edit", lambda: as_user(U["acct"], lambda: refused(lambda: frappe.client.set_value(PACK, NAME, "proposed_settlement", 1))))
    check("granted_accountant_version_still_hidden", lambda: refused(lambda: SP.refuse_request(U["acct"], f"/api/resource/Version/{v_pack.name}", {})))
    drop_rule(OWNER, ra)
    rules.remove(ra)
    rk = rule(OWNER, U["acct"], "SPK-VIEW", "Ask")
    rules.append(rk)
    check("ask_rule_sends_the_request_to_the_owner", lambda: as_user(U["acct"], lambda: refused(lambda: SP.get_pack(NAME), "ASK_OWNER")))
    drop_rule(OWNER, rk)
    rules.remove(rk)
    rb = rule(OWNER, U["acct"], "SPK-VIEW", "Block")
    rules.append(rb)
    check("block_rule_refuses", lambda: as_user(U["acct"], lambda: refused(lambda: SP.get_pack(NAME), "NOT_ALLOWED")))
    check("nobody_sets_a_rule_but_the_owner", lambda: refused(lambda: rule(U["sysmgr"], U["acct"], "SPK-VIEW", "Grant"), "OWNER_ONLY"))
    check("nobody_gives_himself_a_rule", lambda: raises(lambda: rule(OWNER, OWNER, "SPK-VIEW", "Grant"), "BAD_PAYLOAD"))

    # ---------------------------------------------------------------- review of 11 Dec: BLOCKER, the debit note made from the invoice
    SUPD = make_supplier("SD")
    M4 = make_item("M4", season)
    prd = receipt(SUPD, W, [(M4, 10, 10)], add_days(today, -40), season)
    pid = invoice_from_receipt(prd.name, 10, add_days(today, -39))
    pid.insert(ignore_permissions=True)
    pid.submit()
    ra_ = return_receipt(prd.name, 2, add_days(today, -35))
    dna = debit_note_from_invoice(pid.name, 2, add_days(today, -34))
    frappe.db.commit()
    check("blocker_setup_debit_note_from_the_invoice_points_at_the_original_receipt_line",
          lambda: (dna.items[0].pr_detail == prd.items[0].name and dna.items[0].pr_detail != ra_.items[0].name, f"pr_detail={dna.items[0].pr_detail}"))
    pv = as_user(OWNER, lambda: SP.preview(SUPD, season, COMPANY))["pack"]
    tv = pv["totals"]
    _info(f"blocker full: totals {json.dumps(tv, sort_keys=True)} awaiting {pv['returns']['awaiting']} unlinked {pv['returns']['unlinked_credits']}")
    check("blocker_full_debit_note_from_the_invoice_awaiting_zero", lambda: (tv["awaiting_value"] == 0 and pv["returns"]["awaiting"] == [], str(pv["returns"]["awaiting"])[:200]))
    check("blocker_full_debit_note_not_an_unlinked_credit", lambda: (pv["returns"]["unlinked_credits"] == [], str(pv["returns"]["unlinked_credits"])[:200]))
    check("blocker_full_open_balance_is_the_gl", lambda: (tv["open_balance"] == 80 and abs(tv["open_balance"] - gl_balance(SUPD)) < 0.005, f"{tv['open_balance']} gl {gl_balance(SUPD)}"))
    check("blocker_full_proposal_counts_the_return_once", lambda: (tv["proposed_settlement"] == 80, str(tv["proposed_settlement"])))
    rb_ = return_receipt(prd.name, 3, add_days(today, -33))
    dnb = debit_note_from_invoice(pid.name, 1, add_days(today, -32))
    frappe.db.commit()
    # paris-lab merge (D-072 reason): the earlier suites on the merged site leave Repost Item Valuation entries queued (back-dated stock);
    # production's scheduler runs them every few minutes, the CI console does not. Run them as the scheduler would, so the 'clean pack' control
    # below sees a settled ledger; the provisional-while-queued rule itself is unchanged.
    from erpnext.stock.doctype.repost_item_valuation.repost_item_valuation import repost_entries as _repost_entries
    _repost_entries()
    frappe.db.commit()
    pv = as_user(OWNER, lambda: SP.preview(SUPD, season, COMPANY))["pack"]
    tv = pv["totals"]
    _info(f"blocker partial: totals {json.dumps(tv, sort_keys=True)} awaiting {pv['returns']['awaiting']}")
    check("blocker_partial_debit_note_leaves_the_remainder_awaiting",
          lambda: ([(a["document"], a["qty"], a["value"]) for a in pv["returns"]["awaiting"]] == [(rb_.name, 2, 20)], str(pv["returns"]["awaiting"])[:300]))
    check("blocker_partial_proposal", lambda: (tv["open_balance"] == 70 and tv["proposed_settlement"] == 50 and tv["credited_value"] == 30,
                                               f"B {tv['open_balance']} P {tv['proposed_settlement']} credited {tv['credited_value']}"))
    check("blocker_ledger_controls_still_pass", lambda: (all(c["ok"] for c in pv["controls"] if c.get("kind") == "ledger" and c["name"] != "no_stock_revaluation_running"),
                                                         str([c for c in pv["controls"] if not c["ok"]])[:300]))
    check("blocker_clean_pack_needs_no_review_control", lambda: (pv["settlement"].get("needs_review") is False and ctl_of(pv).get("no_tax_mixing") is True
                                                                 and ctl_of(pv).get("no_invoice_without_receipt_link") is True, str([c for c in pv["controls"] if not c["ok"]])[:300]))

    # ---------------------------------------------------------------- should-fix 2: an invoice entered without its receipt link while U > 0
    SUPN = make_supplier("SN")
    M6 = make_item("M6", season)
    receipt(SUPN, W, [(M6, 4, 50)], add_days(today, -30), season)
    pin = frappe.get_doc({"doctype": "Purchase Invoice", "supplier": SUPN, "company": COMPANY, "update_stock": 0, "set_posting_time": 1,
                          "posting_date": str(add_days(today, -29)), "due_date": str(add_days(today, -29)),
                          "items": [{"item_code": M6, "qty": 4, "rate": 50, "price_list_rate": 50, "paris_season": season}]})
    no_tax(pin).insert(ignore_permissions=True)
    pin.submit()
    frappe.db.commit()
    pn = as_user(OWNER, lambda: SP.preview(SUPN, season, COMPANY))["pack"]
    check("unlinked_invoice_with_unbilled_flags_review",
          lambda: (pn["totals"]["unbilled_value"] == 200 and [b["document"] for b in pn["purchases"]["billed_without_receipt"]] == [pin.name]
                   and ctl_of(pn).get("no_invoice_without_receipt_link") is False and pn["settlement"].get("needs_review") is True and pn["check_needed"] is True,
                   f"U {pn['totals']['unbilled_value']} {ctl_of(pn)}"))

    # ---------------------------------------------------------------- should-fix 5: a taxed case
    SUPT = make_supplier("ST")
    M5 = make_item("M5", season)
    try:
        taxed_receipt(SUPT, W, [(M5, 5, 100)], add_days(today, -25), season)
        frappe.db.commit()
        taxed_ok = True
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        taxed_ok = False
        _info(f"taxed receipt not made: {_err(e)}")
    check("tax_setup_taxed_receipt_made", lambda: (taxed_ok, ""))
    if taxed_ok:
        ptx = as_user(OWNER, lambda: SP.preview(SUPT, season, COMPANY))["pack"]
        check("tax_unbilled_shown_with_tax", lambda: (ptx["totals"]["unbilled_value"] == 500 and ptx["totals"].get("unbilled_value_with_tax") == 570,
                                                      f"{ptx['totals']['unbilled_value']} {ptx['totals'].get('unbilled_value_with_tax')}"))
        check("tax_mixing_flags_review", lambda: (ctl_of(ptx).get("no_tax_mixing") is False and ptx["settlement"].get("needs_review") is True, str(ctl_of(ptx))))

    # ---------------------------------------------------------------- the season of a return line is the receipt line's, never the item's
    W_SEASON = None
    for _i in range(40):
        y = 2050 + secrets.randbelow(49)
        if not frappe.db.exists("PARIS Season", f"Winter {y}"):
            W_SEASON = frappe.get_doc({"doctype": "PARIS Season", "season_type": "Winter", "year": y, "season_name": f"Winter {y}",
                                       "start_date": str(add_days(today, -60)), "end_date": str(add_days(today, 30)), "enabled": 1}).insert(ignore_permissions=True).name
            break
    SUPS = make_supplier("SS")
    M7 = make_item("M7", W_SEASON)
    prs = receipt(SUPS, W, [(M7, 6, 20)], add_days(today, -24), season)
    rs1 = return_receipt(prs.name, 1, add_days(today, -23))
    from erpnext.controllers.sales_and_purchase_return import make_return_doc
    rs2 = make_return_doc("Purchase Receipt", prs.name)
    for it in rs2.items:
        it.qty, it.received_qty, it.rejected_qty, it.paris_season = -1, -1, 0, None
    rs2.set_posting_time = 1
    rs2.posting_date = str(add_days(today, -22))
    no_tax(rs2).insert(ignore_permissions=True)
    rs2.submit()
    frappe.db.commit()
    _info(f"return line seasons: copied {frappe.db.get_value('Purchase Receipt Item', {'parent': rs1.name}, 'paris_season')}, "
          f"blanked then {frappe.db.get_value('Purchase Receipt Item', {'parent': rs2.name}, 'paris_season')}; item {W_SEASON}; receipt {season}")
    pss = as_user(OWNER, lambda: SP.preview(SUPS, season, COMPANY))["pack"]
    psw = as_user(OWNER, lambda: SP.preview(SUPS, W_SEASON, COMPANY))["pack"]
    check("return_season_from_the_receipt_line", lambda: (pss["totals"]["returned_qty"] == 2 and psw["totals"]["returned_qty"] == 0,
                                                          f"{pss['totals']['returned_qty']} / {psw['totals']['returned_qty']}"))
    check("return_season_ledger_control_passes", lambda: (ctl_of(pss).get("returned_qty_documents_vs_ledger") is True, str(ctl_of(pss))))

    # ---------------------------------------------------------------- should-fix 3: approval only the day of the pack and before any new entry
    pD = as_user(OWNER, lambda: SP.generate_pack(SUPD, season, COMPANY))
    frappe.db.commit()
    tomorrow = add_days(today, 1)
    try:
        later = payment(SUPD, pid.name, 5, tomorrow).name
        later_how = "payment"
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"a payment dated tomorrow was not accepted ({_err(e)}); a journal entry dated tomorrow instead")
        later = journal(SUPD, 5, tomorrow)
        later_how = "journal"
    frappe.db.commit()
    _info(f"later {later_how} {later} dated {tomorrow}")
    rowD = frappe.db.get_value(PACK, pD["name"], ["as_of", "payments_from", "payments_to"], as_dict=True)
    check("later_payment_is_not_seen_by_the_recompute", lambda: (SP.L.pack_hash(SP.compute(SUPD, season, COMPANY, rowD.payments_from, rowD.payments_to, as_of=rowD.as_of))
                                                                 == pD["pack_hash"], "the old guard alone would approve"))
    check("approve_after_a_later_payment_refused", lambda: raises(lambda: as_user(OWNER, lambda: SP.approve_pack(pD["name"], pD["pack_hash"])), "posted after"))
    check("approve_after_a_later_payment_left_draft", lambda: (frappe.db.get_value(PACK, pD["name"], "status") == "Draft", ""))
    pE = as_user(OWNER, lambda: SP.generate_pack(SUPD, season, COMPANY))
    frappe.db.set_value(PACK, pE["name"], "as_of", str(add_days(today, -1)), update_modified=False)
    frappe.db.commit()
    check("approve_a_pack_not_of_today_refused", lambda: raises(lambda: as_user(OWNER, lambda: SP.approve_pack(pE["name"], pE["pack_hash"])), "not today"))
    pF = as_user(OWNER, lambda: SP.generate_pack(SUPD, season, COMPANY))
    frappe.db.commit()
    check("approve_today_with_no_later_entry_control", lambda: (as_user(OWNER, lambda: SP.approve_pack(pF["name"], pF["pack_hash"]))["status"] == "Approved", ""))
    frappe.db.commit()

    # ---------------------------------------------------------------- should-fix 4: a granted accountant and another company's pack
    check("company_setup_other_company_made", lambda: (bool(other_co), str(other_co)))
    if other_co:
        po = as_user(OWNER, lambda: SP.generate_pack(SUP, season, other_co))
        frappe.db.commit()
        OTHER = po["name"]
        other_pdf = frappe.db.get_value(PACK, OTHER, "pdf")
        other_file = frappe.db.get_value("File", {"attached_to_doctype": PACK, "attached_to_name": OTHER, "file_url": other_pdf}, "name")
        drop_rule(OWNER, rb)
        rules.remove(rb)
        for act in ("SPK-VIEW", "SPK-APPROVE"):
            rules.append(rule(OWNER, U["acct"], act, "Grant"))
        _info(f"default company {frappe.db.get_single_value('Global Defaults', 'default_company')}; other pack {OTHER} of {other_co}")
        check("company_granted_accountant_reads_his_company_pack_control", lambda: as_user(U["acct"], lambda: (SP.get_pack(NAME)["name"] == NAME, "")))
        check("company_granted_accountant_get_pack_other_company_refused", lambda: as_user(U["acct"], lambda: refused(lambda: SP.get_pack(OTHER), "NOT_YOUR_COMPANY")))
        check("company_granted_accountant_approve_other_company_refused",
              lambda: as_user(U["acct"], lambda: refused(lambda: SP.approve_pack(OTHER, po["pack_hash"]), "NOT_YOUR_COMPANY")))
        check("company_granted_accountant_other_pack_not_listed", lambda: no_rows(U["acct"], PACK, OTHER))
        check("company_granted_accountant_client_get_other_refused", lambda: as_user(U["acct"], lambda: refused(lambda: frappe.client.get(PACK, OTHER))))
        check("company_granted_accountant_other_pack_file_closed",
              lambda: (not frappe.has_permission("File", "read", doc=frappe.get_doc("File", other_file), user=U["acct"]), ""))
        check("company_granted_accountant_other_pack_file_not_listed", lambda: no_rows(U["acct"], "File", other_file))
        check("company_granted_accountant_route_other_pack_refused",
              lambda: refused(lambda: SP.refuse_request(U["acct"], f"/api/resource/{PACK}/{OTHER}", {}), "NOT_YOUR_COMPANY"))
        check("company_granted_accountant_route_own_pack_control", lambda: (SP.refuse_request(U["acct"], f"/api/resource/{PACK}/{NAME}", {}) is None, ""))
        check("company_owner_reads_other_company_pack_control", lambda: as_user(OWNER, lambda: (SP.get_pack(OTHER)["name"] == OTHER, "")))
        check("company_approve_other_pack_still_draft", lambda: (frappe.db.get_value(PACK, OTHER, "status") == "Draft", ""))

    # ---------------------------------------------------------------- reports over the packs (Report Builder / query report): made now, run below
    rep_rb = frappe.get_doc({"doctype": "Report", "report_name": f"TEST F14 RB {TAG}", "ref_doctype": PACK, "report_type": "Report Builder",
                             "is_standard": "No", "module": "PARIS ERP",
                             "json": json.dumps({"columns": [["name", PACK], ["proposed_settlement", PACK]]})}).insert(ignore_permissions=True).name
    rep_ctl = frappe.get_doc({"doctype": "Report", "report_name": f"TEST F14 RBS {TAG}", "ref_doctype": "Supplier", "report_type": "Report Builder",
                              "is_standard": "No", "module": "PARIS ERP", "json": json.dumps({"columns": [["name", "Supplier"]]})}).insert(ignore_permissions=True).name
    rep_q = None
    try:
        rep_q = frappe.get_doc({"doctype": "Report", "report_name": f"TEST F14 Q {TAG}", "ref_doctype": "Supplier", "report_type": "Query Report",
                                "is_standard": "No", "module": "PARIS ERP",
                                "query": "select name, proposed_settlement from `tabPARIS Season Pack`"}).insert(ignore_permissions=True).name
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"query report not made: {_err(e)}")
    frappe.db.commit()
    if other_co:
        check("report_over_the_packs_refused_for_a_granted_accountant", lambda: refused(lambda: SP.refuse_request(
            U["acct"], "/api/method/frappe.desk.query_report.run", {"report_name": rep_rb}), "NOT_ALLOWED"))
    check("report_over_the_packs_owner_control", lambda: (SP.refuse_request(OWNER, "/api/method/frappe.desk.query_report.run", {"report_name": rep_rb}) is None, ""))

    # ---------------------------------------------------------------- D-036: an owner designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        check("d036_owner_designated_for_this_block", lambda: bool(OW.owner_account()))
        check("d036_administrator_refused_preview", lambda: refused(lambda: SP.preview(SUP, season, COMPANY), "COMPANY_FIGURES"))
        check("d036_administrator_refused_get_pack", lambda: refused(lambda: SP.get_pack(NAME), "COMPANY_FIGURES"))
        check("d036_administrator_refused_approve", lambda: refused(lambda: SP.approve_pack(p3["name"], p3["pack_hash"]), "COMPANY_FIGURES"))
        check("d036_administrator_route_resource_refused", lambda: refused(lambda: SP.refuse_request("Administrator", f"/api/resource/{PACK}/{NAME}", {}), "COMPANY_FIGURES"))
        check("d036_administrator_route_list_refused", lambda: refused(lambda: SP.refuse_request("Administrator", "/api/method/frappe.client.get_list", {"doctype": PACK}), "COMPANY_FIGURES"))
        check("d036_administrator_route_file_refused", lambda: refused(lambda: SP.refuse_request("Administrator", doc.pdf, {}), "COMPANY_FIGURES"))
        check("d036_administrator_route_file_encoded_refused", lambda: refused(lambda: SP.refuse_request("Administrator", doc.pdf.replace("/files/", "/files//./").replace("-", "%2D"), {}),
                                                                               "COMPANY_FIGURES"))
        check("d036_system_manager_refused", lambda: as_user(U["sysmgr"], lambda: refused(lambda: SP.get_pack(NAME), "COMPANY_FIGURES")))
        check("d036_administrator_report_builder_run_refused", lambda: refused(lambda: SP.refuse_request("Administrator", "/api/method/frappe.desk.query_report.run",
                                                                                                        {"report_name": rep_rb}, method="POST"), "COMPANY_FIGURES"))
        check("d036_administrator_report_builder_cmd_refused", lambda: refused(lambda: SP.refuse_request("Administrator", "/",
                                                                                                        {"cmd": "frappe.desk.query_report.run", "report_name": rep_rb}), "COMPANY_FIGURES"))
        check("d036_administrator_prepared_report_refused", lambda: refused(lambda: SP.refuse_request(
            "Administrator", "/api/method/frappe.core.doctype.prepared_report.prepared_report.make_prepared_report", {"report_name": rep_rb}), "COMPANY_FIGURES"))
        check("d036_administrator_reportview_get_refused", lambda: refused(lambda: SP.refuse_request("Administrator", "/api/method/frappe.desk.reportview.get",
                                                                                                     {"doctype": PACK, "fields": json.dumps(["name"])}), "COMPANY_FIGURES"))
        check("d036_administrator_reportview_export_refused", lambda: refused(lambda: SP.refuse_request("Administrator", "/api/method/frappe.desk.reportview.export_query",
                                                                                                        {"doctype": PACK, "file_format_type": "Excel"}), "COMPANY_FIGURES"))
        check("d036_report_on_another_doctype_not_touched_control", lambda: (SP.refuse_request("Administrator", "/api/method/frappe.desk.query_report.run",
                                                                                                 {"report_name": rep_ctl}) is None, ""))
        if rep_q:
            check("d036_administrator_query_report_sql_refused", lambda: refused(lambda: SP.refuse_request("Administrator", "/api/method/frappe.desk.query_report.run",
                                                                                                          {"report_name": rep_q}), "COMPANY_FIGURES"))
        _info(f"Administrator get_list of the packs with an owner designated: {len(frappe.get_list(PACK, limit=5))} row(s) (q_pack)")
        if not had_owner:
            check("d036_owner_positive_control", lambda: as_user(U["owner_t"], lambda: (SP.get_pack(NAME)["name"] == NAME, "")))
            check("d036_owner_route_control", lambda: (SP.refuse_request(U["owner_t"], f"/api/resource/{PACK}/{NAME}", {}) is None, ""))
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f14_runtime", "exec"), {"__name__": "__paris_f14__"})

print("INFO paris_f14 end of script", flush=True)
