"""F31 DAMAGED / DEFECTIVE GOODS (owner decision D-086). The rules are in damaged_logic.py; this is the Frappe side (docs/features/F31.md).

- record(): a branch user records a damaged / defective piece of HIS branch: item, whole quantity, reason (fixed list), supplier, and a photo
  (mandatory, stored privately under a random token name). In the same transaction the server moves it into the branch's damaged warehouse with a
  Material Transfer made through ONE sanctioned path (branch.guard_stock_document lets that one Stock Entry object through, nothing else: the branch
  user gets no Stock Entry right). The value is the stock ledger's (the transfer's incoming value), never a typed figure.
- The damaged warehouse of each branch is the owner's setting (PARIS Damaged Warehouse); it is never a POS Profile's warehouse, a POS Profile
  cannot take it later, and a POS sale with a line from it is refused: the piece is not sellable.
- The owner decides each lot ONCE (D-097 actions below; owner only by default): claim it from the supplier (qty and value recorded; open_claims()
  is what F13 / F14 will read), sell it as defective at a price he sets (recorded only: no Item Price is touched; the sale is a later normal
  Sales Invoice from the damaged warehouse), or write it off: the owner himself with his step-up code, a written reason, a Material Issue to his
  loss account at the stock ledger's valuation, refused in a closed accounting period. Logged.
- A lot is written by this module only: no edit, no delete, no rename (Administrator included); its seal (HMAC over its fields, the decision
  included) shows a change made in the database, and a decision already in the sealed audit log is never taken again.
- Who reads: a branch manager his own branches' lots and quantities; values (valuation, claim, write-off) only to cost readers
  (cost_guard.sees_cost); D-036: Administrator / a System Manager who is no accountant see nothing of it once an owner is designated (route guard).
- The photo: private, token name, open only to who may view its lot, never shared (DocShare refused), never deleted on any route (the bytes
  would go at the next commit even after a refused delete), never moved or made public. The lot keeps no Version rows (track_changes 0) and
  any Version row of it is the owner's alone.
- The supplier notice: on the owner's explicit request only and when his setting is on (off by default), queued as PARIS WhatsApp Message
  (Pending). Nothing is sent here."""
import base64
import binascii
import secrets
from contextlib import contextmanager
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, getdate, now_datetime

from paris_erp import branch as B
from paris_erp import clock
from paris_erp import damaged_logic as L
from paris_erp import permission_rules as PR

DT = "PARIS Damaged Lot"
MAP_DT = "PARIS Damaged Warehouse"
LOSS_DT = "PARIS Damaged Loss Account"
DTS = (DT, MAP_DT, LOSS_DT)
PWA = "PARIS WhatsApp Message"
STOCK_ROLES = ("Stock Manager",)
VIEWERS = ("Accounts Manager", "Accounts User", "System Manager", "Stock Manager", B.MANAGER_ROLE)
# D-097: the actions of this feature and their DEFAULT roles; the owner changes them per person (PARIS Permission Rule)
ACTIONS = {
    "DMG-RECORD": (B.MANAGER_ROLE, "Stock Manager"),       # a branch manager: his own branches only (never configurable)
    "DMG-VIEW": VIEWERS,                                   # a branch manager: his own branches' lots, quantities only
    "DMG-REPORT": VIEWERS,                                 # the monthly report: quantities; values for cost readers only
    "DMG-DECIDE": (),                                      # claim from supplier / sell as defective: the owner (always Grant)
    "DMG-WRITEOFF": (),                                    # write-off: the owner himself, step-up (fixed: a rule cannot hand it over)
    "DMG-SETTINGS": (),                                    # the damaged warehouse of each branch: the owner himself, step-up
    "DMG-NOTIFY": (),                                      # queue a supplier notice (Pending) with a claim
}
WHAT = {"DMG-RECORD": "Recording a damaged piece", "DMG-VIEW": "Viewing the damaged goods", "DMG-REPORT": "The monthly damaged goods report",
        "DMG-DECIDE": "Deciding a damaged lot", "DMG-WRITEOFF": "Writing off a damaged lot", "DMG-SETTINGS": "Setting a branch's damaged warehouse",
        "DMG-NOTIFY": "Queueing a notice to the supplier"}
READ_TYPES = (None, "read", "select", "print")
VALUE_FIELDS = ("valuation_rate", "value", "claim_value", "writeoff_value")
LIST_FIELDS = ["name", "status", "company", "item_code", "item_name", "qty", "branch", "damaged_warehouse", "supplier", "reason", "notes",
               "photo", "transfer_entry", "recorded_by", "recorded_on", "decision", "sell_price", "claim_qty", "writeoff_entry", "decided_by",
               "decided_on", "decision_note"] + list(VALUE_FIELDS)
SEAL_READ = sorted(set(L.SEAL_FIELDS) | {"seal", "decided_on"})


# ---------------------------------------------------------------- the server's own writes
@contextmanager
def _writing():
    """Only code inside this block writes lots and their photo files (a request cannot set it)."""
    prev = getattr(frappe.local, "paris_damaged_writing", 0) or 0
    frappe.local.paris_damaged_writing = prev + 1
    try:
        yield
    finally:
        frappe.local.paris_damaged_writing = prev


def _is_writing():
    return bool(getattr(frappe.local, "paris_damaged_writing", 0))


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _locked(what):
    frappe.local.message_log = []
    frappe.throw(_("[DMG_LOCKED] {0}: a damaged lot and its photo are written by the PARIS damaged-goods actions only, and never changed or deleted "
                   "afterwards.").format(what), frappe.PermissionError, title=_("PARIS damaged goods"))


def _bad(msg, code="BAD_PAYLOAD"):
    frappe.throw(_("[{0}] {1}").format(code, msg), frappe.ValidationError, title=_("PARIS damaged goods"))


def seal_key():
    """The HMAC key of a lot's seal: derived from the site's encryption key (never printed, never stored in a row)."""
    import hashlib

    from frappe.utils.password import get_encryption_key

    return hashlib.sha256(("paris-damaged-lot|" + str(get_encryption_key())).encode()).hexdigest()


# ---------------------------------------------------------------- who
def _owner_view(user):
    from paris_erp.owner import is_owner

    return bool(user) and bool(is_owner(user))


def _allowed(action, user=None, branch=None):
    return PR.decide(user or frappe.session.user, action, ACTIONS[action], branch) == "Grant"


def has_permission(action, branch=None, name=None):
    """The D-097 gate of every action here (Grant / Ask / Block per person; the owner always Grant): refuses unless Grant."""
    return PR.require(action, ACTIONS[action], _(WHAT[action]), branch=branch, reference=(DT, name) if name else None)


def _d036(user, what):
    from paris_erp import blind

    if blind.owner_only_figures(user):
        frappe.local.message_log = []
        frappe.throw(_("[COMPANY_FIGURES] {0}: the damaged goods are for the designated owner account, the accountants and the branch managers "
                       "(D-036).").format(what), frappe.PermissionError, title=_("PARIS damaged goods"))


def _viewer(user, branch=None):
    from paris_erp import blind

    if not user or user == "Guest" or blind.owner_only_figures(user):
        return False
    return _allowed("DMG-VIEW", user, branch)


def _in_scope(user, branch):
    """Branch isolation (never configurable): a branch-restricted user only his own branches."""
    if not B.is_restricted(user):
        return True
    return bool(branch) and branch in B.user_branches(user)


def _can_view(user, lot_name):
    row = frappe.db.get_value(DT, lot_name, ["branch"], as_dict=True) if lot_name else None
    if not row:
        return _owner_view(user)
    return _owner_view(user) or (_viewer(user, row.branch) and _in_scope(user, row.branch))


def _values_ok(user):
    """Values (valuation, claim, write-off) for cost readers only, never a branch user, never D-036."""
    from paris_erp import blind
    from paris_erp import cost_guard

    return bool(cost_guard.sees_cost(user)) and not blind.owner_only_figures(user) and not B.is_restricted(user)


def _owner_gate(action, what):
    """After the D-097 gate: the fixed guard of a write-off and of the damaged-warehouse setting. The owner himself, signed in as himself, with a
    fresh step-up code; a Grant to anyone else cannot replace his step-up (a step-up code exists for the owner only)."""
    from paris_erp import access_control as AC
    from paris_erp import audit_log
    from paris_erp.owner import is_owner, owner_account

    user = frappe.session.user
    if not is_owner(user):
        audit_log.defer("permission_refused", DT, None, reason=what, details={"action": action, "user": user, "fixed": "owner step-up"})
        frappe.throw(_("[OWNER_STEPUP] {0}: the owner does this himself, with his step-up code (a permission rule cannot hand it over).").format(what),
                     frappe.PermissionError, title=_("PARIS damaged goods"))
    if owner_account() and AC.mode() == "enforce":
        if not AC._owner_himself():
            frappe.throw(_("[OWNER_ONLY] {0}: the owner signed in as himself only (no API key, token or other session).").format(what),
                         frappe.PermissionError, title=_("PARIS damaged goods"))
        if AC._stepup_needed():
            AC._refuse_direct("AC-STEPUP", what, why="step-up required")


# ---------------------------------------------------------------- list / document permission
def _view_rule_branches(user):
    return {b for b in frappe.get_all(PR.DT, filters={"user": user, "action": "DMG-VIEW", "branch": ["is", "set"]}, pluck="branch") if b}


def q_lot(user=None, doctype=None):
    """The lots a person lists: the D-097 DMG-VIEW decision PER BRANCH (a per-branch Block / Ask hides that branch's lots, a per-branch Grant
    opens only that branch) and branch isolation (a branch-restricted user: his own branches only)."""
    user = user or frappe.session.user
    if _owner_view(user):
        return ""
    if not user or user == "Guest" or _d036_blind(user):
        return "1=0"
    col = "`tabPARIS Damaged Lot`.`branch`"
    if B.is_restricted(user):
        allowed = B._in_list([b for b in B.user_branches(user) if _viewer(user, b)])
        return f"{col} in ({allowed})" if allowed else "1=0"
    ruled = _view_rule_branches(user)
    if _viewer(user):
        hidden = B._in_list(sorted(b for b in ruled if not _viewer(user, b)))
        return f"ifnull({col}, '') not in ({hidden})" if hidden else ""
    allowed = B._in_list(sorted(b for b in ruled if _viewer(user, b)))
    return f"{col} in ({allowed})" if allowed else "1=0"


def _d036_blind(user):
    from paris_erp import blind

    return bool(blind.owner_only_figures(user))


def lot_permission(doc, ptype=None, user=None, **kwargs):
    """Frappe 16 has_permission hook (True = no objection, False = refuse; Administrator skips it: the route guard covers him). Read only:
    every write goes through this module's actions."""
    user = user or frappe.session.user
    if ptype not in READ_TYPES:
        return False
    if doc is None or not hasattr(doc, "get"):
        return _owner_view(user) or _viewer(user)
    br = doc.get("branch")
    return _owner_view(user) or (_viewer(user, br) and _in_scope(user, br))


def q_mapping(user=None, doctype=None):
    user = user or frappe.session.user
    return "" if (_owner_view(user) or (_viewer(user) and not B.is_restricted(user))) else "1=0"


def mapping_permission(doc, ptype=None, user=None, **kwargs):
    user = user or frappe.session.user
    if _owner_view(user):
        return True             # the setting's own controller refuses anyone else's write (owner, step-up)
    return ptype in READ_TYPES and _viewer(user) and not B.is_restricted(user)


# ---------------------------------------------------------------- the lot document: written here only
def validate_lot(doc, method=None):
    if _skip() or _is_writing():
        return
    _locked(_("Lot {0}").format(doc.name or _("(new)")))


def on_trash_lot(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    _locked(_("Deleting lot {0}").format(doc.name))


def before_rename_lot(doc, old, new, merge=False):
    _locked(_("Renaming lot {0}").format(old))


def _reseal(name, key=None):
    """The seal of the lot as it is stored NOW (name, status and decision included): every server-side change of a lot ends here."""
    row = frappe.db.get_value(DT, name, SEAL_READ, as_dict=True)
    frappe.db.set_value(DT, name, "seal", L.compute_seal(key or seal_key(), row), update_modified=False)


def _decided_before(name):
    """A decision already in the sealed PARIS Audit Log: the lot is never decided again, whatever its row says."""
    return bool(frappe.db.exists("PARIS Audit Log", {"reference_doctype": DT, "reference_name": name,
                                                     "event": ["in", ["damaged_decided", "damaged_written_off"]]}))


def _lock(name):
    rows = frappe.db.sql("select * from `tabPARIS Damaged Lot` where name = %s for update", (cstr(name),), as_dict=True)
    user = frappe.session.user
    if not rows or not _can_view(user, name):
        frappe.throw(_("[DMG_NOT_FOUND] {0}: no such damaged lot for you.").format(cstr(name)[:140]), frappe.PermissionError,
                     title=_("PARIS damaged goods"))
    return rows[0]


def _check_open(lot):
    problem = L.decision_problem(lot, L.seal_ok(seal_key(), lot), _decided_before(lot.name))
    if problem == "DMG_TAMPERED":
        from paris_erp import audit_log

        audit_log.defer("damaged_tamper_found", DT, lot.name, reason="seal mismatch", details={"status": lot.status, "decision": lot.decision})
        frappe.throw(_("[DMG_TAMPERED] Lot {0} was changed outside PARIS (its seal does not match): nothing is decided; the owner is told in the "
                       "audit log.").format(lot.name), frappe.PermissionError, title=_("PARIS damaged goods"))
    if problem:
        frappe.throw(_("[DMG_DECIDED] Lot {0} is already decided ({1}): a decision is taken once and never changed.").format(lot.name, lot.status),
                     frappe.PermissionError, title=_("PARIS damaged goods"))


# ---------------------------------------------------------------- settings: the damaged warehouse of each branch, the loss account
def damaged_warehouses():
    """Every damaged warehouse: the owner's settings and the warehouses lots were moved into (a setting changed later keeps the old one closed)."""
    out = set(frappe.get_all(MAP_DT, pluck="damaged_warehouse", limit_page_length=0) or [])
    out |= {w for w in frappe.db.sql_list("select distinct damaged_warehouse from `tabPARIS Damaged Lot`") if w}
    return {w for w in out if w}


def _pos_warehouses():
    return {w for w in frappe.get_all("POS Profile", pluck="warehouse", limit_page_length=0) if w}


def _mapping_problem(branch, damaged, own_name=None):
    others = {r.damaged_warehouse: r.branch for r in frappe.get_all(MAP_DT, fields=["name", "branch", "damaged_warehouse"], limit_page_length=0)
              if r.branch != branch and r.name != own_name} if frappe.db.table_exists(MAP_DT) else {}
    wh = {w.name: w for w in frappe.get_all("Warehouse", filters={"name": ["in", [x for x in (branch, damaged) if x]]},
                                             fields=["name", "company", "is_group", "disabled"])}
    return L.mapping_problem(branch, damaged, _pos_warehouses(), others, wh)


def validate_mapping(doc, method=None):
    """PARIS Damaged Warehouse validate: the owner himself (D-097 DMG-SETTINGS, then the fixed owner step-up), a fresh written reason; the
    damaged warehouse is never sellable (no POS Profile's warehouse) and belongs to the branch's company."""
    if _skip():
        return
    has_permission("DMG-SETTINGS", branch=doc.get("branch"))
    _owner_gate("DMG-SETTINGS", _("Setting a branch's damaged warehouse"))
    before = None if doc.is_new() else doc.get_doc_before_save()
    try:
        doc.reason = L.check_text(doc.get("reason"))
    except ValueError as e:
        _bad(str(e))
    if before is not None:
        if cstr(before.get("branch")) != cstr(doc.get("branch")):
            _bad(_("The branch of a setting is not changed: make a new one."))
        if cstr(before.get("reason")).strip() == doc.reason:
            _bad(_("Give a new reason for this change."))
    why = _mapping_problem(doc.get("branch"), doc.get("damaged_warehouse"), doc.name)
    if why:
        _bad(why, "DMG_SETUP")


def on_update_mapping(doc, method=None):
    from paris_erp import audit_log

    before = doc.get_doc_before_save()
    audit_log.log("damaged_setting", MAP_DT, doc.name, reason=doc.reason, branch=doc.branch,
                  details={"before": before.damaged_warehouse if before else None, "after": doc.damaged_warehouse})


def on_trash_mapping(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    has_permission("DMG-SETTINGS", branch=doc.get("branch"))
    _owner_gate("DMG-SETTINGS", _("Removing a branch's damaged warehouse"))
    from paris_erp import audit_log

    audit_log.log("damaged_setting", MAP_DT, doc.name, reason="removed", branch=doc.branch, details={"before": doc.damaged_warehouse, "after": None})


@frappe.whitelist(methods=["POST"])
def set_damaged_warehouse(branch: str, damaged_warehouse: str, reason: str):
    """The owner sets (or changes) the damaged warehouse of one branch. The checks are the setting's own (validate_mapping)."""
    has_permission("DMG-SETTINGS", branch=branch)
    _owner_gate("DMG-SETTINGS", _("Setting a branch's damaged warehouse"))
    if frappe.db.exists(MAP_DT, branch):
        doc = frappe.get_doc(MAP_DT, branch)
        doc.damaged_warehouse, doc.reason = damaged_warehouse, reason
    else:
        doc = frappe.get_doc({"doctype": MAP_DT, "branch": branch, "damaged_warehouse": damaged_warehouse, "reason": reason})
    doc.flags.ignore_permissions = True          # the D-097 rule and the owner's step-up above decided, not the role table
    doc.save()
    return {"branch": doc.branch, "damaged_warehouse": doc.damaged_warehouse}


ACC_FIELDS = ["company", "is_group", "root_type", "disabled", "account_type"]


def _account(acc):
    return frappe.db.get_value("Account", acc, ACC_FIELDS, as_dict=True) if acc else None


def validate_settings(doc, method=None):
    """PARIS Settings validate (the owner-only and reason checks of these two fields are limits.py's): the loss account is an enabled ledger of
    the Expense type and of a loss type (never Bank, Cash, Payable, Receivable...). A company's own loss account (PARIS Damaged Loss Account)
    comes first; this field serves a company that has none."""
    acc = doc.get("damaged_loss_account")
    if acc:
        why = L.loss_account_problem(_account(acc))
        if why:
            _bad(_("damaged_loss_account must be an enabled Expense ledger of a loss type: {0}.").format(why))


def _loss_account(company):
    """The account a write-off of this company is posted to: the company's own setting, else the PARIS Settings field when it is that company's;
    checked again at use (an account disabled or retyped since is refused)."""
    from paris_erp import settings_read

    acc = frappe.db.get_value(LOSS_DT, company, "loss_account") if frappe.db.table_exists(LOSS_DT) else None
    acc = acc or cstr(settings_read.raw("damaged_loss_account") or "") or None
    if not acc or L.loss_account_problem(_account(acc), company):
        _bad(_("The owner has not set a usable loss account for damaged goods of {0} (PARIS Damaged Loss Account, or PARIS Settings: "
               "damaged_loss_account).").format(company), "DMG_SETUP")
    return acc


def q_loss(user=None, doctype=None):
    return q_mapping(user, doctype)


def loss_permission(doc, ptype=None, user=None, **kwargs):
    return mapping_permission(doc, ptype, user, **kwargs)


def validate_loss(doc, method=None):
    """PARIS Damaged Loss Account validate: the owner himself (D-097 DMG-SETTINGS, then the fixed owner step-up), a fresh written reason, an
    enabled Expense ledger of a loss type of THAT company."""
    if _skip():
        return
    has_permission("DMG-SETTINGS")
    _owner_gate("DMG-SETTINGS", _("Setting a company's damaged-goods loss account"))
    before = None if doc.is_new() else doc.get_doc_before_save()
    try:
        doc.reason = L.check_text(doc.get("reason"))
    except ValueError as e:
        _bad(str(e))
    if before is not None:
        if cstr(before.get("company")) != cstr(doc.get("company")):
            _bad(_("The company of a setting is not changed: make a new one."))
        if cstr(before.get("reason")).strip() == doc.reason:
            _bad(_("Give a new reason for this change."))
    why = L.loss_account_problem(_account(doc.get("loss_account")), doc.get("company"))
    if why:
        _bad(_("The loss account of {0}: {1}.").format(doc.get("company"), why), "DMG_SETUP")


def on_update_loss(doc, method=None):
    from paris_erp import audit_log

    before = doc.get_doc_before_save()
    audit_log.log("damaged_setting", LOSS_DT, doc.name, reason=doc.reason, details={"before": before.loss_account if before else None,
                                                                                     "after": doc.loss_account, "company": doc.company})


def on_trash_loss(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    has_permission("DMG-SETTINGS")
    _owner_gate("DMG-SETTINGS", _("Removing a company's damaged-goods loss account"))
    from paris_erp import audit_log

    audit_log.log("damaged_setting", LOSS_DT, doc.name, reason="removed", details={"before": doc.loss_account, "after": None, "company": doc.company})


@frappe.whitelist(methods=["POST"])
def set_loss_account(company: str, loss_account: str, reason: str):
    """The owner sets (or changes) the loss account of one company. The checks are the setting's own (validate_loss)."""
    has_permission("DMG-SETTINGS")
    _owner_gate("DMG-SETTINGS", _("Setting a company's damaged-goods loss account"))
    if not company or not frappe.db.exists("Company", company):
        _bad(_("Unknown company."))
    if frappe.db.exists(LOSS_DT, company):
        doc = frappe.get_doc(LOSS_DT, company)
        doc.loss_account, doc.reason = loss_account, reason
    else:
        doc = frappe.get_doc({"doctype": LOSS_DT, "company": company, "loss_account": loss_account, "reason": reason})
    doc.flags.ignore_permissions = True          # the D-097 rule and the owner's step-up above decided, not the role table
    doc.save()
    return {"company": doc.company, "loss_account": doc.loss_account}


def _damaged_of(branch):
    dmg = frappe.db.get_value(MAP_DT, branch, "damaged_warehouse") if branch else None
    if not dmg:
        _bad(_("The owner has not set the damaged warehouse of {0}.").format(branch), "DMG_SETUP")
    why = _mapping_problem(branch, dmg, branch)
    if why:                     # a POS Profile took the warehouse since: nothing moves into a sellable warehouse
        _bad(why, "DMG_SETUP")
    return dmg


def _period_closed(company, day, doctype="Stock Entry"):
    periods = []
    for p in frappe.get_all("Accounting Period", filters={"company": company, "start_date": ["<=", day], "end_date": [">=", day]},
                            fields=["name", "start_date", "end_date", "disabled"], limit_page_length=0):
        closed = set(frappe.get_all("Closed Document", filters={"parenttype": "Accounting Period", "parent": p.name, "closed": 1},
                                    pluck="document_type", limit_page_length=0))
        periods.append({"start_date": getdate(p.start_date), "end_date": getdate(p.end_date), "disabled": cint(p.disabled), "closed": closed})
    if L.period_closed(periods, getdate(day), doctype):
        _bad(_("{0} is in a closed accounting period: nothing is posted in it (the owner reopens the period first).").format(day), "DMG_PERIOD_CLOSED")


# ---------------------------------------------------------------- the one sanctioned path through the branch stock guard
_SANCTIONED = set()       # id() of the Stock Entry objects _move_to_damaged is inserting / submitting right now (nothing in a request can name one)


def sanctioned(doc, method=None):
    """branch.guard_stock_document asks this first: True only for the very Material Transfer object record() is inserting and submitting."""
    return (id(doc) in _SANCTIONED and doc.doctype == "Stock Entry" and method in ("validate", "before_submit")
            and (doc.get("purpose") or doc.get("stock_entry_type")) == "Material Transfer" and doc.docstatus in (0, 1))


def _writeoff_sanctioned(doc):
    """guard_stock_source asks this: True only for the very Material Issue object write_off() is inserting and submitting."""
    return (id(doc) in _SANCTIONED and doc.doctype == "Stock Entry" and bool(doc.flags.get("paris_damaged"))
            and (doc.get("purpose") or doc.get("stock_entry_type")) == "Material Issue")


def _post_stock(se, sanction=False):
    had = frappe.flags.ignore_account_permission
    frappe.flags.ignore_account_permission = True       # the PARIS rules decided; ERPNext's account read checks must not undo that
    se.flags.ignore_permissions = True
    se.flags.paris_damaged = True
    if sanction:
        _SANCTIONED.add(id(se))
    try:
        se.insert()
        se.submit()
    finally:
        _SANCTIONED.discard(id(se))
        frappe.flags.ignore_account_permission = had
    return se.name


def _sle_rows(voucher):
    return frappe.get_all("Stock Ledger Entry", filters={"voucher_type": "Stock Entry", "voucher_no": voucher},
                          fields=["warehouse", "actual_qty", "stock_value_difference", "is_cancelled"], limit_page_length=0)


# ---------------------------------------------------------------- the photo file
def _lot_files(url):
    """The lots a stored file path belongs to (Frappe keeps one path for identical content: every File row of the path counts)."""
    p = L.norm_file_url(url)
    if not p:
        return []
    rows = frappe.get_all("File", filters={"file_url": ["in", list({url, p})]}, fields=["attached_to_doctype", "attached_to_name"])
    out = {r.attached_to_name for r in rows if r.attached_to_doctype == DT and r.attached_to_name}
    out |= set(frappe.get_all(DT, filters={"photo": ["in", list({url, p})]}, pluck="name"))
    return sorted(out)


def _save_photo(lot_name, content, kind):
    stored = L.stored_photo_name(kind, secrets.token_hex(16))
    f = frappe.get_doc({"doctype": "File", "file_name": stored, "attached_to_doctype": DT, "attached_to_name": lot_name, "attached_to_field": "photo",
                        "is_private": 1, "content": content})
    f.flags.ignore_permissions = True
    f.insert()
    frappe.db.set_value("File", f.name, "owner", "Administrator", update_modified=False)      # recording it gives no right of its own
    return f


def file_permission(doc, ptype=None, user=None, **kwargs):
    """File has_permission hook: a lot's photo is open only to who may view that lot (a DocShare opens nothing: shares are refused); never
    deleted, by anyone (Frappe removes the bytes at the next commit even after a refused delete). Any other file: no objection."""
    if doc is None or not hasattr(doc, "get"):
        return True
    user = user or frappe.session.user
    lots = ([doc.get("attached_to_name")] if doc.get("attached_to_doctype") == DT else []) + _lot_files(doc.get("file_url"))
    if not lots:
        return True
    if ptype == "delete":
        return False
    if any(not _can_view(user, n) for n in set(lots)):
        return False
    return ptype in READ_TYPES or _owner_view(user)


def q_file(user=None, doctype=None):
    """File list condition: the branch rule (branch.q_file) and the lots' photos only for who may view their lot."""
    user = user or frappe.session.user
    base = B.q_file(user, doctype)
    own = q_lot(user)
    if own == "1=0":
        mine = "ifnull(`tabFile`.`attached_to_doctype`, '') != 'PARIS Damaged Lot'"
    elif own:
        mine = (f"(ifnull(`tabFile`.`attached_to_doctype`, '') != 'PARIS Damaged Lot' or `tabFile`.`attached_to_name` in "
                f"(select `tabPARIS Damaged Lot`.`name` from `tabPARIS Damaged Lot` where {own}))")
    else:
        mine = ""
    return " and ".join(f"({x})" for x in (base, mine) if x)


def guard_file(doc, method=None, *args, **kwargs):
    """File before_insert / before_validate / on_trash: a lot's photo is made by record() only, stays private, stays on its lot, never changes
    its path and is never deleted (before_validate runs ahead of File.validate, which would move a file on disk when its privacy changes)."""
    if _skip():
        return
    lots_now = doc.get("attached_to_doctype") == DT
    if method == "on_trash":
        if lots_now or _lot_files(doc.get("file_url")):
            _locked(_("Deleting the photo of a lot"))
        return
    if doc.is_new():
        if lots_now and not _is_writing():
            _locked(_("A file on a lot"))
        if lots_now and not cint(doc.get("is_private")):
            _locked(_("A public file on a lot"))
        return
    before = doc.get_doc_before_save()
    if before is None:
        before = frappe.db.get_value("File", doc.name, ["attached_to_doctype", "attached_to_name", "file_url", "is_private"], as_dict=True)
    if before is not None and (before.get("attached_to_doctype") == DT or _lot_files(before.get("file_url"))):
        if (doc.get("attached_to_doctype") != before.get("attached_to_doctype") or doc.get("attached_to_name") != before.get("attached_to_name")
                or cstr(doc.get("file_url")) != cstr(before.get("file_url")) or not cint(doc.get("is_private"))):
            _locked(_("Moving, renaming or publishing the photo of a lot"))
    elif lots_now and not _is_writing():
        _locked(_("Attaching a file to a lot"))


def guard_share(doc, method=None, *args, **kwargs):
    """DocShare validate: Frappe opens a shared document whatever its has_permission hook says, so a lot, a setting and a lot's photo are never
    shared (to a person or to everyone); who may see them is the D-097 rule alone."""
    dt, name = doc.get("share_doctype"), cstr(doc.get("share_name"))
    blocked = dt in DTS
    if dt == "File" and name:
        row = frappe.db.get_value("File", name, ["attached_to_doctype", "file_url"], as_dict=True)
        blocked = bool(row) and (row.attached_to_doctype == DT or bool(_lot_files(row.file_url)))
    if dt == "Version" and name:
        blocked = frappe.db.get_value("Version", name, "ref_doctype") in DTS
    if blocked:
        frappe.local.message_log = []
        frappe.throw(_("[DMG_NO_SHARE] A damaged lot, its setting and its photo are not shared; the owner gives access with a permission rule."),
                     frappe.PermissionError, title=_("PARIS damaged goods"))


# ---------------------------------------------------------------- Version rows (the lot writes none: track_changes 0; any older one is the owner's)
def q_version(user=None, doctype=None):
    if _owner_view(user or frappe.session.user):
        return ""
    return "ifnull(`tabVersion`.`ref_doctype`, '') not in ({0})".format(", ".join(frappe.db.escape(x) for x in DTS))


def version_permission(doc, ptype=None, user=None, **kwargs):
    if doc is None or not hasattr(doc, "get"):
        return True
    return not (doc.get("ref_doctype") in DTS and not _owner_view(user or frappe.session.user))


# ---------------------------------------------------------------- the stock entries of a lot, POS sales and profiles
def guard_ledger(doc, method=None, *args, **kwargs):
    """Stock Entry before_cancel / on_trash / before_update_after_submit: the transfer and the write-off of a lot change only with the lot (never:
    a decision is final), whoever asks (Administrator and the owner included)."""
    if _skip() or doc.flags.get("paris_damaged") or not doc.get("name") or not frappe.db.table_exists(DT):
        return
    hit = frappe.db.sql("select name from `tabPARIS Damaged Lot` where %(n)s in (transfer_entry, writeoff_entry) limit 1", {"n": doc.name})
    if hit:
        frappe.local.message_log = []
        frappe.throw(_("[DMG_LEDGER] Stock Entry {0} belongs to damaged lot {1}: it is not cancelled, changed or deleted.").format(doc.name, hit[0][0]),
                     frappe.PermissionError, title=_("PARIS damaged goods"))


def guard_pos_profile(doc, method=None, *args, **kwargs):
    """POS Profile before_validate: a damaged warehouse never becomes a sellable POS warehouse."""
    if _skip() or not frappe.db.table_exists(MAP_DT):
        return
    if doc.get("warehouse") and doc.get("warehouse") in damaged_warehouses():
        frappe.throw(_("[DMG_NOT_SELLABLE] {0} is a damaged-goods warehouse: it is not a POS Profile's warehouse.").format(doc.get("warehouse")),
                     frappe.PermissionError, title=_("PARIS damaged goods"))


def _held(msg):
    frappe.local.message_log = []
    frappe.throw(_("[DMG_STOCK_HELD] {0}").format(msg), frappe.PermissionError, title=_("PARIS damaged goods"))


def guard_stock_source(doc, method=None, *args, **kwargs):
    """Stock Entry / Stock Reconciliation / Delivery Note / Purchase Receipt / Purchase Invoice before_validate, validate, before_submit and
    before_cancel (review fix 1): goods leave a damaged warehouse only by a lot decision: the write-off's own Material Issue (write_off) or a
    Sales Invoice of a lot to sell as defective (guard_sale). Anything else that takes goods out of it (a transfer back, an issue, a
    reconciliation, a delivery, a purchase return, the cancel of a receipt into it) is refused, whoever asks (Administrator included: document
    events run for him)."""
    if _skip() or not frappe.db.table_exists(MAP_DT):
        return
    dmg = damaged_warehouses()
    if not dmg:
        return
    src, tgt = L.stock_sides(doc.doctype, doc)
    if method == "before_cancel":
        bad = (tgt | (src if doc.doctype == "Stock Reconciliation" else set())) & dmg
        if bad:
            _held(_("Cancelling {0} {1} would take goods out of the damaged-goods warehouse {2}: only a lot decision does that.").format(
                _(doc.doctype), doc.name, ", ".join(sorted(bad))))
        return
    bad = src & dmg
    if not bad or (doc.doctype == "Stock Entry" and _writeoff_sanctioned(doc)):
        return
    _held(_("A {0} cannot take goods out of the damaged-goods warehouse {1}: only the owner's decision on a lot does (write-off, or a sale of a "
            "lot to sell as defective).").format(_(doc.doctype), ", ".join(sorted(bad))))


def _sold_qty(lot, exclude=None, lock=False):
    """What submitted Sales Invoices already took out of a lot (locking read at submit: two sales of one lot are serialised)."""
    r = frappe.db.sql("select coalesce(sum(sii.stock_qty), 0) from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent "
                      "where si.docstatus = 1 and si.is_return = 0 and si.update_stock = 1 and sii.paris_damaged_lot = %s and si.name != %s"
                      + (" for update" if lock else ""), (lot, cstr(exclude)))
    return flt(r[0][0]) if r else 0.0


def _row_qty(r):
    return flt(r.get("stock_qty")) or flt(r.get("qty")) * (flt(r.get("conversion_factor")) or 1)


def _lot_sale(doc, method, dmg):
    """A normal Sales Invoice (not POS) that takes a piece out of a damaged warehouse names its lot on the row; the lot is decided "sell as
    defective", sealed, of this item, warehouse and company, of a branch the seller may act on, and never sold beyond its quantity."""
    src, tgt = L.stock_sides(doc.doctype, doc)
    if method == "before_cancel":
        if tgt & dmg:
            _held(_("Cancelling return {0} would take goods out of the damaged-goods warehouse {1}.").format(doc.name, ", ".join(sorted(tgt & dmg))))
        return
    rows = doc.get("items") or []
    named = [r for r in rows if r.get("paris_damaged_lot")]
    if not named and not (src & dmg):
        return

    def refuse(msg):
        frappe.local.message_log = []
        frappe.throw(_("[DMG_LOT_SALE] {0}").format(msg), frappe.PermissionError, title=_("PARIS damaged goods"))
    if named and (not cint(doc.get("update_stock")) or cint(doc.get("is_return"))):
        refuse(_("A damaged lot is named only on a sale that takes the piece out of its damaged warehouse (Update Stock, not a return)."))
    per_lot = {}
    for r in rows:
        w = r.get("warehouse") or doc.get("set_warehouse")
        if w in dmg and not r.get("paris_damaged_lot"):
            refuse(_("Row {0}: a piece leaves the damaged-goods warehouse {1} only as the sale of a lot the owner decided to sell as defective: "
                     "name the lot on the row.").format(r.get("idx"), w))
        if r.get("paris_damaged_lot"):
            per_lot.setdefault(r.get("paris_damaged_lot"), []).append((r, w))
    lock = method == "before_submit"
    key = seal_key()
    for name, rs in per_lot.items():
        found = frappe.db.sql("select * from `tabPARIS Damaged Lot` where name = %s" + (" for update" if lock else ""), (cstr(name),), as_dict=True)
        lot = found[0] if found else None
        if lot and not _in_scope(frappe.session.user, lot.branch):
            refuse(_("Lot {0} belongs to another branch.").format(name))
        why = L.lot_sale_problem(lot, sum(_row_qty(r) for r, _w in rs), _sold_qty(name, doc.name, lock) if lot else 0,
                                 {r.get("item_code") for r, _w in rs}, {w for _r, w in rs}, doc.get("company"), bool(lot) and L.seal_ok(key, lot))
        if why:
            refuse(why)
    if lock:
        from paris_erp import audit_log

        for name, rs in per_lot.items():
            audit_log.log("damaged_sold", DT, name, details={"invoice": doc.name, "qty": sum(_row_qty(r) for r, _w in rs)})


def guard_sale(doc, method=None, *args, **kwargs):
    """Sales Invoice / POS Invoice before_validate, validate and before_submit (and a Sales Invoice's before_cancel): a POS sale never takes a
    piece out of a damaged warehouse (the row's warehouse is checked again after the controller filled it). A sale as defective is a normal
    (not POS) Sales Invoice from the damaged warehouse naming its lot (_lot_sale; docs/features/F31.md)."""
    if _skip() or not frappe.db.table_exists(MAP_DT):
        return
    dmg = damaged_warehouses()
    if doc.doctype == "Sales Invoice" and not cint(doc.get("is_pos")):
        if dmg or any(r.get("paris_damaged_lot") for r in doc.get("items") or []):
            _lot_sale(doc, method, dmg)
        return
    if method == "before_cancel":
        return
    whs = {doc.get("set_warehouse")} | {r.get("warehouse") for r in doc.get("items") or []}
    bad = {w for w in whs if w} & dmg
    if bad:
        frappe.throw(_("[DMG_NOT_SELLABLE] A POS sale cannot take goods from the damaged-goods warehouse {0}.").format(", ".join(sorted(bad))),
                     frappe.PermissionError, title=_("PARIS damaged goods"))


# ---------------------------------------------------------------- what a reader gets back
def _public(row, user):
    out = {k: row.get(k) for k in LIST_FIELDS if k in row}
    for k in ("recorded_on", "decided_on"):
        if out.get(k) is not None:
            out[k] = str(out[k])
    out["reason_ar"] = L.REASON_AR.get(row.get("reason"), row.get("reason"))
    out["status_ar"] = L.STATUS_AR.get(row.get("status"), row.get("status"))
    if not _values_ok(user):
        for k in VALUE_FIELDS:
            out.pop(k, None)
    return out


# ---------------------------------------------------------------- recording
def _item_supplier(item_code):
    s = frappe.get_all("Item Supplier", filters={"parent": item_code, "parenttype": "Item"}, pluck="supplier", order_by="idx asc", limit=1)
    if s:
        return s[0]
    d = frappe.get_all("Item Default", filters={"parent": item_code, "parenttype": "Item", "default_supplier": ["is", "set"]},
                       pluck="default_supplier", limit=1)
    return d[0] if d else None


@frappe.whitelist(methods=["POST"])
def record(item_code: str, qty, branch: str, reason: str, photo_b64: str, supplier: str | None = None, notes: str | None = None,
           filename: str | None = None):
    """Records a damaged / defective lot of one branch and moves it into the branch's damaged warehouse (one transaction). Returns the lot."""
    user = frappe.session.user
    _d036(user, _(WHAT["DMG-RECORD"]))
    has_permission("DMG-RECORD", branch=branch)
    if not branch or not frappe.db.exists("Warehouse", branch):
        _bad(_("Unknown branch."))
    if not _in_scope(user, branch):
        frappe.throw(_("[NOT_YOUR_BRANCH] A damaged piece of another branch."), frappe.PermissionError, title=_("PARIS damaged goods"))
    try:
        q = L.check_qty(qty)
        reason = L.check_reason(reason)
    except ValueError as e:
        _bad(str(e))
    try:
        content = base64.b64decode(cstr(photo_b64), validate=True) if photo_b64 else b""
        kind = L.image_kind(content)
    except (binascii.Error, ValueError) as e:
        _bad(_("A photo of the piece is required ({0}).").format(cstr(e) or _("unreadable")), "DMG_PHOTO")
    item = frappe.db.get_value("Item", item_code, ["name", "item_name", "is_stock_item", "has_variants", "disabled"], as_dict=True) if item_code else None
    if not item or not item.is_stock_item or item.has_variants or item.disabled:
        _bad(_("Unknown item (a stock item, not a template)."))
    supplier = supplier or _item_supplier(item.name)
    if not supplier or not frappe.db.exists("Supplier", supplier) or frappe.db.get_value("Supplier", supplier, "disabled"):
        _bad(_("Name the supplier of the piece (the item has no supplier on file)."))
    company = frappe.db.get_value("Warehouse", branch, "company")
    dmg = _damaged_of(branch)
    today = clock.today()
    _period_closed(company, today)
    have = flt(frappe.db.get_value("Bin", {"item_code": item.name, "warehouse": branch}, "actual_qty"))
    if have < q:
        _bad(_("The branch has {0} of this item in stock, fewer than {1}.").format(have, q), "DMG_STOCK_SHORT")
    with _writing():
        lot = frappe.get_doc({"doctype": DT, "status": L.OPEN, "company": company, "item_code": item.name, "item_name": item.item_name, "qty": q,
                              "branch": branch, "damaged_warehouse": dmg, "supplier": supplier, "reason": reason, "notes": cstr(notes)[:1000] or None,
                              "recorded_by": user, "recorded_on": now_datetime(), "posting_date": today})
        lot.flags.ignore_permissions = True       # the D-097 rule and branch isolation above decided, not the role table
        lot.insert()
        f = _save_photo(lot.name, content, kind)
        se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Transfer", "purpose": "Material Transfer", "company": company,
                             "from_warehouse": branch, "to_warehouse": dmg, "posting_date": today,
                             "remarks": f"PARIS damaged lot {lot.name}: {reason}"[:500],
                             "items": [{"item_code": item.name, "qty": q, "s_warehouse": branch, "t_warehouse": dmg}]})
        se_name = _post_stock(se, sanction=True)
        try:
            moved_qty, value = L.moved_value(_sle_rows(se_name), dmg, +1)
        except ValueError as e:
            _bad(_("The transfer did not move the piece ({0}).").format(e), "DMG_LEDGER")
        if abs(moved_qty - q) > 1e-6:
            _bad(_("The transfer moved {0}, not {1}.").format(moved_qty, q), "DMG_LEDGER")
        frappe.db.set_value(DT, lot.name, {"photo": f.file_url, "transfer_entry": se_name, "valuation_rate": L.rate_of(q, value), "value": value},
                            update_modified=False)
        _reseal(lot.name)
    from paris_erp import audit_log

    audit_log.log("damaged_recorded", DT, lot.name, reason=reason, branch=branch,
                  details={"item": item.name, "qty": q, "supplier": supplier, "transfer": se_name, "photo_given_name": cstr(filename)[:140]})
    return _public(frappe.db.get_value(DT, lot.name, LIST_FIELDS, as_dict=True), user)


# ---------------------------------------------------------------- the owner's decision
@frappe.whitelist(methods=["POST"])
def decide(name: str, decision: str, price=None, note: str | None = None, notify_supplier=0):
    """Claim from supplier / sell as defective (owner by default, DMG-DECIDE); a write-off goes to write_off (step-up). Once per lot."""
    if decision == "Write off":
        return write_off(name, note)
    user = frappe.session.user
    _d036(user, _(WHAT["DMG-DECIDE"]))
    lot = _lock(name)
    has_permission("DMG-DECIDE", branch=lot.branch, name=lot.name)
    if not _in_scope(user, lot.branch):
        frappe.throw(_("[NOT_YOUR_BRANCH] A lot of another branch."), frappe.PermissionError, title=_("PARIS damaged goods"))
    try:
        L.check_decision(decision)
    except ValueError as e:
        _bad(str(e))
    _check_open(lot)
    try:
        fields = L.decision_fields(decision, lot, price)
    except ValueError as e:
        _bad(str(e))
    notify = cint(notify_supplier) and decision == "Claim from supplier"
    if notify:
        has_permission("DMG-NOTIFY", branch=lot.branch, name=lot.name)
    fields.update({"decided_by": user, "decided_on": now_datetime(), "decision_note": cstr(note).strip()[:1000] or None})
    with _writing():
        frappe.db.set_value(DT, lot.name, _db_fields(fields), update_modified=False)
        _reseal(lot.name)
    from paris_erp import audit_log

    audit_log.log("damaged_decided", DT, lot.name, reason=fields["decision_note"], branch=lot.branch,
                  details={"decision": decision, "sell_price": fields.get("sell_price"), "claim_qty": fields.get("claim_qty"),
                           "supplier": lot.supplier})
    out = _public(frappe.db.get_value(DT, lot.name, LIST_FIELDS, as_dict=True), user)
    out["notice"] = _queue_notice(lot) if notify else None
    return out


def _db_fields(fields):
    """Numeric columns are NOT NULL in MariaDB: a decision's empty figure is stored as 0 (the decision and status say which figure counts)."""
    return {k: (0 if v is None and k in NUMERIC_FIELDS else v) for k, v in fields.items()}


NUMERIC_FIELDS = ("sell_price", "claim_qty", "claim_value", "writeoff_value", "valuation_rate", "value", "qty")


def _queue_notice(lot):
    """The supplier notice of a claim: only when the owner's setting is on (off by default); queued Pending, never sent here."""
    from paris_erp import settings_read

    if not cint(settings_read.raw("damaged_supplier_notice") or 0):
        return "off"
    s = frappe.db.get_value("Supplier", lot.supplier, ["supplier_name", "mobile_no"], as_dict=True) or {}
    m = frappe.get_doc({"doctype": PWA, "status": "Pending", "phone": cstr(s.get("mobile_no")) or "(no phone on file)",
                        "customer_name": cstr(s.get("supplier_name") or lot.supplier)[:140], "message": L.notice_text(lot, s.get("supplier_name") or lot.supplier)})
    m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
    m.insert()
    from paris_erp import audit_log

    audit_log.log("damaged_supplier_notice", DT, lot.name, branch=lot.branch, details={"message": m.name, "supplier": lot.supplier})
    return m.name


@frappe.whitelist(methods=["POST"])
def write_off(name: str, reason: str | None = None):
    """The owner himself, step-up, a reason: a Material Issue of the lot from the damaged warehouse to his loss account, at the stock ledger's
    valuation (never a typed figure); refused in a closed accounting period. Logged."""
    user = frappe.session.user
    _d036(user, _(WHAT["DMG-WRITEOFF"]))
    lot = _lock(name)
    has_permission("DMG-WRITEOFF", branch=lot.branch, name=lot.name)
    _owner_gate("DMG-WRITEOFF", _("Writing off damaged lot {0}").format(lot.name))
    try:
        reason = L.check_text(reason)
    except ValueError as e:
        _bad(str(e))
    _check_open(lot)
    loss = _loss_account(lot.company)
    today = clock.today()
    _period_closed(lot.company, today)
    have = flt(frappe.db.get_value("Bin", {"item_code": lot.item_code, "warehouse": lot.damaged_warehouse}, "actual_qty"))
    if have < flt(lot.qty):
        _bad(_("The damaged warehouse holds {0} of this item, fewer than the lot's {1}.").format(have, lot.qty), "DMG_STOCK_SHORT")
    cc = frappe.get_cached_value("Company", lot.company, "cost_center")
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Issue", "purpose": "Material Issue", "company": lot.company,
                         "from_warehouse": lot.damaged_warehouse, "posting_date": today, "remarks": f"PARIS damaged lot {lot.name} written off: {reason}"[:500],
                         "items": [{"item_code": lot.item_code, "qty": int(lot.qty), "s_warehouse": lot.damaged_warehouse, "expense_account": loss,
                                    "cost_center": cc}]})
    with _writing():
        se_name = _post_stock(se, sanction=True)
        try:
            _q, value = L.moved_value(_sle_rows(se_name), lot.damaged_warehouse, -1)
        except ValueError as e:
            _bad(_("The write-off did not move the piece ({0}).").format(e), "DMG_LEDGER")
        fields = L.decision_fields("Write off", lot)
        fields.update({"writeoff_entry": se_name, "writeoff_value": value, "decided_by": user, "decided_on": now_datetime(), "decision_note": reason})
        frappe.db.set_value(DT, lot.name, _db_fields(fields), update_modified=False)
        _reseal(lot.name)
    from paris_erp import audit_log

    audit_log.log("damaged_written_off", DT, lot.name, reason=reason, branch=lot.branch,
                  details={"stock_entry": se_name, "loss_account": loss, "qty": int(lot.qty), "value": value})
    return _public(frappe.db.get_value(DT, lot.name, LIST_FIELDS, as_dict=True), user)


# ---------------------------------------------------------------- reading
@frappe.whitelist(methods=["GET", "POST"])
def list_lots(status: str | None = None, branch: str | None = None, month: str | None = None, limit: int = 200):
    """The lots this person may see (a branch manager: his own branches); values for cost readers only."""
    user = frappe.session.user
    _d036(user, _(WHAT["DMG-VIEW"]))
    has_permission("DMG-VIEW", branch=branch)
    filters = {}
    if status:
        if status not in L.STATUSES:
            _bad(_("Unknown status."))
        filters["status"] = status
    if month:
        try:
            s, e = L.month_range(month)
        except ValueError as x:
            _bad(str(x))
        filters["posting_date"] = ["between", [s, e]]
    if B.is_restricted(user):
        mine = list(B.user_branches(user))
        if branch and branch not in mine:
            frappe.throw(_("[NOT_YOUR_BRANCH] Another branch's damaged goods."), frappe.PermissionError, title=_("PARIS damaged goods"))
        filters["branch"] = ["in", [branch] if branch else (mine or ["-"])]
    elif branch:
        filters["branch"] = branch
    rows = frappe.get_all(DT, filters=filters, fields=LIST_FIELDS + [f for f in SEAL_READ if f not in LIST_FIELDS],
                          order_by="creation desc", limit_page_length=max(1, min(cint(limit) or 200, 500)))
    key = seal_key()
    out = []
    for r in rows:
        if not (_owner_view(user) or _viewer(user, r.branch)):
            continue
        p = _public(r, user)
        p["sealed"] = L.seal_ok(key, r)
        out.append(p)
    return {"lots": out, "values_shown": _values_ok(user), "is_owner": _owner_view(user), "reasons": [{"value": x, "ar": L.REASON_AR[x]} for x in L.REASONS]}


@frappe.whitelist(methods=["GET", "POST"])
def verify(name: str):
    """Whether a lot's seal still matches its fields (a change made in the database shows here and refuses any decision)."""
    lot = _lock(name)
    has_permission("DMG-VIEW", branch=lot.branch, name=lot.name)
    return {"name": lot.name, "sealed": L.seal_ok(seal_key(), lot)}


@frappe.whitelist(methods=["GET", "POST"])
def monthly_report(month: str | None = None, company: str | None = None):
    """The month's damaged goods per branch, reason and supplier. A branch manager: his branches, quantities only; values for cost readers."""
    user = frappe.session.user
    _d036(user, _(WHAT["DMG-REPORT"]))
    has_permission("DMG-REPORT")
    try:
        start, end = L.month_range(month or str(clock.today())[:7])
    except ValueError as e:
        _bad(str(e))
    filters = {"posting_date": ["between", [start, end]]}
    if company:
        filters["company"] = company
    scope = None
    if B.is_restricted(user):
        scope = sorted(B.user_branches(user))
        filters["branch"] = ["in", scope or ["-"]]
    lots = [r for r in frappe.get_all(DT, filters=filters, fields=["name", "branch", "reason", "supplier", "qty", "value", "status"], limit_page_length=0)
            if _owner_view(user) or _viewer(user, r.branch)]
    rep = L.report(lots, _values_ok(user))
    rep.update({"month": f"{start:%Y-%m}", "start": str(start), "end": str(end), "branches": scope})
    return rep


def claims(supplier=None, company=None):
    """Pure read (no permission check: the caller's) of the open supplier claims, for F13 (returns awaiting credit) and F14 (season pack)."""
    filters = {"status": L.STATUS_OF["Claim from supplier"]}
    if supplier:
        filters["supplier"] = supplier
    if company:
        filters["company"] = company
    rows = frappe.get_all(DT, filters=filters, fields=["name", "supplier", "item_code", "branch", "reason", "status", "claim_qty", "claim_value",
                                                       "decided_on"], limit_page_length=0)
    return L.claim_rows(rows, supplier)


@frappe.whitelist(methods=["GET", "POST"])
def open_claims(supplier: str | None = None, company: str | None = None):
    """The open supplier claims with their values: cost readers who see every branch (the owner, the accountants)."""
    user = frappe.session.user
    _d036(user, _("The open supplier claims"))
    has_permission("DMG-VIEW")
    if B.is_restricted(user) or not _values_ok(user):
        frappe.throw(_("[NOT_ALLOWED] The supplier claims carry values: cost readers only."), frappe.PermissionError, title=_("PARIS damaged goods"))
    rows = claims(supplier, company)
    return {"rows": rows, "totals": L.claim_totals(rows)}


# ---------------------------------------------------------------- the route guard (Frappe skips has_permission hooks for Administrator)
def _names_in_path(path, doctype):
    out = []
    for prefix in (f"/api/resource/{doctype}/", f"/api/v1/resource/{doctype}/", f"/api/v2/document/{doctype}/"):
        p = unquote(cstr(path))
        if p.startswith(prefix):
            out.append(p[len(prefix):].split("/")[0].split("?")[0])
    return [n for n in out if n]


def _files_param(v):
    import json

    try:
        items = json.loads(v) if isinstance(v, str) else v
    except ValueError:
        return [], []
    if isinstance(items, (str, dict)):
        items = [items]
    names, urls = [], []
    for x in items if isinstance(items, list) else []:
        if isinstance(x, str):
            names.append(x)
            urls.append(x)
        elif isinstance(x, dict):
            names += [x[k] for k in ("name", "file") if isinstance(x.get(k), str)]
            urls += [x[k] for k in ("file_url", "url") if isinstance(x.get(k), str)]
    return names, urls


def _file_names_of(path, fd):
    import json

    names = _names_in_path(path, "File")
    if fd.get("doctype") == "File" and isinstance(fd.get("name"), str):
        names.append(fd.get("name"))
    for k in ("fid", "file_name"):
        if isinstance(fd.get(k), str):
            names.append(fd.get(k))
    if fd.get("dt") == "File" and isinstance(fd.get("dn"), str):               # run_doc_method (v1)
        names.append(fd.get("dn"))
    for k in ("docs", "document"):                                             # run_doc_method with the document itself (v1 docs, v2 document)
        v = fd.get(k)
        try:
            v = json.loads(v) if isinstance(v, str) else v
        except ValueError:
            v = None
        if isinstance(v, dict) and v.get("doctype") == "File" and isinstance(v.get("name"), str):
            names.append(v.get("name"))
    if fd.get("files"):
        names += _files_param(fd.get("files"))[0]
    if fd.get("doctype") == "File" and fd.get("items"):
        names += _files_param(fd.get("items"))[0]
    return [n for n in names if n]


def _lots_of_file(name):
    row = frappe.db.get_value("File", name, ["attached_to_doctype", "attached_to_name", "file_url"], as_dict=True) if name else None
    if not row:
        return []
    return sorted(set(([row.attached_to_name] if row.attached_to_doctype == DT else []) + _lot_files(row.file_url)))


def _refuse_file_delete(path, fd, method):
    """A lot's photo is never deleted, by anyone (the owner and Administrator included): Frappe's File delete removes the bytes at the next commit
    even when a hook refuses afterwards, and remove_attach deletes with the permissions of the lot. Refused before the request reaches Frappe."""
    words = " ".join([path, cstr(fd.get("cmd")), cstr(fd.get("method")), cstr(fd.get("run_method"))]).lower()
    if not (cstr(method).upper() == "DELETE" or any(w in words for w in ("delete", "remove_attach", "remove_file", "trash"))):
        return
    for n in _file_names_of(path, fd):
        if _lots_of_file(n):
            frappe.local.message_log = []
            frappe.throw(_("[DMG_LOCKED] Deleting the photo of a lot: it stays, private, on its lot."), frappe.PermissionError,
                         title=_("PARIS damaged goods"))
    for dt in DTS:
        if _names_in_path(path, dt) or (fd.get("doctype") == dt and (fd.get("name") or fd.get("items"))):
            frappe.local.message_log = []
            frappe.throw(_("[DMG_LOCKED] A damaged lot and its setting are not deleted through this route."), frappe.PermissionError,
                         title=_("PARIS damaged goods"))


def _refuse_version(path, fd, named):
    if "Version" not in named and not any(_names_in_path(path, "Version")) and not cstr(path).startswith(("/api/resource/Version", "/api/v2/document/Version")):
        return
    texts = [cstr(path)] + [v for v in fd.values() if isinstance(v, str)]
    if any(m in " ".join(texts).lower() for m in ("paris damaged lot", "paris damaged warehouse", "paris%20damaged")):
        frappe.throw(_("[PERMISSION] The damaged goods' history is not open to you."), frappe.PermissionError)
    for n in _names_in_path(path, "Version") + [v for k, v in fd.items() if k in ("name", "docname") and isinstance(v, str)]:
        if frappe.db.get_value("Version", n, "ref_doctype") in DTS:
            frappe.throw(_("[PERMISSION] The damaged goods' history is not open to you."), frappe.PermissionError)


def refuse_request(user, path, fd, method=None):
    """Every route: a lot's photo is never deleted; D-036 (Administrator / a System Manager who is no accountant, once an owner is designated)
    reaches nothing of the damaged goods; a Version row of a lot is the owner's; a lot's photo by its path, in any spelling, only for who may
    view its lot."""
    from paris_erp import blind

    if not user or user == "Guest":
        return
    fd = fd or {}
    path = cstr(path)
    _refuse_file_delete(path, fd, method)
    if _owner_view(user):
        return
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    if fd.get("parent") in DTS:
        named.add(fd.get("parent"))
    if named & set(DTS) and blind.owner_only_figures(user):
        frappe.local.message_log = []
        frappe.throw(_("[COMPANY_FIGURES] The damaged goods are not open to you (D-036)."), frappe.PermissionError, title=_("PARIS damaged goods"))
    _refuse_version(path, fd, named)
    candidates = [path] + [v for v in fd.values() if isinstance(v, str)]
    if fd.get("files"):
        candidates += _files_param(fd.get("files"))[1]
    for c in candidates:
        p = L.norm_file_url(c)
        if not L.is_file_path(p):
            continue
        for lot in _lot_files(p):
            if not _can_view(user, lot):
                frappe.throw(_("[PERMISSION] This file is not open to you."), frappe.PermissionError)
    for n in _file_names_of(path, fd):
        if any(not _can_view(user, lot) for lot in _lots_of_file(n)):
            frappe.throw(_("[PERMISSION] This file is not open to you."), frappe.PermissionError)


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
    if path.startswith(("/api/", "/printview", "/app/", "/desk/", "/private/", "/files/")) or fd.get("cmd") or "files" in path:
        refuse_request(user, path, fd, method=getattr(request, "method", None))


def after_auth():
    """ARCH-1 (as blind.after_auth): an API key / token request is authenticated after before_request; the same guard then."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()
