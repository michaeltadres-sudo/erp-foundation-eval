"""No POS sale outside the PARIS cashier flow (owner decision D-025 #1, audit findings AUD-1 / G01 / F04).

Every cashier holds Sales Invoice create/write/submit (the cashier API writes sales with the cashier's own permissions),
so without this guard a cashier could post a POS sale directly through /api/resource or frappe.client at any price, or
post a review draft. Sales Invoice / POS Invoice hooks (validate, before_submit, before_cancel, before_update_after_submit,
on_trash) refuse any POS document (is_pos, is_created_using_pos or a POS Profile, now or before this save) unless:
1. the request is inside the cashier API (cashier_api() sets frappe.flags.paris_pos_api; frappe.flags lives for one
   request on the server and no request parameter can set it; a "flags" key in a REST document is ignored), or
2. an explicit, logged exception: the user holds an EXCEPTION_ROLE and gives a reason:
   - create / edit a draft / submit by REST: the document carries paris_exception_reason (at least 10 characters);
   - submit or cancel an existing document: exception_action(invoice, action, reason) below;
   - delete a draft: the reason stored on the draft.
   Each allowed exception writes a PARIS Audit Log row (event pos_exception: who, roles, action, document, branch, why).
A PARIS Branch Manager is NOT an exception role: managers act through the cashier API (approvals) only.
Owner decision D-026 #2: the same rule covers POS Closing Entry: a shift is closed (and its cash matched) only by the
cashier API's close_shift, or as a logged exception (REST create/submit with the reason on the closing; a cancel after
the owner / Accounts Manager wrote the reason on the submitted closing, where the field is allow-on-submit)."""
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

EXCEPTION_ROLES = ("Accounts Manager", "System Manager")
REASON_FIELD = "paris_exception_reason"
MIN_REASON = 10
GUARDED = ("Sales Invoice", "POS Invoice", "POS Closing Entry")
CLOSING = "POS Closing Entry"


@contextmanager
def cashier_api():
    """Marks the rest of this request as the cashier API's own code path."""
    frappe.flags.paris_pos_api = cint(frappe.flags.paris_pos_api) + 1
    try:
        yield
    finally:
        frappe.flags.paris_pos_api = cint(frappe.flags.paris_pos_api) - 1


def in_cashier_api():
    return cint(frappe.flags.paris_pos_api) > 0


def _is_pos(d):
    return bool(d) and (d.doctype in ("POS Invoice", CLOSING) or cint(d.get("is_pos")) or cint(d.get("is_created_using_pos")) or bool(d.get("pos_profile")))


def is_pos_document(doc):
    if doc.doctype == CLOSING or _is_pos(doc):
        return True
    before = doc.get_doc_before_save() if not doc.is_new() else None
    if before is None and not doc.is_new() and doc.name:
        stored = frappe.db.get_value(doc.doctype, doc.name, ["is_pos", "is_created_using_pos", "pos_profile"], as_dict=True)
        return bool(stored) and (cint(stored.is_pos) or cint(stored.is_created_using_pos) or bool(stored.pos_profile))
    return _is_pos(before)


def is_exception_user(user=None):
    user = user or frappe.session.user
    return user == "Administrator" or bool(set(frappe.get_roles(user)) & set(EXCEPTION_ROLES))


def _refuse(action, doctype=None):
    what = _("A shift is closed (and its cash matched) only through the PARIS cashier screen's closing") if doctype == CLOSING else _(
        "A POS sale is created, changed, posted or cancelled only through the PARIS cashier screen")
    frappe.throw(_("[POS_API_ONLY] {0} (refused: {1}). An exception needs the Accounts Manager or System Manager role and a written "
                   "reason.").format(what, action), frappe.PermissionError, title=_("PARIS cashier"))


def _log_once(doc, action, reason):
    from paris_erp.audit_log import log

    key = f"paris_exception_logged_{action}"
    if doc.flags.get(key):
        return
    doc.flags[key] = True
    stored = None if doc.is_new() else frappe.db.get_value(doc.doctype, doc.name, "docstatus")
    state = {None: "new", 0: "draft", 1: "submitted", 2: "cancelled"}
    after = {"create": "draft" if cint(doc.docstatus) == 0 else "submitted", "save": "draft", "submit": "submitted", "cancel": "cancelled",
             "delete": "deleted", "update after submit": "submitted (changed)"}.get(action, action)
    log("pos_exception", doc.doctype, doc.name, reason=reason, pos_profile=doc.get("pos_profile"),
        details={"action": action, "docstatus": doc.docstatus, "is_return": cint(doc.get("is_return")), "customer": doc.get("customer"),
                 "grand_total": flt(doc.get("grand_total")), "via": "exception_action" if frappe.flags.paris_exception else "rest",
                 "before": {"state": state.get(None if stored is None else cint(stored), stored), "grand_total": flt(doc.get("grand_total"))},
                 "after": {"state": after, "grand_total": flt(doc.get("grand_total"))}})


def _check(doc, action, need_fresh_reason=False):
    if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch:
        return
    if not is_pos_document(doc):
        return
    if in_cashier_api():
        return
    if not is_exception_user():
        _refuse(action, doc.doctype)
    fresh = frappe.flags.paris_exception or {}
    if fresh.get("name") == doc.name and fresh.get("doctype") == doc.doctype:
        reason = fresh.get("reason")
    elif need_fresh_reason:
        reason = None
    else:
        reason = cstr(doc.get(REASON_FIELD)).strip()
    if not reason or len(reason) < MIN_REASON:
        frappe.throw(_("[EXCEPTION_REASON_REQUIRED] {0} of a POS sale outside the cashier screen is an exception: give the reason "
                       "(field {1}, at least {2} characters; to submit or cancel an existing one use "
                       "paris_erp.pos_guard.exception_action).").format(action, REASON_FIELD, MIN_REASON),
                     frappe.PermissionError, title=_("PARIS cashier"))
    if not doc.flags.get(f"paris_exception_logged_{action}"):
        from paris_erp import reason as RQ      # D-027 B: a real reason, not the same one as for another document today

        v = RQ.verdict(reason, MIN_REASON, reference_doctype=doc.doctype, reference_name=doc.name)
        if v:
            frappe.throw(_("[{0}] {1} of a POS document outside the cashier screen: {2}").format(v[0], action, v[1]),
                         frappe.ValidationError, title=_("PARIS cashier"))
    _log_once(doc, action, reason)


def validate(doc, method=None):
    if cint(doc.docstatus) == 1:
        return          # being submitted: before_submit checks it (one check and one log per action)
    _check(doc, "create" if doc.is_new() else "save")


def before_submit(doc, method=None):
    _check(doc, "submit")


def before_cancel(doc, method=None):
    # A POS Closing Entry may also be cancelled from the desk by the owner / Accounts Manager after he wrote the reason
    # on the closing (paris_exception_reason is allow-on-submit there); a sale needs exception_action (a fresh reason).
    _check(doc, "cancel", need_fresh_reason=doc.doctype != CLOSING)


def before_update_after_submit(doc, method=None):
    _check(doc, "update after submit", need_fresh_reason=True)


def on_trash(doc, method=None):
    _check(doc, "delete")


@frappe.whitelist(methods=["POST"])
def exception_action(invoice: str, action: str, reason: str, doctype: str = "Sales Invoice"):
    """The logged exception for an existing POS document: an Accounts Manager (or System Manager) posts a review draft
    or cancels a POS sale, with a written reason. Runs with the user's own document permissions."""
    frappe.only_for(EXCEPTION_ROLES)
    if doctype not in GUARDED or not invoice or not frappe.db.exists(doctype, invoice):
        frappe.throw(_("[BAD_PAYLOAD] {0} {1} does not exist").format(doctype, invoice))
    reason = cstr(reason).strip()
    if len(reason) < MIN_REASON:
        frappe.throw(_("[EXCEPTION_REASON_REQUIRED] Give the reason (at least {0} characters).").format(MIN_REASON))
    if action not in ("submit", "cancel"):
        frappe.throw(_("[BAD_PAYLOAD] action must be submit or cancel"))
    doc = frappe.get_doc(doctype, invoice)
    frappe.flags.paris_exception = {"doctype": doctype, "name": invoice, "reason": reason, "action": action}
    try:
        if action == "submit":
            if doc.docstatus != 0:
                frappe.throw(_("[BAD_PAYLOAD] {0} is not a draft").format(invoice))
            doc.submit()
        else:
            if doc.docstatus != 1:
                frappe.throw(_("[BAD_PAYLOAD] {0} is not submitted").format(invoice))
            doc.cancel()
    finally:
        frappe.flags.paris_exception = None
    return {"status": "submitted" if action == "submit" else "cancelled", "invoice": invoice, "docstatus": doc.docstatus}
