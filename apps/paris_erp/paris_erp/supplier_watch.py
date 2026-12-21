"""F13 (D-083) تنبيهات الموردين: (a) a supplier price change alert, (b) supplier returns awaiting a credit note.

(a) When a purchase invoice / purchase receipt line's price per stock unit differs from the last purchase from the same supplier (same item,
else the same supplier code, else the same style) by more than the owner's percent (default 5), the line is flagged on the document
(paris_price_alert, paris_price_alert_note) and a PARIS Supplier Alert row lists old rate, new rate, difference and quantity impact; on posting
the owner is alerted in the app and a WhatsApp message (a count, no figures) is queued Pending, never sent. What is compared:
supplier_watch_logic (company currency, per stock unit, net of discounts, valuation taxes included; the transaction currency too when both
are the same foreign currency). Posting is never blocked unless the owner switches 'require approval' on; then no route submits an
unapproved line (doc.submit, frappe.client.submit, insert as submitted, bulk / import submit: all run before_submit), the approval is bound to
the exact figures of the exact document line (an edit, an amendment, a rename voids it) and a landed cost voucher that raises a receipt's unit
cost by more than the percent needs it too.
(b) Every day (07:40) and on demand: returns to a supplier (submitted Purchase Receipt returns) with no debit note made from them and no credit
note matched by hand after N days (owner setting, default 14) get an alert row with value and age; the owner is alerted with a count.

Who sees what (fixed guards first; D-097 rules decide inside them, never open them):
- the owner: everything, with figures;
- Guest, a D-036 account (Administrator or a non-accountant System Manager once an owner is designated), a cashier: nothing;
- price and landed cost rows only for a user who sees purchase cost (cost_guard.sees_cost: never branch staff);
- a branch-restricted user only rows of his own branches (a row without a branch is chain-wide: not his);
then SUP-ALERT-VIEW (default Accounts Manager), SUP-APPROVE-PRICE (default nobody: the owner), SUP-MATCH-CREDIT and SUP-RUN (default Accounts
Manager). A non-owner never approves a document he made or last changed. The settings are the owner's alone (limits.py: a fresh reason,
logged before / after; a step-up in enforce mode)."""
import hashlib

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, get_datetime, getdate, now_datetime

from paris_erp import branch as B
from paris_erp import clock
from paris_erp import cost_guard
from paris_erp import permission_rules as PR
from paris_erp import supplier_watch_logic as L

DT = "PARIS Supplier Alert"
PI, PR_DT, LCV, JE = "Purchase Invoice", "Purchase Receipt", "Landed Cost Voucher", "Journal Entry"
VIEW_ROLES = ("System Manager", "PARIS Owner", "Accounts Manager", "Accounts User", "Purchase Manager", "Purchase User", B.MANAGER_ROLE)
DEFAULT_VIEW = ("Accounts Manager",)
DEFAULT_APPROVE = ()                    # the owner only, until he gives it to someone
DEFAULT_MATCH = ("Accounts Manager",)
DEFAULT_RUN = ("Accounts Manager",)
# D-099 (Michael): the old / new price note of a purchase document only for people allowed to see cost, decided per person by the owner (D-097).
# Default = cost_guard.sees_cost (the back-office cost readers); fixed: PARIS cashiers and branch managers never, the owner / Administrator always.
DEFAULT_NOTE = cost_guard.COST_READERS
ACTIONS = {"SUP-ALERT-VIEW": DEFAULT_VIEW, "SUP-APPROVE-PRICE": DEFAULT_APPROVE, "SUP-MATCH-CREDIT": DEFAULT_MATCH, "SUP-RUN": DEFAULT_RUN,
           "SUP-PRICE-NOTE": DEFAULT_NOTE}
CASHIER_ROLE = "PARIS Cashier"
FIGURES = ("old_rate", "new_rate", "difference", "difference_percent", "qty_impact", "value", "matched", "remaining")
BASE_FIELDS = ("name", "kind", "status", "supplier", "item_code", "basis", "compared_in", "branch", "document_type", "document_name", "document_row",
               "last_document_type", "last_document_name", "stock_qty", "posted", "approved_by", "approved_on", "return_receipt", "return_date",
               "age_days", "credit_voucher_type", "credit_voucher_name", "creation")
HISTORY_DAYS = 730
HISTORY_LIMIT = 1           # Fable review: the newest row PER BASIS (a shared limit across bases could hide the item's own last purchase)


# ================================================================ who sees what
def _owner_view(user):
    from paris_erp.owner import is_owner, owner_account

    return is_owner(user) or (user == "Administrator" and not owner_account())


def _decision(user, action):
    """The strictest of the owner's rules for this person over his branches (a Block or Ask on any branch applies). (decision, branch)."""
    order = ("Grant", "Ask", "Block")
    roles = ACTIONS[action]
    best = (PR.decide(user, action, roles), None)
    for b in sorted(B.user_branches(user) or []) if B.is_restricted(user) else []:
        d = PR.decide(user, action, roles, b)
        if order.index(d) > order.index(best[0]):
            best = (d, b)
    return best


def viewer(user=None):
    from paris_erp import blind, cost_guard

    user = user or frappe.session.user
    if _owner_view(user):
        return {"user": user, "owner": True, "may_view": True, "fixed_out": False, "chain": True, "branches": set(), "sees_cost": True}
    roles = set(frappe.get_roles(user))
    fixed_out = (user in ("Guest", "Administrator") or blind.owner_only_figures(user)
                 or (CASHIER_ROLE in roles and B.MANAGER_ROLE not in roles))
    may = not fixed_out and _decision(user, "SUP-ALERT-VIEW")[0] == "Grant"
    chain = not B.is_restricted(user)
    branches = set(B.user_branches(user)) if (not chain and B.MANAGER_ROLE in roles) else set()
    return {"user": user, "owner": False, "may_view": may, "fixed_out": fixed_out, "chain": chain, "branches": branches,
            "sees_cost": cost_guard.sees_cost(user)}


def _note_fixed(user):
    """None: the owner's rule decides; True / False: a fixed answer no rule changes (D-099)."""
    from paris_erp import cost_guard
    from paris_erp.owner import is_owner

    if user == "Administrator" or is_owner(user):
        return True
    if not user or user == "Guest" or set(frappe.get_roles(user)) & set(cost_guard.STAFF_ROLES):
        return False
    return None


def sees_price_note(user=None):
    """D-099: may this person read the old / new price of a supplier price alert on a purchase document (no side effect)."""
    user = user or frappe.session.user
    fixed = _note_fixed(user)
    return fixed if fixed is not None else PR.decide(user, "SUP-PRICE-NOTE", DEFAULT_NOTE) == "Grant"


@frappe.whitelist(methods=["GET"])
def price_note(doctype: str, name: str):
    """D-099: the old and new price of each flagged line of a Purchase Invoice / Receipt (the document itself carries no figure).
    Fixed guards first, then the person must read the document, then the owner's rule SUP-PRICE-NOTE (Ask: [ASK_OWNER], Block: [PRICE_NOTE])."""
    if doctype not in (PI, PR_DT):
        frappe.throw(_("[BAD_DOCTYPE] The supplier price note exists on purchase invoices and receipts only."), frappe.ValidationError)
    user = frappe.session.user
    what = _("Viewing the supplier's old price on a purchase document")
    fixed = _note_fixed(user)
    if fixed is False:
        frappe.throw(_("[PRICE_NOTE] {0}: not open to you.").format(what), frappe.PermissionError)
    frappe.has_permission(doctype, "read", doc=name, throw=True)
    if fixed is None:
        PR.require("SUP-PRICE-NOTE", DEFAULT_NOTE, what, reference=(doctype, name), code="PRICE_NOTE")
    keys = [k for k in cstr(frappe.db.get_value(doctype, name, "paris_price_alert_keys")).split(",") if k]
    rows = frappe.get_all(DT, filters={"alert_key": ["in", keys], "document_type": doctype, "document_name": name,
                                       "status": ["not in", ["Superseded", "Cancelled"]]},
                          fields=["item_code", "basis", "old_rate", "new_rate", "difference_percent", "status", "document_row"]) if keys else []
    rows.sort(key=lambda r: cint(r.document_row))
    findings = [{"item_code": r.item_code, "basis": r.basis, "old_rate": flt(r.old_rate), "new_rate": flt(r.new_rate),
                 "percent": r.difference_percent, "approved": r.status == "Approved"} for r in rows]
    return {"note": L.document_note(findings, settings()["require_approval"])}


def query_conditions(user=None, doctype=None):
    v = viewer(user)
    if v["owner"]:
        return ""
    if not v["may_view"]:
        return "1=0"
    conds = []
    if not v["sees_cost"]:
        conds.append(f"`tabPARIS Supplier Alert`.`kind` = {frappe.db.escape(L.RETURN_KIND)}")
    if not v["chain"]:
        allowed = B._in_list(sorted(v["branches"]))
        if not allowed:
            return "1=0"
        conds.append(f"`tabPARIS Supplier Alert`.`branch` in ({allowed})")
    return " and ".join(conds)


def has_permission(doc, ptype=None, user=None, **kwargs):
    if ptype not in (None, "read", "select", "report"):
        return False             # nobody writes, deletes, prints, e-mails, shares or exports a row
    user = user or frappe.session.user
    if isinstance(doc, str):
        doc = frappe.get_doc(DT, doc)
    return L.visible({"kind": doc.get("kind"), "branch": doc.get("branch")}, viewer(user))


def _gate(v, action, what, branch=None, reference=None):
    """Fixed guards, then the owner's rule for this action (Ask: [ASK_OWNER], Block: [PERMISSION])."""
    if v["owner"]:
        return
    if v["fixed_out"]:
        frappe.throw(_("[PERMISSION] {0}: not open to you.").format(what), frappe.PermissionError)
    PR.require(action, ACTIONS[action], what, branch=branch if branch is not None else _decision(v["user"], action)[1], reference=reference,
               code="PERMISSION")


def _in_scope(v, row_branch):
    return v["owner"] or v["chain"] or (bool(row_branch) and row_branch in v["branches"])


# ================================================================ the rows: written by the server only
def validate_row(doc, method=None):
    if not doc.is_new() or not frappe.flags.get("paris_supplier_writer"):
        frappe.throw(_("[SUPPLIER_ALERT_LOCKED] Supplier alert rows are written by the server only and never changed by hand."),
                     frappe.PermissionError)


def refuse_change(doc, *args, **kwargs):
    frappe.throw(_("[SUPPLIER_ALERT_LOCKED] Supplier alert rows are never deleted or renamed."), frappe.PermissionError)


def guard_share(doc, method=None):
    """DocShare validate: Frappe opens a shared document whatever its has_permission hook says; a supplier alert is never shared."""
    if doc.get("share_doctype") == DT:
        frappe.throw(_("[SUPPLIER_NO_SHARE] A supplier alert is not shared; the owner gives access with a permission rule."),
                     frappe.PermissionError)


def _upsert(payload):
    """The row for this alert key: the existing one (a Superseded one opens again: the same figures are back), else a new Open row."""
    have = frappe.db.get_value(DT, {"alert_key": payload["alert_key"]}, ["name", "status"], as_dict=True)
    if have:
        if have.status == "Superseded":
            frappe.db.set_value(DT, have.name, "status", "Open", update_modified=False)
        return have.name
    doc = frappe.get_doc(dict(payload, doctype=DT, status=payload.get("status") or "Open"))
    doc.flags.ignore_permissions = doc.flags.ignore_links = doc.flags.ignore_mandatory = True
    frappe.flags.paris_supplier_writer = True
    try:
        frappe.db.savepoint("paris_supplier_row")
        doc.insert()
        return doc.name
    except frappe.DuplicateEntryError:
        frappe.db.rollback(save_point="paris_supplier_row")
        return frappe.db.get_value(DT, {"alert_key": payload["alert_key"]}, "name")
    finally:
        frappe.flags.paris_supplier_writer = False


def _alert_owner(msg, doctype=None, name=None):
    """In-app alert and one WhatsApp message queued Pending (never sent); the same text within the hour once."""
    from paris_erp.owner import owner_account

    if not msg:
        return None
    owner = owner_account() or "Administrator"
    subject = frappe.utils.escape_html(msg)[:140]
    if frappe.db.exists("Notification Log", {"for_user": owner, "subject": subject, "creation": [">", frappe.utils.add_to_date(None, hours=-1)]}):
        return None
    try:
        frappe.db.savepoint("paris_supplier_alert")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "subject": subject, "document_type": doctype,
                            "document_name": name})
        n.flags.ignore_permissions = True
        n.insert()
        phone = frappe.db.get_value("User", owner, "mobile_no") or "(no phone on file)"
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": owner, "message": msg[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
        return m.name
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_supplier_alert")
        frappe.log_error(title="paris_erp supplier watch owner alert", message=str(exc)[:300])
        return None


# ================================================================ settings
def _raw_settings():
    """The stored values, missing = None (read_settings then uses the default): get_single_value reads a missing row as 0."""
    rows = frappe.db.sql("select `field`, `value` from `tabSingles` where `doctype` = 'PARIS Settings' and `field` in %(f)s",
                         {"f": tuple(L.settings_fields())}, as_dict=True)
    stored = {r.field: r.value for r in rows}
    return {f: stored.get(f) for f in L.settings_fields()}


def settings():
    return L.read_settings(_raw_settings())


def validate_settings(doc, method=None):
    """PARIS Settings validate (after limits.validate_settings, which asks a fresh reason and logs before / after for these fields)."""
    from paris_erp import limits
    from paris_erp.owner import owner_account

    if limits._skip():
        return
    raw = _raw_settings()
    changed = [f for f in L.settings_fields() if limits._differs(raw.get(f), doc.get(f))]
    if not changed:
        return
    if not _owner_view(frappe.session.user):          # the owner; Administrator only while no owner is designated (D-033)
        frappe.throw(_("[OWNER_ONLY] Only the owner changes the supplier alert settings ({0}).").format(", ".join(changed)), frappe.PermissionError)
    from paris_erp import access_control as AC

    if owner_account() and AC.mode() == "enforce" and not AC._owner_himself():
        AC._refuse_direct("AC-STEPUP", "change of the supplier alert settings", why="owner session required")
    for f in changed:
        if doc.get(f) in (None, ""):
            doc.set(f, L.DEFAULTS[f])          # a blank is the default, never "off"
            continue
        try:
            doc.set(f, L.check_setting(f, doc.get(f)))
        except ValueError as exc:
            frappe.throw(_("[BAD_PAYLOAD] {0}").format(str(exc)), frappe.ValidationError)


# ================================================================ (a) the price alert
def _history(doc, codes, exclude, limit=None):
    """Submitted, non-return purchase lines from this supplier for these items, newest first (whatever their date: a backdated document
    cannot hide behind an older price). Asked once per basis (item, supplier code, style)."""
    if not codes:
        return []
    return frappe.db.sql(
        """select * from (
             select 'Purchase Invoice' as `dt`, p.`name` as `parent`, i.`item_code`, i.`base_net_amount`, i.`item_tax_amount`, i.`stock_qty`,
                    i.`net_rate`, i.`conversion_factor`, p.`currency`, p.`posting_date`, p.`posting_time`, p.`creation`
             from `tabPurchase Invoice Item` i join `tabPurchase Invoice` p on p.`name` = i.`parent`
             where p.`docstatus` = 1 and p.`is_return` = 0 and p.`supplier` = %(s)s and p.`company` = %(c)s and i.`item_code` in %(items)s
               and p.`name` not in %(ex)s and i.`stock_qty` > 0
             union all
             select 'Purchase Receipt' as `dt`, p.`name` as `parent`, i.`item_code`, i.`base_net_amount`, i.`item_tax_amount`, i.`stock_qty`,
                    i.`net_rate`, i.`conversion_factor`, p.`currency`, p.`posting_date`, p.`posting_time`, p.`creation`
             from `tabPurchase Receipt Item` i join `tabPurchase Receipt` p on p.`name` = i.`parent`
             where p.`docstatus` = 1 and p.`is_return` = 0 and p.`supplier` = %(s)s and p.`company` = %(c)s and i.`item_code` in %(items)s
               and p.`name` not in %(ex)s and i.`stock_qty` > 0
           ) h order by `posting_date` desc, `posting_time` desc, `creation` desc limit %(lim)s""",
        {"s": doc.supplier, "c": doc.company, "items": tuple(sorted(codes)), "ex": tuple(exclude) or ("",), "lim": cint(limit or HISTORY_LIMIT)},
        as_dict=True)


def _reference(doc, bases, exclude, cache):
    """(basis, row) of the last purchase: the item's own first, then the same supplier code, then the same style; one query per basis."""
    for basis in L.BASES:
        codes = bases.get(basis) or set()
        if not codes:
            continue
        key = (basis, tuple(sorted(codes)))
        if key not in cache:
            cache[key] = _history(doc, codes, exclude)
        if cache[key]:
            return basis, cache[key][0]
    return None, None


def _last_document(doc):
    """The newest submitted, non-return purchase document from this supplier with goods on it (for the extras on the document), with its
    (extras, goods); None when there is none."""
    rows = frappe.db.sql(
        """select * from (
             select 'Purchase Invoice' as `dt`, `name`, `posting_date`, `posting_time`, `creation` from `tabPurchase Invoice`
             where `docstatus` = 1 and `is_return` = 0 and `supplier` = %(s)s and `company` = %(c)s and `name` != %(ex)s
             union all
             select 'Purchase Receipt' as `dt`, `name`, `posting_date`, `posting_time`, `creation` from `tabPurchase Receipt`
             where `docstatus` = 1 and `is_return` = 0 and `supplier` = %(s)s and `company` = %(c)s and `name` != %(ex)s
           ) h order by `posting_date` desc, `posting_time` desc, `creation` desc limit 5""",
        {"s": doc.supplier, "c": doc.company, "ex": doc.name or ""}, as_dict=True)
    for r in rows:
        extras, goods = _stored_extras(r.dt, r.name)
        if goods > 0:
            return frappe._dict(r, extras=extras, goods=goods)
    return None


def _extras_of(taxes, lines):
    """(extras, goods) in the company currency: extras = charges of category Total (added, less deducted) + lines of non-stock items or
    without an item; goods = the other lines (valuation charges are already in each line's cost)."""
    charges = 0.0
    for t in taxes or []:
        if t.get("category") == "Total":
            amt = flt(t.get("base_tax_amount_after_discount_amount"))
            charges += -amt if t.get("add_deduct_tax") == "Deduct" else amt
    codes = {ln.get("item_code") for ln in lines or [] if ln.get("item_code")}
    stock = set(frappe.get_all("Item", filters={"name": ["in", list(codes)], "is_stock_item": 1}, pluck="name")) if codes else set()
    goods = extra_lines = 0.0
    for ln in lines or []:
        if ln.get("item_code") in stock:
            goods += flt(ln.get("base_net_amount"))
        else:
            extra_lines += flt(ln.get("base_net_amount"))
    return charges + extra_lines, goods


def _stored_extras(dt, name):
    taxes = frappe.get_all("Purchase Taxes and Charges", filters={"parent": name, "parenttype": dt},
                           fields=["category", "add_deduct_tax", "base_tax_amount_after_discount_amount"])
    lines = frappe.get_all(f"{dt} Item", filters={"parent": name, "parenttype": dt}, fields=["item_code", "base_net_amount"])
    return _extras_of(taxes, lines)


def _same_code(item, supplier):
    rows = frappe.db.sql(
        """select distinct s2.`parent` from `tabItem Supplier` s1 join `tabItem Supplier` s2
             on s2.`supplier_part_no` = s1.`supplier_part_no` and s2.`supplier` = s1.`supplier` and s2.`parenttype` = 'Item'
           where s1.`parent` = %(i)s and s1.`parenttype` = 'Item' and s1.`supplier` = %(s)s and ifnull(s1.`supplier_part_no`, '') != ''""",
        {"i": item, "s": supplier})
    return {r[0] for r in rows}


def _same_style(item):
    tmpl = frappe.db.get_value("Item", item, "variant_of")
    if not tmpl:
        return set()
    return set(frappe.get_all("Item", filters={"variant_of": tmpl}, pluck="name")) | {tmpl}


def _key(*parts):
    return hashlib.sha1("|".join(cstr(p) for p in parts).encode()).hexdigest()


def _created(doc):
    return cstr(get_datetime(doc.creation) if doc.get("creation") else "")[:19]


def _charges_payload(doc, s, extras, goods):
    last = _last_document(doc)
    if not last:
        return None
    f = L.charges_finding(extras, goods, last.extras, last.goods, s["percent"])
    if not f:
        return None
    lines = doc.get("items") or []
    fp = L.fingerprint({"doctype": doc.doctype, "name": doc.name, "creation": _created(doc), "row": "charges", "supplier": doc.supplier,
                        "company": doc.company, "extras": extras, "goods": goods, "old": f["old_rate"], "last": last.name})
    return {"kind": "Price Change", "supplier": doc.supplier, "item_code": None, "basis": "charges", "compared_in": f["compared_in"],
            "branch": doc.get("set_warehouse") or (lines[0].get("warehouse") if lines else None), "document_type": doc.doctype,
            "document_name": doc.name, "document_row": "charges", "last_document_type": last.dt, "last_document_name": last.name, "stock_qty": 0,
            "made_by": doc.owner or frappe.session.user, "changed_by": frappe.session.user, "old_rate": f["old_rate"], "new_rate": f["new_rate"],
            "difference": f["difference"], "difference_percent": f["percent"], "qty_impact": f["qty_impact"], "fingerprint": fp,
            "alert_key": _key(doc.doctype, doc.name, "charges", fp)}


def _line_payloads(doc, s):
    """Fable review: a document marked is_return is checked too (only lines going back, with a negative quantity, are skipped);
    one reference query per basis; a currency switch is flagged; the extras on the document (charges of category Total, non-stock lines)
    are compared with the last purchase document and are part of every line's approval fingerprint."""
    if doc.docstatus == 2 or not doc.get("supplier"):
        return []
    lines = L.lines_to_check(doc.get("items") or [])
    extras, goods = _extras_of(doc.get("taxes"), doc.get("items"))
    out = []
    charges = _charges_payload(doc, s, extras, goods) if doc.get("items") else None
    if charges:
        out.append(charges)
    if not lines:
        return out
    bases = {}
    for ln in lines:
        if ln.item_code not in bases:
            bases[ln.item_code] = {"item": {ln.item_code}, "supplier code": _same_code(ln.item_code, doc.supplier), "style": _same_style(ln.item_code)}
    cache = {}
    exclude = [doc.name] if doc.name else []
    for ln in lines:
        new = L.unit_costs({"base_net_amount": ln.base_net_amount, "item_tax_amount": ln.item_tax_amount, "stock_qty": ln.stock_qty,
                            "net_rate": ln.net_rate, "conversion_factor": ln.conversion_factor, "currency": doc.currency})
        basis, row = _reference(doc, bases[ln.item_code], exclude, cache)
        if not row:
            continue
        old = L.unit_costs(row)
        f = L.finding(new, old, s["percent"], ln.stock_qty)
        if not f:
            continue
        fp = L.fingerprint({"doctype": doc.doctype, "name": doc.name, "creation": _created(doc), "row": ln.idx, "item": ln.item_code,
                            "supplier": doc.supplier, "company": doc.company, "currency": doc.currency, "conversion_rate": flt(doc.conversion_rate),
                            "base": new["base"], "txn": new["txn"], "stock_qty": flt(ln.stock_qty), "uom": ln.uom, "cf": flt(ln.conversion_factor),
                            "old": f["old_rate"], "basis": basis, "last": row["parent"], "extras": round(extras, 2), "goods": round(goods, 2)})
        out.append({"kind": "Price Change", "supplier": doc.supplier, "item_code": ln.item_code, "basis": basis, "compared_in": f["compared_in"],
                    "branch": ln.get("warehouse") or doc.get("set_warehouse"), "document_type": doc.doctype, "document_name": doc.name,
                    "document_row": cstr(ln.idx), "last_document_type": row["dt"], "last_document_name": row["parent"], "stock_qty": flt(ln.stock_qty),
                    "made_by": doc.owner or frappe.session.user, "changed_by": frappe.session.user, "old_rate": f["old_rate"],
                    "new_rate": f["new_rate"], "difference": f["difference"], "difference_percent": f["percent"], "qty_impact": f["qty_impact"],
                    "fingerprint": fp, "alert_key": _key(doc.doctype, doc.name, ln.idx, fp)})
    return out


def _landed_payloads(doc, s):
    """A landed cost voucher: each receipt line's unit cost with every landed cost (this voucher's share included) against the line's own
    purchase price; above the percent it needs the owner's approval while 'require approval' is on (freight cannot carry a price rise)."""
    out = []
    for it in doc.get("items") or []:
        rdt = it.get("receipt_document_type")
        if rdt not in (PI, PR_DT) or not it.get("purchase_receipt_item"):
            continue
        line = frappe.db.get_value(f"{rdt} Item", it.purchase_receipt_item, ["base_net_amount", "item_tax_amount", "landed_cost_voucher_amount",
                                                                               "stock_qty", "warehouse", "parent"], as_dict=True)
        if not line or flt(line.stock_qty) <= 0:
            continue
        rec = frappe.db.get_value(rdt, line.parent, ["supplier", "docstatus"], as_dict=True) or frappe._dict()
        qty = flt(line.stock_qty)
        own = (flt(line.base_net_amount) + flt(line.item_tax_amount)) / qty
        landed = own + (flt(line.landed_cost_voucher_amount) + flt(it.applicable_charges)) / qty
        f = L.compare({"base": landed, "txn": 0, "currency": None}, {"base": own, "txn": 0, "currency": None}, s["percent"], qty)
        if not f:
            continue
        fp = L.fingerprint({"doctype": doc.doctype, "name": doc.name, "creation": _created(doc), "row": it.idx, "item": it.item_code,
                            "receipt": line.parent, "receipt_row": it.purchase_receipt_item, "charges": flt(it.applicable_charges), "base": landed,
                            "own": own, "stock_qty": qty})
        out.append({"kind": "Landed Cost", "supplier": rec.supplier, "item_code": it.item_code, "basis": "item", "compared_in": f["compared_in"],
                    "branch": line.warehouse, "document_type": doc.doctype, "document_name": doc.name, "document_row": cstr(it.idx),
                    "last_document_type": rdt, "last_document_name": line.parent, "stock_qty": qty, "made_by": doc.owner or frappe.session.user,
                    "changed_by": frappe.session.user, "old_rate": f["old_rate"], "new_rate": f["new_rate"], "difference": f["difference"],
                    "difference_percent": f["percent"], "qty_impact": f["qty_impact"], "fingerprint": fp,
                    "alert_key": _key(doc.doctype, doc.name, it.idx, fp)})
    return out


def _payloads(doc, s=None):
    s = s or settings()
    if doc.doctype == LCV:
        return _landed_payloads(doc, s) if s["require_approval"] and doc.docstatus != 2 else []
    return _line_payloads(doc, s)


def _approved(key):
    return frappe.db.get_value(DT, {"alert_key": key}, "status") == "Approved"


def _sync(doc, payloads):
    """Write the current findings; an Open row of this document whose figures are no longer current is Superseded."""
    keys = set()
    for p in payloads:
        _upsert(p)
        keys.add(p["alert_key"])
    if doc.name:
        for r in frappe.get_all(DT, filters={"document_type": doc.doctype, "document_name": doc.name, "status": "Open", "kind": ["in", L.COST_KINDS]},
                                fields=["name", "alert_key"]):
            if r.alert_key not in keys:
                frappe.db.set_value(DT, r.name, "status", "Superseded", update_modified=False)


def doc_validate(doc, method=None):
    if doc.docstatus == 2:
        return
    s = settings()
    payloads = _payloads(doc, s)
    _sync(doc, payloads)
    if doc.doctype in (PI, PR_DT):
        findings = [dict(p, percent=p["difference_percent"], approved=_approved(p["alert_key"])) for p in payloads]
        doc.paris_price_alert = 1 if findings else 0
        doc.paris_price_alert_note = L.flag_note(findings, s["require_approval"]) or None       # D-099: no figure on the document
        doc.paris_price_alert_keys = ",".join(p["alert_key"] for p in payloads) or None
        if findings and not getattr(frappe.local, "paris_sw_told", None) == doc.name:
            frappe.local.paris_sw_told = doc.name
            frappe.msgprint(_("Supplier price alert: {0} line(s) differ from the last purchase from this supplier by more than {1}%.").format(
                len(findings), s["percent"]), indicator="orange", alert=True)


def doc_before_submit(doc, method=None):
    s = settings()
    if not s["require_approval"]:
        return
    payloads = _payloads(doc, s)
    waiting = [p for p in payloads if not _approved(p["alert_key"])]
    if not waiting:
        return
    _defer({"payloads": payloads, "doctype": doc.doctype, "name": doc.name, "count": len(waiting)})
    from paris_erp import audit_log

    audit_log.defer("supplier_price_blocked", doc.doctype, doc.name, reason=f"{len(waiting)} line(s) need the owner's approval",
                    details={"lines": [p["document_row"] for p in waiting]}, extra={"outcome": "refused"})
    frappe.throw(_("[SUP_PRICE_APPROVAL] {0}: {1} line(s) changed price against the last purchase from this supplier and need the owner's "
                   "approval before posting (Supplier Alerts).").format(doc.name, len(waiting)), frappe.ValidationError)


def doc_on_submit(doc, method=None):
    payloads = _payloads(doc)
    for p in payloads:
        name = frappe.db.get_value(DT, {"alert_key": p["alert_key"]}, "name") or _upsert(p)
        if name:
            frappe.db.set_value(DT, name, "posted", 1, update_modified=False)
    told = [p for p in payloads if not _approved(p["alert_key"])]
    if told:
        _alert_owner(L.price_message(doc.name, len(told)), doc.doctype, doc.name)


def doc_closed(doc, method=None):
    """on_cancel / on_trash: the open alerts of this document are closed (an approval stays on record)."""
    if not doc.name:
        return
    for name in frappe.get_all(DT, filters={"document_type": doc.doctype, "document_name": doc.name, "status": "Open"}, pluck="name"):
        frappe.db.set_value(DT, name, "status", "Cancelled", update_modified=False)


# ---------------------------------------------------------------- a refused submit: its rows and the owner's alert survive the rollback
def _defer(item):
    if not getattr(frappe.local, "request", None) and not frappe.flags.in_test:
        try:
            # Fable review: a job gets the document's name only (its arguments are stored in the queue): it recomputes the figures
            frappe.enqueue("paris_erp.supplier_watch.write_pending", queue="short", enqueue_after_commit=False,
                           items=[{"doctype": item.get("doctype"), "name": item.get("name"), "count": cint(item.get("count"))}])
        except Exception as exc:  # noqa: BLE001
            frappe.log_error(title="paris_erp supplier watch: blocked submit not recorded", message=str(exc)[:300])
        return
    pend = getattr(frappe.local, "paris_supplier_pending", None)
    if pend is None:
        pend = frappe.local.paris_supplier_pending = []
    pend.append(item)


def write_pending(items):
    for it in items or []:
        payloads = it.get("payloads")
        if payloads is None and it.get("doctype") in (PI, PR_DT, LCV) and it.get("name") and frappe.db.exists(it["doctype"], it["name"]):
            payloads = _payloads(frappe.get_doc(it["doctype"], it["name"]))
        for p in payloads or []:
            _upsert(p)
        _alert_owner(L.price_message(it.get("name"), it.get("count"), blocked=True), it.get("doctype"), it.get("name"))


def flush_pending(response=None, request=None):
    """after_request (and by hand in a test): the rows and the owner's alert of the submits refused in this request, after the rollback."""
    pend = getattr(frappe.local, "paris_supplier_pending", None)
    if not pend:
        return
    frappe.local.paris_supplier_pending = []
    try:
        write_pending(pend[:20])
        frappe.db.commit()  # nosemgrep: the record of a refused submit survives the refusal
    except Exception:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp supplier watch: blocked submit not recorded")


# ---------------------------------------------------------------- the owner's approval
def _pre_gate(v, action, what):
    """Before any lookup: refused unless the owner's rules grant this action somewhere (chain-wide or on one of his branches); the exact
    branch is checked again once the row is known."""
    roles = ACTIONS[action]
    if PR.decide(v["user"], action, roles) == "Grant":
        return
    for b in sorted(B.user_branches(v["user"]) or []) if B.is_restricted(v["user"]) else []:
        if PR.decide(v["user"], action, roles, b) == "Grant":
            return
    PR.require(action, roles, what, code="PERMISSION")


def _touched(row, user):
    """Four eyes (Fable review): the document's maker or last editor, whoever wrote the figures of this alert (made_by / changed_by), or
    anyone with a saved change on the document (its Version history) never approves it; an unchanged re-save by a colleague hides nothing."""
    from paris_erp.owner import same_user

    made = frappe.db.get_value(row.document_type, row.document_name, ["owner", "modified_by"], as_dict=True) or frappe._dict()
    if any(same_user(u, user) for u in (made.owner, made.modified_by, row.get("made_by"), row.get("changed_by")) if u):
        return True
    return bool(frappe.db.exists("Version", {"ref_doctype": row.document_type, "docname": row.document_name, "owner": user}))


@frappe.whitelist(methods=["POST"])
def approve_price(alert: str, reason: str):
    from paris_erp import audit_log
    from paris_erp import reason as RQ

    frappe.only_for(VIEW_ROLES)
    v = viewer()
    what = _("Approving a supplier price change")
    if not v["owner"]:                      # Fable review: the permission before any lookup (no answer tells whether a name exists)
        if v["fixed_out"] or not v["sees_cost"]:
            frappe.throw(_("[PERMISSION] Approving a supplier price: not open to you."), frappe.PermissionError)
        _pre_gate(v, "SUP-APPROVE-PRICE", what)
    row = frappe.db.get_value(DT, alert, ["name", "kind", "status", "branch", "document_type", "document_name", "alert_key", "made_by",
                                          "changed_by"], as_dict=True) if isinstance(alert, str) else None
    if not row or row.kind not in L.COST_KINDS:
        frappe.throw(_("[BAD_PAYLOAD] No such price alert."), frappe.ValidationError)
    if not v["owner"]:
        if not _in_scope(v, row.branch):
            frappe.throw(_("[PERMISSION] Approving a supplier price: not open to you."), frappe.PermissionError)
        PR.require("SUP-APPROVE-PRICE", DEFAULT_APPROVE, what, branch=row.branch, reference=(DT, row.name), code="PERMISSION")
        if _touched(row, v["user"]):
            frappe.throw(_("[PERMISSION] Nobody approves a price on a document he made or changed."), frappe.PermissionError)
    RQ.check(reason, 10, _("Approving a supplier price change"), DT, row.name)
    if row.status != "Open":
        frappe.throw(_("[STALE] This alert is {0}: approve the current one.").format(row.status), frappe.ValidationError)
    doc = frappe.get_doc(row.document_type, row.document_name) if frappe.db.exists(row.document_type, row.document_name) else None
    if doc is None:
        frappe.throw(_("[STALE] The document of this alert no longer exists."), frappe.ValidationError)
    if doc.docstatus == 0 and row.alert_key not in {p["alert_key"] for p in _payloads(doc)}:
        frappe.db.set_value(DT, row.name, "status", "Superseded", update_modified=False)
        frappe.throw(_("[STALE] The document changed since this alert: approve the current one."), frappe.ValidationError)
    frappe.db.set_value(DT, row.name, {"status": "Approved", "approved_by": v["user"], "approved_on": now_datetime(), "approval_reason": reason},
                        update_modified=False)
    audit_log.log("supplier_price_approved", DT, row.name, reason=reason, details={"document": f"{row.document_type} {row.document_name}"})
    return {"name": row.name, "status": "Approved"}


# ================================================================ (b) returns awaiting a credit note
def _credit_data(today):
    since = add_days(today, -HISTORY_DAYS)
    returns = frappe.db.sql(
        """select p.`name`, p.`supplier`, p.`posting_date`, p.`base_net_total`, p.`set_warehouse`,
                  (select i.`warehouse` from `tabPurchase Receipt Item` i where i.`parent` = p.`name` and i.`parenttype` = 'Purchase Receipt'
                   order by i.`idx` limit 1) as `item_warehouse`
           from `tabPurchase Receipt` p
           where p.`is_return` = 1 and p.`docstatus` = 1 and p.`posting_date` between %(since)s and %(today)s""",
        {"since": since, "today": today}, as_dict=True)
    linked = {r.ret: flt(r.amt) for r in frappe.db.sql(
        """select i.`purchase_receipt` as `ret`, sum(abs(i.`base_net_amount`)) as `amt`
           from `tabPurchase Invoice Item` i join `tabPurchase Invoice` p on p.`name` = i.`parent`
             join `tabPurchase Receipt` r on r.`name` = i.`purchase_receipt`
           where p.`docstatus` = 1 and p.`is_return` = 1 and p.`supplier` = r.`supplier` and r.`is_return` = 1 and r.`docstatus` = 1
             and r.`posting_date` >= %(since)s
           group by i.`purchase_receipt`""", {"since": since}, as_dict=True)}
    claimed = set(frappe.get_all(DT, filters={"kind": L.RETURN_KIND, "claim_key": ["is", "set"]}, pluck="return_receipt"))
    rows = [{"name": r.name, "supplier": r.supplier, "posting_date": getdate(r.posting_date), "value": abs(flt(r.base_net_total)),
             "branch": r.item_warehouse or r.set_warehouse} for r in returns]
    return rows, linked, claimed


def _reopen_claim(name, why):
    from paris_erp import audit_log

    frappe.db.set_value(DT, name, {"status": "Open", "claim_key": None, "credit_voucher_type": None, "credit_voucher_name": None, "matched": 0,
                                   "resolved_by": None, "resolution_reason": None}, update_modified=False)
    audit_log.log("supplier_credit_unmatched", DT, name, reason=why, details={"why": why})


def _drop_dead_claims():
    """Fable review B2: a return matched by hand to a voucher that is no longer posted (cancelled, deleted, never submitted) awaits again."""
    for r in frappe.get_all(DT, filters={"kind": L.RETURN_KIND, "claim_key": ["is", "set"]}, fields=["name", "credit_voucher_type", "credit_voucher_name"],
                            limit_page_length=0):
        ok = r.credit_voucher_type in (PI, JE, PR_DT) and r.credit_voucher_name and frappe.db.get_value(
            r.credit_voucher_type, r.credit_voucher_name, "docstatus") == 1
        if not ok:
            _reopen_claim(r.name, f"credit note {r.credit_voucher_type} {r.credit_voucher_name} is no longer posted")
        elif r.credit_voucher_type == PR_DT and _billed_lines(r.credit_voucher_name):
            # PILOT-GATE (F13): replacement goods that were billed later are paid for: they no longer settle the return
            _reopen_claim(r.name, f"replacement goods billed: {r.credit_voucher_type} {r.credit_voucher_name}")


def _billed_lines(receipt):
    return frappe.db.sql("""select count(*) from `tabPurchase Invoice Item` i join `tabPurchase Invoice` p on p.`name` = i.`parent`
                            where i.`purchase_receipt` = %s and p.`docstatus` = 1""", (receipt,))[0][0]


def voucher_cancelled(doc, method=None):
    """Journal Entry / Purchase Invoice on_cancel: a return this voucher cleared by hand awaits its credit note again."""
    for name in frappe.get_all(DT, filters={"kind": L.RETURN_KIND, "claim_key": f"{doc.doctype}|{doc.name}"}, pluck="name"):
        _reopen_claim(name, f"credit note {doc.doctype} {doc.name} cancelled")


def check_credit_notes(day=None):
    """The daily check: a row for each return newly due, the rows of returns now covered resolved; the owner alerted with a count.
    Returns the names of the new rows."""
    today = getdate(day or clock.today())
    s = settings()
    _drop_dead_claims()
    rows, linked, claimed = _credit_data(today)
    due = L.awaiting(rows, linked, claimed, s["days"], today)
    have = {r.return_receipt: r for r in frappe.get_all(DT, filters={"kind": L.RETURN_KIND}, fields=["name", "return_receipt", "status", "claim_key"],
                                                         limit_page_length=0)}
    new = []
    for r in due:
        h = have.get(r["name"])
        figures = {"age_days": r["age"], "value": r["value"], "matched": r["matched"], "remaining": r["remaining"]}
        if h:
            if h.status == "Resolved" and not h.claim_key:     # its debit note was cancelled: open again
                figures["status"] = "Open"
            if h.status in ("Open", "Resolved") and not h.claim_key:
                frappe.db.set_value(DT, h.name, figures, update_modified=False)
            continue
        name = _upsert(dict(figures, kind=L.RETURN_KIND, supplier=r["supplier"], return_receipt=r["name"], return_date=r["posting_date"],
                            branch=r["branch"], document_type=PR_DT, document_name=r["name"], alert_key=_key("return", r["name"])))
        if name:
            new.append(name)
    left = {r["name"]: r for r in rows}
    for ret, h in have.items():
        if h.status != "Open":
            continue
        r = left.get(ret)
        in_window = r is not None
        submitted = in_window or frappe.db.get_value(PR_DT, ret, "docstatus") == 1
        covered = in_window and (ret in claimed or round(abs(r["value"]) - abs(flt(linked.get(ret))), 2) <= L.ROUND_TOLERANCE)
        why = L.close_reason(in_window, submitted, covered)      # a return older than the window stays awaiting (Fable review)
        if why:
            frappe.db.set_value(DT, h.name, {"status": "Resolved", "resolution_reason": why, "matched": flt(linked.get(ret)), "remaining": 0},
                                update_modified=False)
    if new:
        _alert_owner(L.credit_message(len(new), s["days"]), DT, None)
    return new


def scheduled():
    from paris_erp import audit_log

    new = check_credit_notes()
    audit_log.log("supplier_credit_check", DT, None, reason=f"{len(new)} new", details={"new": len(new)})
    frappe.db.commit()  # nosemgrep: a scheduled job commits its own work


def _live_rows(v):
    today = clock.today()
    s = settings()
    rows, linked, claimed = _credit_data(today)
    due = L.awaiting(rows, linked, claimed, s["days"], today)
    alerts = {r.return_receipt: r.name for r in frappe.get_all(DT, filters={"kind": L.RETURN_KIND, "status": "Open"}, fields=["name", "return_receipt"],
                                                               limit_page_length=0)}
    out = []
    for r in due:
        if not L.visible({"kind": L.RETURN_KIND, "branch": r["branch"]}, v):
            continue
        row = {"return_receipt": r["name"], "supplier": r["supplier"], "return_date": str(r["posting_date"]), "age": r["age"], "branch": r["branch"],
               "alert": alerts.get(r["name"])}
        if v["sees_cost"]:
            row.update({"value": r["value"], "matched": r["matched"], "remaining": r["remaining"]})
        out.append(row)
    return out, s


@frappe.whitelist(methods=["GET"])
def awaiting_credit_notes():
    frappe.only_for(VIEW_ROLES)
    v = viewer()
    if not v["may_view"]:
        _gate(v, "SUP-ALERT-VIEW", _("Viewing the returns awaiting a credit note"))
        frappe.throw(_("[PERMISSION] The returns awaiting a credit note are not open to you."), frappe.PermissionError)
    rows, s = _live_rows(v)
    return {"rows": rows, "days": s["days"]}


def _voucher_amount(voucher_type, voucher_name, supplier, company):
    """(amount, None) a submitted debit note / credit note gives back from this supplier in this company, or (None, why). Fable review B3:
    a journal entry counts by its NET debit to the supplier, never with a Bank / Cash leg (a payment) or a row allocated against an
    invoice or order."""
    if voucher_type == PI:
        d = frappe.db.get_value(PI, voucher_name, ["docstatus", "is_return", "supplier", "company", "base_net_total"], as_dict=True)
        if not d or d.docstatus != 1 or not cint(d.is_return) or d.supplier != supplier:
            return None, "not a submitted debit note from this supplier"
        if d.company != company:
            return None, "another company"
        return abs(flt(d.base_net_total)), None
    if voucher_type == JE:
        d = frappe.db.get_value(JE, voucher_name, ["docstatus", "company"], as_dict=True)
        if not d or d.docstatus != 1:
            return None, "not a submitted journal entry"
        if d.company != company:
            return None, "another company"
        rows = frappe.db.sql("""select a.`account`, ac.`account_type`, a.`party_type`, a.`party`, a.`debit`, a.`credit`, a.`reference_type`,
                                       a.`reference_name`
                                from `tabJournal Entry Account` a left join `tabAccount` ac on ac.`name` = a.`account`
                                where a.`parent` = %(p)s and a.`parenttype` = 'Journal Entry'""", {"p": voucher_name}, as_dict=True)
        return L.journal_credit(rows, supplier)
    return None, "not a credit note"


def _replacement_amount(receipt_name, ret):
    """PILOT-GATE (F13): replacement goods for a return: an unbilled receipt of the same supplier (supplier_watch_logic.replacement_amount)."""
    r = frappe.db.get_value(PR_DT, receipt_name, ["docstatus", "is_return", "supplier", "company", "posting_date", "base_net_total", "per_billed"],
                            as_dict=True)
    if not r:
        return None, "not a receipt"
    r["billed_lines"] = _billed_lines(receipt_name)
    return L.replacement_amount(r, {"supplier": ret.supplier, "company": ret.company, "posting_date": getdate(ret.posting_date)})


@frappe.whitelist(methods=["POST"])
def match_credit_note(return_receipt: str, voucher_type: str, voucher_name: str, reason: str):
    """A credit note received outside the system's link (a journal entry, or a debit note not made from the return) matched by hand to one
    return: once only (one voucher never clears two returns), same supplier, at least the amount still open, with a reason, logged."""
    from paris_erp import audit_log
    from paris_erp import reason as RQ

    frappe.only_for(VIEW_ROLES)
    v = viewer()
    what = _("Matching a supplier credit note to a return")
    if not v["owner"]:                      # Fable review: fixed guards (sees_cost: D-095 (2)) and the rule before any lookup
        if v["fixed_out"] or not v["sees_cost"]:
            frappe.throw(_("[PERMISSION] Matching a credit note: not open to you."), frappe.PermissionError)
        _pre_gate(v, "SUP-MATCH-CREDIT", what)
    ret = frappe.db.get_value(PR_DT, return_receipt, ["name", "supplier", "company", "is_return", "docstatus", "posting_date", "base_net_total",
                                                      "set_warehouse"], as_dict=True) if isinstance(return_receipt, str) else None
    if not ret or not cint(ret.is_return) or ret.docstatus != 1:
        frappe.throw(_("[BAD_PAYLOAD] Not a submitted return to a supplier."), frappe.ValidationError)
    branch = frappe.db.get_value("Purchase Receipt Item", {"parent": ret.name, "parenttype": PR_DT}, "warehouse", order_by="idx asc") or ret.set_warehouse
    if not v["owner"]:
        if v["fixed_out"] or not _in_scope(v, branch):
            frappe.throw(_("[PERMISSION] Matching a credit note: not open to you."), frappe.PermissionError)
        PR.require("SUP-MATCH-CREDIT", DEFAULT_MATCH, what, branch=branch, reference=(PR_DT, ret.name), code="PERMISSION")
    RQ.check(reason, 10, _("Matching a supplier credit note"), PR_DT, ret.name)
    if voucher_type not in (PI, JE, PR_DT) or not isinstance(voucher_name, str) or not voucher_name:
        frappe.throw(_("[BAD_VOUCHER] A credit note is a submitted debit note (Purchase Invoice return) or Journal Entry, or the receipt of "
                       "replacement goods (Purchase Receipt, never billed)."), frappe.ValidationError)
    if voucher_type == PR_DT:            # PILOT-GATE (F13): the supplier sent goods instead of a credit note
        amount, why = _replacement_amount(voucher_name, ret)
    else:
        amount, why = _voucher_amount(voucher_type, voucher_name, ret.supplier, ret.company)
    if amount is None:
        frappe.throw(_("[BAD_VOUCHER] This voucher is not a submitted credit note from this supplier in this company ({0}).").format(why),
                     frappe.ValidationError)
    claim = f"{voucher_type}|{voucher_name}"
    used_by_link = voucher_type == PI and frappe.db.exists("Purchase Invoice Item", {"parent": voucher_name, "parenttype": PI,
                                                                                     "purchase_receipt": ["is", "set"]})
    if used_by_link or frappe.db.exists(DT, {"claim_key": claim}):
        frappe.throw(_("[ALREADY_MATCHED] {0} {1} already clears a return.").format(voucher_type, voucher_name), frappe.ValidationError)
    rows, linked, claimed = _credit_data(clock.today())
    if ret.name in claimed:
        frappe.throw(_("[ALREADY_MATCHED] This return is already matched to a credit note."), frappe.ValidationError)
    value = abs(flt(ret.base_net_total))
    remaining = round(value - flt(linked.get(ret.name)), 2)
    if amount < remaining - L.ROUND_TOLERANCE:
        frappe.throw(_("[BAD_VOUCHER] The credit note is less than what the return still awaits."), frappe.ValidationError)
    name = _upsert({"kind": L.RETURN_KIND, "supplier": ret.supplier, "return_receipt": ret.name, "return_date": ret.posting_date, "branch": branch,
                    "document_type": PR_DT, "document_name": ret.name, "alert_key": _key("return", ret.name), "value": value,
                    "age_days": (clock.today() - getdate(ret.posting_date)).days})
    try:
        frappe.db.savepoint("paris_supplier_claim")
        frappe.db.set_value(DT, name, {"status": "Resolved", "claim_key": claim, "credit_voucher_type": voucher_type, "credit_voucher_name": voucher_name,
                                       "resolved_by": v["user"], "resolution_reason": reason, "matched": amount, "remaining": 0}, update_modified=False)
    except frappe.DuplicateEntryError:
        frappe.db.rollback(save_point="paris_supplier_claim")
        frappe.throw(_("[ALREADY_MATCHED] {0} {1} already clears a return.").format(voucher_type, voucher_name), frappe.ValidationError)
    audit_log.log("supplier_credit_matched", DT, name, reason=reason, details={"return": ret.name, "voucher": claim})
    return {"name": name, "status": "Resolved"}


@frappe.whitelist(methods=["POST"])
def run_credit_check():
    frappe.only_for(("System Manager", "PARIS Owner") + DEFAULT_RUN)
    v = viewer()
    _gate(v, "SUP-RUN", _("Running the supplier credit note check"))
    new = check_credit_notes()
    return {"new": len(new)} if v["owner"] else {"done": True}


# ================================================================ the list screen (تنبيهات الموردين)
@frappe.whitelist(methods=["GET"])
def supplier_alerts(status: str = "Open", kind: str | None = None):
    frappe.only_for(VIEW_ROLES)
    v = viewer()
    if not v["may_view"]:
        _gate(v, "SUP-ALERT-VIEW", _("Viewing the supplier alerts"))
        frappe.throw(_("[PERMISSION] The supplier alerts are not open to you."), frappe.PermissionError)
    filters = {}
    if status and status != "All":
        filters["status"] = status
    if kind:
        if kind not in L.KINDS:
            frappe.throw(_("[BAD_PAYLOAD] Unknown kind."), frappe.ValidationError)
        filters["kind"] = kind
    fields = list(BASE_FIELDS) + (list(FIGURES) if v["sees_cost"] else [])
    rows = frappe.get_list(DT, filters=filters, fields=fields, order_by="creation desc", limit_page_length=500)
    for r in rows:
        r["basis_label"] = L.BASIS_AR.get(r.get("basis"), r.get("basis"))
        if not v["sees_cost"]:
            for f in FIGURES:
                r.pop(f, None)
    return rows


# ================================================================ every route (before_request): D-036
def refuse_request(user, path, fd):
    """Frappe skips has_permission hooks for Administrator: once an owner is designated, a request that names this doctype is refused to
    him and to a non-owner System Manager without an accounting role (form, REST, print, export, frappe.client, report view)."""
    from paris_erp import blind

    if not user or user == "Guest" or _owner_view(user):
        return None
    fd = fd or {}
    named = blind._doctypes_named(fd) | {blind._doctype_of(path or "", fd)}
    if fd.get("parent") == DT:
        named.add(DT)
    if DT in named and blind.owner_only_figures(user):
        frappe.throw(_("[PERMISSION] The supplier alerts are not open to you."), frappe.PermissionError)
    return None


def before_request():
    request = getattr(frappe.local, "request", None)
    if request is None:
        return
    try:
        user = frappe.session.user
    except AttributeError:
        return
    path = getattr(request, "path", "") or ""
    fd = frappe.local.form_dict or {}
    if path.startswith(("/api/", "/printview", "/app/")) or fd.get("cmd"):
        refuse_request(user, path, fd)


def after_auth():
    """An API key / token request is authenticated after before_request: the same guard then (as blind.after_auth)."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()
