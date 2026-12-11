"""OFF-1 round 2 (R4 F1-F3, D-090): a till user (PARIS Cashier, not a manager / owner / chain-wide role) reads NO customer through the standard
Frappe routes (list, reportview, link search, /api/resource, frappe.client.get). The only customers he may open one by one are the POS Profile's
walk-in customer and a customer he found by exact mobile (customer_lookup) or created himself in this sale. Creating a customer stays allowed.
ERPNext core is not changed: this is a permission_query_conditions + has_permission hook."""
import frappe

SELECTED_TTL = 8 * 3600
TILL_ROLE = "PARIS Cashier"
MANAGER_ROLES = ("PARIS Branch Manager", "PARIS Owner")


def selected_key(customer, user=None):
    return frappe.cache.make_key(f"paris_pos_selected:{user or frappe.session.user}:{customer}")


def grant(customer, user=None):
    frappe.cache.set(selected_key(customer, user), 1, ex=SELECTED_TTL)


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
