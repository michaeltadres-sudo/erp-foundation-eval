"""F4 MONTHLY STOCKTAKE per branch (D-079, D-075, D-097, D-036, FIFO study O-8 / D-F6). Rules in stocktake_logic.py; this is the Frappe side
(docs/features/F4.md).

- open_count(): the branch manager opens a count of HIS branch and names the counters (people allowed STK-COUNT in that branch: by default the
  branch manager and the D-075 stock keeper of that branch). One open count per branch.
- add_count() / void_count(): a named counter adds counted pieces by scanning a barcode or from the item grid. BLIND: no PARIS route returns the
  system quantity before submission (the count entries hold the counted pieces only; the lines with the system quantity are made at
  submission; the cashier screen hides the branch stock from a named counter while the count is open; while a person is a named counter of an
  open count, the ERPNext stock-level methods, stock reports and Bin / Stock Ledger Entry routes are refused to him).
- submit(): the branch manager. First submission: the items whose count differs by more than the per-item limit go to a SECOND count (the
  counters see which items, never by how much); the second submission (or a first one with nothing to recount) reads the system quantity and
  makes the lines. Stock that moved in the branch during the count makes the count LARGE.
- set_reason() then approve() / reject(): D-079 tiers. SMALL (every item within the owner's per-item limit AND the total within his percent of
  the pieces counted): the branch manager may approve (STK-APPROVE-SMALL); LARGE: the owner or whom he grants STK-APPROVE-LARGE. Every
  difference line needs a reason (theft, damage, error, unknown). Approval posts ONE Material Issue for the shortages and ONE Material Receipt
  for the surpluses (never a Stock Reconciliation: it would collapse the FIFO queue, study O-8 / D-F6); the shortage is valued by FIFO from the
  ledger. The stock read at submission must still be the stock at approval (else [STK_STALE]: count again).
- Every difference reaches the owner (Michael, 11 Dec: no threshold for visibility): a desk alert and a WhatsApp message QUEUED (Pending, never
  sent) at submission and at the decision, whoever approves; the shrinkage report (by reason, season, branch) and its detail list every line.
- Managers never see cost (values at permlevel 1 and in the API only for cost readers who see every branch). D-036: Administrator / a System
  Manager who is no accountant reach nothing of it once an owner is designated (route guard). Documents are written by this module only, keep
  no Version rows, are never shared (DocShare refused) and never deleted or renamed."""
import json
from contextlib import contextmanager
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, now_datetime

from paris_erp import branch as B
from paris_erp import clock
from paris_erp import permission_rules as PR
from paris_erp import settings_read
from paris_erp import stocktake_logic as L

DT = "PARIS Stocktake"
CDT = "PARIS Stocktake Count"
LDT = "PARIS Stocktake Line"
DTS = (DT, CDT, LDT)
PWA = "PARIS WhatsApp Message"
KEEPER_ROLE = "PARIS Stock Keeper"          # D-075 (paris-d075): his ONE branch is his PARIS Stock Keeper row
BACK_OFFICE = ("System Manager", "Accounts Manager", "Accounts User")
# D-097: the actions of this feature and their DEFAULT roles; the owner changes them per person (PARIS Permission Rule)
ACTIONS = {
    "STK-OPEN": (B.MANAGER_ROLE,),                                  # open / cancel a count of his own branch, name the counters
    "STK-COUNT": (B.MANAGER_ROLE, KEEPER_ROLE),                     # count (blind), when named on the count
    "STK-SUBMIT": (B.MANAGER_ROLE,),                                # submit (second count of big differences first), set reasons
    "STK-VIEW": BACK_OFFICE + (B.MANAGER_ROLE, KEEPER_ROLE),        # the counts and their counted entries (never the system quantity)
    "STK-REVIEW": BACK_OFFICE + (B.MANAGER_ROLE,),                  # the differences of a submitted count (quantities; values: cost readers)
    "STK-REPORT": BACK_OFFICE + (B.MANAGER_ROLE,),                  # the shrinkage report (his branches for a manager)
    "STK-APPROVE-SMALL": (B.MANAGER_ROLE,),                         # D-079: approve a SMALL difference (his own branch)
    "STK-APPROVE-LARGE": (),                                        # D-079: a LARGE difference: the owner, or whom he grants
}
WHAT = {"STK-OPEN": "Opening a stocktake", "STK-COUNT": "Counting in a stocktake", "STK-SUBMIT": "Submitting a stocktake",
        "STK-VIEW": "Viewing the stocktakes", "STK-REVIEW": "Viewing the differences of a stocktake", "STK-REPORT": "The shrinkage report",
        "STK-APPROVE-SMALL": "Approving a stocktake with a small difference", "STK-APPROVE-LARGE": "Approving a stocktake with a large difference"}
READ_TYPES = (None, "read", "select", "print", "email", "export", "report")
SETTING_FIELDS = ("stocktake_small_max_pieces", "stocktake_small_max_percent")
HEAD_FIELDS = ["name", "status", "company", "branch", "item_group", "posting_date", "count_round", "counters", "recount_items", "note", "opened_by",
               "opened_on", "submitted_by", "submitted_on", "tier", "moved_during_count", "counted_pieces", "short_pieces", "over_pieces", "diff_lines",
               "decided_by", "decided_on", "decision_note", "issue_entry", "receipt_entry", "owner_alerted_on"]
RESULT_FIELDS = ("tier", "moved_during_count", "counted_pieces", "short_pieces", "over_pieces", "diff_lines")
VALUE_FIELDS = ("short_value", "over_value")
LINE_FIELDS = ["name", "stocktake", "branch", "item_code", "item_name", "season", "system_qty", "counted_qty", "diff_qty", "count_round", "reason",
               "reason_by", "posting_date", "status"]
# while a person is a named counter of an open count: the routes that would show him the system quantity of stock (defence in depth: PARIS staff
# hold no Stock User role, so ERPNext refuses most of them already)
STOCK_LEVEL_METHODS = {
    "erpnext.stock.dashboard.item_dashboard.get_data", "erpnext.stock.utils.get_stock_balance", "erpnext.stock.utils.get_latest_stock_qty",
    "erpnext.stock.get_item_details.get_bin_details", "erpnext.stock.get_item_details.get_item_details",
    "erpnext.stock.doctype.stock_entry.stock_entry.get_warehouse_details", "erpnext.stock.doctype.stock_entry.stock_entry.get_uom_details",
    "erpnext.stock.doctype.stock_reconciliation.stock_reconciliation.get_stock_balance_for",
    "erpnext.stock.doctype.stock_reconciliation.stock_reconciliation.get_items",
    "erpnext.stock.doctype.stock_entry.stock_entry.get_items_from_subcontract_order", "erpnext.stock.utils.get_incoming_rate",
    "erpnext.selling.page.point_of_sale.point_of_sale.get_items", "erpnext.accounts.doctype.pos_invoice.pos_invoice.get_stock_availability",
    "erpnext.stock.doctype.pick_list.pick_list.get_available_item_locations", "erpnext.stock.dashboard.warehouse_capacity_dashboard.get_data",
    "erpnext.stock.doctype.quick_stock_balance.quick_stock_balance.get_stock_item_details",
}
STOCK_DOCTYPES = {"Bin", "Stock Ledger Entry", "Stock Reconciliation", "Stock Reconciliation Item", "Quick Stock Balance", "Serial and Batch Bundle"}
REPORT_METHODS = {"frappe.desk.query_report.run", "frappe.desk.query_report.export_query", "frappe.desk.query_report.get_script",
                  "frappe.desk.query_report.background_enqueue_run", "frappe.desk.query_report.get_prepared_report_result"}


# ---------------------------------------------------------------- the server's own writes
@contextmanager
def _writing():
    prev = getattr(frappe.local, "paris_stocktake_writing", 0) or 0
    frappe.local.paris_stocktake_writing = prev + 1
    try:
        yield
    finally:
        frappe.local.paris_stocktake_writing = prev


def _is_writing():
    return bool(getattr(frappe.local, "paris_stocktake_writing", 0))


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _locked(what):
    frappe.local.message_log = []
    frappe.throw(_("[STK_LOCKED] {0}: a stocktake, its counts and its lines are written by the PARIS stocktake actions only.").format(what),
                 frappe.PermissionError, title=_("PARIS stocktake"))


def _bad(msg, code="BAD_PAYLOAD"):
    frappe.throw(_("[{0}] {1}").format(code, msg), frappe.ValidationError, title=_("PARIS stocktake"))


def _refuse(msg, code="NOT_YOUR_BRANCH"):
    frappe.local.message_log = []
    frappe.throw(_("[{0}] {1}").format(code, msg), frappe.PermissionError, title=_("PARIS stocktake"))


def validate_doc(doc, method=None):
    if _skip() or _is_writing():
        return
    _locked(_("{0} {1}").format(doc.doctype, doc.name or _("(new)")))


def on_trash_doc(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    _locked(_("Deleting {0} {1}").format(doc.doctype, doc.name))


def before_rename_doc(doc, old, new, merge=False):
    _locked(_("Renaming {0} {1}").format(doc.doctype, old))


# ---------------------------------------------------------------- who
def _owner_view(user):
    from paris_erp.owner import is_owner

    return bool(user) and user != "Guest" and bool(is_owner(user))


def _allowed(action, user=None, branch=None):
    return PR.decide(user or frappe.session.user, action, ACTIONS[action], branch) == "Grant"


def has_permission(action, branch=None, name=None):
    """The D-097 gate of every action here (Grant / Ask / Block per person; the owner always Grant): refuses unless Grant."""
    return PR.require(action, ACTIONS[action], _(WHAT[action]), branch=branch, reference=(DT, name) if name else None)


def _d036_blind(user):
    from paris_erp import blind

    return bool(blind.owner_only_figures(user))


def _d036(user, what):
    if _d036_blind(user):
        _refuse(_("{0}: the stocktakes are for the owner account, the accountants and the branches (D-036).").format(what), "COMPANY_FIGURES")


def _keeper_branch(user):
    """D-075: the ONE branch of a stock keeper (his PARIS Stock Keeper row), when that part is installed; else none."""
    if not user or KEEPER_ROLE not in set(frappe.get_roles(user)) or not frappe.db.table_exists("PARIS Stock Keeper"):
        return None
    if hasattr(B, "keeper_branch"):
        return B.keeper_branch(user)
    return frappe.db.get_value("PARIS Stock Keeper", user, "warehouse")


def _branches(user):
    out = set(B.user_branches(user))
    kb = _keeper_branch(user)
    if kb:
        out.add(kb)
    return out


def _in_scope(user, branch):
    """Branch isolation (never configurable): a branch-restricted user only his own branches; a keeper only his one branch."""
    if _owner_view(user):
        return True
    if not B.is_restricted(user):
        return True
    return bool(branch) and branch in _branches(user)


def _viewer(user, branch=None):
    if not user or user == "Guest" or _d036_blind(user):
        return False
    return _owner_view(user) or _allowed("STK-VIEW", user, branch)


def _reviewer(user, branch=None):
    if not user or user == "Guest" or _d036_blind(user):
        return False
    return _owner_view(user) or any(_allowed(a, user, branch) for a in ("STK-REVIEW", "STK-SUBMIT", "STK-APPROVE-SMALL", "STK-APPROVE-LARGE"))


def _values_ok(user):
    """Values for cost readers only: never a branch user, never D-036."""
    from paris_erp import cost_guard

    return bool(cost_guard.sees_cost(user)) and not _d036_blind(user) and not B.is_restricted(user)


def _scope_branches(user, check):
    """The branches a restricted user may see under `check` (his own, each judged by its D-097 rule)."""
    return sorted(b for b in _branches(user) if check(user, b))


def _cond(table, user, check):
    if _owner_view(user):
        return ""
    if not user or user == "Guest" or _d036_blind(user):
        return "1=0"
    col = f"`tab{table}`.`branch`"
    if B.is_restricted(user):
        allowed = B._in_list(_scope_branches(user, check))
        return f"{col} in ({allowed})" if allowed else "1=0"
    return "" if check(user) else "1=0"


def q_stocktake(user=None, doctype=None):
    return _cond(DT, user or frappe.session.user, _viewer)


def q_count(user=None, doctype=None):
    return _cond(CDT, user or frappe.session.user, _viewer)


def q_line(user=None, doctype=None):
    return _cond(LDT, user or frappe.session.user, _reviewer)


def _doc_ok(doc, ptype, user, check):
    user = user or frappe.session.user
    if ptype not in READ_TYPES:
        return False
    if doc is None or not hasattr(doc, "get"):
        return _owner_view(user) or check(user)
    br = doc.get("branch")
    return _owner_view(user) or (check(user, br) and _in_scope(user, br))


def stocktake_permission(doc, ptype=None, user=None, **kwargs):
    """Frappe 16 has_permission hook (False refuses; Administrator skips it: the route guard covers him). Read only: writes go through here."""
    return _doc_ok(doc, ptype, user, _viewer)


def count_permission(doc, ptype=None, user=None, **kwargs):
    return _doc_ok(doc, ptype, user, _viewer)


def line_permission(doc, ptype=None, user=None, **kwargs):
    return _doc_ok(doc, ptype, user, _reviewer)


# ---------------------------------------------------------------- settings (the owner's: step-up, a fresh reason, logged before / after)
def limits():
    try:
        return L.thresholds(settings_read.raw("stocktake_small_max_pieces"), settings_read.raw("stocktake_small_max_percent"))
    except ValueError:
        return L.DEFAULT_MAX_PIECES, L.DEFAULT_MAX_PERCENT


def _owner_gate(what):
    """The owner himself (a permission rule cannot hand this over), signed in as himself, with a fresh step-up code once he is designated and
    the access guard is in enforce mode."""
    from paris_erp import access_control as AC
    from paris_erp import audit_log
    from paris_erp.owner import is_owner, owner_account

    user = frappe.session.user
    if not is_owner(user):
        audit_log.defer("permission_refused", DT, None, reason=what, details={"user": user, "fixed": "owner only"})
        _refuse(_("{0}: the owner does this himself (a permission rule cannot hand it over).").format(what), "OWNER_ONLY")
    if owner_account() and AC.mode() == "enforce" and not _skip():
        if not AC._owner_himself():
            _refuse(_("{0}: the owner signed in as himself only (no API key, token or other session).").format(what), "OWNER_ONLY")
        if AC._stepup_needed():
            AC._refuse_direct("AC-STEPUP", what, why="step-up required")


def validate_settings(doc, method=None):
    """PARIS Settings validate (appended): the stocktake limits are the owner's (fixed: D-097 keeps owner-only settings with the owner)."""
    if _skip():
        return
    before = doc.get_doc_before_save()
    old = {f: (before.get(f) if before is not None else settings_read.raw(f)) for f in SETTING_FIELDS + ("limit_change_reason",)}
    changed = []
    for f in SETTING_FIELDS:
        a, b = old.get(f), doc.get(f)
        if (None if a in (None, "") else flt(a)) != (None if b in (None, "") else flt(b)):
            changed.append(f)
    if not changed:
        return
    _owner_gate(_("Changing the stocktake small-difference limits"))
    try:
        L.thresholds(doc.get(SETTING_FIELDS[0]), doc.get(SETTING_FIELDS[1]))
    except ValueError as e:
        _bad(str(e))
    reason = cstr(doc.get("limit_change_reason")).strip()
    if len(reason) < 10 or reason == cstr(old.get("limit_change_reason")).strip():
        _bad(_("Give a new reason for this change (at least 10 characters) in 'Reason for the limit change'."), "REASON_REQUIRED")
    from paris_erp import audit_log

    audit_log.log("stocktake_setting", "PARIS Settings", "PARIS Settings", reason=reason,
                  details={f: {"before": old.get(f), "after": doc.get(f)} for f in changed})


@frappe.whitelist(methods=["POST"])
def set_limits(max_pieces, max_percent, reason: str):
    """The owner sets what a SMALL difference is (D-079): at most `max_pieces` per item AND at most `max_percent` % of the pieces counted."""
    frappe.has_permission("PARIS Settings", "read", throw=False)       # the owner gate below decides (his alone)
    _owner_gate(_("Changing the stocktake small-difference limits"))
    try:
        p, c = L.thresholds(max_pieces, max_percent)
    except ValueError as e:
        _bad(str(e))
    doc = frappe.get_doc("PARIS Settings")
    doc.set(SETTING_FIELDS[0], p)
    doc.set(SETTING_FIELDS[1], c)
    doc.limit_change_reason = cstr(reason)
    doc.flags.ignore_permissions = True
    doc.save()
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    return {"max_pieces": p, "max_percent": c}


# ---------------------------------------------------------------- blind counting
def _open_counts_of(user):
    """The open counts (Counting / Recount) that name this person as a counter: {branch: [names]} (cached per request)."""
    from paris_erp.owner import same_user

    c = getattr(frappe.local, "paris_stocktake_counter", None)
    if c and same_user(c[0], user):
        return c[1]
    out = {}
    if frappe.db.table_exists(DT):
        for r in frappe.get_all(DT, filters={"status": ["in", list(L.OPEN)]}, fields=["name", "branch", "counters"], limit_page_length=0):
            if _named(user, _counters(r.counters)):
                out.setdefault(r.branch, []).append(r.name)
    frappe.local.paris_stocktake_counter = (user, out)
    return out


def _named(user, people):
    from paris_erp.owner import same_user

    return any(same_user(user, p) for p in people or ())


def _clear_counter_cache():
    frappe.local.paris_stocktake_counter = None


def blind_warehouse(user, warehouse):
    """True when `user` is a named counter of an open count of `warehouse`: the cashier screen then shows him no stock quantity there."""
    try:
        return bool(user) and bool(warehouse) and warehouse in _open_counts_of(user)
    except Exception:  # noqa: BLE001
        return True                 # fail closed: a counter never sees the stock because a look-up failed


def _counters(text):
    if not text:
        return []
    try:
        v = json.loads(text)
        return [cstr(x) for x in v] if isinstance(v, list) else []
    except ValueError:
        return []


def _recount(text):
    return _counters(text)


# ---------------------------------------------------------------- sessions
def _lock(name, lock=True):
    rows = frappe.db.sql("select * from `tabPARIS Stocktake` where name = %s" + (" for update" if lock else ""), (cstr(name),), as_dict=True)
    user = frappe.session.user
    if not rows or not (_viewer(user, rows[0].branch) and _in_scope(user, rows[0].branch)):
        _refuse(_("{0}: no such stocktake for you.").format(cstr(name)[:140]), "STK_NOT_FOUND")
    return rows[0]


def _item_group_ok(item_group, group):
    if not group:
        return True
    from frappe.utils.nestedset import get_descendants_of

    return item_group == group or item_group in set(get_descendants_of("Item Group", group))


def _scope_items(group):
    if not group:
        return None
    from frappe.utils.nestedset import get_descendants_of

    return [group] + list(get_descendants_of("Item Group", group))


@frappe.whitelist(methods=["POST"])
def open_count(branch: str, counters=None, item_group: str | None = None, note: str | None = None):
    """Opens a count of one branch (one open count per branch) and names its counters (default: the person opening it)."""
    user = frappe.session.user
    _d036(user, _(WHAT["STK-OPEN"]))
    has_permission("STK-OPEN", branch=branch)
    wh = frappe.db.get_value("Warehouse", branch, ["name", "company", "is_group", "disabled"], as_dict=True) if branch else None
    if not wh or wh.is_group or wh.disabled:
        _bad(_("Unknown branch."))
    if not _in_scope(user, branch):
        _refuse(_("A stocktake of another branch."))
    if item_group and not frappe.db.exists("Item Group", item_group):
        _bad(_("Unknown item group."))
    if isinstance(counters, str):
        try:
            counters = json.loads(counters) if counters.strip().startswith("[") else [x.strip() for x in counters.split(",")]
        except ValueError:
            _bad(_("The counters are a list of user ids."))
    people = sorted({cstr(x).strip() for x in (counters or [user]) if cstr(x).strip()})
    if not people or len(people) > 30:
        _bad(_("Name 1 to 30 counters."))
    for p in people:
        if not frappe.db.get_value("User", p, "enabled"):
            _bad(_("{0} is not an active user.").format(p))
        if not (_allowed("STK-COUNT", p, branch) and _in_scope(p, branch)) or _d036_blind(p):
            _refuse(_("{0} may not count in this branch (STK-COUNT, his own branch only).").format(p), "STK_NOT_A_COUNTER")
    frappe.db.sql("select name from `tabWarehouse` where name = %s for update", (branch,))       # one open count per branch, two at once included
    dup = frappe.db.get_value(DT, {"branch": branch, "status": ["in", list(L.OPEN) + list(L.REVIEW)]}, "name")
    if dup:
        _bad(_("Branch {0} already has an open stocktake ({1}).").format(branch, dup), "STK_OPEN_EXISTS")
    with _writing():
        doc = frappe.get_doc({"doctype": DT, "status": "Counting", "company": wh.company, "branch": branch, "item_group": item_group or None,
                              "posting_date": clock.today(), "count_round": 1, "counters": json.dumps(people), "note": cstr(note)[:1000] or None,
                              "opened_by": user, "opened_on": now_datetime()})
        doc.flags.ignore_permissions = True
        doc.insert()
    _clear_counter_cache()
    from paris_erp import audit_log

    audit_log.log("stocktake_opened", DT, doc.name, branch=branch, details={"counters": people, "item_group": item_group})
    return {"name": doc.name, "status": doc.status, "branch": branch, "counters": people}


def _resolve_item(item_code, barcode):
    code = None
    if barcode:
        code = frappe.db.get_value("Item Barcode", {"barcode": cstr(barcode).strip(), "parenttype": "Item"}, "parent")
        if not code:
            _bad(_("Unknown barcode."), "STK_UNKNOWN_ITEM")
    code = code or cstr(item_code).strip()
    item = frappe.db.get_value("Item", code, ["name", "item_name", "item_group", "is_stock_item", "has_variants", "disabled"], as_dict=True) if code else None
    if not item or not item.is_stock_item or item.has_variants or item.disabled:
        _bad(_("Unknown item (a stock item, not a template)."), "STK_UNKNOWN_ITEM")
    return item


def _counter_gate(st, user):
    if st.status not in L.OPEN:
        _bad(_("Stocktake {0} is not counting any more ({1}).").format(st.name, st.status), "STK_CLOSED")
    has_permission("STK-COUNT", branch=st.branch, name=st.name)
    if not _in_scope(user, st.branch):
        _refuse(_("A stocktake of another branch."))
    if not _named(user, _counters(st.counters)):
        _refuse(_("You are not named as a counter of {0}.").format(st.name), "STK_NOT_A_COUNTER")


def _round_total(name, round_no, item_code):
    return cint(frappe.db.sql("select ifnull(sum(qty), 0) from `tabPARIS Stocktake Count` where stocktake = %s and count_round = %s and item_code = %s "
                              "and ifnull(voided, 0) = 0", (name, round_no, item_code))[0][0])


@frappe.whitelist(methods=["POST"])
def add_count(name: str, qty=None, item_code: str | None = None, barcode: str | None = None, client_uuid: str | None = None):
    """A named counter adds counted pieces (scan: barcode, qty 1 by default; grid: item_code and qty). Returns the counted total of that item in
    this round (counted pieces only: never the system quantity).
    STK-PHONE: `client_uuid` is the phone's id of this one entry. The same id sent again by the same counter (offline queue, lost answer) adds
    nothing and answers `duplicate: 1` with the first entry, also once the count is submitted (so the phone can drop it from its queue; then
    without any total)."""
    user = frappe.session.user
    _d036(user, _(WHAT["STK-COUNT"]))
    has_permission("STK-COUNT")
    try:
        uid = L.check_uuid(client_uuid)
    except ValueError as e:
        _bad(str(e))
    st = _lock(name)
    if uid:
        dup = frappe.db.get_value(CDT, {"stocktake": st.name, "counter": user, "client_uuid": uid},
                                  ["name", "item_code", "item_name", "qty", "count_round"], as_dict=True)
        if dup:
            has_permission("STK-COUNT", branch=st.branch, name=st.name)
            if not _in_scope(user, st.branch) or not _named(user, _counters(st.counters)):
                _refuse(_("You are not named as a counter of {0}.").format(st.name), "STK_NOT_A_COUNTER")
            out = {"entry": dup.name, "item_code": dup.item_code, "item_name": dup.item_name, "qty": cint(dup.qty), "round": cint(dup.count_round) or 1,
                   "duplicate": 1}
            if st.status in L.OPEN and (cint(dup.count_round) or 1) == (cint(st.count_round) or 1):
                out["counted_total"] = _round_total(st.name, cint(st.count_round) or 1, dup.item_code)
            return out
    _counter_gate(st, user)
    try:
        q = L.check_qty(1 if qty in (None, "") and barcode else qty)
    except ValueError as e:
        _bad(str(e))
    item = _resolve_item(item_code, barcode)
    if not _item_group_ok(item.item_group, st.item_group):
        _bad(_("{0} is not in the item group this stocktake counts.").format(item.name), "STK_NOT_IN_SCOPE")
    rnd = cint(st.count_round) or 1
    if st.status == "Recount" and item.name not in _recount(st.recount_items):
        _bad(_("{0} is not on the second-count list.").format(item.name), "STK_NOT_IN_RECOUNT")
    with _writing():
        e = frappe.get_doc({"doctype": CDT, "stocktake": st.name, "branch": st.branch, "count_round": rnd, "item_code": item.name,
                            "item_name": item.item_name, "qty": q, "source": "Scan" if barcode else "Grid", "counter": user, "counted_on": now_datetime(),
                            "client_uuid": uid})
        e.flags.ignore_permissions = True
        e.insert()
    return {"entry": e.name, "item_code": item.name, "item_name": item.item_name, "qty": q, "round": rnd,
            "counted_total": _round_total(st.name, rnd, item.name)}


@frappe.whitelist(methods=["POST"])
def void_count(entry: str):
    """The counter takes back one of his own entries of the current round while the count is open."""
    user = frappe.session.user
    _d036(user, _(WHAT["STK-COUNT"]))
    has_permission("STK-COUNT")
    e = frappe.db.get_value(CDT, entry, ["name", "stocktake", "counter", "count_round", "voided"], as_dict=True) if entry else None
    if not e:
        _refuse(_("No such count entry for you."), "STK_NOT_FOUND")
    st = _lock(e.stocktake)
    _counter_gate(st, user)
    if not _named(user, [e.counter]):
        _refuse(_("Only the counter who entered it takes an entry back."), "STK_NOT_YOURS")
    if cint(e.voided) or cint(e.count_round) != cint(st.count_round):
        _bad(_("This entry is already taken back or belongs to the other round."), "STK_CLOSED")
    with _writing():
        frappe.db.set_value(CDT, e.name, "voided", 1, update_modified=False)
    return {"entry": e.name, "voided": 1}


@frappe.whitelist(methods=["GET"])
def my_counts():
    """STK-PHONE: the open counts (counting or second count) the person is named on, for the phone screen. Branch, status and round only:
    no quantity of any kind."""
    user = frappe.session.user
    _d036(user, _(WHAT["STK-COUNT"]))
    has_permission("STK-COUNT")
    rows = frappe.get_all(DT, filters={"status": ["in", list(L.OPEN)]}, fields=["name", "branch", "status", "count_round", "counters", "posting_date"],
                          order_by="creation desc", limit_page_length=200)
    out = []
    for r in rows:
        if not _named(user, _counters(r.counters)) or not _in_scope(user, r.branch) or not _allowed("STK-COUNT", user, r.branch):
            continue
        out.append({"name": r.name, "branch": r.branch, "status": r.status, "status_ar": L.STATUS_AR.get(r.status), "round": cint(r.count_round) or 1,
                    "posting_date": str(r.posting_date)})
    return {"counts": out}


@frappe.whitelist(methods=["GET", "POST"])
def count_items(name: str, search: str | None = None, start: int = 0):
    """The item grid of a count: stock items of its item group matching the search, with the pieces counted so far in this round. No stock
    level and no "items the branch holds" list: the grid is the item master, not the stock."""
    user = frappe.session.user
    _d036(user, _(WHAT["STK-COUNT"]))
    has_permission("STK-VIEW")
    st = _lock(name, lock=False)
    filters = {"is_stock_item": 1, "has_variants": 0, "disabled": 0}
    recount = set(_recount(st.recount_items)) if st.status == "Recount" else None
    if recount is not None:
        filters["name"] = ["in", sorted(recount) or ["-"]]      # V4 claim 1: the second-count list is searched, not the first page of the master
    groups = _scope_items(st.item_group)
    if groups:
        filters["item_group"] = ["in", groups]
    or_filters = None
    s = cstr(search).strip()[:140]
    if s:
        codes = frappe.get_all("Item Barcode", filters={"barcode": s, "parenttype": "Item"}, pluck="parent")
        or_filters = {"name": ["like", f"%{s}%"], "item_name": ["like", f"%{s}%"]}
        if codes:
            or_filters["name"] = ["in", codes]
    items = frappe.get_all("Item", filters=filters, or_filters=or_filters, fields=["name", "item_name"], order_by="name asc",
                           start=max(0, cint(start)), limit_page_length=50)
    rnd = cint(st.count_round) or 1
    mine = L.totals_by_item(_entries(st.name, rnd), rnd)
    return {"items": [{"item_code": i.name, "item_name": i.item_name, "counted": mine.get(i.name, 0)} for i in items
                      if recount is None or i.name in recount], "round": rnd, "status": st.status}


def _entries(name, round_no=None):
    f = {"stocktake": name}
    if round_no:
        f["count_round"] = round_no
    rows = frappe.get_all(CDT, filters=f, fields=["name", "item_code", "item_name", "qty", "count_round", "voided", "counter", "counted_on", "source"],
                          order_by="creation asc", limit_page_length=0)
    for r in rows:
        r["round"] = cint(r.count_round) or 1
    return rows


def _system(branch, group):
    f = {"warehouse": branch}
    items = None
    if group:
        items = frappe.get_all("Item", filters={"item_group": ["in", _scope_items(group)]}, pluck="name", limit_page_length=0)
        f["item_code"] = ["in", items or ["-"]]
    return {b.item_code: flt(b.actual_qty) for b in frappe.get_all("Bin", filters=f, fields=["item_code", "actual_qty"], limit_page_length=0)}


def _moved_since(branch, since):
    return bool(frappe.db.sql("select name from `tabStock Ledger Entry` where warehouse = %s and creation >= %s limit 1", (branch, since)))


def _season_of(item_code):
    if frappe.db.has_column("Item", "paris_season"):       # F1 (paris-f-seasons): the item's season, when that part is installed
        return L.season_of(frappe.db.get_value("Item", item_code, "paris_season"))
    return L.NO_SEASON


@frappe.whitelist(methods=["POST"])
def submit(name: str):
    """The branch manager submits. The first time: items whose count differs by more than the per-item limit go to a second count (the counters
    learn which items, never by how much). Otherwise the system quantity is read now and the difference lines are made (status Submitted)."""
    user = frappe.session.user
    _d036(user, _(WHAT["STK-SUBMIT"]))
    has_permission("STK-SUBMIT")
    st = _lock(name)
    has_permission("STK-SUBMIT", branch=st.branch, name=st.name)
    if not _in_scope(user, st.branch):
        _refuse(_("A stocktake of another branch."))
    if st.status not in L.OPEN:
        _bad(_("Stocktake {0} is already {1}.").format(st.name, st.status), "STK_CLOSED")
    max_pieces, max_percent = limits()
    system = _system(st.branch, st.item_group)
    entries = _entries(st.name)
    from paris_erp import audit_log

    if st.status == "Counting":
        recount = L.recount_list(system, L.totals_by_item(entries, 1), max_pieces)
        if recount:
            with _writing():
                frappe.db.set_value(DT, st.name, {"status": "Recount", "count_round": 2, "recount_items": json.dumps(recount)}, update_modified=False)
            audit_log.log("stocktake_recount", DT, st.name, branch=st.branch, details={"items": len(recount)})
            names = dict(frappe.get_all("Item", filters={"name": ["in", recount]}, fields=["name", "item_name"], as_list=True))
            return {"name": st.name, "status": "Recount", "recount_items": [{"item_code": k, "item_name": names.get(k)} for k in recount]}
    counts = L.counted(entries, _recount(st.recount_items) if st.status == "Recount" else [])
    lines = L.differences(system, counts)
    moved = _moved_since(st.branch, st.opened_on)
    tier = L.tier(lines, max_pieces, max_percent, moved)
    s = L.summary(lines)
    today, now = clock.today(), now_datetime()
    with _writing():
        for ln in lines:
            item = frappe.db.get_value("Item", ln["item_code"], ["item_name"], as_dict=True) or {}
            rate = flt(frappe.db.get_value("Bin", {"item_code": ln["item_code"], "warehouse": st.branch}, "valuation_rate"))
            d = frappe.get_doc({"doctype": LDT, "stocktake": st.name, "branch": st.branch, "company": st.company, "posting_date": today,
                                "item_code": ln["item_code"], "item_name": item.get("item_name"), "season": _season_of(ln["item_code"]),
                                "system_qty": ln["system_qty"], "counted_qty": ln["counted_qty"], "diff_qty": ln["diff_qty"], "count_round": ln["round"],
                                "status": "Submitted", "valuation_rate": rate, "value": round(ln["diff_qty"] * rate, 2)})
            d.flags.ignore_permissions = True
            d.insert()
        frappe.db.set_value(DT, st.name, {"status": "Submitted", "submitted_by": user, "submitted_on": now, "tier": tier, "moved_during_count": 1 if moved else 0,
                                          "counted_pieces": s["counted_pieces"], "short_pieces": s["short_pieces"], "over_pieces": s["over_pieces"],
                                          "diff_lines": s["diff_lines"]}, update_modified=False)
    _clear_counter_cache()
    audit_log.log("stocktake_submitted", DT, st.name, branch=st.branch, details=dict(s, tier=tier, moved_during_count=moved))
    if s["diff_lines"]:
        _alert_owner(st.name, st.branch, s, tier, "submitted")
    return _view(st.name, user)


def _lines(name):
    return frappe.get_all(LDT, filters={"stocktake": name}, fields=LINE_FIELDS + ["valuation_rate", "value"], order_by="item_code asc", limit_page_length=0)


def _may_decide(user, st):
    """D-079: SMALL: STK-APPROVE-SMALL (or a holder of LARGE); LARGE: STK-APPROVE-LARGE. Refuses with the tier's own action."""
    if st.tier == "Small" and _allowed("STK-APPROVE-LARGE", user, st.branch):
        return
    has_permission(L.approve_action(st.tier or "Large"), branch=st.branch, name=st.name)


@frappe.whitelist(methods=["POST"])
def set_reason(name: str, item_code: str, reason: str):
    """The reason of one difference line (theft, damage, error, unknown): the person who submits or the person who may approve this tier."""
    user = frappe.session.user
    _d036(user, _(WHAT["STK-SUBMIT"]))
    has_permission("STK-REVIEW")
    st = _lock(name)
    if not _in_scope(user, st.branch):
        _refuse(_("A stocktake of another branch."))
    if st.status != "Submitted":
        _bad(_("Reasons are set on a submitted stocktake."), "STK_CLOSED")
    if not _allowed("STK-SUBMIT", user, st.branch):
        _may_decide(user, st)
    try:
        r = L.check_reason(reason)
    except ValueError as e:
        _bad(str(e))
    ln = frappe.db.get_value(LDT, {"stocktake": st.name, "item_code": cstr(item_code)}, ["name", "diff_qty"], as_dict=True)
    if not ln or abs(flt(ln.diff_qty)) < 1e-9:
        _bad(_("{0} has no difference in this stocktake.").format(cstr(item_code)[:140]), "STK_NO_DIFFERENCE")
    with _writing():
        frappe.db.set_value(LDT, ln.name, {"reason": r, "reason_by": user}, update_modified=False)
    return {"item_code": item_code, "reason": r}


def _stale(st, lines):
    now = _system(st.branch, st.item_group)
    return sorted(ln.item_code for ln in lines if abs(flt(now.get(ln.item_code, 0)) - flt(ln.system_qty)) > 1e-9)


_SANCTIONED = set()          # id() of the Stock Entry objects approve() is inserting / submitting right now (nothing in a request names one)


def sanctioned(doc, method=None):
    """branch.guard_stock_document asks this first: True only for the very Material Issue / Receipt object approve() is posting."""
    return (id(doc) in _SANCTIONED and doc.doctype == "Stock Entry" and bool(doc.flags.get("paris_stocktake"))
            and (doc.get("purpose") or doc.get("stock_entry_type")) in ("Material Issue", "Material Receipt"))


def _receipt_rate(item_code, branch):
    rate = flt(frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": branch}, "valuation_rate"))
    if rate <= 0:
        r = frappe.get_all("Stock Ledger Entry", filters={"item_code": item_code, "is_cancelled": 0, "valuation_rate": [">", 0]},
                           fields=["valuation_rate"], order_by="posting_datetime desc, creation desc", limit_page_length=1)
        rate = flt(r[0].valuation_rate) if r else flt(frappe.db.get_value("Item", item_code, "valuation_rate"))
    return rate


def _post(st, purpose, rows):
    """One Material Issue (shortages) or Material Receipt (surpluses) of the branch, against the company's stock adjustment account; the value
    is the ledger's (FIFO for an issue). Never a Stock Reconciliation (FIFO study O-8 / D-F6)."""
    if not rows:
        return None
    acc = frappe.get_cached_value("Company", st.company, "stock_adjustment_account")
    cc = frappe.get_cached_value("Company", st.company, "cost_center")
    if not acc:
        _bad(_("Company {0} has no stock adjustment account.").format(st.company), "STK_SETUP")
    items = []
    for code, q in rows:
        r = {"item_code": code, "qty": q, "expense_account": acc, "cost_center": cc}
        if purpose == "Material Issue":
            r["s_warehouse"] = st.branch
        else:
            rate = _receipt_rate(code, st.branch)
            r.update({"t_warehouse": st.branch, "basic_rate": rate, "set_basic_rate_manually": 1, "allow_zero_valuation_rate": 1 if rate <= 0 else 0})
        items.append(r)
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": purpose, "purpose": purpose, "company": st.company, "posting_date": clock.today(),
                         "from_warehouse": st.branch if purpose == "Material Issue" else None,
                         "to_warehouse": st.branch if purpose == "Material Receipt" else None,
                         "remarks": f"PARIS stocktake {st.name} ({'shortages' if purpose == 'Material Issue' else 'surpluses'})", "items": items})
    had = frappe.flags.ignore_account_permission
    frappe.flags.ignore_account_permission = True
    se.flags.ignore_permissions = True
    se.flags.paris_stocktake = True
    _SANCTIONED.add(id(se))
    try:
        se.insert()
        se.submit()
    finally:
        _SANCTIONED.discard(id(se))
        frappe.flags.ignore_account_permission = had
    return se.name


def _ledger_values(voucher, branch):
    out = {}
    if not voucher:
        return out
    for r in frappe.get_all("Stock Ledger Entry", filters={"voucher_type": "Stock Entry", "voucher_no": voucher, "warehouse": branch, "is_cancelled": 0},
                            fields=["item_code", "stock_value_difference"], limit_page_length=0):
        out[r.item_code] = round(out.get(r.item_code, 0.0) + flt(r.stock_value_difference), 2)
    return out


@frappe.whitelist(methods=["POST"])
def approve(name: str, note: str | None = None):
    """D-079: the branch manager approves a SMALL difference, the owner (or whom he grants) a LARGE one. Posts the stock entries; every difference
    reaches the owner whoever approves."""
    user = frappe.session.user
    _d036(user, _(WHAT["STK-APPROVE-SMALL"]))
    has_permission("STK-REVIEW")
    st = _lock(name)
    if not _in_scope(user, st.branch):
        _refuse(_("A stocktake of another branch."))
    if st.status != "Submitted":
        _bad(_("Stocktake {0} is {1}: only a submitted stocktake is approved.").format(st.name, st.status), "STK_CLOSED")
    _may_decide(user, st)
    lines = _lines(st.name)
    missing = L.missing_reasons([dict(ln) for ln in lines])
    if missing:
        _bad(_("Give the reason of every difference first ({0}).").format(", ".join(missing[:20])), "STK_REASON_REQUIRED")
    stale = _stale(st, lines)
    if stale:
        _bad(_("The stock of {0} changed since the submission: reject this stocktake and count again.").format(", ".join(stale[:20])), "STK_STALE")
    issue, receipt = L.postings([{"item_code": ln.item_code, "diff_qty": flt(ln.diff_qty)} for ln in lines])
    with _writing():
        issue_entry = _post(st, "Material Issue", issue)
        receipt_entry = _post(st, "Material Receipt", receipt)
        values = _ledger_values(issue_entry, st.branch)
        values.update(_ledger_values(receipt_entry, st.branch))
        for ln in lines:
            upd = {"status": "Posted"}
            if ln.item_code in values:
                upd["value"] = values[ln.item_code]
            frappe.db.set_value(LDT, ln.name, upd, update_modified=False)
        frappe.db.set_value(DT, st.name, {"status": "Posted", "decided_by": user, "decided_on": now_datetime(), "decision_note": cstr(note)[:1000] or None,
                                          "issue_entry": issue_entry, "receipt_entry": receipt_entry,
                                          "short_value": round(-sum(v for v in values.values() if v < 0), 2),
                                          "over_value": round(sum(v for v in values.values() if v > 0), 2)}, update_modified=False)
    from paris_erp import audit_log

    s = {"short_pieces": flt(st.short_pieces), "over_pieces": flt(st.over_pieces), "diff_lines": cint(st.diff_lines)}
    audit_log.log("stocktake_approved", DT, st.name, branch=st.branch, reason=cstr(note)[:500] or None,
                  details=dict(s, tier=st.tier, issue=issue_entry, receipt=receipt_entry))
    if s["diff_lines"]:
        _alert_owner(st.name, st.branch, s, st.tier, "approved")
    return _view(st.name, user)


@frappe.whitelist(methods=["POST"])
def reject(name: str, reason: str):
    """The person who may approve this tier rejects it (count again): nothing is posted. The owner is told of the differences."""
    user = frappe.session.user
    _d036(user, _(WHAT["STK-APPROVE-SMALL"]))
    has_permission("STK-REVIEW")
    st = _lock(name)
    if not _in_scope(user, st.branch):
        _refuse(_("A stocktake of another branch."))
    if st.status != "Submitted":
        _bad(_("Only a submitted stocktake is rejected."), "STK_CLOSED")
    _may_decide(user, st)
    try:
        why = L.check_text(reason)
    except ValueError as e:
        _bad(str(e))
    with _writing():
        frappe.db.sql("update `tabPARIS Stocktake Line` set status = 'Rejected' where stocktake = %s", (st.name,))
        frappe.db.set_value(DT, st.name, {"status": "Rejected", "decided_by": user, "decided_on": now_datetime(), "decision_note": why}, update_modified=False)
    from paris_erp import audit_log

    s = {"short_pieces": flt(st.short_pieces), "over_pieces": flt(st.over_pieces), "diff_lines": cint(st.diff_lines)}
    audit_log.log("stocktake_rejected", DT, st.name, branch=st.branch, reason=why, details=dict(s, tier=st.tier))
    if s["diff_lines"]:
        _alert_owner(st.name, st.branch, s, st.tier, "rejected")
    return {"name": st.name, "status": "Rejected"}


@frappe.whitelist(methods=["POST"])
def cancel(name: str, reason: str):
    """The person who opened counts of this branch (STK-OPEN) cancels a count that is still counting."""
    user = frappe.session.user
    _d036(user, _(WHAT["STK-OPEN"]))
    has_permission("STK-OPEN")
    st = _lock(name)
    has_permission("STK-OPEN", branch=st.branch, name=st.name)
    if not _in_scope(user, st.branch):
        _refuse(_("A stocktake of another branch."))
    if st.status not in L.OPEN:
        _bad(_("Only a stocktake that is still counting is cancelled."), "STK_CLOSED")
    try:
        why = L.check_text(reason)
    except ValueError as e:
        _bad(str(e))
    with _writing():
        frappe.db.set_value(DT, st.name, {"status": "Cancelled", "decided_by": user, "decided_on": now_datetime(), "decision_note": why}, update_modified=False)
    _clear_counter_cache()
    from paris_erp import audit_log

    audit_log.log("stocktake_cancelled", DT, st.name, branch=st.branch, reason=why)
    return {"name": st.name, "status": "Cancelled"}


# ---------------------------------------------------------------- reading
def _view(name, user):
    head = frappe.db.get_value(DT, name, HEAD_FIELDS + list(VALUE_FIELDS), as_dict=True)
    out = {k: (str(v) if k.endswith("_on") or k == "posting_date" else v) for k, v in head.items() if k not in VALUE_FIELDS}
    out["counters"] = _counters(head.counters)
    out["recount_items"] = _recount(head.recount_items)
    out["status_ar"] = L.STATUS_AR.get(head.status)
    out["tier_ar"] = L.TIER_AR.get(head.tier) if head.tier else None
    see_diff = head.status not in L.OPEN and _reviewer(user, head.branch)
    if not see_diff:
        for f in RESULT_FIELDS:
            out.pop(f, None)
    rnd = cint(head.count_round) or 1
    mine = [e for e in _entries(name) if cint(e.count_round) == rnd]
    out["entries"] = [{"entry": e.name, "item_code": e.item_code, "item_name": e.item_name, "qty": e.qty, "voided": cint(e.voided), "counter": e.counter,
                       "source": e.source, "counted_on": str(e.counted_on)} for e in mine] if head.status in L.OPEN else []
    out["counted_by_item"] = L.totals_by_item(mine, rnd) if head.status in L.OPEN else {}
    vals = _values_ok(user)
    if see_diff:
        out["lines"] = [dict({k: v for k, v in ln.items() if k not in ("valuation_rate", "value") or vals}, posting_date=str(ln.posting_date),
                             reason_ar=L.REASON_AR.get(ln.reason)) for ln in _lines(name)]
    if vals and see_diff:
        out.update({f: head.get(f) for f in VALUE_FIELDS})
    out["values_shown"] = bool(vals and see_diff)
    out["may"] = {"count": head.status in L.OPEN and _named(user, out["counters"]) and _allowed("STK-COUNT", user, head.branch),
                  "submit": head.status in L.OPEN and _allowed("STK-SUBMIT", user, head.branch),
                  "decide": head.status == "Submitted" and (_owner_view(user) or (_allowed(L.approve_action(head.tier or "Large"), user, head.branch))
                                                           or (head.tier == "Small" and _allowed("STK-APPROVE-LARGE", user, head.branch)))}
    return out


@frappe.whitelist(methods=["GET", "POST"])
def get_stocktake(name: str):
    """One stocktake as this person may see it: counted entries while counting; the differences (quantities) after submission for a reviewer;
    values for cost readers. The system quantity is never shown before submission, to anyone."""
    user = frappe.session.user
    _d036(user, _(WHAT["STK-VIEW"]))
    has_permission("STK-VIEW")
    st = _lock(name, lock=False)
    has_permission("STK-VIEW", branch=st.branch, name=st.name)
    return _view(st.name, user)


@frappe.whitelist(methods=["GET", "POST"])
def list_stocktakes(status: str | None = None, branch: str | None = None, limit: int = 100):
    user = frappe.session.user
    _d036(user, _(WHAT["STK-VIEW"]))
    has_permission("STK-VIEW", branch=branch)
    filters = {}
    if status:
        if status not in L.STATUSES:
            _bad(_("Unknown status."))
        filters["status"] = status
    if B.is_restricted(user) and not _owner_view(user):
        mine = sorted(_branches(user))
        if branch and branch not in mine:
            _refuse(_("Another branch's stocktakes."))
        filters["branch"] = ["in", [branch] if branch else (mine or ["-"])]
    elif branch:
        filters["branch"] = branch
    rows = frappe.get_all(DT, filters=filters, fields=["name", "status", "branch", "posting_date", "tier", "count_round", "opened_by", "diff_lines",
                                                       "short_pieces", "over_pieces", "decided_by"], order_by="creation desc",
                          limit_page_length=max(1, min(cint(limit) or 100, 500)))
    out = []
    for r in rows:
        if not _viewer(user, r.branch):
            continue
        d = {"name": r.name, "status": r.status, "status_ar": L.STATUS_AR.get(r.status), "branch": r.branch, "posting_date": str(r.posting_date),
             "round": r.count_round, "opened_by": r.opened_by, "decided_by": r.decided_by}
        if r.status not in L.OPEN and _reviewer(user, r.branch):
            d.update({"tier": r.tier, "tier_ar": L.TIER_AR.get(r.tier) if r.tier else None, "diff_lines": r.diff_lines, "short_pieces": r.short_pieces,
                      "over_pieces": r.over_pieces})
        out.append(d)
    return {"stocktakes": out, "is_owner": _owner_view(user), "reasons": [{"value": x, "ar": L.REASON_AR[x]} for x in L.REASONS]}


@frappe.whitelist(methods=["GET", "POST"])
def shrinkage_report(month: str | None = None, company: str | None = None, detail: int = 1):
    """Shrinkage of the POSTED stocktakes of a month, by reason, by season and by branch; with `detail`, every difference line (the owner sees
    every difference of every branch, whoever approved it). A branch manager: his branches, quantities only; values for cost readers."""
    user = frappe.session.user
    _d036(user, _(WHAT["STK-REPORT"]))
    has_permission("STK-REPORT")
    try:
        start, end = L.month_range(month or str(clock.today())[:7])
    except ValueError as e:
        _bad(str(e))
    filters = {"status": "Posted", "posting_date": ["between", [start, end]], "diff_qty": ["!=", 0]}
    if company:
        filters["company"] = company
    scope = None
    if B.is_restricted(user) and not _owner_view(user):
        scope = sorted(b for b in _branches(user) if _allowed("STK-REPORT", user, b))
        filters["branch"] = ["in", scope or ["-"]]
    rows = [r for r in frappe.get_all(LDT, filters=filters, fields=LINE_FIELDS + ["value"], order_by="branch asc, item_code asc", limit_page_length=0)
            if _owner_view(user) or _allowed("STK-REPORT", user, r.branch)]
    vals = _values_ok(user)
    rep = L.report([dict(r) for r in rows], vals)
    if cint(detail):
        heads = {h.name: h for h in frappe.get_all(DT, filters={"name": ["in", sorted({r.stocktake for r in rows}) or ["-"]]},
                                                    fields=["name", "tier", "decided_by", "submitted_by"], limit_page_length=0)}
        rep["lines"] = [dict({k: v for k, v in r.items() if k != "value" or vals}, posting_date=str(r.posting_date), reason_ar=L.REASON_AR.get(r.reason),
                             tier=heads.get(r.stocktake, {}).get("tier"), approved_by=heads.get(r.stocktake, {}).get("decided_by")) for r in rows]
    rep.update({"month": f"{start:%Y-%m}", "start": str(start), "end": str(end), "branches": scope,
                "season_source": "Item.paris_season" if frappe.db.has_column("Item", "paris_season") else None})
    return rep


# ---------------------------------------------------------------- the owner sees every difference
def _alert_owner(name, branch, s, tier, event):
    """A desk alert and ONE WhatsApp message QUEUED (Pending; nothing is sent here) to the owner, for every count with a difference, whoever
    approved it (Michael, 11 Dec: no threshold for visibility). A failed alert never undoes the count."""
    from paris_erp import owner

    user = owner.owner_account() or "Administrator"
    text = L.owner_message(name, branch, s, tier, event)
    try:
        frappe.db.savepoint("paris_stocktake_alert")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": user, "type": "Alert", "document_type": DT, "document_name": name,
                            "subject": frappe.utils.escape_html(text)[:140], "email_content": frappe.utils.escape_html(text)})
        n.flags.ignore_permissions = True
        n.insert()
        phone = cstr(frappe.db.get_value("User", user, "mobile_no") or "") or "(no phone on file)"
        m = frappe.get_doc({"doctype": PWA, "status": "Pending", "phone": phone, "customer_name": user, "message": text})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
        with _writing():
            frappe.db.set_value(DT, name, "owner_alerted_on", now_datetime(), update_modified=False)
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_stocktake_alert")
        frappe.log_error(title="paris_erp stocktake owner alert", message=cstr(exc)[:300])


# ---------------------------------------------------------------- shares, versions, ledger
def guard_share(doc, method=None, *args, **kwargs):
    """DocShare validate: Frappe opens a shared document whatever its has_permission hook says: a stocktake, its counts and lines are never shared."""
    dt, name = doc.get("share_doctype"), cstr(doc.get("share_name"))
    blocked = dt in DTS or (dt == "Version" and bool(name) and frappe.db.get_value("Version", name, "ref_doctype") in DTS)
    if blocked:
        _refuse(_("A stocktake, its counts and lines are not shared; the owner gives access with a permission rule."), "STK_NO_SHARE")


def q_version(user=None, doctype=None):
    if _owner_view(user or frappe.session.user):
        return ""
    return "ifnull(`tabVersion`.`ref_doctype`, '') not in ({0})".format(", ".join(frappe.db.escape(x) for x in DTS))


def version_permission(doc, ptype=None, user=None, **kwargs):
    if doc is None or not hasattr(doc, "get"):
        return True
    return not (doc.get("ref_doctype") in DTS and not _owner_view(user or frappe.session.user))


def guard_ledger(doc, method=None, *args, **kwargs):
    """Stock Entry before_cancel / on_trash / before_update_after_submit: the issue and receipt of a stocktake are never cancelled, changed or
    deleted on their own (Administrator and the owner included): a wrong count is corrected by a new count."""
    if _skip() or doc.flags.get("paris_stocktake") or not doc.get("name") or not frappe.db.table_exists(DT):
        return
    hit = frappe.db.sql("select name from `tabPARIS Stocktake` where %(n)s in (issue_entry, receipt_entry) limit 1", {"n": doc.name})
    if hit:
        _refuse(_("Stock Entry {0} belongs to stocktake {1}: it is not cancelled, changed or deleted (count again instead).").format(doc.name, hit[0][0]),
                "STK_LEDGER")


# ---------------------------------------------------------------- the route guard (Administrator skips has_permission hooks)
def _cmd(path, fd):
    c = cstr(fd.get("cmd"))
    for prefix in ("/api/method/", "/api/v1/method/", "/api/v2/method/"):
        if path.startswith(prefix):
            c = c or unquote(path[len(prefix):].split("?")[0])
    return c


def _names_in_path(path, doctype):
    out = []
    p = unquote(cstr(path))
    for prefix in (f"/api/resource/{doctype}/", f"/api/v1/resource/{doctype}/", f"/api/v2/document/{doctype}/"):
        if p.startswith(prefix):
            out.append(p[len(prefix):].split("/")[0].split("?")[0])
    return [n for n in out if n]


def _stock_report(fd):
    name = fd.get("report_name") or fd.get("report")
    if not isinstance(name, str) or not name:
        return False
    r = frappe.db.get_value("Report", name, ["module", "ref_doctype"], as_dict=True)
    return bool(r) and (r.module == "Stock" or r.ref_doctype in STOCK_DOCTYPES | {"Item", "Warehouse", "Stock Entry"})


def refuse_request(user, path, fd, method=None):
    """Every route: D-036 (Administrator / a System Manager who is no accountant, once an owner is designated) reaches nothing of the stocktakes;
    a Version row of a stocktake is the owner's; a named counter of an open count reaches no stock level (methods, stock reports, Bin / Stock
    Ledger Entry / Stock Reconciliation documents) until the count is submitted or cancelled."""
    from paris_erp import blind

    if not user or user == "Guest":
        return
    fd = fd or {}
    path = cstr(path)
    if _owner_view(user):
        return
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    if fd.get("parent") in DTS:
        named.add(fd.get("parent"))
    if named & set(DTS) and _d036_blind(user):
        _refuse(_("The stocktakes are not open to you (D-036)."), "COMPANY_FIGURES")
    if "Version" in named or _names_in_path(path, "Version") or path.startswith(("/api/resource/Version", "/api/v2/document/Version")):
        texts = " ".join([path] + [v for v in fd.values() if isinstance(v, str)]).lower()
        if any(m in texts for m in ("paris stocktake", "paris%20stocktake")):
            _refuse(_("The history of the stocktakes is not open to you."), "PERMISSION")
        for n in _names_in_path(path, "Version") + [v for k, v in fd.items() if k in ("name", "docname") and isinstance(v, str)]:
            if frappe.db.get_value("Version", n, "ref_doctype") in DTS:
                _refuse(_("The history of the stocktakes is not open to you."), "PERMISSION")
    if not frappe.db.table_exists(DT) or not _open_counts_of(user):
        return
    cmd = _cmd(path, fd)
    if cmd in STOCK_LEVEL_METHODS or (cmd in REPORT_METHODS and _stock_report(fd)) or path.startswith("/app/query-report/") or (named & STOCK_DOCTYPES):
        _refuse(_("You are counting in an open stocktake: stock levels are closed to you until it is submitted (blind count)."), "STK_BLIND")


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
    """An API key / token request is authenticated after before_request: the same guard then (as blind.after_auth)."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()
