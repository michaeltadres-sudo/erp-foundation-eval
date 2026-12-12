"""F27 ONLINE ORDERS with courier cash-on-delivery reconciliation (owner decision D-085). The rules are in online_logic.py; this is the Frappe side.
No Meta / TikTok API: an order is registered by hand (from the phone) from what the customer wrote on Instagram, Facebook or TikTok.

Design (docs/features/F27.md):
- register(): the order's pieces are RESERVED in the chosen branch: never more than the branch's stock minus what other open orders reserved
  (the Bin rows and the open orders' lines are read with locks, so two orders cannot take the same last piece). The price is the branch's price
  list rate, never a price sent by the client; nothing changes a price.
- Flow New -> Confirmed -> Packed -> Shipped (courier, tracking no.) -> Delivered / Returned / Refused; Cancelled before shipping. Returned,
  Refused and Cancelled release the reservation (nothing left the books). Delivered makes ONE Sales Invoice (update stock, the owner's "online
  orders" customer, the order's own price list rates): the stock leaves once and the order stops reserving at the same moment. The order's fields
  are locked; its status changes only through these actions; it is never deleted; its invoice is never cancelled on its own ([OO_LEDGER]); a
  return after delivery goes through the normal PARIS returns.
- A counter sale (POS / Sales Invoice) cannot take a piece an open online order reserved ([RESERVED]).
- The customer's phone and address are stored hidden (Password fields: never in a list, a get, a report, an export or a Version row) and read
  only through customer_contact(), by who may (D-097 OO-CONTACT, own branch), each read logged. The customer's shipping notice is a PARIS
  WhatsApp Message queued Pending (never sent here), on request, with the order number, courier, tracking no. and amount only.
- The courier's settlement sheet (.xlsx) is untrusted: size and row limits, required columns, formulas never read as numbers and kept as safe
  text, the same file twice refused; matching is deterministic (online_logic.match). Uploading posts nothing. Posting (another person than the
  uploader: four eyes) makes ONE Journal Entry for the matched rows only (net to the owner's COD receipt account, courier fees to his fee
  account, each invoice credited), after locking and re-checking each order; every other row stays flagged for review.
- Who may do what is the owner's per-person choice (D-097, permission_rules): ACTIONS are the defaults. Branch isolation is never configurable;
  D-036: Administrator and a non-accountant System Manager see nothing of it once an owner is designated (route guard + query conditions)."""
import base64
import hashlib
import io
import json

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, getdate, now_datetime

from paris_erp import branch as B
from paris_erp import clock
from paris_erp import online_logic as L
from paris_erp import permission_rules as PR
from paris_erp import settings_read

DT = "PARIS Online Order"
ITEM_DT = "PARIS Online Order Item"
ST = "PARIS COD Settlement"
LINE_DT = "PARIS COD Settlement Line"
DTS = (DT, ITEM_DT, ST, LINE_DT)
ACCOUNTANTS = ("Accounts Manager", "Accounts User")
# D-097: the actions of this feature and their DEFAULT roles; the owner changes them per person (PARIS Permission Rule)
ACTIONS = {
    "OO-VIEW": (B.MANAGER_ROLE, "Accounts Manager", "Accounts User", "System Manager"),
    "OO-REGISTER": (B.MANAGER_ROLE,),
    "OO-STATUS": (B.MANAGER_ROLE,),                      # confirm, pack, ship, cancel, returned, refused
    "OO-DELIVER": (B.MANAGER_ROLE,),                     # makes the sale (Sales Invoice): also needs ERPNext's selling permissions
    "OO-CONTACT": (B.MANAGER_ROLE,),                     # reads the customer's phone and address
    "OO-REPORT": (B.MANAGER_ROLE,) + ACCOUNTANTS,
    "OO-COD-VIEW": ACCOUNTANTS,
    "OO-COD-UPLOAD": ACCOUNTANTS,                        # upload / discard a courier's settlement sheet
    "OO-COD-POST": ("Accounts Manager",),                # post the matched rows (never the uploader)
}
LOCKED = ("channel", "campaign", "customer_name", "phone", "governorate", "address", "branch", "company", "cod_amount", "price_list", "registered_by")
CONTROLLED = ("status", "courier", "tracking_no", "shipped_on", "delivered_on", "sales_invoice", "cod_status", "settlement", "closed_on", "closed_reason")
SETTING_FIELDS = ("online_order_customer", "cod_receipt_account", "cod_fee_account")
MAX_BYTES = 2 * 1024 * 1024
READ_TYPES = (None, "read", "select", "print")


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _allowed(action, user=None, branch=None):
    return PR.decide(user or frappe.session.user, action, ACTIONS[action], branch) == "Grant"


def _require(action, what, branch=None, ref=None):
    return PR.require(action, ACTIONS[action], what, branch=branch, reference=ref)


def _locked(what):
    frappe.local.message_log = []
    frappe.throw(_("[OO_LOCKED] {0}: an online order and a courier settlement change only through their actions.").format(what),
                 frappe.PermissionError, title=_("PARIS online orders"))


def _in_scope(user, branch):
    return (not B.is_restricted(user)) or (bool(branch) and branch in B.user_branches(user))


def _require_scope(user, branch):
    if not _in_scope(user, branch):
        frappe.throw(_("[NOT_YOUR_BRANCH] An online order of another branch."), frappe.PermissionError)


def _chain_wide_closed(user, what):
    """D-036: a chain-wide view by Administrator / a non-accountant System Manager once an owner is designated."""
    from paris_erp import blind

    if not B.is_restricted(user) and blind.owner_only_figures(user):
        blind._closed(what)


def _audit(event, ref_dt, name, reason=None, branch=None, details=None):
    from paris_erp import audit_log

    audit_log.log(event, ref_dt, name, reason=reason, branch=branch, details=details)


# ---------------------------------------------------------------- settings (owner only: limits._online_changes)
def validate_settings(doc, method=None):
    cust = doc.get("online_order_customer")
    if cust and not frappe.db.exists("Customer", cust):
        frappe.throw(_("[BAD_PAYLOAD] online_order_customer: unknown customer."), frappe.ValidationError)
    for f, kinds in (("cod_receipt_account", ("Bank", "Cash")), ("cod_fee_account", None)):
        acc = doc.get(f)
        if not acc:
            continue
        a = frappe.db.get_value("Account", acc, ["account_type", "is_group", "root_type"], as_dict=True)
        if not a or a.is_group or (kinds and a.account_type not in kinds) or (not kinds and a.root_type != "Expense"):
            frappe.throw(_("[BAD_PAYLOAD] {0}: a ledger account of type Bank or Cash (receipts) / an Expense account (courier fees).").format(f),
                         frappe.ValidationError)


def _setting(f):
    return cstr(settings_read.raw(f) or "") or None


# ---------------------------------------------------------------- reservation
def reserved_qty(item_code, warehouse, exclude=None, lock=False):
    """Pieces of the item that open online orders (New .. Shipped) reserve in the warehouse (an order named by exclude left out)."""
    rows = frappe.db.sql("select i.`qty` from `tabPARIS Online Order Item` i join `tabPARIS Online Order` o on o.`name` = i.`parent` "
                         "where i.`parenttype` = 'PARIS Online Order' and o.`branch` = %(w)s and i.`item_code` = %(i)s "
                         "and o.`status` in ('New', 'Confirmed', 'Packed', 'Shipped') and o.`name` != %(x)s" + (" for update" if lock else ""),
                         {"w": warehouse, "i": item_code, "x": exclude or ""})
    return sum(cint(r[0]) for r in rows)


def _actual(item_code, warehouse, lock=False):
    rows = frappe.db.sql("select `actual_qty` from `tabBin` where `item_code` = %(i)s and `warehouse` = %(w)s" + (" for update" if lock else ""),
                         {"i": item_code, "w": warehouse})
    return flt(rows[0][0]) if rows else 0.0


def guard_sale(doc, method=None):
    """Sales Invoice / POS Invoice validate: a sale cannot take pieces open online orders reserved in that warehouse ([RESERVED]). The order's
    own invoice (made at delivery) leaves its own reservation out. A consolidated POS invoice and a return are not new sales."""
    if _skip() or cint(doc.get("is_return")) or cint(doc.get("is_consolidated")):
        return
    if doc.doctype == "Sales Invoice" and not cint(doc.get("update_stock")):
        return
    if not frappe.db.table_exists(DT) or not frappe.db.exists(DT, {"status": ["in", sorted(L.RESERVING)]}):
        return
    need = {}
    for d in doc.get("items") or []:
        wh = d.get("warehouse") or doc.get("set_warehouse")
        if d.get("item_code") and wh:
            need[(d.item_code, wh)] = need.get((d.item_code, wh), 0) + flt(d.get("stock_qty") or d.get("qty"))
    exclude = doc.flags.get("paris_online_invoice")
    for (item, wh), q in sorted(need.items()):
        res = reserved_qty(item, wh, exclude=exclude)
        if res and _actual(item, wh) - res < q:
            frappe.throw(_("[RESERVED] {0}: {1} piece(s) in {2} are reserved for online orders; only {3} can be sold.").format(
                item, res, wh, max(0, _actual(item, wh) - res)), frappe.ValidationError, title=_("PARIS online orders"))


# ---------------------------------------------------------------- the order document
def validate_order(doc):
    if _skip():
        return
    if doc.is_new():
        if not doc.flags.get("paris_online"):
            _locked(_("An online order is registered only through register()"))
        return
    before = doc.get_doc_before_save() or frappe.get_doc(DT, doc.name)
    changed = [f for f in LOCKED + CONTROLLED if cstr(doc.get(f)) != cstr(before.get(f)) and not (f == "cod_amount" and abs(flt(doc.get(f)) - flt(before.get(f))) < 0.005)]
    if _items_sig(doc) != _items_sig(before):
        changed.append("items")
    locked = [f for f in changed if f not in CONTROLLED]
    if locked or (changed and not doc.flags.get("paris_online")):
        from paris_erp import audit_log

        audit_log.defer("online_order_change_refused", DT, doc.name, reason=", ".join(changed), details={"fields": changed})
        _locked(_("Changing {0}").format(", ".join(changed)))


def _items_sig(doc):
    return sorted((cstr(d.get("item_code")), cint(d.get("qty")), round(flt(d.get("rate")), 2)) for d in doc.get("items") or [])


def validate_settlement(doc):
    if _skip():
        return
    if doc.is_new():
        if not doc.flags.get("paris_online"):
            _locked(_("A courier settlement is made only by uploading its sheet"))
        return
    if doc.flags.get("paris_online"):
        return
    before = doc.get_doc_before_save() or frappe.get_doc(ST, doc.name)
    sig = lambda d: json.dumps([d.as_dict(no_default_fields=True) for d in d.get("lines") or []], default=str, sort_keys=True)  # noqa: E731
    fields = [f.fieldname for f in frappe.get_meta(ST).fields if f.fieldtype not in ("Section Break", "Column Break", "Table")]
    if sig(doc) != sig(before) or any(cstr(doc.get(f)) != cstr(before.get(f)) for f in fields):
        _locked(_("Changing a courier settlement"))


def on_trash(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    _locked(_("Deleting it (cancel or discard it with a reason instead)"))


def before_rename(doc, old, new, merge=False):
    _locked(_("Renaming it"))


def guard_ledger(doc, method=None):
    """The Sales Invoice of an online order and the Journal Entry of a settlement are not cancelled, deleted or changed on their own."""
    if _skip() or doc.flags.get("paris_online_ledger") or not doc.get("name") or not frappe.db.table_exists(DT):
        return
    hit = (frappe.db.get_value(DT, {"sales_invoice": doc.name}, "name") if doc.doctype == "Sales Invoice"
           else frappe.db.get_value(ST, {"journal_entry": doc.name}, "name"))
    if hit:
        frappe.local.message_log = []
        frappe.throw(_("[OO_LEDGER] {0} belongs to {1}: it is not cancelled, changed or deleted on its own (a return goes through PARIS returns).").format(
            doc.name, hit), frappe.PermissionError, title=_("PARIS online orders"))


# ---------------------------------------------------------------- scope
def _order_cond(user):
    from paris_erp import blind

    if blind.owner_only_figures(user) or not _allowed("OO-VIEW", user):
        return "1=0"
    if not B.is_restricted(user):
        return ""
    allowed = B._in_list(B.user_branches(user))
    return f"`tabPARIS Online Order`.`branch` in ({allowed})" if allowed else "1=0"


def q_order(user=None, doctype=None):
    return _order_cond(user or frappe.session.user)


def q_order_item(user=None, doctype=None):
    cond = _order_cond(user or frappe.session.user)
    if cond in ("", "1=0"):
        return cond
    return f"`tabPARIS Online Order Item`.`parent` in (select `tabPARIS Online Order`.`name` from `tabPARIS Online Order` where {cond})"


def order_permission(doc, ptype=None, user=None, **kwargs):
    user = user or frappe.session.user
    if doc is None or not hasattr(doc, "get"):
        return True
    if doc.get("doctype") == ITEM_DT or doc.get("parenttype") == DT:
        parent = doc.get("parent")
        branch = frappe.db.get_value(DT, parent, "branch") if parent else None
    else:
        branch = doc.get("branch")
    if _order_cond(user) == "1=0" or not _in_scope(user, branch):
        return False
    return ptype in READ_TYPES


def _settlement_cond(user):
    from paris_erp import blind

    if blind.owner_only_figures(user) or B.is_restricted(user) or not _allowed("OO-COD-VIEW", user):
        return "1=0"
    return ""


def q_settlement(user=None, doctype=None):
    return _settlement_cond(user or frappe.session.user)


def q_settlement_line(user=None, doctype=None):
    return _settlement_cond(user or frappe.session.user)


def settlement_permission(doc, ptype=None, user=None, **kwargs):
    if doc is None or not hasattr(doc, "get"):
        return True
    return _settlement_cond(user or frappe.session.user) != "1=0" and ptype in READ_TYPES


def guard_share(doc, method=None, *args, **kwargs):
    """DocShare validate: Frappe opens a shared document whatever its has_permission hook says: these are never shared."""
    dt = doc.get("share_doctype")
    if dt == "Version" and doc.get("share_name"):
        dt = frappe.db.get_value("Version", doc.get("share_name"), "ref_doctype")
    if dt in DTS:
        frappe.local.message_log = []
        frappe.throw(_("[OO_NO_SHARE] Online orders and courier settlements are not shared; the owner gives access with a permission rule."),
                     frappe.PermissionError, title=_("PARIS online orders"))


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
    """Every route: D-036 (Administrator / a non-accountant System Manager, once an owner is designated) reaches nothing of the online orders;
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
        frappe.throw(_("[COMPANY_FIGURES] The online orders are not open to you (D-036)."), frappe.PermissionError, title=_("PARIS online orders"))
    if "Version" in named and any(x in json.dumps(fd, default=str) for x in DTS):
        frappe.local.message_log = []
        frappe.throw(_("[OO_NO_HISTORY] The history of online orders is the owner's."), frappe.PermissionError, title=_("PARIS online orders"))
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


# ---------------------------------------------------------------- register
def _price_list(branch):
    for p in B.profiles_of_branches([branch]):
        pl = frappe.db.get_value("POS Profile", p, "selling_price_list")
        if pl:
            return pl
    return frappe.db.get_single_value("Selling Settings", "selling_price_list") or "Standard Selling"


def _variant(item_code):
    rows = frappe.get_all("Item Variant Attribute", filters={"parenttype": "Item", "parent": item_code}, fields=["attribute", "attribute_value"],
                          order_by="idx asc")
    return L.safe_text(", ".join(f"{r.attribute}: {r.attribute_value}" for r in rows if r.attribute_value))


@frappe.whitelist(methods=["POST"])
def register(channel: str, customer_name: str, phone: str, governorate: str, address: str, branch: str, items, campaign: str | None = None,
             notes: str | None = None):
    """Registers an online order and reserves its pieces in the branch. Returns {name, status, cod_amount}."""
    frappe.has_permission(DT, "read", throw=True)
    user = frappe.session.user
    if isinstance(items, str):
        try:
            items = json.loads(items)
        except ValueError:
            items = None
    _require("OO-REGISTER", _("Registering an online order"), branch=branch)
    if not branch or not frappe.db.exists("Warehouse", {"name": branch, "is_group": 0}):
        frappe.throw(_("[BAD_PAYLOAD] Unknown branch."), frappe.ValidationError)
    _require_scope(user, branch)
    data = {"channel": channel, "campaign": campaign, "customer_name": customer_name, "phone": phone, "governorate": governorate, "address": address,
            "items": items}
    bad = L.order_problems(data)
    if bad:
        frappe.throw(_("[BAD_PAYLOAD] Check these fields of the order: {0}.").format(", ".join(bad)), frappe.ValidationError)
    need = L.need_by_item(items)
    price_list = _price_list(branch)
    rates = {}
    for code in sorted(need):
        it = frappe.db.get_value("Item", code, ["is_stock_item", "disabled", "has_variants", "item_name"], as_dict=True)
        if not it or not it.is_stock_item or it.disabled or it.has_variants:
            frappe.throw(_("[BAD_PAYLOAD] {0} is not a stock item that can be sold (a size / colour variant, not its template).").format(L.safe_text(code)),
                         frappe.ValidationError)
        rate = frappe.db.get_value("Item Price", {"item_code": code, "price_list": price_list}, "price_list_rate")
        if not flt(rate):
            frappe.throw(_("[NO_PRICE] {0} has no price in {1}.").format(code, price_list), frappe.ValidationError)
        rates[code] = (flt(rate), it.item_name)
    # the reservation: the Bin rows and the other open orders' lines are read with locks (two orders never take the same last piece)
    actual = {code: _actual(code, branch, lock=True) for code in sorted(need)}
    reserved = {code: reserved_qty(code, branch, lock=True) for code in sorted(need)}
    short = L.shortages(need, actual, reserved)
    if short:
        frappe.throw(_("[NO_STOCK] Not enough free stock in {0}: {1}.").format(branch, ", ".join(f"{k} (missing {v:g})" for k, v in sorted(short.items()))),
                     frappe.ValidationError, title=_("PARIS online orders"))
    doc = frappe.new_doc(DT)
    doc.update({"channel": channel, "campaign": L.safe_text(campaign) or None, "customer_name": L.safe_text(customer_name),
                "phone": L.norm_phone(phone), "governorate": governorate, "address": L.safe_text(address, 300), "branch": branch,
                "company": frappe.db.get_value("Warehouse", branch, "company"), "status": "New", "price_list": price_list,
                "notes": L.safe_text(notes, 500) or None, "registered_by": user})
    total = 0.0
    for x in items:
        code, q = x["item_code"], int(float(x["qty"]))
        rate, name = rates[code]
        doc.append("items", {"item_code": code, "item_name": name, "variant": _variant(code), "qty": q, "rate": rate, "amount": round(rate * q, 2)})
        total += rate * q
    doc.cod_amount = round(total, 2)
    doc.flags.paris_online = True
    doc.flags.ignore_permissions = True
    doc.insert()
    _audit("online_order_registered", DT, doc.name, branch=branch,
           details={"channel": channel, "campaign": doc.campaign, "cod_amount": doc.cod_amount, "items": sorted(need.items())})
    return {"name": doc.name, "status": doc.status, "cod_amount": doc.cod_amount}


# ---------------------------------------------------------------- the status actions
@frappe.whitelist(methods=["POST"])
def set_status(name: str, status: str, courier: str | None = None, tracking_no: str | None = None, reason: str | None = None,
               notify_customer: int = 0):
    """Moves an order on (Confirmed, Packed, Shipped, Delivered, Returned, Refused, Cancelled), as one transaction."""
    frappe.has_permission(DT, "read", throw=True)
    status = cstr(status).strip()
    if status not in L.STATUSES:
        frappe.throw(_("[BAD_PAYLOAD] Unknown order status."), frappe.ValidationError)
    frappe.db.sql("select `name` from `tabPARIS Online Order` where `name` = %(n)s for update", {"n": name})
    if not frappe.db.exists(DT, name):
        frappe.throw(_("[BAD_PAYLOAD] Unknown order."), frappe.ValidationError)
    doc = frappe.get_doc(DT, name, for_update=True)
    user = frappe.session.user
    _require_scope(user, doc.branch)
    if not L.can_move(doc.status, status):
        frappe.throw(_("[BAD_MOVE] An order cannot go from {0} to {1}.").format(doc.status, status), frappe.ValidationError)
    _require("OO-DELIVER" if status == "Delivered" else "OO-STATUS", _("Changing online order {0} to {1}").format(name, status),
             branch=doc.branch, ref=(DT, name))
    reason = L.safe_text(reason, 500)
    if L.needs_reason(status) and len(reason) < 10:
        frappe.throw(_("[REASON_REQUIRED] Give the reason (at least 10 characters)."), frappe.ValidationError)
    today = clock.today()
    old = doc.status
    if status == "Shipped":
        bad = L.ship_problems(courier, tracking_no)
        if not bad and not frappe.db.exists("Supplier", {"name": courier, "disabled": 0}):
            bad = ["courier"]
        if bad:
            frappe.throw(_("[BAD_PAYLOAD] Shipping needs the courier and a valid tracking number: {0}.").format(", ".join(bad)), frappe.ValidationError)
        doc.courier, doc.tracking_no, doc.shipped_on = courier, L.norm_tracking(tracking_no), today
    if status == "Delivered":
        doc.sales_invoice = _make_invoice(doc, today)
        doc.delivered_on, doc.cod_status = today, "Unpaid"
    if status in L.REASON_STATUSES:
        doc.closed_on, doc.closed_reason = today, reason
    doc.status = status
    doc.flags.paris_online = True
    doc.flags.ignore_permissions = True
    doc.save()
    _audit("online_order_" + status.lower(), DT, name, reason=reason or None, branch=doc.branch,
           details={"from": old, "to": status, "courier": doc.courier, "tracking_no": doc.tracking_no, "sales_invoice": doc.sales_invoice,
                    "cod_amount": flt(doc.cod_amount)})
    queued = None
    if status == "Shipped" and cint(notify_customer):
        queued = _queue_customer_notice(doc)
    return {"name": name, "status": status, "sales_invoice": doc.sales_invoice, "whatsapp": queued}


def _make_invoice(doc, today):
    customer = _setting("online_order_customer")
    if not customer or not frappe.db.exists("Customer", customer):
        frappe.throw(_("[OO_SETUP] The owner has not chosen the customer for online orders (PARIS Settings: online_order_customer)."),
                     frappe.ValidationError)
    # ERPNext's own sale validation checks, whatever the flags, that the person may select the customer's account (get_party_account) and
    # read the items: a person the owner granted OO-DELIVER also needs the selling permissions of a cashier (PARIS Cashier holds them).
    acc = _party_account(customer, doc.company)
    can = lambda dt, name=None: frappe.has_permission(dt, "select", name) or frappe.has_permission(dt, "read", name)  # noqa: E731
    if not (can("Account", acc) and can("Item") and frappe.has_permission("Sales Invoice", "create")):
        frappe.throw(_("[OO_SETUP] Delivering makes the sale: this person also needs the selling permissions of a cashier (PARIS Cashier)."),
                     frappe.PermissionError)
    had = frappe.flags.ignore_account_permission
    frappe.flags.ignore_account_permission = True      # the PARIS rules (D-097) decided who may deliver
    try:
        si = frappe.new_doc("Sales Invoice")
        si.update({"customer": customer, "company": doc.company, "posting_date": today, "set_posting_time": 1, "due_date": today, "update_stock": 1,
                   "set_warehouse": doc.branch, "selling_price_list": doc.price_list, "ignore_pricing_rule": 1,
                   "remarks": cstr(f"PARIS online order {doc.name} ({doc.channel}) courier {doc.courier} tracking {doc.tracking_no}")[:500]})
        for d in doc.items:
            si.append("items", {"item_code": d.item_code, "qty": d.qty, "rate": d.rate, "price_list_rate": d.rate, "warehouse": doc.branch})
        si.flags.ignore_permissions = True
        si.flags.paris_online_invoice = doc.name
        si.flags.paris_online_ledger = True
        si.set_missing_values()
        for d, src in zip(si.items, doc.items):          # the order's own prices, whatever the price list says today
            d.rate = d.price_list_rate = src.rate
            d.discount_percentage = d.discount_amount = 0
        si.insert()
        si.submit()
        return si.name
    finally:
        frappe.flags.ignore_account_permission = had


def _queue_customer_notice(doc):
    from frappe.utils.password import get_decrypted_password

    phone = get_decrypted_password(DT, doc.name, "phone", raise_exception=False)
    if not phone:
        return None
    courier_name = frappe.db.get_value("Supplier", doc.courier, "supplier_name") or doc.courier
    try:
        frappe.db.savepoint("paris_online_whatsapp")
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": doc.name,
                            "message": L.customer_message(doc.name, courier_name, doc.tracking_no, doc.cod_amount)})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
        return m.name
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_online_whatsapp")
        frappe.log_error(title="paris_erp online order whatsapp", message=cstr(exc)[:300])
        return None


@frappe.whitelist(methods=["POST"])
def customer_contact(name: str):
    """The customer's phone and address, for who may read them (D-097 OO-CONTACT, own branch). Every read is logged."""
    frappe.has_permission(DT, "read", throw=True)
    from frappe.utils.password import get_decrypted_password

    row = frappe.db.get_value(DT, name, ["branch", "customer_name", "governorate"], as_dict=True)
    if not row:
        frappe.throw(_("[BAD_PAYLOAD] Unknown order."), frappe.ValidationError)
    user = frappe.session.user
    _chain_wide_closed(user, _("The customers of the online orders"))
    _require_scope(user, row.branch)
    _require("OO-CONTACT", _("Reading the phone and address of the customer of {0}").format(name), branch=row.branch, ref=(DT, name))
    _audit("online_contact_read", DT, name, branch=row.branch, details={"fields": ["phone", "address"]})
    return {"name": name, "customer_name": row.customer_name, "governorate": row.governorate,
            "phone": get_decrypted_password(DT, name, "phone", raise_exception=False),
            "address": get_decrypted_password(DT, name, "address", raise_exception=False)}


# ---------------------------------------------------------------- the courier's settlement sheet
def _read_xlsx(raw):
    if raw[:2] != b"PK":
        frappe.throw(_("[BAD_SHEET] The file is not an Excel workbook (.xlsx)."), frappe.ValidationError)
    try:
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=False)       # formulas stay text: never read as a number
        ws = wb.worksheets[0]
        rows = []
        for r in ws.iter_rows(values_only=True, max_col=L.MAX_COLS):
            rows.append(list(r))
            if len(rows) > L.MAX_ROWS + 50:
                break
        wb.close()
        return rows
    except Exception as exc:  # noqa: BLE001
        frappe.throw(_("[BAD_SHEET] The workbook could not be read: {0}").format(L.safe_text(type(exc).__name__)), frappe.ValidationError)


@frappe.whitelist(methods=["POST"])
def upload_settlement(courier: str, filename: str, content: str):
    """Reads a courier's settlement sheet (.xlsx, base64) and matches it to the delivered orders. Posts nothing. Returns {name, summary}."""
    frappe.has_permission(ST, "read", throw=True)
    user = frappe.session.user
    _require("OO-COD-UPLOAD", _("Uploading a courier settlement sheet"))
    if B.is_restricted(user):
        frappe.throw(_("[NOT_YOUR_BRANCH] A courier settlement covers every branch."), frappe.PermissionError)
    _chain_wide_closed(user, _("The courier settlements"))
    if not courier or not frappe.db.exists("Supplier", courier):
        frappe.throw(_("[BAD_PAYLOAD] Unknown courier."), frappe.ValidationError)
    content = cstr(content)
    if len(content) > (MAX_BYTES * 4) // 3 + 8:
        frappe.throw(_("[TOO_BIG] The sheet is larger than {0} MB.").format(MAX_BYTES // (1024 * 1024)), frappe.ValidationError)
    try:
        raw = base64.b64decode(content, validate=True)
    except ValueError:
        frappe.throw(_("[BAD_SHEET] The file content is not valid."), frappe.ValidationError)
    if len(raw) > MAX_BYTES:
        frappe.throw(_("[TOO_BIG] The sheet is larger than {0} MB.").format(MAX_BYTES // (1024 * 1024)), frappe.ValidationError)
    digest = hashlib.sha256(raw).hexdigest()
    dup = frappe.db.get_value(ST, {"file_hash": digest}, "name")
    if dup:
        frappe.throw(_("[DUPLICATE] This sheet was already uploaded ({0}).").format(dup), frappe.ValidationError)
    try:
        lines = L.parse_sheet(_read_xlsx(raw))
    except ValueError as exc:
        code = "TOO_BIG" if "more than" in str(exc) else "BAD_SHEET"
        frappe.throw(_("[{0}] {1}").format(code, L.safe_text(str(exc))), frappe.ValidationError)
    tracks = sorted({ln["tracking_no"] for ln in lines if not ln["error"]})
    by = {}
    if tracks:
        for o in frappe.get_all(DT, filters={"tracking_no": ["in", tracks]}, fields=["name", "tracking_no", "cod_amount", "courier", "status", "cod_status"]):
            by.setdefault(o.tracking_no, []).append(dict(o))
    names = [n for n in (frappe.db.get_value("Supplier", courier, "supplier_name"),) if n]
    results = L.match(lines, by, courier, names)
    s = L.summary(results)
    receipt = _setting("cod_receipt_account")
    company = (frappe.db.get_value("Account", receipt, "company") if receipt else None) or frappe.defaults.get_user_default("Company") \
        or frappe.db.get_single_value("Global Defaults", "default_company")
    doc = frappe.new_doc(ST)
    doc.update({"courier": courier, "company": company, "file_name": L.safe_text(filename), "file_hash": digest, "uploaded_by": user, "status": "To Review",
                "rows_count": s["rows"], "matched_count": s["Matched"], "to_review_count": s["to_review"], "matched_amount": s["matched_amount"],
                "matched_fee": s["matched_fee"], "matched_net": s["matched_net"]})
    for r in results:
        doc.append("lines", {"row_no": r["row_no"], "tracking_no": L.safe_text(r["tracking_no"], 60), "amount": r["amount"], "fee": r["fee"],
                             "courier_text": r["courier_text"], "result": r["result"], "online_order": r["online_order"], "difference": r["difference"],
                             "error": r["error"]})
    doc.flags.paris_online = True
    doc.flags.ignore_permissions = True
    doc.flags.ignore_links = True
    doc.insert()
    _audit("cod_settlement_uploaded", ST, doc.name, details={"courier": courier, "summary": s, "sha256": digest})
    return {"name": doc.name, "summary": s}


def _party_account(customer, company):
    acc = frappe.db.get_value("Party Account", {"parenttype": "Customer", "parent": customer, "company": company}, "account")
    if not acc:
        group = frappe.db.get_value("Customer", customer, "customer_group")
        acc = frappe.db.get_value("Party Account", {"parenttype": "Customer Group", "parent": group, "company": company}, "account") if group else None
    return acc or frappe.get_cached_value("Company", company, "default_receivable_account")


@frappe.whitelist(methods=["POST"])
def post_settlement(name: str):
    """Posts the matched rows of a reviewed settlement: one Journal Entry; the orders become Collected. Never the uploader (four eyes)."""
    frappe.has_permission(ST, "read", throw=True)
    user = frappe.session.user
    if B.is_restricted(user):
        frappe.throw(_("[NOT_YOUR_BRANCH] A courier settlement covers every branch."), frappe.PermissionError)
    _chain_wide_closed(user, _("The courier settlements"))
    frappe.db.sql("select `name` from `tabPARIS COD Settlement` where `name` = %(n)s for update", {"n": name})
    if not frappe.db.exists(ST, name):
        frappe.throw(_("[BAD_PAYLOAD] Unknown settlement."), frappe.ValidationError)
    doc = frappe.get_doc(ST, name, for_update=True)
    _require("OO-COD-POST", _("Posting courier settlement {0}").format(name), ref=(ST, name))
    if doc.status != "To Review":
        frappe.throw(_("[BAD_MOVE] Settlement {0} is {1}.").format(name, doc.status), frappe.ValidationError)
    from paris_erp import owner

    if owner.same_user(user, doc.uploaded_by) and not owner.is_owner(user):
        frappe.throw(_("[FOUR_EYES] The person who uploaded a settlement does not post it."), frappe.PermissionError)
    rows = []
    for ln in doc.lines:
        if ln.result != "Matched":
            continue
        frappe.db.sql("select `name` from `tabPARIS Online Order` where `name` = %(n)s for update", {"n": ln.online_order})
        o = frappe.db.get_value(DT, ln.online_order, ["status", "cod_status", "courier", "cod_amount", "sales_invoice", "settlement", "company"], as_dict=True)
        if (not o or o.status != "Delivered" or o.cod_status == "Collected" or o.settlement or o.courier != doc.courier or not o.sales_invoice
                or o.company != doc.company
                or abs(flt(o.cod_amount) - flt(ln.amount)) > 0.005):
            ln.result = "Already Settled" if o and (o.cod_status == "Collected" or o.settlement) else "Amount Mismatch"
            continue
        rows.append({"invoice": o.sales_invoice, "amount": flt(ln.amount), "fee": flt(ln.fee), "order": ln.online_order})
    if not rows:
        frappe.throw(_("[NOTHING_TO_POST] No matched row is left to post in {0}.").format(name), frappe.ValidationError)
    receipt, fee_acc = _setting("cod_receipt_account"), _setting("cod_fee_account")
    customer = _setting("online_order_customer")
    if not receipt or not customer or frappe.db.get_value("Account", receipt, "company") != doc.company:
        frappe.throw(_("[OO_SETUP] The owner has not set the COD receipt account / online orders customer (PARIS Settings)."), frappe.ValidationError)
    try:
        jl = L.settlement_journal(rows, receipt=receipt, fee_account=fee_acc, receivable=_party_account(customer, doc.company), customer=customer)
    except ValueError:
        frappe.throw(_("[OO_SETUP] The owner has not set the courier fees account (PARIS Settings: cod_fee_account)."), frappe.ValidationError)
    cost_center = frappe.get_cached_value("Company", doc.company, "cost_center")
    had = frappe.flags.ignore_account_permission
    frappe.flags.ignore_account_permission = True
    try:
        accounts = []
        for x in jl:
            row = {"account": x["account"], "debit_in_account_currency": x["debit"], "credit_in_account_currency": x["credit"], "cost_center": cost_center}
            for k in ("party_type", "party", "reference_type", "reference_name"):
                if x.get(k):
                    row[k] = x[k]
            accounts.append(row)
        je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": doc.company, "posting_date": clock.today(),
                             "user_remark": cstr(f"PARIS courier settlement {name} ({doc.courier})")[:500], "accounts": accounts})
        je.flags.ignore_permissions = True
        je.flags.paris_online_ledger = True
        je.insert()
        je.submit()
    finally:
        frappe.flags.ignore_account_permission = had
    for r in rows:
        frappe.db.set_value(DT, r["order"], {"cod_status": "Collected", "settlement": name}, update_modified=False)
    s = L.summary([{"result": ln.result, "amount": ln.amount, "fee": ln.fee} for ln in doc.lines])
    doc.update({"status": "Posted", "journal_entry": je.name, "posted_by": user, "posted_on": now_datetime(), "matched_count": s["Matched"],
                "to_review_count": s["to_review"], "matched_amount": s["matched_amount"], "matched_fee": s["matched_fee"], "matched_net": s["matched_net"]})
    doc.flags.paris_online = True
    doc.flags.ignore_permissions = True
    doc.save()
    _audit("cod_settlement_posted", ST, name, details={"journal_entry": je.name, "orders": [r["order"] for r in rows], "amount": s["matched_amount"],
                                                       "fee": s["matched_fee"]})
    return {"name": name, "journal_entry": je.name, "posted": len(rows), "summary": s}


@frappe.whitelist(methods=["POST"])
def discard_settlement(name: str, reason: str):
    """Drops an uploaded sheet that was wrong (nothing was posted); the same file can then be uploaded again."""
    frappe.has_permission(ST, "read", throw=True)
    user = frappe.session.user
    if B.is_restricted(user):
        frappe.throw(_("[NOT_YOUR_BRANCH] A courier settlement covers every branch."), frappe.PermissionError)
    _chain_wide_closed(user, _("The courier settlements"))
    _require("OO-COD-UPLOAD", _("Discarding courier settlement {0}").format(name), ref=(ST, name))
    reason = L.safe_text(reason, 500)
    if len(reason) < 10:
        frappe.throw(_("[REASON_REQUIRED] Give the reason (at least 10 characters)."), frappe.ValidationError)
    frappe.db.sql("select `name` from `tabPARIS COD Settlement` where `name` = %(n)s for update", {"n": name})
    doc = frappe.get_doc(ST, name, for_update=True)
    if doc.status != "To Review":
        frappe.throw(_("[BAD_MOVE] Settlement {0} is {1}.").format(name, doc.status), frappe.ValidationError)
    doc.update({"status": "Discarded", "discard_reason": reason, "file_hash": f"{doc.file_hash}-discarded-{name}"})
    doc.flags.paris_online = True
    doc.flags.ignore_permissions = True
    doc.save()
    _audit("cod_settlement_discarded", ST, name, reason=reason)
    return {"name": name, "status": "Discarded"}


# ---------------------------------------------------------------- reports
def _report_rows(fields, filters):
    user = frappe.session.user
    _chain_wide_closed(user, _("The online orders reports across the whole chain"))
    _require("OO-REPORT", _("The online orders reports"))
    if B.is_restricted(user):
        branches = B.user_branches(user)
        if not branches:
            return []
        filters["branch"] = ["in", branches]
    return frappe.get_all(DT, filters=filters, fields=fields, limit_page_length=0)


@frappe.whitelist(methods=["GET", "POST"])
def channel_report(from_date: str | None = None, to_date: str | None = None):
    """Orders and return rate by channel and campaign (registered between the dates; the last 90 days by default), as the caller may see them."""
    frappe.has_permission(DT, "read", throw=True)
    today = clock.today()
    try:
        start = getdate(from_date) if from_date else add_days(today, -90)
        end = getdate(to_date) if to_date else today
    except Exception:  # noqa: BLE001
        frappe.throw(_("[BAD_PAYLOAD] Dates."), frappe.ValidationError)
    rows = _report_rows(["channel", "campaign", "status", "cod_amount"],
                        {"creation": ["between", [f"{start} 00:00:00", f"{end} 23:59:59"]]})
    return {"rows": L.channel_report(rows), "from_date": str(start), "to_date": str(end)}


@frappe.whitelist(methods=["GET", "POST"])
def unpaid_cod():
    """Cash on delivery not yet settled, by courier (delivered orders only), as the caller may see them."""
    frappe.has_permission(DT, "read", throw=True)
    rows = _report_rows(["courier", "status", "cod_status", "cod_amount", "delivered_on"], {"status": "Delivered", "cod_status": ["!=", "Collected"]})
    for r in rows:
        r["delivered_on"] = getdate(r["delivered_on"]) if r.get("delivered_on") else None
    out = L.unpaid_by_courier(rows, clock.today())
    for g in out:
        g["courier_name"] = frappe.db.get_value("Supplier", g["courier"], "supplier_name") if g["courier"] != "(none)" else g["courier"]
    return {"rows": out, "as_of": str(clock.today())}
