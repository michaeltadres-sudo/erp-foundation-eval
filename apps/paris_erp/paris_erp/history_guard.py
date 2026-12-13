"""H1-R1 (D-112, D-097 / PERM-1): Version and Deleted Document rows carry the content of the document they record (every changed value, the
whole deleted JSON). Frappe gives them to a System Manager whatever the recorded doctype, so a System Manager with no read right on Sales
Invoice read an invoice's history and a deleted invoice draft in full (run 49168869086).

The rule: a Version / Deleted Document row is readable only by a user who may read the doctype it records; for a Version row of a
document that still exists, only by a user who may read that document (branch rules included). The designated owner reads them all.
Administrator reads every doctype, so nothing changes for him. A row with no recorded doctype records nothing and stays as it is.

Named history_guard (not version_guard) because paris-f-version-guard (DVG, D-098) adds its own version_guard.py: both register their hooks by
appending, so after a merge Frappe applies both (query conditions joined by AND, either has_permission hook refuses).
"""
import frappe

FIELD = {"Version": "ref_doctype", "Deleted Document": "deleted_doctype"}


def _readable_doctypes(user):
    cache = getattr(frappe.local, "paris_version_guard_can_read", None)
    if cache is None:
        cache = {}
        frappe.local.paris_version_guard_can_read = cache
    if user not in cache:
        from frappe.utils.user import UserPermissions

        cache[user] = frozenset(UserPermissions(user).get_can_read() or ())
    return cache[user]


def _exempt(user):
    from paris_erp import owner

    return user == "Administrator" or bool(owner.is_owner(user))


def q_version(user=None, doctype=None):
    """permission_query_conditions of Version: only rows of the doctypes the user may read."""
    return _conditions("Version", user or frappe.session.user)


def q_deleted_document(user=None, doctype=None):
    """permission_query_conditions of Deleted Document: only rows of the doctypes the user may read."""
    return _conditions("Deleted Document", user or frappe.session.user)


def _conditions(doctype, user):
    if _exempt(user):
        return ""
    column = f"`tab{doctype}`.`{FIELD[doctype]}`"
    readable = sorted(_readable_doctypes(user))
    allowed = ", ".join(frappe.db.escape(dt) for dt in readable)
    inside = f" or {column} in ({allowed})" if allowed else ""
    return f"(ifnull({column}, '') = ''{inside})"


def has_permission(doc, ptype=None, user=None, **kwargs):
    """has_permission of Version and Deleted Document (can only deny): the recorded doctype, and for a Version row the recorded document, must be
    readable by the user."""
    user = user or frappe.session.user
    if _exempt(user) or doc is None or isinstance(doc, str):
        return True
    recorded = doc.get(FIELD.get(doc.doctype, "ref_doctype"))
    if not recorded:
        return True
    if recorded not in _readable_doctypes(user):
        return False
    if doc.doctype == "Version" and doc.get("docname") and frappe.db.exists(recorded, doc.get("docname")):
        return bool(frappe.has_permission(recorded, "read", doc=doc.get("docname"), user=user))
    return True
