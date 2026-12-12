"""OFF-1 round 2 (R4 F1-F3, D-090): a till user (PARIS Cashier, not a manager / owner / chain-wide role) reads NO customer through the standard
Frappe routes (list, reportview, link search, /api/resource, frappe.client.get). The only customers he may open one by one are the POS Profile's
walk-in customer and a customer he found by exact mobile (customer_lookup) or created himself in this sale. Creating a customer stays allowed.
ERPNext core is not changed: this is a permission_query_conditions + has_permission hook."""
import json
import time

import frappe

SELECTED_TTL = 8 * 3600
TILL_ROLE = "PARIS Cashier"
MANAGER_ROLES = ("PARIS Branch Manager", "PARIS Owner")


def selected_key(customer, user=None):
    return frappe.cache.make_key(f"paris_pos_selected:{user or frappe.session.user}:{customer}")


def _list_key(user=None):
    return frappe.cache.make_key(f"paris_pos_selected_list:{user or frappe.session.user}")


def granted_customers(user=None):
    """The customers this user may read now (SQL conditions need the list; the per-customer key stays the source for is_granted)."""
    try:
        raw = frappe.cache.get(_list_key(user))
        data = json.loads(raw) if raw else {}
    except Exception:  # noqa: BLE001
        data = {}
    now = time.time()
    return {c for c, until in data.items() if isinstance(until, (int, float)) and until > now and is_granted(c, user)}


def grant(customer, user=None):
    frappe.cache.set(selected_key(customer, user), 1, ex=SELECTED_TTL)
    try:
        raw = frappe.cache.get(_list_key(user))
        data = json.loads(raw) if raw else {}
    except Exception:  # noqa: BLE001
        data = {}
    now = time.time()
    data = {c: u for c, u in data.items() if isinstance(u, (int, float)) and u > now}
    data[customer] = now + SELECTED_TTL
    frappe.cache.set(_list_key(user), json.dumps(data), ex=SELECTED_TTL)     # a lost update only hides a contact (fails closed)


def is_granted(customer, user=None):
    return bool(frappe.cache.get(selected_key(customer, user)))


def is_till_user(user=None):
    from paris_erp import branch as B

    user = user or frappe.session.user
    if user == "Administrator" or B.is_chain_wide(user):
        return False
    roles = set(frappe.get_roles(user))
    return TILL_ROLE in roles and not roles & set(MANAGER_ROLES)


def walk_in_customers(user):
    from paris_erp import branch as B

    profiles = B.allowed_profiles(user)
    return set(frappe.get_all("POS Profile", filters={"name": ["in", profiles]}, pluck="customer")) if profiles else set()


def query_conditions(user=None, doctype=None):
    return "1=0" if is_till_user(user) else ""


def has_permission(doc, ptype=None, user=None, **kwargs):
    """Can only deny. Create stays open (the new-customer path of a sale)."""
    user = user or frappe.session.user
    if not is_till_user(user):
        return True
    if ptype == "create":
        return True
    name = doc.get("name") if hasattr(doc, "get") else getattr(doc, "name", None)
    if not name or ptype not in ("read", "select", "print", "email"):
        return False
    return is_granted(name, user) or name in walk_in_customers(user)


# ---- R4r1 N1: the Contact doctype carries the same mobile numbers (Dynamic Link to the Customer). A till user reads only the contacts he made
# himself and those linked to the walk-in, a looked-up or a self-created customer. Same rule, same data, no ERPNext core change.
def _readable_customers(user):
    return walk_in_customers(user) | granted_customers(user)


def contact_query_conditions(user=None, doctype=None):
    user = user or frappe.session.user
    if not is_till_user(user):
        return ""
    allowed = _readable_customers(user)
    own = f"`tabContact`.`owner` = {frappe.db.escape(user)}"
    if not allowed:
        return f"({own})"
    names = ", ".join(frappe.db.escape(c) for c in sorted(allowed))
    return (f"({own} or exists (select 1 from `tabDynamic Link` _pdl where _pdl.parent = `tabContact`.`name` and _pdl.parenttype = 'Contact' "
            f"and _pdl.link_doctype = 'Customer' and _pdl.link_name in ({names})))")


def contact_has_permission(doc, ptype=None, user=None, **kwargs):
    """Can only deny. Create stays open (ERPNext makes a customer's contact when the cashier creates the customer)."""
    user = user or frappe.session.user
    if not is_till_user(user) or ptype == "create":
        return True
    if ptype not in ("read", "select", "print", "email", "write"):
        return False
    if doc.get("owner") == user:
        return True
    linked = {d.get("link_name") for d in (doc.get("links") or []) if d.get("link_doctype") == "Customer"}
    return bool(linked & _readable_customers(user))


def address_query_conditions(user=None, doctype=None):
    """X4_4 (N10): a till user sees only the Addresses of the customers he may read (walk-in / looked up / granted)."""
    user = user or frappe.session.user
    if not is_till_user(user):
        return ""
    allowed = _readable_customers(user)
    if not allowed:
        return "1=0"
    names = ", ".join(frappe.db.escape(c) for c in sorted(allowed))
    return (f"exists (select 1 from `tabDynamic Link` _adl where _adl.parent = `tabAddress`.`name` and _adl.parenttype = 'Address' "
            f"and _adl.link_doctype = 'Customer' and _adl.link_name in ({names}))")


def address_has_permission(doc, ptype=None, user=None, **kwargs):
    """Can only deny: a till user reads an Address only of a customer he may read; he writes none."""
    user = user or frappe.session.user
    if not is_till_user(user):
        return True
    if ptype not in ("read", "select"):
        return False
    linked = {d.get("link_name") for d in (doc.get("links") or []) if d.get("link_doctype") == "Customer"}
    return bool(linked & _readable_customers(user))


# ---- D-098 (R4r1r2 N5): the customer and mobile of every sale of the branch sit on its Sales Invoices (customer, paris_customer_phone, contact_*).
# A till user does not browse them: outside the PARIS cashier API he reads only the invoices he made in his own open shift (and so the customers he
# already knows). Returns start from the full invoice number through find_invoice_for_return, which masks the mobile of a customer he did not look up.
def _open_shifts(user):
    return frappe.get_all("POS Opening Entry", filters={"user": user, "status": "Open", "docstatus": 1}, fields=["pos_profile", "period_start_date"])


def sales_invoice_conditions(user=None, doctype=None):
    user = user or frappe.session.user
    from paris_erp.pos_guard import in_cashier_api

    if in_cashier_api() or not is_till_user(user):
        return ""
    shifts = [s for s in _open_shifts(user) if s.period_start_date]
    if not shifts:
        return "1=0"
    parts = " or ".join(f"(`tabSales Invoice`.`pos_profile` = {frappe.db.escape(s.pos_profile)} and `tabSales Invoice`.`creation` >= {frappe.db.escape(str(s.period_start_date))})"
                        for s in shifts)
    return f"(`tabSales Invoice`.`owner` = {frappe.db.escape(user)} and ({parts}))"


def sales_invoice_permission(doc, ptype=None, user=None, **kwargs):
    """Can only deny, and only reading by a till user outside the cashier API."""
    from paris_erp import branch as B
    from paris_erp.pos_guard import in_cashier_api

    user = user or frappe.session.user
    if ptype not in ("read", "select", "print", "email") or in_cashier_api() or not is_till_user(user):
        return True
    if B._granted(doc) or doc.is_new():
        return True
    if doc.get("owner") != user:
        return False
    return any(s.pos_profile == doc.get("pos_profile") and str(doc.get("creation") or "") >= str(s.period_start_date) for s in _open_shifts(user))


# ---- X4_3 (R4r1 K5): ERPNext's whitelisted get_loyalty_details has no permission check, so called in-process it returned another customer's points.
# Wrapped here (no ERPNext file is changed): a till user outside the cashier API gets it only for the walk-in or a customer he looked up.
def install_loyalty_guard():
    try:
        import functools

        from erpnext.accounts.doctype.loyalty_program import loyalty_program as LPM
    except Exception:  # noqa: BLE001
        return
    orig = getattr(LPM, "get_loyalty_details", None)
    if orig is None or getattr(orig, "_paris_guarded", False):
        return

    @functools.wraps(orig)
    def guarded(*args, **kwargs):
        from paris_erp.pos_guard import in_cashier_api

        customer = kwargs.get("customer") or (args[0] if args else None)
        user = frappe.session.user
        if not in_cashier_api() and is_till_user(user) and customer and not (is_granted(customer, user) or customer in walk_in_customers(user)):
            frappe.throw("Not permitted", frappe.PermissionError)
        return orig(*args, **kwargs)

    guarded._paris_guarded = True
    LPM.get_loyalty_details = guarded
