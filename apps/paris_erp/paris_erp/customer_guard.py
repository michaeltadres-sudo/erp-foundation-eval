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
