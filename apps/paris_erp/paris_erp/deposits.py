"""F21 CUSTOMER DEPOSITS AND RESERVATIONS (العربون والحجوزات, owner decision D-084). The rules are in deposit_logic.py; this is the Frappe side.

Design (docs/features/F21.md):
- take(): at the counter, in the cashier's own open shift, a customer leaves a deposit for pieces of the shift's branch. The pieces are RESERVED
  there (reservations.py: never more than the branch's stock minus every reservation, deposits and online orders, read with locks). The price is
  the branch's price list rate at that moment (never a price sent by the client) and stays the deposit's price. The money is ERPNext's own
  customer ADVANCE: a Payment Entry (Receive, unallocated) into the mode of payment's account, counted in the shift's expected cash
  (drawer.drawer_extras).
- pickup(): in the deposit's own branch only, in the cashier's own open shift: ONE Sales Invoice (update stock, the deposit's customer and
  prices); the rest is a second advance Payment Entry into the shift; both are allocated on the invoice through ERPNext's advances (its own
  reconciliation links them: the deposit is applied once, its unallocated amount becomes 0). The deposit stops reserving at the same moment the
  invoice takes the stock out.
- cancel(): by the deposit's own branch (a person of that branch) or the owner, never a chain-wide non-owner; a reason; the refund follows the
  owner's rule (PARIS Settings, owner only, step-up): Full refund / Keep a percentage / No refund. Another amount within the deposit needs
  DEP-REFUND-OVERRIDE (default: the owner only); more than the deposit is refused for everyone. The refund is a Payment Entry (Pay) out of an open
  shift of the branch; the kept part is a Journal Entry from the customer to the owner's kept-deposits income account. Every cancel is logged.
- The deposit's own entries (advance, rest, refund, kept part, invoice) are never cancelled or changed on their own ([DEP_LEDGER]); no other
  invoice may allocate them ([DEP_API_ONLY]); a counter sale cannot take reserved pieces ([RESERVED]).
- Overdue pickups: a daily job alerts the owner and the branch managers once per deposit and queues the customer's reminder (PARIS WhatsApp
  Message, Pending, never sent here; number, branch and date only).
- The customer's phone is stored hidden (a Password field: never in a list, a get, a report, an export or the Customer record) and read only
  through contact() by who may (D-097 DEP-CONTACT, own branch), each read logged.
- Who may do what is the owner's per-person choice (D-097, permission_rules): ACTIONS are the defaults. Branch isolation is never configurable;
  D-036: Administrator and a non-accountant System Manager see nothing of it once an owner is designated (route guard + query conditions)."""
import json

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, getdate, now_datetime

from paris_erp import branch as B
from paris_erp import clock
from paris_erp import deposit_logic as L
from paris_erp import permission_rules as PR
from paris_erp import reservations as RV
from paris_erp import settings_read

DT = "PARIS Deposit"
ITEM_DT = "PARIS Deposit Item"
DTS = (DT, ITEM_DT)
CASHIER = "PARIS Cashier"
ACCOUNTANTS = ("Accounts Manager", "Accounts User")
# D-097: the actions of this feature and their DEFAULT roles; the owner changes them per person (PARIS Permission Rule)
ACTIONS = {
    "DEP-VIEW": (B.MANAGER_ROLE, CASHIER) + ACCOUNTANTS + ("System Manager",),
    "DEP-TAKE": (B.MANAGER_ROLE, CASHIER),               # take a deposit and reserve (in one's own open shift)
    "DEP-PICKUP": (B.MANAGER_ROLE, CASHIER),             # hand the pieces over: the sale, the deposit applied
    "DEP-CANCEL": (B.MANAGER_ROLE,),                     # cancel: releases the pieces, refunds by the owner's rule
    "DEP-REFUND-OVERRIDE": (),                           # refund another amount than the rule (within the deposit): the owner only by default
    "DEP-CONTACT": (B.MANAGER_ROLE,),                    # read the customer's phone
}
LOCKED = ("customer", "customer_name", "branch", "company", "pos_profile", "pickup_date", "deposit_amount", "total_amount", "mode_of_payment",
          "payment_entry", "pos_opening_entry", "taken_by", "price_list", "client_uuid")
SETTING_FIELDS = ("deposit_refund_rule", "deposit_keep_percent", "deposit_forfeit_account")
READ_TYPES = (None, "read", "select", "print")
PICKUP_FLAG = "paris_deposit_pickup"


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _allowed(action, user=None, branch=None):
    return PR.decide(user or frappe.session.user, action, ACTIONS[action], branch) == "Grant"


def _require(action, what, branch=None, ref=None):
    return PR.require(action, ACTIONS[action], what, branch=branch, reference=ref)


def _locked(what):
    frappe.local.message_log = []
    frappe.throw(_("[DEP_LOCKED] {0}: a deposit changes only through its actions (take, pickup, cancel).").format(what),
                 frappe.PermissionError, title=_("PARIS deposits"))


def _in_scope(user, branch):
    return (not B.is_restricted(user)) or (bool(branch) and branch in B.user_branches(user))


def _require_scope(user, branch):
    if not _in_scope(user, branch):
        frappe.throw(_("[NOT_YOUR_BRANCH] A deposit of another branch."), frappe.PermissionError)


def _is_owner(user):
    from paris_erp import owner

    return owner.is_owner(user)


def _chain_wide_closed(user, what):
    """D-036: a chain-wide view by Administrator / a non-accountant System Manager once an owner is designated."""
    from paris_erp import blind

    if not B.is_restricted(user) and blind.owner_only_figures(user):
        blind._closed(what)


def _audit(event, name, reason=None, branch=None, details=None):
    from paris_erp import audit_log

    audit_log.log(event, DT, name, reason=reason, branch=branch, details=details)


def _fail(code, msg, exc=frappe.ValidationError):
    frappe.local.message_log = []
    frappe.throw(_("[{0}] {1}").format(code, msg), exc, title=_("PARIS deposits"))


# ---------------------------------------------------------------- the owner's settings (owner only: limits._deposit_changes)
def settings():
    rule = cstr(settings_read.raw("deposit_refund_rule") or "") or L.DEFAULT_RULE
    return {"rule": rule if rule in L.RULES else L.DEFAULT_RULE, "keep_percent": flt(settings_read.raw("deposit_keep_percent") or 0),
            "forfeit_account": cstr(settings_read.raw("deposit_forfeit_account") or "") or None}


def validate_settings(doc, method=None):
    rule = doc.get("deposit_refund_rule")
    if rule not in (None, "") and rule not in L.RULES:
        frappe.throw(_("[BAD_PAYLOAD] deposit_refund_rule: one of {0}.").format(", ".join(L.RULES)), frappe.ValidationError)
    pct = doc.get("deposit_keep_percent")
    if pct not in (None, "") and not 0 <= flt(pct) <= 100:
        frappe.throw(_("[BAD_PAYLOAD] deposit_keep_percent: between 0 and 100."), frappe.ValidationError)
    acc = doc.get("deposit_forfeit_account")
    if acc:
        a = frappe.db.get_value("Account", acc, ["is_group", "root_type"], as_dict=True)
        if not a or a.is_group or a.root_type != "Income":
            frappe.throw(_("[BAD_PAYLOAD] deposit_forfeit_account: a ledger account of the Income root (kept deposits)."), frappe.ValidationError)


# ---------------------------------------------------------------- the deposit document
def validate_deposit(doc):
    if _skip():
        return
    if doc.is_new():
        if not doc.flags.get("paris_deposit"):
            _locked(_("A deposit is taken only through take()"))
        return
    before = doc.get_doc_before_save() or frappe.get_doc(DT, doc.name)
    fields = [f.fieldname for f in frappe.get_meta(DT).fields if f.fieldtype not in ("Section Break", "Column Break", "Tab Break", "Table", "Password")]
    changed = [f for f in fields if cstr(doc.get(f)) != cstr(before.get(f))
               and not (frappe.get_meta(DT).get_field(f).fieldtype == "Currency" and abs(flt(doc.get(f)) - flt(before.get(f))) < 0.005)]
    if _items_sig(doc) != _items_sig(before):
        changed.append("items")
    # the deposit's own advance is recorded once, right after it is taken (take()); no other locked field ever changes
    locked = [f for f in changed if (f in LOCKED or f == "items")
              and not (f == "payment_entry" and doc.flags.get("paris_deposit") and not before.get(f))]
    if locked or (changed and not doc.flags.get("paris_deposit")):
        from paris_erp import audit_log

        audit_log.defer("deposit_change_refused", DT, doc.name, reason=", ".join(changed), details={"fields": changed})
        _locked(_("Changing {0}").format(", ".join(changed)))


def _items_sig(doc):
    return sorted((cstr(d.get("item_code")), cint(d.get("qty")), round(flt(d.get("rate")), 2)) for d in doc.get("items") or [])


def on_trash(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    _locked(_("Deleting it (cancel it with a reason instead)"))


def before_rename(doc, old, new, merge=False):
    _locked(_("Renaming it"))


def _ledger_owner(doctype, name):
    """The deposit a ledger document belongs to (None for any other document)."""
    if not name or not frappe.db.table_exists(DT):
        return None
    if doctype == "Sales Invoice":
        return frappe.db.get_value(DT, {"sales_invoice": name}, "name")
    if doctype == "Journal Entry":
        return frappe.db.get_value(DT, {"forfeit_journal": name}, "name")
    if doctype == "Payment Entry":
        for f in ("payment_entry", "pickup_payment_entry", "refund_entry"):
            hit = frappe.db.get_value(DT, {f: name}, "name")
            if hit:
                return hit
    return None


def guard_ledger(doc, method=None):
    """The deposit's advance, rest and refund Payment Entries, its kept-part Journal Entry and its invoice are not cancelled, deleted or changed
    on their own. The pickup's own allocation (ERPNext's reconciliation of the advances onto the invoice) is the only change allowed."""
    if _skip() or doc.flags.get("paris_deposit_ledger"):
        return
    hit = _ledger_owner(doc.doctype, doc.get("name"))
    if not hit:
        return
    if method == "before_update_after_submit" and doc.doctype == "Payment Entry" and frappe.flags.get(PICKUP_FLAG) == hit:
        return
    frappe.local.message_log = []
    frappe.throw(_("[DEP_LEDGER] {0} belongs to deposit {1}: it is not cancelled, changed or deleted on its own (cancel the deposit; a return "
                   "after pickup goes through PARIS returns).").format(doc.name, hit), frappe.PermissionError, title=_("PARIS deposits"))


def guard_advances(doc, method=None):
    """Sales Invoice before_validate: a deposit's Payment Entry is allocated only by its own pickup, onto its own customer's invoice."""
    if _skip() or not frappe.db.table_exists(DT):
        return
    for a in doc.get("advances") or []:
        if a.get("reference_type") != "Payment Entry" or not a.get("reference_name"):
            continue
        dep = _ledger_owner("Payment Entry", a.reference_name)
        if not dep:
            continue
        ok = (frappe.flags.get(PICKUP_FLAG) == dep and doc.flags.get("paris_deposit_invoice") == dep
              and doc.get("customer") == frappe.db.get_value(DT, dep, "customer"))
        if not ok:
            frappe.local.message_log = []
            frappe.throw(_("[DEP_API_ONLY] {0} is the money of deposit {1}: it is applied only by that deposit's pickup.").format(a.reference_name, dep),
                         frappe.PermissionError, title=_("PARIS deposits"))


def guard_sale(doc, method=None):
    """Sales Invoice / POS Invoice validate: a sale cannot take pieces reserved in that warehouse (deposits and online orders: reservations.py).
    A deposit's own pickup invoice leaves its own reservation out. A consolidated POS invoice and a return are not new sales."""
    if _skip() or cint(doc.get("is_return")) or cint(doc.get("is_consolidated")):
        return
    if doc.doctype == "Sales Invoice" and not cint(doc.get("update_stock")):
        return
    if not RV.any_open():
        return
    need = {}
    for d in doc.get("items") or []:
        wh = d.get("warehouse") or doc.get("set_warehouse")
        if d.get("item_code") and wh:
            need[(d.item_code, wh)] = need.get((d.item_code, wh), 0) + flt(d.get("stock_qty") or d.get("qty"))
    own = doc.flags.get("paris_deposit_invoice")
    exclude = (DT, own) if own else None
    if not exclude and doc.flags.get("paris_online_invoice"):
        exclude = (RV.ONLINE, doc.flags.get("paris_online_invoice"))
    for (item, wh), q in sorted(need.items()):
        res = RV.reserved_qty(item, wh, exclude=exclude)
        if res and RV.actual_qty(item, wh) - res < q - 1e-9:
            frappe.throw(_("[RESERVED] {0}: {1} piece(s) in {2} are reserved (deposits / online orders); only {3} can be sold.").format(
                item, res, wh, max(0, RV.actual_qty(item, wh) - res)), frappe.ValidationError, title=_("PARIS deposits"))


# ---------------------------------------------------------------- scope
def _cond(user):
    from paris_erp import blind

    if blind.owner_only_figures(user) or not _allowed("DEP-VIEW", user):
        return "1=0"
    if not B.is_restricted(user):
        return ""
    allowed = B._in_list(B.user_branches(user))
    return f"`tabPARIS Deposit`.`branch` in ({allowed})" if allowed else "1=0"


def q_deposit(user=None, doctype=None):
    from paris_erp import blind

    blind.guard_aggregate_query(DT)          # review 5 F1b: no total / grouping over the deposits for a blind cashier
    return _cond(user or frappe.session.user)


def q_deposit_item(user=None, doctype=None):
    from paris_erp import blind

    blind.guard_aggregate_query(ITEM_DT)
    cond = _cond(user or frappe.session.user)
    if cond in ("", "1=0"):
        return cond
    return f"`tabPARIS Deposit Item`.`parent` in (select `tabPARIS Deposit`.`name` from `tabPARIS Deposit` where {cond})"


def deposit_permission(doc, ptype=None, user=None, **kwargs):
    user = user or frappe.session.user
    if doc is None or not hasattr(doc, "get"):
        return True
    if doc.get("doctype") == ITEM_DT or doc.get("parenttype") == DT:
        parent = doc.get("parent")
        branch = frappe.db.get_value(DT, parent, "branch") if parent else None
    else:
        branch = doc.get("branch")
    if _cond(user) == "1=0" or not _in_scope(user, branch):
        return False
    return ptype in READ_TYPES


def guard_share(doc, method=None, *args, **kwargs):
    """DocShare validate: Frappe opens a shared document whatever its has_permission hook says: deposits are never shared."""
    dt = doc.get("share_doctype")
    if dt == "Version" and doc.get("share_name"):
        dt = frappe.db.get_value("Version", doc.get("share_name"), "ref_doctype")
    if dt in DTS:
        frappe.local.message_log = []
        frappe.throw(_("[DEP_NO_SHARE] Deposits are not shared; the owner gives access with a permission rule."), frappe.PermissionError,
                     title=_("PARIS deposits"))


def _owner_view(user):
    from paris_erp import owner

    return owner.is_owner(user) or (user == "Administrator" and not owner.owner_account())


def q_version(user=None, doctype=None):
    if _owner_view(user or frappe.session.user):
        return ""
    return "ifnull(`tabVersion`.`ref_doctype`, '') not in ({0})".format(", ".join(frappe.db.escape(x) for x in DTS))


def version_permission(doc, ptype=None, user=None, **kwargs):
    if doc is None or not hasattr(doc, "get"):
        return True
    return not (doc.get("ref_doctype") in DTS and not _owner_view(user or frappe.session.user))


def refuse_request(user, path, fd, method=None):
    """Every route: D-036 (Administrator / a non-accountant System Manager, once an owner is designated) reaches nothing of the deposits;
    a Version row of them is the owner's."""
    from paris_erp import blind

    if not user or user == "Guest" or _owner_view(user):
        return None
    fd = fd or {}
    named = blind._doctypes_named(fd) | {blind._doctype_of(cstr(path), fd)}
    if fd.get("parent") in DTS:
        named.add(fd.get("parent"))
    if named & set(DTS) and blind.owner_only_figures(user):
        frappe.local.message_log = []
        frappe.throw(_("[COMPANY_FIGURES] The deposits are not open to you (D-036)."), frappe.PermissionError, title=_("PARIS deposits"))
    if "Version" in named and any(x in json.dumps(fd, default=str) for x in DTS):
        frappe.local.message_log = []
        frappe.throw(_("[DEP_NO_HISTORY] The history of deposits is the owner's."), frappe.PermissionError, title=_("PARIS deposits"))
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
    if path.startswith(("/api/", "/printview", "/app/", "/desk/")) or fd.get("cmd"):
        refuse_request(user, path, fd, method=getattr(request, "method", None))


def after_auth():
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()


# ---------------------------------------------------------------- money helpers (native ERPNext entries, preset fields: D-097 already decided)
def _party_account(customer, company):
    """ERPNext's get_party_account read without its check that the session user may read the Account (the PARIS rules decided)."""
    acc = frappe.db.get_value("Party Account", {"parenttype": "Customer", "parent": customer, "company": company}, "account")
    if not acc:
        group = frappe.db.get_value("Customer", customer, "customer_group")
        acc = frappe.db.get_value("Party Account", {"parenttype": "Customer Group", "parent": group, "company": company}, "account") if group else None
    if not acc:
        acc = frappe.get_cached_value("Company", company, "default_receivable_account")
    if not acc:
        _fail("DEP_SETUP", _("No receivable account for customer {0}.").format(customer))
    return acc


def _mode_account(mode, company):
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account

    acc = (get_bank_cash_account(mode, company) or {}).get("account")
    if not acc:
        _fail("DEP_SETUP", _("Mode of payment {0} has no account for {1}.").format(mode, company))
    return acc


def _payment(kind, customer, company, mode, amount, today, remarks):
    """A submitted Payment Entry: kind "Receive" (money in from the customer, unallocated = an advance) or "Pay" (a refund to the customer)."""
    had = frappe.flags.ignore_account_permission
    frappe.flags.ignore_account_permission = True
    try:
        pe = frappe.new_doc("Payment Entry")
        pe.payment_type = kind
        pe.company = company
        pe.posting_date = today
        pe.party_type, pe.party = "Customer", customer
        party_acc, money_acc = _party_account(customer, company), _mode_account(mode, company)
        pe.paid_from, pe.paid_to = (party_acc, money_acc) if kind == "Receive" else (money_acc, party_acc)
        pe.mode_of_payment = mode
        pe.paid_amount = pe.received_amount = flt(amount)
        pe.source_exchange_rate = pe.target_exchange_rate = 1
        pe.reference_no, pe.reference_date = cstr(remarks)[:140], today
        pe.remarks = cstr(remarks)[:500]
        pe.setup_party_account_field()
        company_currency = frappe.get_cached_value("Company", company, "default_currency")
        pe.party_account = party_acc
        for side in ("paid_from", "paid_to"):
            acc = frappe.get_cached_value("Account", pe.get(side), ["account_currency", "account_type"], as_dict=True) or {}
            pe.set(f"{side}_account_currency", acc.get("account_currency") or company_currency)
            pe.set(f"{side}_account_type", acc.get("account_type") or "")
        pe.party_account_currency = pe.get("paid_from_account_currency" if kind == "Receive" else "paid_to_account_currency")
        if {pe.paid_from_account_currency, pe.paid_to_account_currency} != {company_currency}:
            _fail("DEP_SETUP", _("Deposits are in {0} only.").format(company_currency))
        pe.set_missing_values()
        pe.paid_amount = pe.received_amount = flt(amount)
        pe.base_paid_amount = pe.base_received_amount = flt(amount)
        pe.flags.ignore_permissions = True
        pe.flags.paris_deposit_ledger = True
        pe.insert()
        pe.submit()
        return pe.name
    finally:
        frappe.flags.ignore_account_permission = had


def _modes(profile):
    names = [p.mode_of_payment for p in profile.payments]
    types = dict(frappe.get_all("Mode of Payment", filters={"name": ["in", names]}, fields=["name", "type"], as_list=True)) if names else {}
    return {n: types.get(n) for n in names}


def _pick_mode(profile, mode):
    types = _modes(profile)
    if mode:
        if mode not in types or types.get(mode) not in ("Cash", "Bank"):
            _fail("BAD_PAYLOAD", _("Mode of payment {0} is not a cash or bank mode of this till.").format(mode))
        return mode
    for name, t in types.items():
        if t == "Cash":
            return name
    _fail("DEP_SETUP", _("The till {0} has no cash mode of payment.").format(profile.name))


def _variant(item_code):
    rows = frappe.get_all("Item Variant Attribute", filters={"parenttype": "Item", "parent": item_code}, fields=["attribute", "attribute_value"],
                          order_by="idx asc")
    return L.safe_text(", ".join(f"{r.attribute}: {r.attribute_value}" for r in rows if r.attribute_value))


def _customer(profile, customer, name, phone):
    """An existing customer (by id, or found by the mobile number the till already knows), else a new one WITHOUT the phone: the phone stays
    only in the deposit's hidden field. Never the till's walk-in customer (a deposit needs a person to call)."""
    if customer:
        if not frappe.db.exists("Customer", customer):
            _fail("BAD_PAYLOAD", _("Unknown customer."))
    else:
        customer = frappe.db.get_value("Customer", {"paris_mobile": phone}, "name") if frappe.get_meta("Customer").has_field("paris_mobile") else None
    if customer and customer == profile.customer:
        _fail("DEP_CUSTOMER", _("A deposit is for a named customer, not the walk-in customer."))
    if customer:
        return customer
    base = frappe.db.get_value("Customer", profile.customer, ["customer_group", "territory"], as_dict=True) or {}
    doc = frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": "Individual",
                          "customer_group": base.get("customer_group") or frappe.db.get_value("Customer Group", {"is_group": 0}),
                          "territory": base.get("territory") or frappe.db.get_value("Territory", {"is_group": 0})})
    doc.flags.ignore_permissions = True       # DEP-TAKE (D-097) decided who may take a deposit
    doc.insert()
    return doc.name


# ---------------------------------------------------------------- take
@frappe.whitelist(methods=["POST"])
def take(pos_profile: str, customer_name: str, phone: str, items, deposit_amount, pickup_date: str, mode_of_payment: str | None = None,
         customer: str | None = None, notes: str | None = None, client_uuid: str | None = None):
    """Takes a deposit in the caller's open shift and reserves its pieces in the till's branch. Returns {name, status, customer, ...}."""
    from paris_erp.api import pos as P

    frappe.has_permission(DT, "read", throw=True)
    profile = P._profile(pos_profile)
    branch = B.branch_of_profile(profile.name)
    user = frappe.session.user
    _require("DEP-TAKE", _("Taking a deposit"), branch=branch)
    _require_scope(user, branch)
    uuid = cstr(client_uuid).strip()[:64] or None
    if uuid:
        found = frappe.db.get_value(DT, {"client_uuid": uuid}, ["name", "pos_profile"], as_dict=True)
        if found:
            if found.pos_profile != profile.name:
                _fail("BAD_PAYLOAD", _("This client_uuid belongs to another till."))
            return _result(found.name, "duplicate")
    if isinstance(items, str):
        try:
            items = json.loads(items)
        except ValueError:
            items = None
    today = clock.today()
    phone = L.norm_phone(phone)
    data = {"customer_name": customer_name, "phone": phone, "items": items, "deposit_amount": deposit_amount, "pickup_date": pickup_date}
    bad = L.deposit_problems(data, today)
    if bad:
        _fail("BAD_PAYLOAD", _("Check these fields of the deposit: {0}.").format(", ".join(bad)))
    shift = P._open_shift(profile)
    mode = _pick_mode(profile, mode_of_payment)
    rows = L.parse_items(items)
    need = L.need_by_item(rows)
    price_list = profile.selling_price_list
    rates = {}
    for code in sorted(need):
        it = frappe.db.get_value("Item", code, ["is_stock_item", "disabled", "has_variants", "item_name"], as_dict=True)
        if not it or not it.is_stock_item or it.disabled or it.has_variants:
            _fail("BAD_PAYLOAD", _("{0} is not a stock item that can be sold (a size / colour variant, not its template).").format(L.safe_text(code)))
        rate = frappe.db.get_value("Item Price", {"item_code": code, "price_list": price_list}, "price_list_rate")
        if not flt(rate):
            _fail("NO_PRICE", _("{0} has no price in {1}.").format(code, price_list))
        rates[code] = (flt(rate), it.item_name)
    total = L.money(sum(rates[c][0] * q for c, q in rows))
    amount = L.money(L.number(deposit_amount))
    if amount > total + 0.004:
        _fail("DEP_AMOUNT", _("The deposit ({0}) is more than the pieces' price ({1}).").format(amount, total))
    # the reservation: the Bin rows and every other reservation are read with locks (two requests never take the same last piece)
    actual = {code: RV.actual_qty(code, branch, lock=True) for code in sorted(need)}
    reserved = {code: RV.reserved_qty(code, branch, lock=True) for code in sorted(need)}
    short = L.shortages(need, actual, reserved)
    if short:
        _fail("NO_STOCK", _("Not enough free stock in {0}: {1}.").format(branch, ", ".join(f"{k} (missing {v:g})" for k, v in sorted(short.items()))))
    cust = _customer(profile, customer, L.safe_text(customer_name), phone)
    doc = frappe.new_doc(DT)
    doc.update({"status": "Open", "customer": cust, "customer_name": L.safe_text(customer_name), "phone": phone, "branch": branch,
                "company": profile.company, "pos_profile": profile.name, "pickup_date": getdate(pickup_date), "deposit_amount": amount,
                "total_amount": total, "balance_due": L.money(total - amount), "mode_of_payment": mode, "price_list": price_list,
                "pos_opening_entry": shift.name, "taken_by": user, "taken_on": now_datetime(), "notes": L.safe_text(notes, 500) or None,
                "client_uuid": uuid})
    for code, q in rows:
        rate, iname = rates[code]
        doc.append("items", {"item_code": code, "item_name": iname, "variant": _variant(code), "qty": q, "rate": rate, "amount": L.money(rate * q)})
    doc.flags.paris_deposit = True
    doc.flags.ignore_permissions = True
    doc.insert()
    pe = _payment("Receive", cust, profile.company, mode, amount, today, f"PARIS deposit {doc.name}")
    doc.payment_entry = pe
    doc.save()
    _audit("deposit_taken", doc.name, branch=branch, details={"customer": cust, "deposit_amount": amount, "total_amount": total, "payment_entry": pe,
                                                               "shift": shift.name, "pickup_date": str(pickup_date)[:10], "items": sorted(need.items())})
    return _result(doc.name, "created")


def _result(name, status):
    d = frappe.db.get_value(DT, name, ["name", "status", "customer", "deposit_amount", "total_amount", "balance_due", "payment_entry", "sales_invoice",
                                       "pickup_date"], as_dict=True)
    return {"result": status, "name": d.name, "status": d.status, "customer": d.customer, "deposit_amount": flt(d.deposit_amount),
            "total_amount": flt(d.total_amount), "balance_due": flt(d.balance_due), "payment_entry": d.payment_entry, "sales_invoice": d.sales_invoice,
            "pickup_date": str(d.pickup_date)}


def _lock(name):
    frappe.db.sql("select `name` from `tabPARIS Deposit` where `name` = %(n)s for update", {"n": name})
    if not name or not frappe.db.exists(DT, name):
        _fail("BAD_PAYLOAD", _("Unknown deposit."))
    doc = frappe.get_doc(DT, name, for_update=True)
    if doc.status != "Open":
        _fail("DEP_NOT_OPEN", _("Deposit {0} is {1}: it was already handled.").format(name, doc.status))
    return doc


def _check_advance(doc):
    pe = frappe.db.get_value("Payment Entry", doc.payment_entry, ["docstatus", "party_type", "party", "unallocated_amount"], as_dict=True)
    if not pe or pe.docstatus != 1 or pe.party_type != "Customer" or pe.party != doc.customer or flt(pe.unallocated_amount) + 0.004 < flt(doc.deposit_amount):
        _fail("DEP_LEDGER_MISMATCH", _("The deposit's payment {0} is not what it was when taken; ask the accountant.").format(doc.payment_entry))


# ---------------------------------------------------------------- pickup
@frappe.whitelist(methods=["POST"])
def pickup(name: str, pos_profile: str, mode_of_payment: str | None = None):
    """The customer takes the pieces: one Sales Invoice in the deposit's branch, the deposit and the rest (paid now into the caller's shift)
    allocated on it as advances. Returns {name, status, sales_invoice, payment_entry}."""
    from paris_erp.api import pos as P

    frappe.has_permission(DT, "read", throw=True)
    profile = P._profile(pos_profile)
    doc = _lock(name)
    user = frappe.session.user
    if B.branch_of_profile(profile.name) != doc.branch:
        _fail("DEP_OTHER_BRANCH", _("Deposit {0} is picked up only in its own branch.").format(name), frappe.PermissionError)
    _require_scope(user, doc.branch)
    _require("DEP-PICKUP", _("Handing over deposit {0}").format(name), branch=doc.branch, ref=(DT, name))
    shift = P._open_shift(profile)
    mode = _pick_mode(profile, mode_of_payment or (doc.mode_of_payment if doc.mode_of_payment in _modes(profile) else None))
    _check_advance(doc)
    today = clock.today()
    rest = L.money(flt(doc.total_amount) - flt(doc.deposit_amount))
    rest_pe = _payment("Receive", doc.customer, doc.company, mode, rest, today, f"PARIS deposit {doc.name} pickup") if rest > 0.004 else None
    frappe.flags[PICKUP_FLAG] = doc.name
    try:
        si = _make_invoice(doc, today, rest_pe, rest)
    finally:
        frappe.flags[PICKUP_FLAG] = None
    doc.update({"status": "Picked Up", "sales_invoice": si, "pickup_payment_entry": rest_pe, "pickup_amount": rest, "pickup_mode": mode if rest_pe else None,
                "pickup_opening_entry": shift.name, "picked_up_by": user, "picked_up_on": today})
    doc.flags.paris_deposit = True
    doc.flags.ignore_permissions = True
    doc.save()
    _audit("deposit_picked_up", doc.name, branch=doc.branch, details={"sales_invoice": si, "deposit_applied": flt(doc.deposit_amount), "rest": rest,
                                                                       "rest_payment_entry": rest_pe, "shift": shift.name})
    return {"name": doc.name, "status": doc.status, "sales_invoice": si, "payment_entry": rest_pe}


def _make_invoice(doc, today, rest_pe, rest):
    # ERPNext's own sale validation checks that the person may select the customer's account and read the items: a person the owner granted
    # DEP-PICKUP also needs the selling permissions of a cashier (PARIS Cashier holds them).
    acc = _party_account(doc.customer, doc.company)
    can = lambda dt, name=None: frappe.has_permission(dt, "select", name) or frappe.has_permission(dt, "read", name)  # noqa: E731
    if not (can("Account", acc) and can("Item") and frappe.has_permission("Sales Invoice", "create")):
        _fail("DEP_SETUP", _("Handing over makes the sale: this person also needs the selling permissions of a cashier (PARIS Cashier)."),
              frappe.PermissionError)
    had = frappe.flags.ignore_account_permission
    frappe.flags.ignore_account_permission = True      # the PARIS rules (D-097) decided who may hand over
    try:
        si = frappe.new_doc("Sales Invoice")
        si.update({"customer": doc.customer, "company": doc.company, "posting_date": today, "set_posting_time": 1, "due_date": today, "update_stock": 1,
                   "set_warehouse": doc.branch, "selling_price_list": doc.price_list, "ignore_pricing_rule": 1, "disable_rounded_total": 1,
                   "remarks": cstr(f"PARIS deposit {doc.name}: pieces handed over")[:500]})
        for d in doc.items:
            si.append("items", {"item_code": d.item_code, "qty": d.qty, "rate": d.rate, "price_list_rate": d.rate, "warehouse": doc.branch})
        si.flags.ignore_permissions = True
        si.flags.paris_deposit_invoice = doc.name
        si.flags.paris_deposit_ledger = True
        si.set_missing_values()
        for d, src in zip(si.items, doc.items):          # the deposit's own prices, whatever the price list says today
            d.rate = d.price_list_rate = src.rate
            d.discount_percentage = d.discount_amount = 0
        si.set("advances", [])
        for pe, amount in ((doc.payment_entry, flt(doc.deposit_amount)), (rest_pe, rest)):
            if pe and amount > 0.004:
                si.append("advances", {"reference_type": "Payment Entry", "reference_name": pe, "remarks": f"PARIS deposit {doc.name}",
                                       "advance_amount": amount, "allocated_amount": amount, "ref_exchange_rate": 1, "difference_posting_date": today})
        si.insert()
        # ERPNext's reconciliation of the advances (on submit) reads the invoice as the session user: a desk invoice has no till, so a branch
        # user would not see it; this request alone may read this one invoice (branch.grant_read, the pattern of cross-branch returns)
        B.grant_read("Sales Invoice", si.name)
        try:
            si.submit()
        finally:
            B.revoke_read("Sales Invoice", si.name)
        return si.name
    finally:
        frappe.flags.ignore_account_permission = had


# ---------------------------------------------------------------- cancel
def _release_scope(user, branch):
    """A reservation is released by its own branch or the owner: never by another branch, nor by a chain-wide person who is not the owner
    (whatever rule he holds). A safety guard of D-097 (branch isolation), not a per-person permission."""
    if _is_owner(user):
        return
    if not B.is_restricted(user) or branch not in B.user_branches(user):
        frappe.throw(_("[NOT_YOUR_BRANCH] A deposit is released only by its own branch or the owner."), frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def cancel(name: str, reason: str, pos_profile: str | None = None, refund_amount=None):
    """Cancels an open deposit: releases its pieces, refunds by the owner's rule out of an open shift of the branch, books the kept part.
    Returns {name, status, refund_amount, kept_amount, refund_entry, forfeit_journal, rule}."""
    from paris_erp.api import pos as P

    frappe.has_permission(DT, "read", throw=True)
    doc = _lock(name)
    user = frappe.session.user
    _release_scope(user, doc.branch)
    _require("DEP-CANCEL", _("Cancelling deposit {0}").format(name), branch=doc.branch, ref=(DT, name))
    reason = P._exception_reason(reason, "deposit cancel", DT, name)
    s = settings()
    rule_amount = L.rule_refund(doc.deposit_amount, s["rule"], s["keep_percent"])
    verdict = L.refund_check(doc.deposit_amount, rule_amount, refund_amount if refund_amount not in (None, "") else None)
    if verdict == "bad":
        _fail("BAD_PAYLOAD", _("The refund must be a positive amount (piastres at most)."))
    if verdict == "above":
        _fail("REFUND_ABOVE_DEPOSIT", _("A refund is never more than the deposit ({0}).").format(flt(doc.deposit_amount)))
    if verdict == "override":
        _require("DEP-REFUND-OVERRIDE", _("Refunding {0} instead of the rule's {1} on deposit {2}").format(refund_amount, rule_amount, name),
                 branch=doc.branch, ref=(DT, name))
    refund = L.money(L.number(refund_amount)) if verdict == "override" else rule_amount
    kept = L.money(flt(doc.deposit_amount) - refund)
    if kept > 0.004 and not s["forfeit_account"]:
        _fail("DEP_SETUP", _("The owner has not chosen the kept-deposits income account (PARIS Settings: deposit_forfeit_account)."))
    _check_advance(doc)
    today = clock.today()
    shift, mode, refund_pe, je = None, None, None, None
    if refund > 0.004:
        if not pos_profile:
            _fail("NO_OPEN_SHIFT", _("Choose the till whose drawer pays the refund back."))
        if not frappe.db.exists("POS Profile", pos_profile) or B.branch_of_profile(pos_profile) != doc.branch:
            _fail("DEP_OTHER_BRANCH", _("The refund is paid from a till of the deposit's own branch."), frappe.PermissionError)
        from paris_erp import drawer, shift_guard

        rows = shift_guard.open_shifts(pos_profile=pos_profile)
        if len(rows) != 1 or drawer.lock_open_shift(rows[0].name) != "Open":
            _fail("NO_OPEN_SHIFT", _("No open shift on {0} to pay the refund from.").format(pos_profile))
        shift = rows[0].name
        profile = frappe.get_doc("POS Profile", pos_profile)
        mode = _pick_mode(profile, doc.mode_of_payment if doc.mode_of_payment in _modes(profile) else None)
        _refund_cap(doc, user, pos_profile, shift, refund)
        refund_pe = _payment("Pay", doc.customer, doc.company, mode, refund, today, f"PARIS deposit {doc.name} refund")
    if kept > 0.004:
        je = _kept_journal(doc, kept, s["forfeit_account"], today)
    doc.update({"status": "Cancelled", "refund_amount": refund, "kept_amount": kept, "refund_rule": f"{s['rule']} {s['keep_percent']:g}%"[:140],
                "refund_entry": refund_pe, "refund_mode": mode, "refund_opening_entry": shift, "forfeit_journal": je, "cancelled_by": user,
                "closed_on": today, "closed_reason": reason})
    doc.flags.paris_deposit = True
    doc.flags.ignore_permissions = True
    doc.save()
    _audit("deposit_cancelled", doc.name, reason=reason, branch=doc.branch,
           details={"deposit_amount": flt(doc.deposit_amount), "rule": s["rule"], "keep_percent": s["keep_percent"], "rule_refund": rule_amount,
                    "refund": refund, "kept": kept, "override": verdict == "override", "refund_entry": refund_pe, "forfeit_journal": je, "shift": shift,
                    "before": {"status": "Open"}, "after": {"status": "Cancelled"}})
    return {"name": doc.name, "status": doc.status, "refund_amount": refund, "kept_amount": kept, "refund_entry": refund_pe, "forfeit_journal": je,
            "rule": s["rule"]}


def _refund_cap(doc, user, pos_profile, shift, refund):
    """PILOT-GATE (D-134 (2), D-026 #1): the refund is cash out of this shift's drawer: with the shift's cash moves out and earlier refunds it
    stays within the per-shift cap (drawer.shift_cash_out_limit), else only the branch's own manager or the owner pays it (logged as a
    cash-limit approval, a sensitive event). Read under the shift row lock taken by drawer.lock_open_shift."""
    from paris_erp import drawer

    taken, limit = drawer.shift_cash_out(shift), drawer.shift_cash_out_limit(pos_profile)
    if not L.refund_cap_problem(taken, refund, limit):
        return
    manager = B.MANAGER_ROLE in frappe.get_roles(user) and (not B.is_restricted(user) or doc.branch in B.user_branches(user))
    if not (_is_owner(user) or manager):
        _fail("APPROVAL_REQUIRED", _("This refund takes the cash out of the shift above {0}: the branch manager or the owner pays it.").format(limit),
              frappe.PermissionError)
    _audit("cash_limit_approval", doc.name, branch=doc.branch,
           details={"what": "deposit refund above the shift cash-out cap", "shift": shift, "taken_before": taken, "refund": refund, "limit": limit,
                    "approved_by": user})


def _kept_journal(doc, kept, account, today):
    cc = frappe.get_cached_value("Company", doc.company, "cost_center")
    je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": doc.company, "posting_date": today,
                         "cheque_no": doc.name, "cheque_date": today, "user_remark": f"PARIS deposit {doc.name}: kept part of a cancelled deposit",
                         "accounts": [{"account": _party_account(doc.customer, doc.company), "party_type": "Customer", "party": doc.customer,
                                       "debit_in_account_currency": kept, "cost_center": cc},
                                      {"account": account, "credit_in_account_currency": kept, "cost_center": cc}]})
    je.flags.ignore_permissions = True
    je.flags.paris_deposit_ledger = True
    had = frappe.flags.ignore_account_permission
    frappe.flags.ignore_account_permission = True
    try:
        je.insert()
        je.submit()
    finally:
        frappe.flags.ignore_account_permission = had
    return je.name


# ---------------------------------------------------------------- the customer's phone
@frappe.whitelist(methods=["POST"])
def contact(name: str):
    """The customer's phone, for who may read it (D-097 DEP-CONTACT, own branch). Every read is logged."""
    frappe.has_permission(DT, "read", throw=True)
    from frappe.utils.password import get_decrypted_password

    row = frappe.db.get_value(DT, name, ["branch", "customer_name"], as_dict=True)
    if not row:
        _fail("BAD_PAYLOAD", _("Unknown deposit."))
    user = frappe.session.user
    _chain_wide_closed(user, _("The customers of the deposits"))
    _require_scope(user, row.branch)
    _require("DEP-CONTACT", _("Reading the phone of the customer of {0}").format(name), branch=row.branch, ref=(DT, name))
    _audit("deposit_contact_read", name, branch=row.branch, details={"fields": ["phone"]})
    return {"name": name, "customer_name": row.customer_name, "phone": get_decrypted_password(DT, name, "phone", raise_exception=False)}


# ---------------------------------------------------------------- the open reservations
@frappe.whitelist(methods=["GET", "POST"])
def open_list(branch: str | None = None):
    """Open deposits the caller may see, oldest first, with their age and days past the promised pickup date."""
    frappe.has_permission(DT, "read", throw=True)
    user = frappe.session.user
    _chain_wide_closed(user, _("The open deposits"))
    filters = {"status": "Open"}
    if branch:
        _require_scope(user, branch)
        filters["branch"] = branch
    today = clock.today()
    rows = frappe.get_list(DT, filters=filters, fields=["name", "customer_name", "branch", "deposit_amount", "total_amount", "balance_due",
                                                        "pickup_date", "creation", "overdue_alerted_on"], order_by="creation asc", limit_page_length=500)
    items = {}
    if rows:
        for it in frappe.get_all(ITEM_DT, filters={"parent": ["in", [r.name for r in rows]], "parenttype": DT}, fields=["parent", "item_code", "variant", "qty"]):
            items.setdefault(it.parent, []).append(f"{it.item_code} x{cint(it.qty)}")
    return {"rows": [{"name": r.name, "customer_name": r.customer_name, "branch": r.branch, "deposit_amount": flt(r.deposit_amount),
                      "total_amount": flt(r.total_amount), "balance_due": flt(r.balance_due), "pickup_date": str(r.pickup_date),
                      "age_days": L.age_days(r.creation, today), "overdue_days": L.overdue_days(r.pickup_date, today),
                      "alerted": bool(r.overdue_alerted_on), "items": items.get(r.name, [])} for r in rows]}


# ---------------------------------------------------------------- overdue pickups (daily, the schedule mechanism of F7)
def _managers_of(branch):
    profiles = B.profiles_of_branches([branch])
    if not profiles:
        return []
    users = frappe.get_all("POS Profile User", filters={"parent": ["in", profiles], "parenttype": "POS Profile"}, pluck="user")
    return sorted(u for u in set(users) if u and B.MANAGER_ROLE in frappe.get_roles(u) and frappe.db.get_value("User", u, "enabled"))


def _notify(user, subject, name):
    try:
        frappe.db.savepoint("paris_deposit_notify")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": user, "type": "Alert", "subject": frappe.utils.escape_html(subject)[:140],
                            "document_type": DT, "document_name": name})
        n.flags.ignore_permissions = True
        n.insert()
        return True
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_deposit_notify")
        frappe.log_error(title="paris_erp deposit alert", message=cstr(exc)[:300])
        return False


def _queue_whatsapp(phone, who, text):
    if not phone:
        return None
    try:
        frappe.db.savepoint("paris_deposit_whatsapp")
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": who, "message": text})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
        return m.name
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_deposit_whatsapp")
        frappe.log_error(title="paris_erp deposit whatsapp", message=cstr(exc)[:300])
        return None


def run_overdue(today=None):
    """Alerts once per open deposit whose promised pickup date has passed: the owner and the branch's managers (in the app), the owner's
    WhatsApp summary and the customer's reminder (both queued Pending, never sent here). Idempotent."""
    from frappe.utils.password import get_decrypted_password

    from paris_erp import owner

    today = getdate(today or clock.today())
    rows = frappe.get_all(DT, filters={"status": "Open", "pickup_date": ["<", today], "overdue_alerted_on": ["is", "not set"]},
                          fields=["name", "status", "branch", "customer_name", "deposit_amount", "pickup_date", "overdue_alerted_on"], order_by="pickup_date asc")
    due = L.due_for_alert(rows, today)
    result = {"deposits": [], "reminders": [], "owner_notified": False, "managers_notified": [], "whatsapp": None}
    for r in due:
        frappe.db.sql("select `name` from `tabPARIS Deposit` where `name` = %(n)s for update", {"n": r.name})
        if frappe.db.get_value(DT, r.name, "overdue_alerted_on") or frappe.db.get_value(DT, r.name, "status") != "Open":
            continue
        label = frappe.db.get_value("Warehouse", r.branch, "warehouse_name") or r.branch
        phone = get_decrypted_password(DT, r.name, "phone", raise_exception=False)
        msg = _queue_whatsapp(phone, r.name, L.customer_message(r.name, label, r.pickup_date))
        frappe.db.set_value(DT, r.name, {"overdue_alerted_on": today, "reminder_message": msg}, update_modified=False)
        result["deposits"].append(r.name)
        if msg:
            result["reminders"].append(msg)
    if not result["deposits"]:
        return result
    alerted = [r for r in due if r.name in result["deposits"]]
    total = L.money(sum(flt(r.deposit_amount) for r in alerted))
    owner_user = owner.owner_account() or "Administrator"
    result["owner_notified"] = _notify(owner_user, f"Overdue deposit pickups: {len(alerted)}, deposits {total:,.2f}", alerted[0].name)
    by_branch = {}
    for r in alerted:
        by_branch.setdefault(r.branch, []).append(r)
    for br, items in sorted(by_branch.items()):
        for u in _managers_of(br):
            if _notify(u, f"Overdue deposit pickups in {br}: {len(items)}", items[0].name):
                result["managers_notified"].append(u)
    phone = frappe.db.get_value("User", owner_user, "mobile_no") or "(no phone on file)"
    result["whatsapp"] = _queue_whatsapp(phone, owner_user, L.owner_message(alerted, today))
    _audit("deposit_overdue_alerts", alerted[0].name, details={"deposits": result["deposits"], "reminders": len(result["reminders"]), "date": str(today)})
    return result


def scheduled():
    try:
        run_overdue()
        frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp deposit overdue alerts", message=cstr(exc)[:1000])
