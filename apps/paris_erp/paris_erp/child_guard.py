"""Review 8 R8-1 / R8-2: a child row (Sales Invoice Payment, Sales Invoice Item, POS Opening Entry Detail, POS Closing
Entry Detail, POS Invoice Reference, Payment Entry Reference, Journal Entry Account, POS Profile User, Has Role, ...) is
written only together with its parent, by the parent's own save.

Frappe's REST layers (/api/resource, /api/v1/resource, /api/v2/document) create, change and delete a child doctype
like any other document: a row POSTed on its own is inserted WITHOUT the parent's validation, without the parent's
permission check, and without a PARIS Audit Log row. A blind cashier could POST a Sales Invoice Payment of -100 on his own
submitted sale and move the server's expected drawer amount (review 8 X01); an accountant could list a user who holds
forbidden roles on a POS Profile (review 8 K01).

Two layers (the first is the cheaper and answers every route that names the doctype in its path, the second answers
every other route that ends in a save of a child document on its own: frappe.client.set_value / save / bulk_update,
frappe.desk.form.save.savedocs, frappe.delete_doc of a child, ...):
1. route(): before_request refuses POST / PUT / PATCH / DELETE on a child doctype through /api/resource,
   /api/v1/resource and /api/v2/document, for every user including Administrator;
2. refuse_alone(): doc_events "*" before_insert / validate / before_update_after_submit / on_trash. Frappe runs these hooks
   for a document's OWN save only: the save of a parent never runs them for its child rows (children are written by
   db_insert / db_update of the parent's save), so a child document that reaches them is being saved on its own.
Allow-list (what Frappe's own code does with a child on its own, found by a scan of frappe v16.60.2 and erpnext v16.60.0):
- DefaultValue: frappe.defaults.add_default inserts a DefaultValue row directly (user and global defaults).
Install / migrate / patch / uninstall run unguarded. Refusals: [CHILD_ROW_ALONE] (HTTP 403)."""
from urllib.parse import unquote

import frappe
from frappe import _

ALLOWED_ALONE = {"DefaultValue"}
ROUTE_PREFIXES = ("/api/resource/", "/api/v1/resource/", "/api/v2/document/")
WRITE_VERBS = ("POST", "PUT", "PATCH", "DELETE")


def _refuse(what):
    frappe.local.message_log = []
    frappe.throw(_("[CHILD_ROW_ALONE] {0}: a child row is written only together with its parent document (the parent's own save "
                   "validates it); saving or deleting one on its own is refused.").format(what), frappe.PermissionError,
                 title=_("Child rows"))


def is_child(doctype):
    if not doctype or not isinstance(doctype, str):
        return False
    try:
        return bool(frappe.get_meta(doctype).istable)
    except Exception:  # noqa: BLE001  (an unknown doctype: Frappe answers the request itself)
        return False


def route(path, verb):
    """before_request: no write to a child doctype through a REST route that names the doctype."""
    if verb not in WRITE_VERBS:
        return
    for prefix in ROUTE_PREFIXES:
        if path.startswith(prefix):
            doctype = unquote(path[len(prefix):].split("/")[0])
            if doctype not in ALLOWED_ALONE and is_child(doctype):
                _refuse(f"{verb} {doctype}")
            return


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


DECISION_KEY_PREFIX = "paris_cap_"     # capabilities._decision_key: the owner's per-person decisions (D-097) live in user-default rows with this key


def protected_decision_row(doc):
    """RF3 r1 m4: a DefaultValue row that stores a capability decision (grant / ask / block). Nobody grants himself more than he has (D-097): only Administrator (the owner) or
    install / migrate / bench code may write or delete one. Any other user, including the person it is about, is refused on every route (client insert / save / set_value / delete)."""
    return doc.doctype == "DefaultValue" and str(doc.get("defkey") or "").startswith(DECISION_KEY_PREFIX)


def decision_rows_changed(doc):
    """A User document whose `defaults` rows carry a different set of capability-decision rows than the database has (frappe.client.insert / save of a DefaultValue with a parent
    appends the row to the User and saves the USER, so no child hook runs: the parent is where it is caught)."""
    rows = doc.get("defaults") or []
    mine = {(r.get("defkey"), r.get("defvalue")) for r in rows if str(r.get("defkey") or "").startswith(DECISION_KEY_PREFIX)}
    if not doc.get("name") or doc.is_new():
        return bool(mine)
    stored = {(r.defkey, r.defvalue) for r in frappe.get_all("DefaultValue", filters={"parent": doc.name, "defkey": ["like", DECISION_KEY_PREFIX + "%"]}, fields=["defkey", "defvalue"])}
    return mine != stored


def refuse_alone(doc, method=None):
    """doc_events "*": a child document saved or deleted on its own."""
    if frappe.session.user != "Administrator" and not _skip() and (protected_decision_row(doc) or (doc.doctype == "User" and method != "on_trash" and decision_rows_changed(doc))):
        _refuse(f"{method or 'save'} capability decision")
    if doc.doctype in ALLOWED_ALONE or _skip():
        return
    if is_child(doc.doctype):
        _refuse(f"{method or 'save'} {doc.doctype} {doc.get('name') or ''}".strip())
