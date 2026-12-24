"""F34 FIXED OBLIGATIONS REMINDERS / الالتزامات الثابتة (owner decision D-086). The rules are in obligation_logic.py; this is the Frappe side.

- PARIS Obligation: a fixed obligation or a document with a due / expiry date: shop rent, electricity / water / gas, phone, social insurance, taxes
  paid through the accountant (a reminder only), lease contracts, licences, the commercial registry, insurance policies, subscriptions. Company,
  optional branch, expected amount, due date, repeats (monthly ... yearly), its own reminder days, the contract / licence number and a PRIVATE copy
  of the document.
- Reminders: every morning (and send_reminders), an Open obligation whose due date is within its days (its own, else the owner's default in PARIS
  Settings obligation_reminder_days) or passed gets ONE reminder per due date: a desk alert to the owner and a WhatsApp message QUEUED Pending to
  the owner (nothing is sent here). Those messages start with obligation_logic.MESSAGE_PREFIX and are the owner's alone.
- mark_done: NOTHING is paid or posted. "Paid" only LINKS an existing SUBMITTED Payment Entry (money out) or Journal Entry of the same company that
  marks no other obligation (one document, one obligation: a unique key in the database); a different amount is flagged, not refused. A renewal or
  a reminder-only obligation (tax via the accountant) is marked with a note. Repeating obligations: the next due date is created (once); a
  renewal may give the new expiry date. The payment cancelled later: the obligation opens again and the owner is told. unlink_payment: the owner's
  undo of a wrong link.
- After done or cancelled nothing of an obligation is edited (owner included); an obligation is never deleted or renamed; its document file is
  never deleted, moved or made public; nothing of it is shared (DocShare); no Version rows (track_changes 0, reminder messages too).
- Who (D-097, permission_rules), every action's DEFAULT = nobody: the owner only. OBL-VIEW read; OBL-MANAGE register / edit / cancel; OBL-MARK mark
  paid / renewed (an accountant, if the owner grants it); OBL-UNLINK undo a link; OBL-FILES open the attached documents. Fixed (never
  configurable): Guest; a PARIS cashier; D-036 (Administrator / a non-owner System Manager who is no accountant once an owner is designated,
  refused at every route by before_request); branch isolation (a branch manager, if granted, sees his own branches' obligations only, never a
  company-wide one); every act is logged (PARIS Audit Log).
- Merge point F26 (cash flow forecast): cashflow_items(company, today, days) -> [{"kind": "obligations", "date", "amount"(, "projected")}], money OUT.
- The phone page /paris-obligations (Arabic, right to left): overdue, due soon, later, recently done; each opens the desk form, where the buttons
  are (paris_obligation.js)."""
import posixpath
import secrets
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, get_datetime, getdate, now_datetime

from paris_erp import branch as B
from paris_erp import clock
from paris_erp import obligation_logic as L
from paris_erp import permission_rules as PR
from paris_erp import settings_read

DT = "PARIS Obligation"
PWA = "PARIS WhatsApp Message"
PATH = "paris-obligations"
CASHIER_ROLE = "PARIS Cashier"
SETTING = "obligation_reminder_days"
# D-097: the actions of this feature and their DEFAULT roles (none: the owner only); the owner changes them per person (PARIS Permission Rule)
ACTIONS = {
    "OBL-VIEW": (),         # read the obligations (list, form, phone page)
    "OBL-MANAGE": (),       # register, correct while open, cancel, attach a document
    "OBL-MARK": (),         # mark paid (link an existing payment) / renewed / done
    "OBL-UNLINK": (),       # undo a payment link
    "OBL-FILES": (),        # open the attached documents (contracts, licences, policies)
}
EDITABLE = ("title", "kind", "company", "branch", "due_date", "amount", "recurrence", "reminder_days", "counterparty", "reference_no", "document_file",
            "notes")
CONTROLLED = ("status", "done_as", "done_on", "done_by", "done_note", "payment_doctype", "payment_document", "payment_amount", "amount_mismatch",
              "payment_difference", "payment_key", "previous_obligation", "next_obligation", "reminded_for", "due_day", "registered_by", "cancel_reason")
NUM = ("amount", "payment_amount", "payment_difference")
INT = ("reminder_days", "amount_mismatch", "due_day")
DATES = ("due_date", "reminded_for")
STAMPS = ("done_on",)
CLEAR_DONE = {"status": "Open", "done_as": None, "done_on": None, "done_by": None, "done_note": None, "payment_doctype": None, "payment_document": None,
              "payment_amount": 0, "amount_mismatch": 0, "payment_difference": 0, "payment_key": None}
READ_TYPES = (None, "read", "select", "print", "report", "export")


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _throw(code, msg, exc=frappe.ValidationError):
    frappe.throw(f"[{code}] {msg}", exc, title=_("PARIS obligations"))


# ---------------------------------------------------------------- the owner's setting
def default_days():
    try:
        return L.norm_reminder_days(settings_read.raw(SETTING))
    except ValueError:
        return L.DEFAULT_REMINDER_DAYS


def _norm_setting(v):
    if v in (None, ""):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return cstr(v)


def owner_setting_changes(doc, before=None):
    """[(field, before, after)] when this save changes the default reminder days (read against what is stored; a missing row is not a change to
    its default). limits._owner_changes refuses it to anyone but the owner and logs it with the fresh reason."""
    a, b = _norm_setting(settings_read.raw(SETTING)), _norm_setting(doc.get(SETTING))
    if a is None and b in (None, L.DEFAULT_REMINDER_DAYS):
        return []
    return [] if a == b else [(SETTING, a, b)]


def validate_settings(doc, method=None):
    if _skip() or not owner_setting_changes(doc):
        return
    try:
        L.norm_reminder_days(doc.get(SETTING))
    except ValueError as e:
        _throw("BAD_PAYLOAD", cstr(e))


# ---------------------------------------------------------------- who (D-097 + the fixed guards)
def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(is_owner(user))


def _fixed_out(user):
    """Never configurable: Guest; a PARIS cashier (who is no branch manager); D-036 (Administrator / non-owner System Manager once designated)."""
    if not user or user == "Guest":
        return True
    if _is_owner(user):
        return False
    from paris_erp import blind

    if blind.owner_only_figures(user) or user == "Administrator":
        return True
    roles = set(frappe.get_roles(user))
    return CASHIER_ROLE in roles and B.MANAGER_ROLE not in roles


def _branches(user, action):
    """None: every branch and the company-wide obligations; else the branches where this person's decision for the action is Grant (his own
    branches only when he is branch-restricted). [] : nothing."""
    if _fixed_out(user):
        return []
    if _is_owner(user):
        return None
    if not B.is_restricted(user):
        if PR.decide(user, action, ACTIONS[action]) == "Grant":
            return None
        cand = sorted(set(frappe.get_all(PR.DT, filters={"user": user, "action": action, "decision": "Grant", "branch": ["is", "set"]}, pluck="branch")))
    else:
        cand = B.user_branches(user)
    return [b for b in cand if PR.decide(user, action, ACTIONS[action], b) == "Grant"]


def _in_scope(user, action, branch):
    s = _branches(user, action)
    return s is None or (bool(branch) and branch in s)


def _refuse_fixed(user, what):
    from paris_erp import audit_log, blind

    if blind.owner_only_figures(user):
        blind._closed(what)
    audit_log.defer("permission_refused", DT, None, reason=what, details={"action": "fixed", "user": user, "rule": "obligations are the owner's"})
    _throw("NOT_ALLOWED", _("{0}: the fixed obligations are not open to you.").format(what), frappe.PermissionError)


def _require(action, what, branch=None, name=None):
    user = frappe.session.user
    if _fixed_out(user):
        _refuse_fixed(user, what)
    if not _is_owner(user) and B.is_restricted(user) and (not branch or branch not in B.user_branches(user)):
        _throw("NOT_YOUR_BRANCH", _("{0}: another branch or the whole company.").format(what), frappe.PermissionError)   # never configurable
    PR.require(action, ACTIONS[action], what, branch=branch, reference=(DT, name) if name else None)


def _require_view(what=None):
    """The branches the caller may read (None = all). A non-empty answer, or the refusal (with its Ask / Block wording)."""
    user = frappe.session.user
    what = what or _("The fixed obligations")
    if _fixed_out(user):
        _refuse_fixed(user, what)
    scope = _branches(user, "OBL-VIEW")
    if scope == []:
        PR.require("OBL-VIEW", ACTIONS["OBL-VIEW"], what)      # refuses (Ask or Block)
        _throw("NOT_ALLOWED", what, frappe.PermissionError)
    return scope


# ---------------------------------------------------------------- the obligation document
def _norm(f, v):
    if f in NUM:
        return round(flt(v), 2)
    if f in INT:
        return cint(v)
    if f in DATES:
        return str(getdate(v)) if v else ""
    if f in STAMPS:
        return str(get_datetime(v))[:19] if v else ""
    return cstr(v)


def before_insert(doc, method=None):
    """A new obligation from a client: the fields only the obligation actions write are wiped (no status, payment, link or reminder sent)."""
    if _skip() or doc.flags.get("paris_obligation"):
        return
    for f in CONTROLLED:
        doc.set(f, None)
    doc.status = "Open"


def _check(doc):
    bad = L.problems({f: doc.get(f) for f in ("title", "kind", "due_date", "amount", "recurrence", "reminder_days")})
    if bad:
        _throw("BAD_PAYLOAD", _("Check these fields of the obligation: {0}.").format(", ".join(bad)))
    doc.recurrence = doc.recurrence or "None"
    doc.amount = L.money(doc.amount)
    if not doc.company or not frappe.db.exists("Company", doc.company):
        _throw("BAD_PAYLOAD", _("Unknown company."))
    if doc.branch:
        wh = frappe.db.get_value("Warehouse", doc.branch, ["company", "is_group"], as_dict=True)
        if not wh or wh.is_group or wh.company != doc.company:
            _throw("BAD_PAYLOAD", _("The branch must be a branch (warehouse) of the obligation's company."))


def validate(doc, method=None):
    if _skip():
        return
    if doc.is_new():
        _check(doc)
        if not doc.flags.get("paris_obligation"):
            _require("OBL-MANAGE", _("Registering a fixed obligation"), branch=doc.branch)
            doc.registered_by = frappe.session.user
            doc.status = "Open"
        doc.due_day = cint(doc.due_day) or getdate(doc.due_date).day
        return
    before = doc.get_doc_before_save() or frappe.get_doc(DT, doc.name)
    changed = [f for f in EDITABLE + CONTROLLED if _norm(f, doc.get(f)) != _norm(f, before.get(f))]
    if not changed:
        return
    if [f for f in changed if f in CONTROLLED] or before.status != "Open":
        _locked(doc, changed, before)
    _require("OBL-MANAGE", _("Correcting obligation {0}").format(doc.name), branch=before.branch, name=doc.name)
    if cstr(doc.branch) != cstr(before.branch):
        _require("OBL-MANAGE", _("Moving obligation {0} to another branch").format(doc.name), branch=doc.branch, name=doc.name)
    _check(doc)
    if "due_date" in changed:
        doc.due_day = getdate(doc.due_date).day


def _locked(doc, changed, before):
    from paris_erp import audit_log

    audit_log.defer("obligation_change_refused", DT, doc.name, reason=", ".join(changed),
                    details={"fields": changed, "before": {f: cstr(before.get(f)) for f in changed}, "after": {f: cstr(doc.get(f)) for f in changed}})
    _throw("OBLIGATION_LOCKED", _("An obligation is not edited once paid, renewed or cancelled, and its status, payment and reminders change only "
                                  "through the obligation actions ({0}).").format(", ".join(changed)), frappe.PermissionError)


def after_insert(doc, method=None):
    from paris_erp import audit_log

    audit_log.log("obligation_registered", DT, doc.name, reason=cstr(doc.title)[:140], branch=doc.branch,
                  details={"kind": doc.kind, "company": doc.company, "due_date": str(doc.due_date), "amount": flt(doc.amount), "recurrence": doc.recurrence,
                           "previous": doc.previous_obligation})


def on_update(doc, method=None):
    if _skip() or doc.is_new():
        return
    before = doc.get_doc_before_save()
    if before is None:
        return
    changed = [f for f in EDITABLE if _norm(f, doc.get(f)) != _norm(f, before.get(f))]
    if changed:
        from paris_erp import audit_log

        audit_log.log("obligation_corrected", DT, doc.name, branch=doc.branch, reason=", ".join(changed),
                      details={"before": {f: cstr(before.get(f)) for f in changed}, "after": {f: cstr(doc.get(f)) for f in changed}})


def on_trash(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    _throw("OBLIGATION_LOCKED", _("A fixed obligation is never deleted: cancel it (with a reason)."), frappe.PermissionError)


def before_rename(doc, old, new, merge=False):
    _throw("OBLIGATION_LOCKED", _("A fixed obligation is not renamed."), frappe.PermissionError)


# ---------------------------------------------------------------- scope at the query and the document
def q_obligation(user=None, doctype=None):
    from paris_erp import blind

    blind.guard_aggregate_query(DT)
    user = user or frappe.session.user
    s = _branches(user, "OBL-VIEW")
    if s is None:
        return ""
    allowed = B._in_list(s)
    return f"`tab{DT}`.`branch` in ({allowed})" if allowed else "1=0"


def has_permission(doc, ptype=None, user=None, **kwargs):
    """Frappe 16: a hook can only refuse (False); True = no objection. A new document: the insert checks OBL-MANAGE itself (validate)."""
    user = user or frappe.session.user
    br = doc.get("branch")
    if ptype == "create":
        return not _fixed_out(user)
    view = _in_scope(user, "OBL-VIEW", br) if br else _branches(user, "OBL-VIEW") is None
    if ptype in READ_TYPES:
        return view
    if ptype == "write":
        return view and (_in_scope(user, "OBL-MANAGE", br) if br else _branches(user, "OBL-MANAGE") is None)
    return False                    # delete, share, submit, cancel, amend, email ...: never through Frappe's own routes


# ---------------------------------------------------------------- the private documents (File)
def _norm_url(url):
    p = unquote(cstr(url)).split("?", 1)[0].split("#", 1)[0].strip()
    while "//" in p:
        p = p.replace("//", "/")
    return posixpath.normpath(p) if p else ""


def _protected_url(url):
    """Whether a file address or name points at an obligation's document, however it is written (the file NAME is compared)."""
    base = _norm_url(url).rsplit("/", 1)[-1].lower()
    if not base or base in (".", ".."):
        return False
    return bool(frappe.db.sql("""select 1 from `tabFile` where attached_to_doctype = 'PARIS Obligation'
        and lower(substring_index(file_url, '/', -1)) = %s limit 1""", (base,)))


def _file_obligation(row):
    """The obligation a File row belongs to ("" when its address is an obligation document's), None for any other file."""
    if not row:
        return None
    if row.get("attached_to_doctype") == DT:
        return cstr(row.get("attached_to_name")) or ""
    if _protected_url(row.get("file_url")) or (row.get("file_name") and _protected_url(row.get("file_name"))):
        return ""
    return None


def _file_reader(user, ob_name):
    if _fixed_out(user):
        return False
    if _is_owner(user):
        return True
    br = frappe.db.get_value(DT, ob_name, "branch") if ob_name else None
    return _in_scope(user, "OBL-FILES", br) if br else _branches(user, "OBL-FILES") is None


def file_permission(doc, ptype=None, user=None, **kwargs):
    """No objection (True) for any other file: Frappe's own File rule runs as well."""
    ob = _file_obligation(doc)
    if ob is None:
        return True
    user = user or frappe.session.user
    if ptype in READ_TYPES:
        return _file_reader(user, ob)
    return _is_owner(user)


def q_file(user=None, doctype=None):
    user = user or frappe.session.user
    s = _branches(user, "OBL-FILES")
    if s is None:
        return ""
    hidden = "ifnull(`tabFile`.`attached_to_doctype`, '') != 'PARIS Obligation'"
    allowed = B._in_list(s)
    if allowed:
        return (f"({hidden} or `tabFile`.`attached_to_name` in (select o.name from `tab{DT}` o where o.branch in ({allowed})))")
    return hidden


def guard_file(doc, method=None, *args, **kwargs):
    """A document of an obligation: attached by who may manage that obligation, PRIVATE only, never deleted, moved, made public or copied by its
    address onto another document (Administrator included). Frappe deletes a file's bytes only when no other File row uses its address: each
    document has a second (keeper) row, so even a delete that slipped through would not lose it."""
    if _skip() or doc.flags.get("paris_obligation_keeper"):
        return
    if method == "on_trash":
        if _file_obligation(doc) is not None:
            _throw("OBLIGATION_LOCKED", _("An obligation's document is never deleted."), frappe.PermissionError)
        return
    if method == "before_insert" or doc.is_new():
        if doc.get("attached_to_doctype") == DT:
            ob = frappe.db.get_value(DT, doc.get("attached_to_name"), ["name", "branch"], as_dict=True) if doc.get("attached_to_name") else None
            if not ob:
                _throw("BAD_PAYLOAD", _("Unknown obligation."))
            _require("OBL-MANAGE", _("Attaching a document to obligation {0}").format(ob.name), branch=ob.branch, name=ob.name)
            if not cint(doc.get("is_private")):
                _throw("OBLIGATION_FILE_PRIVATE", _("An obligation's document is kept as a PRIVATE file (tick Private)."))
        elif doc.get("file_url") and _protected_url(doc.get("file_url")):
            _throw("OBLIGATION_LOCKED", _("An obligation's document is not copied onto another document."), frappe.PermissionError)
        return
    old = doc.get_doc_before_save()
    if old is None:
        old = frappe._dict(frappe.db.get_value("File", doc.name, ["attached_to_doctype", "attached_to_name", "file_url", "is_private", "file_name"],
                                               as_dict=True) or {})
    if _file_obligation(old) is None and _file_obligation(doc) is None:
        return
    if any(cstr(doc.get(f)) != cstr(old.get(f)) for f in ("attached_to_doctype", "attached_to_name", "file_url")) or cint(doc.get("is_private")) != cint(old.get("is_private")):
        _throw("OBLIGATION_LOCKED", _("An obligation's document is not moved, re-pointed or made public."), frappe.PermissionError)


def file_after_insert(doc, method=None):
    if doc.flags.get("paris_obligation_keeper") or doc.get("attached_to_doctype") != DT or cint(doc.get("is_folder")) or not doc.get("file_url"):
        return
    k = frappe.get_doc({"doctype": "File", "file_name": doc.file_name, "file_url": doc.file_url, "is_private": 1, "attached_to_doctype": DT,
                        "attached_to_name": doc.attached_to_name})
    k.flags.paris_obligation_keeper = True
    k.flags.ignore_permissions = True
    k.flags.ignore_duplicate_entry_error = True
    k.insert()
    frappe.db.set_value("File", k.name, "owner", "Administrator", update_modified=False)


# ---------------------------------------------------------------- the owner's messages (PARIS WhatsApp Message)
def _is_reminder(message):
    return cstr(message).startswith(L.MESSAGE_PREFIX)


def q_whatsapp(user=None, doctype=None):
    user = user or frappe.session.user
    if _is_owner(user):
        return ""
    return "ifnull(`tabPARIS WhatsApp Message`.`message`, '') not like " + frappe.db.escape(L.MESSAGE_PREFIX + "%")


def whatsapp_permission(doc, ptype=None, user=None, **kwargs):
    user = user or frappe.session.user
    if not _is_reminder(doc.get("message")):
        return True
    return _is_owner(user)


def guard_whatsapp(doc, method=None, *args, **kwargs):
    """The owner's obligation messages are written by this module only: never typed, re-worded or deleted by another person; their status may
    change (the future sender); no Version row keeps their text."""
    if _skip() or doc.flags.get("paris_obligation"):
        return
    if method == "before_insert":
        if _is_reminder(doc.get("message")):
            _throw("OBLIGATION_LOCKED", _("An obligation reminder is written by the system only."), frappe.PermissionError)
        return
    if method == "on_trash":
        if _is_reminder(doc.get("message")) and not _is_owner(frappe.session.user):
            _throw("OBLIGATION_LOCKED", _("An obligation reminder is the owner's."), frappe.PermissionError)
        return
    if doc.is_new():
        return
    old = frappe._dict(frappe.db.get_value(PWA, doc.name, ["message", "phone", "customer_name", "sales_invoice"], as_dict=True) or {})
    if _is_reminder(old.get("message")):
        doc.flags.ignore_version = True
        if any(cstr(doc.get(f)) != cstr(old.get(f)) for f in ("message", "phone", "customer_name", "sales_invoice")):
            _throw("OBLIGATION_LOCKED", _("An obligation reminder is not re-worded or re-addressed."), frappe.PermissionError)
    elif _is_reminder(doc.get("message")):
        _throw("OBLIGATION_LOCKED", _("A message is not turned into an obligation reminder."), frappe.PermissionError)


def guard_share(doc, method=None, *args, **kwargs):
    """A DocShare opens a document past every has_permission hook: never on an obligation, its documents or the owner's reminders."""
    if _skip():
        return
    dt, name = doc.get("share_doctype"), cstr(doc.get("share_name"))
    hit = dt == DT
    if not hit and dt == "File" and name:
        hit = _file_obligation(frappe.db.get_value("File", name, ["attached_to_doctype", "attached_to_name", "file_url", "file_name"], as_dict=True)) is not None
    if not hit and dt == PWA and name:
        hit = _is_reminder(frappe.db.get_value(PWA, name, "message"))
    if hit:
        _throw("OBLIGATION_LOCKED", _("The fixed obligations are not shared: the owner gives access per person (PARIS Permission Rule)."),
               frappe.PermissionError)


# ---------------------------------------------------------------- actions
def _get(name):
    if not name or not frappe.db.exists(DT, name):
        _throw("NOT_FOUND", _("Unknown obligation."), frappe.DoesNotExistError)
    frappe.db.sql("select name from `tabPARIS Obligation` where name = %s for update", (name,))
    return frappe.get_doc(DT, name)


def _reason(text, what, n=5):
    t = cstr(text).strip()
    if len(t) < n:
        _throw("REASON_REQUIRED", _("{0}: write a note (at least {1} characters).").format(what, n))
    return t[:500]


def _payment(doc, payment_doctype, payment_document):
    user = frappe.session.user
    if payment_doctype not in L.PAYMENT_DOCTYPES:
        _throw("PAYMENT_KIND", _("Only a Payment Entry or a Journal Entry marks an obligation paid."))
    fields = ["name", "docstatus", "company"] + (["payment_type", "paid_amount"] if payment_doctype == "Payment Entry" else ["total_debit"])
    row = frappe.db.get_value(payment_doctype, cstr(payment_document), fields, as_dict=True) if payment_document else None
    if not row:
        _throw("PAYMENT_NOT_FOUND", _("Unknown payment document."))
    if not _is_owner(user) and not frappe.has_permission(payment_doctype, "read", doc=row.name, user=user):
        _throw("NOT_ALLOWED", _("You cannot read this payment document."), frappe.PermissionError)
    key = L.payment_key(payment_doctype, row.name)
    linked = frappe.db.get_value(DT, {"payment_key": key}, "name")
    code = L.payment_problem({"doctype": payment_doctype, "docstatus": row.docstatus, "company": row.company, "payment_type": row.get("payment_type"),
                              "linked_to": linked}, {"name": doc.name, "company": doc.company})
    if code:
        _throw(code, _("This document cannot mark the obligation paid ({0}).").format(code))
    paid = flt(row.get("paid_amount")) if payment_doctype == "Payment Entry" else flt(row.get("total_debit"))
    return row.name, key, paid


def _make_next(doc, date):
    n = frappe.get_doc({"doctype": DT, **{f: doc.get(f) for f in EDITABLE}, "due_date": date, "status": "Open", "previous_obligation": doc.name,
                        "due_day": cint(doc.due_day) or getdate(doc.due_date).day, "registered_by": doc.registered_by})
    n.flags.paris_obligation = True
    n.flags.ignore_permissions = True
    n.insert()
    return n.name


@frappe.whitelist(methods=["POST"])
def mark_done(name: str, payment_doctype: str | None = None, payment_document: str | None = None, new_due_date: str | None = None,
              note: str | None = None):
    """Mark an Open obligation paid (by linking an existing submitted payment), renewed or done. Nothing is paid or posted here."""
    doc = _get(name)
    _require("OBL-MARK", _("Marking obligation {0} paid / renewed").format(name), branch=doc.branch, name=name)
    if not frappe.has_permission(DT, "read", doc):  # the action rule passed; he must also be able to read this one
        _throw("NOT_ALLOWED", _("You cannot read obligation {0}.").format(name), frappe.PermissionError)
    if doc.status != "Open":
        _throw("OBLIGATION_NOT_OPEN", _("Obligation {0} is {1}.").format(name, doc.status))
    pay = None
    if payment_doctype or payment_document:
        pay = _payment(doc, payment_doctype, payment_document)
    elif flt(doc.amount) > 0:
        _throw("PAYMENT_REQUIRED", _("Choose the Payment Entry or Journal Entry that paid it (the system does not pay or post anything)."))
    note = cstr(note).strip()[:500] if pay else _reason(note, _("Marking without a payment document"))
    new_due = None
    if new_due_date:
        try:
            new_due = getdate(new_due_date)
        except Exception:  # noqa: BLE001
            new_due = None
        if not new_due or new_due <= getdate(doc.due_date):
            _throw("BAD_PAYLOAD", _("The new due / expiry date must be after {0}.").format(doc.due_date))
    flag, diff = L.mismatch(doc.amount, pay[2]) if pay else (False, 0.0)
    values = {"status": "Done", "done_as": L.done_as(doc.kind, bool(pay), bool(new_due)), "done_on": now_datetime(), "done_by": frappe.session.user,
              "done_note": note or None, "payment_doctype": payment_doctype if pay else None, "payment_document": pay[0] if pay else None,
              "payment_amount": L.money(pay[2]) if pay else 0, "amount_mismatch": 1 if flag else 0, "payment_difference": diff,
              "payment_key": pay[1] if pay else None}
    try:
        frappe.db.savepoint("paris_obligation_mark")
        frappe.db.set_value(DT, name, values)
    except Exception as exc:  # noqa: BLE001
        if frappe.db.is_duplicate_entry(exc) or frappe.db.is_unique_key_violation(exc):
            frappe.db.rollback(save_point="paris_obligation_mark")
            _throw("PAYMENT_ALREADY_LINKED", _("This payment document already marks another obligation."))
        raise
    nxt = doc.next_obligation if doc.next_obligation and frappe.db.exists(DT, doc.next_obligation) else None
    if not nxt:
        date = new_due or L.next_due(getdate(doc.due_date), doc.recurrence, cint(doc.due_day) or None)
        if date:
            nxt = _make_next(doc, date)
            frappe.db.set_value(DT, name, "next_obligation", nxt)
    from paris_erp import audit_log

    audit_log.log("obligation_done", DT, name, reason=note or values["payment_key"], branch=doc.branch,
                  details={"done_as": values["done_as"], "payment": values["payment_key"], "expected": flt(doc.amount), "paid": values["payment_amount"],
                           "amount_mismatch": values["amount_mismatch"], "difference": diff, "next": nxt})
    return {"name": name, "status": "Done", "done_as": values["done_as"], "amount_mismatch": values["amount_mismatch"], "difference": diff,
            "next_obligation": nxt}


@frappe.whitelist(methods=["POST"])
def unlink_payment(name: str, reason: str | None = None):
    """The owner's undo of a wrong mark: the obligation is Open again; the next due date already made stays (it is not made twice)."""
    doc = _get(name)
    _require("OBL-UNLINK", _("Undoing the payment of obligation {0}").format(name), branch=doc.branch, name=name)
    if not frappe.has_permission(DT, "read", doc):  # the action rule passed; he must also be able to read this one
        _throw("NOT_ALLOWED", _("You cannot read obligation {0}.").format(name), frappe.PermissionError)
    reason = _reason(reason, _("Undoing a payment link"), 10)
    if doc.status != "Done":
        _throw("OBLIGATION_NOT_OPEN", _("Obligation {0} is not marked done.").format(name))
    frappe.db.set_value(DT, name, CLEAR_DONE)
    from paris_erp import audit_log

    audit_log.log("obligation_unlinked", DT, name, reason=reason, branch=doc.branch, details={"payment": doc.payment_key, "done_as": doc.done_as})
    return {"name": name, "status": "Open"}


@frappe.whitelist(methods=["POST"])
def cancel(name: str, reason: str | None = None):
    doc = _get(name)
    _require("OBL-MANAGE", _("Cancelling obligation {0}").format(name), branch=doc.branch, name=name)
    if not frappe.has_permission(DT, "read", doc):  # the action rule passed; he must also be able to read this one
        _throw("NOT_ALLOWED", _("You cannot read obligation {0}.").format(name), frappe.PermissionError)
    reason = _reason(reason, _("Cancelling an obligation"), 10)
    if doc.status != "Open":
        _throw("OBLIGATION_NOT_OPEN", _("Obligation {0} is {1}.").format(name, doc.status))
    frappe.db.set_value(DT, name, {"status": "Cancelled", "cancel_reason": reason})
    from paris_erp import audit_log

    audit_log.log("obligation_cancelled", DT, name, reason=reason, branch=doc.branch, details={"title": doc.title})
    return {"name": name, "status": "Cancelled"}


def on_payment_cancel(doc, method=None):
    """Payment Entry / Journal Entry on_cancel: the obligation it marked paid opens again (the payment no longer exists) and the owner is told."""
    ob = frappe.db.get_value(DT, {"payment_key": L.payment_key(doc.doctype, doc.name)}, ["name", "title", "kind", "branch", "due_date", "amount", "company"],
                             as_dict=True)
    if not ob:
        return
    frappe.db.set_value(DT, ob.name, CLEAR_DONE)
    from paris_erp import audit_log

    audit_log.log("obligation_reopened", DT, ob.name, reason=f"{doc.doctype} {doc.name} cancelled", branch=ob.branch,
                  details={"payment": L.payment_key(doc.doctype, doc.name), "by": frappe.session.user})
    ob.due_date = getdate(ob.due_date)
    _alert_owner(ob, f"PARIS obligation open again: {ob.name}",
                 f"{L.MESSAGE_PREFIX} اتلغى مستند الدفع {doc.name} فرجع الالتزام ({ob.name}) {ob.title} مفتوح تاني - ميعاده {ob.due_date.isoformat()}")


# ---------------------------------------------------------------- reminders (desk + WhatsApp queued Pending, to the owner)
def _owner_user():
    from paris_erp import owner

    u = owner.owner_account()
    if u and frappe.db.exists("User", u):
        return u
    return None if u else "Administrator"


def _alert_owner(ob, subject, message):
    owner_user = _owner_user()
    try:
        frappe.db.savepoint("paris_obligation_alert")
        if owner_user:
            n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner_user, "type": "Alert", "document_type": DT, "document_name": ob.name,
                                "subject": frappe.utils.escape_html(subject)[:140], "email_content": frappe.utils.escape_html(message)[:1000]})
            n.flags.ignore_permissions = True
            n.insert()
        phone = cstr(frappe.db.get_value("User", owner_user, "mobile_no") or "") if owner_user else ""
        m = frappe.get_doc({"doctype": PWA, "status": "Pending", "phone": phone or "(no phone on file)", "customer_name": owner_user or "(owner)",
                            "message": message[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.flags.paris_obligation = True
        m.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_obligation_alert")
        frappe.log_error(title="paris_erp obligation alert", message=cstr(exc)[:300])


def send_reminders(today=None):
    """One reminder per Open obligation per due date, when the due date is within its days (or passed). Returns how many were queued."""
    today = getdate(today or clock.today())
    default = default_days()
    rows = frappe.get_all(DT, filters={"status": "Open", "due_date": ["<=", add_days(today, L.MAX_REMINDER_DAYS)]},
                          fields=["name", "title", "kind", "branch", "company", "due_date", "amount", "reminder_days", "reminded_for"], limit_page_length=0)
    n = 0
    for r in rows:
        due = getdate(r.due_date)
        if not L.reminder_due(due, today, L.effective_days(r.reminder_days, default), getdate(r.reminded_for) if r.reminded_for else None):
            continue
        frappe.db.sql("""update `tabPARIS Obligation` set reminded_for = %s where name = %s and (reminded_for is null or reminded_for != %s)""",
                      (due, r.name, due))
        if not frappe.db.sql("select row_count()")[0][0]:
            continue                # another run claimed this due date first: once per due date
        r.due_date = due
        _alert_owner(r, f"PARIS obligation due: {r.title} {due.isoformat()}", L.owner_message(r, today))
        n += 1
    return n


def scheduled():
    try:
        send_reminders()
        frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp obligation reminders", message=cstr(exc)[:300])


# ---------------------------------------------------------------- reading
def _row(r, today):
    due = getdate(r.due_date)
    return {"name": r.name, "title": r.title, "kind": r.kind, "kind_ar": L.KIND_AR.get(r.kind, r.kind), "company": r.company, "branch": r.branch,
            "due_date": str(due), "days_left": (due - today).days, "amount": flt(r.amount), "recurrence": r.recurrence, "counterparty": r.counterparty,
            "reference_no": r.reference_no, "has_document": bool(r.document_file)}


@frappe.whitelist()
def upcoming(days: int = 60):
    """Open obligations due within `days` (and every overdue one), and those done in the last 45 days, of the branches the caller may read."""
    scope = _require_view()
    if not frappe.has_permission(DT, "read"):
        _throw("NOT_ALLOWED", _("You cannot read fixed obligations."), frappe.PermissionError)
    today = clock.today()
    days = max(1, min(cint(days) or 60, L.MAX_REMINDER_DAYS))
    base = {} if scope is None else {"branch": ["in", scope]}
    fields = ["name", "title", "kind", "company", "branch", "due_date", "amount", "recurrence", "counterparty", "reference_no", "document_file"]
    items = frappe.get_all(DT, filters=dict(base, status="Open", due_date=["<=", add_days(today, days)]), fields=fields, order_by="due_date asc",
                           limit_page_length=500)
    done = frappe.get_all(DT, filters=dict(base, status="Done", done_on=[">=", add_days(today, -45)]),
                          fields=fields + ["done_as", "done_on", "payment_doctype", "payment_document", "payment_amount", "amount_mismatch",
                                           "payment_difference", "next_obligation"], order_by="done_on desc", limit_page_length=200)
    out_done = []
    for r in done:
        x = _row(r, today)
        x.update({"done_as": r.done_as, "done_on": str(r.done_on)[:16], "payment": f"{r.payment_doctype} {r.payment_document}" if r.payment_document else "",
                  "paid": flt(r.payment_amount), "amount_mismatch": cint(r.amount_mismatch), "difference": flt(r.payment_difference),
                  "next_obligation": r.next_obligation})
        out_done.append(x)
    return {"today": str(today), "days": days, "reminder_days": default_days(), "items": [_row(r, today) for r in items], "done": out_done}


def cashflow_items(company, today=None, days=30):
    """F26 merge point (cash flow forecast): money OUT for the Open obligations of the company with an amount, on their due date (today when it
    has passed), and their next recurrences inside the window (projected). Read-only; the caller applies its own gate (CASHFLOW-VIEW)."""
    today = getdate(today or clock.today())
    rows = frappe.get_all(DT, filters={"company": company, "status": "Open", "amount": [">", 0]},
                          fields=["status", "due_date", "amount", "recurrence", "due_day"], limit_page_length=0)
    for r in rows:
        r["due_date"] = getdate(r["due_date"])
    return L.cashflow_items(rows, today, days)


# ---------------------------------------------------------------- D-036 at every route (Frappe skips has_permission hooks for Administrator)
def _name_in_path(path, doctype):
    from paris_erp import blind

    p = unquote(cstr(path)).split("?", 1)[0]
    for prefix in blind.RESOURCE_PREFIXES:
        head = f"{prefix}{doctype}/"
        if p.startswith(head):
            return p[len(head):].split("/", 1)[0] or None
    return None


def refuse_request(user, path, fd):
    from paris_erp import blind

    if not user or user == "Guest" or not blind.owner_only_figures(user):
        return None
    fd = fd or {}
    path = cstr(path)
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    if fd.get("parent") == DT:
        named.add(DT)
    try:
        method = cstr(blind.method_of(path, fd))
    except Exception:  # noqa: BLE001
        method = ""
    refuse = DT in named or method.startswith("paris_erp.obligations.") or path.strip("/") == PATH
    if not refuse and _norm_url(path).startswith(("/private/files/", "/files/")):
        refuse = _protected_url(path)
    for key in ("file_url", "file_name"):
        if not refuse and isinstance(fd.get(key), str):
            refuse = _protected_url(fd.get(key))
    if not refuse and "File" in named:
        name = fd.get("name") or _name_in_path(path, "File")
        if isinstance(name, str) and name:
            refuse = _file_obligation(frappe.db.get_value("File", name, ["attached_to_doctype", "attached_to_name", "file_url", "file_name"],
                                                          as_dict=True)) is not None
    if not refuse and PWA in named:
        name = fd.get("name") or _name_in_path(path, PWA)
        if isinstance(name, str) and name:
            refuse = _is_reminder(frappe.db.get_value(PWA, name, "message"))
    if refuse:
        frappe.local.message_log = []
        _throw("COMPANY_FIGURES", _("The fixed obligations are the owner's (D-036)."), frappe.PermissionError)
    return None


def before_request():
    request_obj = getattr(frappe.local, "request", None)
    if request_obj is None:
        return
    try:
        user = frappe.session.user
    except AttributeError:
        return
    path = getattr(request_obj, "path", "") or ""
    fd = frappe.local.form_dict or {}
    if _norm_url(path).startswith(("/api/", "/printview", "/app/", "/private/files/", "/files/", "/" + PATH)) or fd.get("cmd"):
        refuse_request(user, path, fd)


def after_auth():
    """The same check once an API key / token request is authenticated (its before_request ran as Guest; see blind.after_auth)."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()


# ---------------------------------------------------------------- the phone page /paris-obligations
REFUSED_PAGE = ('<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
                '<title>PARIS</title></head><body style="font-family:system-ui,sans-serif;padding:30px;text-align:center">'
                '<p>الصفحة دي للمالك بس، أو لحد هو سمحله.</p><p><a href="/app">رجوع</a></p></body></html>')


def refusal(user):
    """True when the page must not open for this person (it holds no figure either way; the calls it makes check again)."""
    return _fixed_out(user) or _branches(user, "OBL-VIEW") == []


def _with_nav(html):
    """MENU (24 Dec): the fixed bar and «رجوع» (public/js/paris_nav.js, inlined with this page's nonce; paris_erp.menu.with_nav)."""
    from paris_erp import menu

    return menu.with_nav(html)


class ObligationsPage:
    """hooks.page_renderer: /paris-obligations (the owner, or a person he granted OBL-VIEW). The page holds no figure."""

    def __init__(self, path=None, http_status_code=None):
        self.path = (path or "").strip("/ ")

    def can_render(self):
        return self.path == PATH

    @staticmethod
    def _headers(r, nonce=None):
        r.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "same-origin"
        if nonce:
            r.headers["Content-Security-Policy"] = (f"default-src 'self'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src 'self' data:; "
                                                    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        return r

    def render(self):
        from werkzeug.wrappers import Response

        user = frappe.session.user
        if not user or user == "Guest":
            r = Response("", status=302)
            r.headers["Location"] = "/login?redirect-to=/" + PATH
            return self._headers(r)
        if refusal(user):
            return self._headers(Response(REFUSED_PAGE, status=403, mimetype="text/html"))
        nonce = secrets.token_urlsafe(16)
        with open(frappe.get_app_path("paris_erp", "public", "html", "obligations.html"), encoding="utf-8") as fh:
            body = _with_nav(fh.read()).replace("{{NONCE}}", nonce)
        return self._headers(Response(body, status=200, mimetype="text/html"), nonce)
