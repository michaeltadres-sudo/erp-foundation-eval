"""F16 EMPLOYEE ADVANCES DEDUCTED FROM PAY / سلف الموظفين (owner decision D-083). The rules are in advance_logic.py; this is the Frappe side.

HRMS (Employee Advance, Salary Slip) is not installed on this base (proven by f16_runtime_attacks, check hrms_absent_so_the_paris_doctype_is_used),
so the advance is a PARIS doctype linked to ERPNext's own Employee, and the payroll stays the owner's monthly payroll sheet (outside the system).

- A request (accountant by default) is Pending. Approval (Accounts Manager by default, never the person who asked, never the employee himself);
  above the owner's limit (PARIS Settings advance_owner_limit, his setting alone) only the owner approves, and he is alerted at the request
  (desk + a WhatsApp message QUEUED Pending; nothing is sent here). After approval nothing of the advance is edited; a Pending one may be corrected.
- Payment from a treasury account (Cash / Bank): a Journal Entry Dr the owner's advances account, Cr that account. From a branch drawer: a PARIS
  Cash Move (Out) of an open shift of the advance's branch, so the shift's expected cash counts it (drawer.drawer_extras); above the drawer's caps
  it waits for the branch manager like any cash move (approve_cash_move); rejected, the advance waits for payment again. The cash reason the
  advance uses is refused to every other cash move (a cashier cannot book cash out to the advances account).
- Deductions, one per payroll month: a Journal Entry Dr the owner's deductions account (salaries), Cr the advances account; never more than what
  is left, never for a future month; reversal is a NEW entry (nothing posted is cancelled). Fully deducted: Repaid.
- Nobody deletes an advance or a deduction (Administrator included); an advance that ever had a deduction is never cancelled; their ledger
  entries change only through the advance.
- Scope (D-097 per-person rules through permission_rules, defaults below). Fixed (never configurable): a PARIS cashier sees nothing; branch
  isolation (a branch manager, when the owner grants him, sees and acts in his own branches only); D-036 (Administrator / a non-owner System
  Manager who is no accountant see nothing once an owner is designated: salaries are personal data and the totals are company figures);
  every act is logged (PARIS Audit Log).
- The payroll sheet (كشف الخصم من المرتبات) per month and its CSV for Excel, the open advances report, and the phone page /paris-advances.
- Merge points: F26 cash flow reads cashflow_items(); F29 approvals inbox calls approve(name, note) / reject(name, reason) on status Pending."""
import secrets

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, get_datetime, getdate, now_datetime

from paris_erp import advance_logic as L
from paris_erp import branch as B
from paris_erp import clock
from paris_erp import permission_rules as PR
from paris_erp import settings_read

DT = "PARIS Employee Advance"
DED = "PARIS Advance Deduction"
PATH = "paris-advances"
CASHIER_ROLE = "PARIS Cashier"
# D-097: the actions of this feature and their DEFAULT roles; the owner changes them per person (PARIS Permission Rule)
ACTIONS = {
    "ADV-VIEW": ("Accounts Manager", "Accounts User"),          # read advances, deductions, the payroll sheet and the report
    "ADV-REQUEST": ("Accounts Manager", "Accounts User"),       # register a request (a branch manager only when the owner grants it)
    "ADV-APPROVE": ("Accounts Manager",),                       # approve / reject up to the owner's limit
    "ADV-PAY": ("Accounts Manager", "Accounts User"),
    "ADV-DEDUCT": ("Accounts Manager", "Accounts User"),
    "ADV-REVERSE": ("Accounts Manager",),
    "ADV-CANCEL": ("Accounts Manager",),
}
LOCKED = ("employee", "branch", "amount", "advance_date", "plan", "instalments", "first_month", "reason", "company")
CONTROLLED = ("status", "employee_name", "requested_by", "needs_owner", "approved_by", "approved_on", "approval_note", "paid_via", "treasury_account",
              "pos_opening_entry", "cash_move", "advance_account", "journal_entry", "paid_by", "paid_on", "deducted", "remaining", "closed_on",
              "closed_reason", "return_journal")
NUM = ("amount", "deducted", "remaining")
INT = ("instalments", "needs_owner")
DATES = ("advance_date", "first_month", "paid_on", "closed_on")
STAMPS = ("approved_on",)
SETTING_FIELDS = ("advance_owner_limit", "advance_account", "advance_deduction_account")
DEFAULT_LIMIT = 2000.0
AR = {"title": "سلف الموظفين", "sheet": "كشف الخصم من المرتبات", "employee": "الموظف", "branch": "الفرع", "due": "القسط المستحق",
      "deducted": "المخصوم", "remaining": "الباقي", "short": "لم يُخصم", "open": "السلف المفتوحة", "count": "عدد السلف", "amount": "المبلغ"}


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _throw(code, msg, exc=frappe.ValidationError):
    frappe.throw(f"[{code}] {msg}", exc, title=_("PARIS advances"))


# ---------------------------------------------------------------- settings (the owner's)
def settings():
    raw = settings_read.raw("advance_owner_limit")
    try:
        limit = float(raw) if raw not in (None, "") else 0.0
    except (TypeError, ValueError):
        limit = 0.0
    return frappe._dict({"limit": limit, "account": cstr(settings_read.raw("advance_account") or "") or None,
                         "deduction_account": cstr(settings_read.raw("advance_deduction_account") or "") or None})


def _norm_setting(f, v):
    if v in (None, ""):
        return None
    if f == "advance_owner_limit":
        try:
            return round(float(v), 2)
        except (TypeError, ValueError):
            return cstr(v)
    return cstr(v).strip() or None


def owner_setting_changes(doc, before=None):
    """[(field, before, after)] of the advance settings this save changes (read against what is stored: a missing row is not a change to its
    default). limits._owner_changes refuses them to anyone but the owner and logs them with the fresh reason."""
    out = []
    for f in SETTING_FIELDS:
        a, b = _norm_setting(f, settings_read.raw(f)), _norm_setting(f, doc.get(f))
        if a is None and f == "advance_owner_limit" and b == DEFAULT_LIMIT:
            continue
        if a != b:
            out.append((f, a, b))
    return out


def validate_settings(doc, method=None):
    """PARIS Settings validate: the values of the advance settings that change (who may change them: limits.py, owner only)."""
    if _skip():
        return
    changed = {f for f, _a, _b in owner_setting_changes(doc)}
    if not changed:
        return
    if "advance_owner_limit" in changed:
        v = doc.get("advance_owner_limit")
        if v not in (None, "") and not 0 <= flt(v) <= L.MAX_AMOUNT:
            _throw("BAD_PAYLOAD", _("The advance owner limit must be between 0 and {0}.").format(L.MAX_AMOUNT))
    acc, ded = doc.get("advance_account"), doc.get("advance_deduction_account")
    if "advance_account" in changed and acc:
        a = frappe.db.get_value("Account", acc, ["is_group", "root_type", "account_type"], as_dict=True)
        if not a or a.is_group or a.root_type != "Asset" or (a.account_type or ""):
            _throw("BAD_PAYLOAD", _("The employee advances account must be a ledger Asset account with no account type (not Receivable, Payable, "
                                    "Cash or Bank)."))
    if "advance_deduction_account" in changed and ded:
        a = frappe.db.get_value("Account", ded, ["is_group", "root_type", "account_type"], as_dict=True)
        if not a or a.is_group or a.root_type not in ("Expense", "Liability") or a.account_type in ("Receivable", "Payable", "Cash", "Bank"):
            _throw("BAD_PAYLOAD", _("The deductions account must be a ledger Expense or Liability account (salaries), not Receivable / Payable."))
    if acc and ded and acc == ded:
        _throw("BAD_PAYLOAD", _("The advances account and the deductions account must be different."))


def _advance_account(company):
    acc = settings().account
    if not acc or frappe.db.get_value("Account", acc, "company") != company:
        _throw("ADVANCE_SETUP", _("The owner has not set the employee advances account of {0} (PARIS Settings: advance_account).").format(company))
    return acc


def _deduction_account(company):
    acc = settings().deduction_account
    if not acc or frappe.db.get_value("Account", acc, "company") != company:
        _throw("ADVANCE_SETUP", _("The owner has not set the deductions account of {0} (PARIS Settings: advance_deduction_account).").format(company))
    return acc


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

    if blind.owner_only_figures(user):
        return True
    roles = set(frappe.get_roles(user))
    return CASHIER_ROLE in roles and B.MANAGER_ROLE not in roles


def _branches(user, action):
    """None: every branch; else the branches where this person's decision for the action is Grant (his own branches only when he is restricted)."""
    if _fixed_out(user):
        return []
    if _is_owner(user):
        return None
    roles = ACTIONS[action]
    if not B.is_restricted(user):
        if PR.decide(user, action, roles) == "Grant":
            return None
        cand = sorted(set(frappe.get_all(PR.DT, filters={"user": user, "action": action, "decision": "Grant", "branch": ["is", "set"]}, pluck="branch")))
    else:
        cand = B.user_branches(user)
    return [b for b in cand if PR.decide(user, action, roles, b) == "Grant"]


def _in_scope(user, action, branch):
    s = _branches(user, action)
    return s is None or (bool(branch) and branch in s)


def _refuse_fixed(user, what):
    from paris_erp import audit_log, blind

    if blind.owner_only_figures(user):
        blind._closed(what)
    audit_log.defer("permission_refused", DT, None, reason=what, details={"action": "fixed", "user": user, "rule": "cashier sees no advance"})
    _throw("NOT_ALLOWED", _("{0}: the employee advances are not open to you.").format(what), frappe.PermissionError)


def _require(action, what, branch=None, name=None):
    user = frappe.session.user
    if _fixed_out(user):
        _refuse_fixed(user, what)
    if branch and B.is_restricted(user) and branch not in B.user_branches(user):
        _throw("NOT_YOUR_BRANCH", _("{0}: another branch.").format(what), frappe.PermissionError)          # branch isolation: never configurable
    PR.require(action, ACTIONS[action], what, branch=branch, reference=(DT, name) if name else None)


def _require_view(branch=None, what=None):
    """The reports: the branches the caller may read (None = all). A non-empty answer, or the refusal (with its Ask / Block wording)."""
    user = frappe.session.user
    what = what or _("The employee advances")
    if _fixed_out(user):
        _refuse_fixed(user, what)
    scope = _branches(user, "ADV-VIEW")
    if branch:
        _require("ADV-VIEW", what, branch=branch)
        return [branch]
    if scope == []:
        PR.require("ADV-VIEW", ACTIONS["ADV-VIEW"], what)      # refuses (Ask or Block)
        _throw("NOT_ALLOWED", what, frappe.PermissionError)
    return scope


# ---------------------------------------------------------------- the advance document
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


def before_validate(doc, method=None):
    """A new advance: the fields only the advance actions write are wiped (a client cannot send a status, an approver or an entry)."""
    if _skip() or not doc.is_new():
        return
    for f in CONTROLLED:
        doc.set(f, None)
    doc.status = "Pending"


def validate(doc, method=None):
    if _skip():
        return
    if doc.is_new():
        _check_request(doc)
        doc.requested_by = frappe.session.user
        return
    before = doc.get_doc_before_save() or frappe.get_doc(DT, doc.name)
    changed = [f for f in LOCKED + CONTROLLED if _norm(f, doc.get(f)) != _norm(f, before.get(f))]
    if not changed:
        return
    locked = [f for f in changed if f in LOCKED]
    if doc.flags.get("paris_advance") and not locked:
        return
    if doc.flags.get("paris_advance") or [f for f in changed if f in CONTROLLED and f not in ("employee_name",)] or before.status != "Pending":
        _locked(doc, changed, before)
    # a Pending request may still be corrected, by someone who may register it in its (old and new) branch
    _require("ADV-REQUEST", _("Correcting advance {0}").format(doc.name), branch=before.branch, name=doc.name)
    _check_request(doc)


def _locked(doc, changed, before):
    from paris_erp import audit_log

    audit_log.defer("advance_change_refused", DT, doc.name, reason=", ".join(changed),
                    details={"fields": changed, "before": {f: cstr(before.get(f)) for f in changed}, "after": {f: cstr(doc.get(f)) for f in changed}})
    _throw("ADVANCE_LOCKED", _("An advance is not edited once approved, and its status, payment and deductions change only through the advance "
                               "actions ({0}).").format(", ".join(changed)), frappe.PermissionError)


def _check_request(doc):
    today = clock.today()
    doc.plan = cstr(doc.plan).strip() or "Monthly"
    doc.instalments = 1 if doc.plan == "One-time" else cint(doc.instalments)
    doc.advance_date = getdate(doc.advance_date) if doc.advance_date else today
    try:
        doc.first_month = L.month_start(getdate(doc.first_month)) if doc.first_month else L.default_first_month(doc.advance_date)
    except (TypeError, ValueError):
        doc.first_month = None
    bad = L.request_problems({"amount": doc.amount, "plan": doc.plan, "instalments": doc.instalments, "advance_date": getdate(doc.advance_date),
                              "first_month": doc.first_month}, today)
    if len(cstr(doc.reason).strip()) < 5:
        bad.append("reason")
    if bad:
        _throw("BAD_PAYLOAD", _("Check these fields of the advance: {0}.").format(", ".join(bad)))
    emp = frappe.db.get_value("Employee", doc.employee, ["employee_name", "company", "status"], as_dict=True) if doc.employee else None
    if not emp or emp.status not in ("Active", None, ""):
        _throw("BAD_PAYLOAD", _("Unknown or inactive employee."))
    wh = frappe.db.get_value("Warehouse", doc.branch, ["company", "is_group"], as_dict=True) if doc.branch else None
    if not wh or wh.is_group:
        _throw("BAD_PAYLOAD", _("Unknown branch."))
    if emp.company and emp.company != wh.company:
        _throw("BAD_PAYLOAD", _("The employee and the branch belong to different companies."))
    _require("ADV-REQUEST", _("Registering an employee advance"), branch=doc.branch, name=None if doc.is_new() else doc.name)
    doc.company = wh.company
    doc.employee_name = emp.employee_name
    doc.amount = L.money(flt(doc.amount))
    doc.deducted = 0
    doc.remaining = doc.amount
    doc.needs_owner = 1 if L.needs_owner(doc.amount, settings().limit) else 0


def after_insert(doc, method=None):
    from paris_erp import audit_log

    audit_log.log("advance_requested", DT, doc.name, reason=cstr(doc.reason)[:500], branch=doc.branch,
                  details={"employee": doc.employee, "amount": flt(doc.amount), "plan": doc.plan, "instalments": cint(doc.instalments),
                           "first_month": str(doc.first_month), "needs_owner": cint(doc.needs_owner)})
    if cint(doc.needs_owner):
        _alert_owner(doc)


def on_update(doc, method=None):
    if _skip() or doc.is_new() or doc.flags.get("paris_advance"):
        return
    from paris_erp import audit_log

    before = doc.get_doc_before_save()
    if before is not None:
        changed = [f for f in LOCKED if _norm(f, doc.get(f)) != _norm(f, before.get(f))]
        if changed:
            audit_log.log("advance_corrected", DT, doc.name, branch=doc.branch, reason=", ".join(changed),
                          details={"before": {f: cstr(before.get(f)) for f in changed}, "after": {f: cstr(doc.get(f)) for f in changed}})


def on_trash(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    _throw("ADVANCE_LOCKED", _("An employee advance is never deleted: reject or cancel it (with a reason)."), frappe.PermissionError)


def before_rename(doc, old, new, merge=False):
    _throw("ADVANCE_LOCKED", _("An employee advance is not renamed."), frappe.PermissionError)


def validate_deduction(doc, method=None):
    """A deduction is written only by record_deduction / reverse_deduction (never typed, never inserted through another route)."""
    if _skip() or doc.flags.get("paris_advance"):
        return
    _throw("ADVANCE_LOCKED", _("A deduction is recorded and reversed only through the advance actions."), frappe.PermissionError)


def deduction_on_trash(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    _throw("ADVANCE_LOCKED", _("A deduction is never deleted: reverse it (with a reason)."), frappe.PermissionError)


def deduction_before_rename(doc, old, new, merge=False):
    _throw("ADVANCE_LOCKED", _("A deduction is not renamed."), frappe.PermissionError)


def guard_share(doc, method=None, *args, **kwargs):
    """A DocShare opens a document past every has_permission hook: never on an advance or a deduction (personal data)."""
    if _skip():
        return
    if doc.get("share_doctype") in (DT, DED):
        _throw("ADVANCE_LOCKED", _("An employee advance is not shared: the owner gives access per person (PARIS Permission Rule)."), frappe.PermissionError)


# ---------------------------------------------------------------- scope at the query and the document
def _q(table, user):
    from paris_erp import blind

    blind.guard_aggregate_query(table)
    user = user or frappe.session.user
    s = _branches(user, "ADV-VIEW")
    if s is None:
        return ""
    allowed = B._in_list(s)
    return f"`tab{table}`.`branch` in ({allowed})" if allowed else "1=0"


def q_advance(user=None, doctype=None):
    return _q(DT, user)


def q_deduction(user=None, doctype=None):
    return _q(DED, user)


def has_permission(doc, ptype=None, user=None, **kwargs):
    user = user or frappe.session.user
    br = doc.get("branch")
    in_scope = _in_scope(user, "ADV-VIEW", br) if br else _branches(user, "ADV-VIEW") is None
    if ptype in (None, "read", "select", "print", "report", "export"):
        return in_scope
    if doc.doctype == DT and ptype == "create":
        return not br or _in_scope(user, "ADV-REQUEST", br)        # the insert checks the branch and the rules again (_check_request)
    if doc.doctype == DT and ptype == "write":
        return in_scope and _in_scope(user, "ADV-REQUEST", br)
    return False


# ---------------------------------------------------------------- the ledger
def _journal(company, lines, remark):
    had = frappe.flags.ignore_account_permission       # the PARIS rules (D-097) decided who acts; ERPNext's account read checks must not undo a Grant
    frappe.flags.ignore_account_permission = True
    try:
        cc = frappe.get_cached_value("Company", company, "cost_center")
        je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": company, "posting_date": clock.today(),
                             "user_remark": cstr(remark)[:500],
                             "accounts": [{"account": a, "debit_in_account_currency": L.money(d), "credit_in_account_currency": L.money(c), "cost_center": cc}
                                          for a, d, c in lines]})
        je.flags.ignore_permissions = True
        je.flags.paris_advance_ledger = True
        je.insert()
        je.submit()
        return je.name
    finally:
        frappe.flags.ignore_account_permission = had


def _money_account(account, company, what):
    a = frappe.db.get_value("Account", account, ["company", "is_group", "account_type"], as_dict=True) if account else None
    s = settings()
    if not a or a.is_group or a.company != company or a.account_type not in ("Cash", "Bank") or account in (s.account, s.deduction_account):
        _throw("BAD_PAYLOAD", _("{0}: choose a Cash or Bank ledger account of {1}.").format(what, company))
    return account


def _ledger_owner(name):
    try:
        r = (frappe.db.sql("select `name` from `tabPARIS Employee Advance` where %(n)s in (`journal_entry`, `return_journal`) limit 1", {"n": name})
             or frappe.db.sql("select `advance` from `tabPARIS Advance Deduction` where %(n)s in (`journal_entry`, `reverse_journal`) limit 1", {"n": name})
             or frappe.db.sql("select a.`name` from `tabPARIS Employee Advance` a join `tabPARIS Cash Move` m on m.`name` = a.`cash_move` "
                              "where m.`journal_entry` = %(n)s limit 1", {"n": name}))
    except Exception as exc:  # noqa: BLE001
        if frappe.db.is_table_missing(exc):
            return None
        raise
    return r[0][0] if r else None


JE_MONEY = ("company", "posting_date", "docstatus")


def _money_of(doc):
    rows = sorted((cstr(r.get("account")), round(flt(r.get("debit_in_account_currency")), 2), round(flt(r.get("credit_in_account_currency")), 2),
                   cstr(r.get("party_type")), cstr(r.get("party"))) for r in doc.get("accounts") or [])
    return tuple(cstr(doc.get(f)) for f in JE_MONEY) + tuple(rows)


def guard_ledger(doc, method=None):
    """The Journal Entries of an advance (payment, its drawer cash move's entry, deductions, reversals, return) are not cancelled, deleted or
    changed on their own; a change after submit that leaves the money as it was (a remark) is let through."""
    if _skip() or doc.flags.get("paris_advance_ledger") or not doc.name:
        return
    adv = _ledger_owner(doc.name)
    if not adv:
        return
    if method == "before_update_after_submit":
        before = doc.get_doc_before_save() or frappe.get_doc(doc.doctype, doc.name)
        if _money_of(before) == _money_of(doc):
            return
    _throw("ADVANCE_LEDGER", _("This entry belongs to employee advance {0}: change the advance (deduction reversal, cancel), not the entry.").format(adv),
           frappe.PermissionError)


# ---------------------------------------------------------------- the drawer (PARIS Cash Move)
def _advance_of_move(name):
    return frappe.db.get_value(DT, {"cash_move": name}, "name") if name else None


def guard_cash_move(doc, method=None):
    """PARIS Cash Move validate: the advances account is reached through an advance only (a cashier cannot take cash out 'as an advance')."""
    if _skip() or doc.flags.get("paris_advance"):
        return
    if not doc.is_new() and _advance_of_move(doc.name):
        return
    acc = settings().account
    if acc and doc.get("account") == acc:
        _throw("ADVANCE_ONLY", _("This cash reason pays an employee advance: pay it from the advance (PARIS Employee Advance), not as a cash move."))


def cash_move_before_cancel(doc, method=None):
    if _skip():
        return
    adv = _advance_of_move(doc.name)
    if adv:
        _throw("ADVANCE_LOCKED", _("This cash move paid employee advance {0}: it is not cancelled on its own.").format(adv), frappe.PermissionError)


def cash_move_on_submit(doc, method=None):
    """The drawer's cash out of an advance is posted (at once, or approved by the branch manager): the advance is paid."""
    adv = _advance_of_move(doc.name)
    if not adv:
        return
    frappe.db.sql("select `name` from `tabPARIS Employee Advance` where `name` = %(n)s for update", {"n": adv})
    a = frappe.get_doc(DT, adv, for_update=True)
    if a.status != "Payment Pending":
        return
    a.status, a.paid_on, a.paid_by = "Paid", clock.today(), doc.owner
    a.journal_entry = doc.get("journal_entry") or frappe.db.get_value("PARIS Cash Move", doc.name, "journal_entry")
    _save(a)
    from paris_erp import audit_log

    audit_log.log("advance_paid", DT, adv, branch=a.branch, details={"via": "Drawer", "cash_move": doc.name, "shift": doc.pos_opening_entry,
                                                                     "amount": flt(a.amount), "approved_by": doc.get("approved_by")})


def cash_move_on_update(doc, method=None):
    """A drawer payment the branch manager rejected: the advance waits for payment again (Approved, no cash move)."""
    if doc.docstatus != 0 or doc.get("approval_status") != "Rejected":
        return
    adv = _advance_of_move(doc.name)
    if not adv:
        return
    a = frappe.get_doc(DT, adv, for_update=True)
    if a.status != "Payment Pending":
        return
    a.status, a.cash_move, a.pos_opening_entry, a.paid_via, a.advance_account = "Approved", None, None, None, None
    _save(a)
    from paris_erp import audit_log

    audit_log.log("advance_payment_rejected", DT, adv, branch=a.branch, details={"cash_move": doc.name, "by": frappe.session.user})


def _cash_reason(company, account):
    r = frappe.db.get_value("PARIS Cash Move Reason", {"company": company, "account": account, "enabled": 1, "direction": ["in", ["Out", "Both"]]}, "name")
    if r:
        return r
    abbr = frappe.get_cached_value("Company", company, "abbr") or company
    base = f"سلفة موظف - {abbr}"
    name, i = base, 2
    while frappe.db.exists("PARIS Cash Move Reason", name) or frappe.db.exists("PARIS Cash Move Reason", {"reason_name": name}):
        name, i = f"{base} {i}", i + 1
    d = frappe.get_doc({"doctype": "PARIS Cash Move Reason", "reason_name": name, "company": company, "account": account, "direction": "Out", "enabled": 1})
    d.flags.ignore_permissions = True
    d.insert()
    from paris_erp import audit_log

    audit_log.log("advance_cash_reason", "PARIS Cash Move Reason", d.name, reason="F16: the cash reason of employee advances paid from a drawer",
                  details={"company": company, "account": account})
    return d.name


def _cash_mode(profile):
    for mop in frappe.get_all("POS Payment Method", filters={"parent": profile, "parenttype": "POS Profile"}, pluck="mode_of_payment"):
        if frappe.db.get_value("Mode of Payment", mop, "type") == "Cash":
            return mop
    _throw("BAD_PAYLOAD", _("The POS Profile {0} has no cash mode of payment.").format(profile))


def _save(doc):
    doc.flags.paris_advance = True
    doc.flags.ignore_permissions = True
    doc.save()


def _lock(name):
    if not name or not isinstance(name, str) or not frappe.db.exists(DT, name):
        _throw("BAD_PAYLOAD", _("Unknown employee advance."))
    frappe.db.sql("select `name` from `tabPARIS Employee Advance` where `name` = %(n)s for update", {"n": name})
    return frappe.get_doc(DT, name, for_update=True)


def _move_ok(doc, new):
    if not L.can_move(doc.status, new):
        _throw("BAD_MOVE", _("An advance cannot go from {0} to {1}.").format(doc.status, new))


def _reason(text, what):
    text = cstr(text).strip()
    if len(text) < 10:
        _throw("REASON_REQUIRED", _("{0}: write the reason (at least 10 characters).").format(what))
    return text[:500]


# ---------------------------------------------------------------- the actions
@frappe.whitelist(methods=["POST"])
def request(employee: str, branch: str, amount: float, advance_date: str | None = None, plan: str = "Monthly", instalments: int = 1,
            first_month: str | None = None, reason: str | None = None):
    """Registers an advance request (Pending). Above the owner's limit the owner is alerted at once."""
    frappe.has_permission(DT, "read", throw=True)
    doc = frappe.get_doc({"doctype": DT, "employee": employee, "branch": branch, "amount": flt(amount), "advance_date": advance_date or None,
                          "plan": plan, "instalments": cint(instalments), "first_month": first_month or None, "reason": reason})
    doc.flags.ignore_permissions = True          # the PARIS rules of _check_request decide (D-097), not the doctype's role table
    doc.insert()
    return {"name": doc.name, "status": doc.status, "needs_owner": cint(doc.needs_owner), "amount": flt(doc.amount)}


@frappe.whitelist(methods=["POST"])
def approve(name: str, note: str | None = None):
    """Approves a Pending advance: not by the person who asked, not by the employee himself; above the owner's limit by the owner only."""
    frappe.has_permission(DT, "read", throw=True)
    doc = _lock(name)
    _require("ADV-APPROVE", _("Approving employee advance {0}").format(name), branch=doc.branch, name=name)
    _move_ok(doc, "Approved")
    user = frappe.session.user
    owner = _is_owner(user)
    if not owner:
        from paris_erp.owner import same_user

        emp_user = frappe.db.get_value("Employee", doc.employee, "user_id")
        if same_user(user, doc.requested_by) or (emp_user and same_user(user, emp_user)):
            _throw("FOUR_EYES", _("The person who asked for an advance, or the employee himself, does not approve it."), frappe.PermissionError)
        if L.needs_owner(doc.amount, settings().limit):
            _alert_owner(doc)
            _throw("OWNER_LIMIT", _("This advance is above the owner's limit ({0}): only the owner approves it; he was alerted.").format(
                L.money(settings().limit)), frappe.PermissionError)
    doc.status, doc.approved_by, doc.approved_on = "Approved", user, now_datetime()
    doc.approval_note = cstr(note).strip()[:500] or None
    doc.needs_owner = 1 if L.needs_owner(doc.amount, settings().limit) else 0
    _save(doc)
    from paris_erp import audit_log

    audit_log.log("advance_approved", DT, name, reason=doc.approval_note, branch=doc.branch,
                  details={"employee": doc.employee, "amount": flt(doc.amount), "limit": L.money(settings().limit), "by_owner": int(owner),
                           "before": {"status": "Pending"}, "after": {"status": "Approved"}})
    return {"name": name, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def reject(name: str, reason: str | None = None):
    frappe.has_permission(DT, "read", throw=True)
    doc = _lock(name)
    _require("ADV-APPROVE", _("Rejecting employee advance {0}").format(name), branch=doc.branch, name=name)
    _move_ok(doc, "Rejected")
    why = _reason(reason, _("Rejecting an advance"))
    doc.status, doc.closed_on, doc.closed_reason = "Rejected", clock.today(), why
    _save(doc)
    from paris_erp import audit_log

    audit_log.log("advance_rejected", DT, name, reason=why, branch=doc.branch, details={"employee": doc.employee, "amount": flt(doc.amount)})
    return {"name": name, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def pay(name: str, source: str, account: str | None = None, pos_opening_entry: str | None = None):
    """Pays an approved advance: source Treasury (account: a Cash / Bank ledger account) or Drawer (pos_opening_entry: an open shift of the
    advance's branch; a cash move counted in that shift's expected cash, waiting for the branch manager above the drawer caps)."""
    frappe.has_permission(DT, "read", throw=True)
    doc = _lock(name)
    _require("ADV-PAY", _("Paying employee advance {0}").format(name), branch=doc.branch, name=name)
    if doc.status != "Approved":
        _throw("BAD_MOVE", _("Only an approved advance is paid (this one is {0}).").format(doc.status))
    adv_acc = _advance_account(doc.company)
    amt = L.money(flt(doc.amount))
    from paris_erp import audit_log

    if source == "Treasury":
        acc = _money_account(account, doc.company, _("Paying an advance"))
        doc.journal_entry = _journal(doc.company, [(adv_acc, amt, 0), (acc, 0, amt)], f"PARIS employee advance {doc.name}: {doc.employee_name}")
        doc.paid_via, doc.treasury_account, doc.advance_account = "Treasury", acc, adv_acc
        doc.status, doc.paid_on, doc.paid_by = "Paid", clock.today(), frappe.session.user
        _save(doc)
        audit_log.log("advance_paid", DT, name, branch=doc.branch, details={"via": "Treasury", "account": acc, "amount": amt, "journal_entry": doc.journal_entry})
        return {"name": name, "status": doc.status, "journal_entry": doc.journal_entry, "cash_move": None}
    if source != "Drawer":
        _throw("BAD_PAYLOAD", _("Pay from Treasury or Drawer."))
    from paris_erp import drawer
    from paris_erp.paris_erp.doctype.paris_cash_move.paris_cash_move import cap_of

    op = frappe.db.get_value("POS Opening Entry", pos_opening_entry, ["pos_profile", "docstatus", "company"], as_dict=True) if pos_opening_entry else None
    if not op or op.docstatus != 1:
        _throw("NO_OPEN_SHIFT", _("Choose an open shift of the branch."))
    if B.branch_of_profile(op.pos_profile) != doc.branch:
        _throw("NOT_YOUR_BRANCH", _("The shift belongs to another branch than the advance."), frappe.PermissionError)
    if op.company != doc.company:
        _throw("NOT_YOUR_BRANCH", _("The shift belongs to another company."), frappe.PermissionError)
    if drawer.lock_open_shift(pos_opening_entry) != "Open":
        _throw("NO_OPEN_SHIFT", _("The shift {0} is closed.").format(pos_opening_entry))
    pending = amt > cap_of(op.pos_profile) + L.TOL or drawer.shift_cash_out(pos_opening_entry) + amt > drawer.shift_cash_out_limit(op.pos_profile) + L.TOL
    cm = frappe.get_doc({"doctype": "PARIS Cash Move", "direction": "Out", "amount": amt, "reason": _cash_reason(doc.company, adv_acc),
                         "note": f"Employee advance {doc.name}", "mode_of_payment": _cash_mode(op.pos_profile), "pos_profile": op.pos_profile,
                         "pos_opening_entry": pos_opening_entry, "company": doc.company, "posting_date": clock.today(), "user": frappe.session.user,
                         "approval_status": "Pending" if pending else "Not Needed"})
    cm.flags.ignore_permissions = True
    cm.flags.paris_advance = True
    cm.insert()
    doc.status, doc.paid_via, doc.cash_move, doc.pos_opening_entry, doc.advance_account = "Payment Pending", "Drawer", cm.name, pos_opening_entry, adv_acc
    _save(doc)
    audit_log.log("advance_payment_from_drawer", DT, name, branch=doc.branch,
                  details={"cash_move": cm.name, "shift": pos_opening_entry, "amount": amt, "waits_for_branch_manager": int(pending)})
    if not pending:
        cm.submit()          # cash_move_on_submit marks the advance Paid
    return {"name": name, "status": frappe.db.get_value(DT, name, "status"), "cash_move": cm.name,
            "journal_entry": frappe.db.get_value(DT, name, "journal_entry"), "waits_for_branch_manager": int(pending)}


def _live_deductions(name):
    return frappe.get_all(DED, filters={"advance": name, "status": "Active"}, fields=["name", "month", "amount"], limit_page_length=0)


def _refresh(doc):
    deducted = L.money(sum(flt(d.amount) for d in _live_deductions(doc.name)))
    doc.deducted = deducted
    doc.remaining = L.money(flt(doc.amount) - deducted)
    if doc.status == "Paid" and doc.remaining <= L.TOL:
        doc.status, doc.closed_on = "Repaid", clock.today()
    elif doc.status == "Repaid" and doc.remaining > L.TOL:
        doc.status, doc.closed_on = "Paid", None


@frappe.whitelist(methods=["POST"])
def record_deduction(name: str, month: str, amount: float, note: str | None = None):
    """Records what was deducted from the employee's pay of one month (one deduction per advance and month)."""
    frappe.has_permission(DT, "read", throw=True)
    doc = _lock(name)
    _require("ADV-DEDUCT", _("Recording a deduction of advance {0}").format(name), branch=doc.branch, name=name)
    if doc.status not in ("Paid", "Repaid"):
        _throw("NOT_PAID", _("Only a paid advance is deducted (this one is {0}).").format(doc.status))
    try:
        m = L.month_start(month)
    except ValueError:
        _throw("BAD_PAYLOAD", _("The payroll month is YYYY-MM."))
    problem = L.deduction_problem(amount, flt(doc.remaining))
    if problem:
        _throw("BAD_PAYLOAD", _("{0}: the deduction must be more than 0 and not more than what is left ({1}).").format(problem, L.money(flt(doc.remaining))))
    if m > L.month_start(clock.today()):
        _throw("BAD_PAYLOAD", _("FUTURE_MONTH: a month that has not started is not deducted yet."))
    if doc.paid_on and m < L.month_start(getdate(doc.paid_on)):
        _throw("BAD_PAYLOAD", _("BEFORE_PAYMENT: the month is before the advance was paid."))
    if frappe.db.exists(DED, {"advance": name, "month": m, "status": "Active"}):
        _throw("DUPLICATE", _("A deduction of {0} for {1} is already recorded: reverse it first to change it.").format(name, m.strftime("%Y-%m")))
    amt = L.money(flt(amount))
    ded_acc = _deduction_account(doc.company)
    held = doc.advance_account or _advance_account(doc.company)          # the account the advance was paid into, whatever the setting says now
    je = _journal(doc.company, [(ded_acc, amt, 0), (held, 0, amt)], f"PARIS advance {name} deducted from {m.strftime('%Y-%m')} pay: {doc.employee_name}")
    d = frappe.get_doc({"doctype": DED, "advance": name, "employee": doc.employee, "employee_name": doc.employee_name, "branch": doc.branch,
                        "company": doc.company, "month": m, "amount": amt, "status": "Active", "journal_entry": je, "recorded_by": frappe.session.user,
                        "recorded_on": now_datetime(), "note": cstr(note).strip()[:500] or None})
    d.flags.paris_advance = True
    d.flags.ignore_permissions = True
    d.insert()
    _refresh(doc)
    _save(doc)
    from paris_erp import audit_log

    audit_log.log("advance_deducted", DT, name, branch=doc.branch, reason=d.note,
                  details={"deduction": d.name, "month": m.strftime("%Y-%m"), "amount": amt, "journal_entry": je, "remaining": flt(doc.remaining),
                           "status": doc.status})
    return {"deduction": d.name, "remaining": flt(doc.remaining), "status": doc.status, "journal_entry": je}


@frappe.whitelist(methods=["POST"])
def reverse_deduction(deduction: str, reason: str | None = None):
    """A deduction recorded by mistake: a NEW reversing entry, the deduction kept as Reversed, the advance's remaining back."""
    frappe.has_permission(DED, "read", throw=True)
    if not deduction or not isinstance(deduction, str) or not frappe.db.exists(DED, deduction):
        _throw("BAD_PAYLOAD", _("Unknown deduction."))
    adv = frappe.db.get_value(DED, deduction, "advance")
    doc = _lock(adv)
    _require("ADV-REVERSE", _("Reversing deduction {0}").format(deduction), branch=doc.branch, name=adv)
    why = _reason(reason, _("Reversing a deduction"))
    d = frappe.get_doc(DED, deduction, for_update=True)
    if d.status != "Active":
        _throw("BAD_MOVE", _("This deduction is already reversed."))
    lines = frappe.get_all("Journal Entry Account", filters={"parent": d.journal_entry}, fields=["account", "debit", "credit"])
    ded_acc = next((x.account for x in lines if flt(x.debit) > 0), None)
    held = next((x.account for x in lines if flt(x.credit) > 0), None)
    if not ded_acc or not held:
        _throw("ADVANCE_SETUP", _("The entry of this deduction cannot be read."))
    je = _journal(doc.company, [(held, flt(d.amount), 0), (ded_acc, 0, flt(d.amount))], f"PARIS advance {adv}: deduction {deduction} reversed: {why}")
    d.status, d.reversed_by, d.reversed_on, d.reverse_reason, d.reverse_journal = "Reversed", frappe.session.user, now_datetime(), why, je
    d.flags.paris_advance = True
    d.flags.ignore_permissions = True
    d.save()
    _refresh(doc)
    _save(doc)
    from paris_erp import audit_log

    audit_log.log("advance_deduction_reversed", DT, adv, reason=why, branch=doc.branch,
                  details={"deduction": deduction, "amount": flt(d.amount), "journal_entry": je, "remaining": flt(doc.remaining), "status": doc.status})
    return {"deduction": deduction, "status": "Reversed", "remaining": flt(doc.remaining), "advance_status": doc.status}


@frappe.whitelist(methods=["POST"])
def cancel(name: str, reason: str | None = None, return_account: str | None = None):
    """Cancels an advance that never had a deduction: before payment, or paid and returned in cash (return_account: where the money came back)."""
    frappe.has_permission(DT, "read", throw=True)
    doc = _lock(name)
    _require("ADV-CANCEL", _("Cancelling employee advance {0}").format(name), branch=doc.branch, name=name)
    from paris_erp import audit_log

    if frappe.db.exists(DED, {"advance": name}):
        audit_log.defer("advance_change_refused", DT, name, reason="cancel with deductions", details={"status": doc.status})
        _throw("HAS_DEDUCTIONS", _("An advance that has deductions is never cancelled (reverse a wrong deduction instead)."), frappe.PermissionError)
    why = _reason(reason, _("Cancelling an advance"))
    if doc.status == "Payment Pending":
        _throw("PAYMENT_PENDING", _("The drawer payment of this advance waits for the branch manager: he rejects it first."))
    _move_ok(doc, "Cancelled")
    before = doc.status
    if doc.status == "Paid":
        acc = _money_account(return_account, doc.company, _("The money given back"))
        held = doc.advance_account or _advance_account(doc.company)
        doc.return_journal = _journal(doc.company, [(acc, flt(doc.amount), 0), (held, 0, flt(doc.amount))],
                                      f"PARIS employee advance {name} returned: {why}")
        doc.remaining = 0
    doc.status, doc.closed_on, doc.closed_reason = "Cancelled", clock.today(), why
    _save(doc)
    audit_log.log("advance_cancelled", DT, name, reason=why, branch=doc.branch,
                  details={"before": {"status": before}, "after": {"status": "Cancelled"}, "return_journal": doc.return_journal, "amount": flt(doc.amount)})
    return {"name": name, "status": doc.status, "return_journal": doc.return_journal}


# ---------------------------------------------------------------- reports
def _scope_filters(scope):
    return {} if scope is None else {"branch": ["in", list(scope) or ["-"]]}


@frappe.whitelist(methods=["GET", "POST"])
def payroll_sheet(month: str, branch: str | None = None):
    """The month of the payroll sheet: per employee the instalment due, what was deducted, what is left after the month, what was not deducted."""
    frappe.has_permission(DT, "read", throw=True)
    scope = _require_view(branch, _("The advances payroll sheet"))
    try:
        m = L.month_start(month)
    except ValueError:
        _throw("BAD_PAYLOAD", _("The payroll month is YYYY-MM."))
    f = dict(_scope_filters(scope), status=["in", ["Paid", "Repaid"]], paid_on=["<=", L.month_end(m)])
    advs = frappe.get_all(DT, filters=f, fields=["name", "employee", "employee_name", "branch", "amount", "plan", "instalments", "first_month"],
                          limit_page_length=0)
    by_adv = {}
    if advs:
        for d in frappe.get_all(DED, filters={"advance": ["in", [a.name for a in advs]], "status": "Active"}, fields=["advance", "month", "amount"],
                                limit_page_length=0):
            by_adv.setdefault(d.advance, []).append((getdate(d.month), flt(d.amount)))
    lines = []
    for a in advs:
        ml = L.month_line({"amount": a.amount, "plan": a.plan, "instalments": a.instalments or 1, "first_month": getdate(a.first_month)},
                          by_adv.get(a.name, []), m)
        if ml["remaining_before"] > L.TOL or ml["deducted"] > L.TOL:
            lines.append(dict(ml, employee=a.employee, employee_name=a.employee_name, branch=a.branch, advance=a.name))
    rows = L.payroll_rows(lines)
    totals = {k: L.money(sum(r[k] for r in rows)) for k in ("due", "deducted", "remaining", "short")}
    return {"month": m.strftime("%Y-%m"), "rows": rows, "totals": totals, "labels": AR}


@frappe.whitelist(methods=["GET"])
def payroll_sheet_csv(month: str, branch: str | None = None):
    """The same month as a CSV file for Excel (Arabic headers)."""
    frappe.has_permission(DT, "read", throw=True)
    sheet = payroll_sheet(month, branch)
    m = L.month_start(sheet["month"])
    frappe.response["filename"] = f"paris-advances-{sheet['month']}.csv"
    frappe.response["filecontent"] = L.csv_text(sheet["rows"], m).encode("utf-8")
    frappe.response["type"] = "download"


@frappe.whitelist(methods=["GET", "POST"])
def open_advances(branch: str | None = None):
    """Open advances (paid, not fully deducted) per employee and branch, and per branch."""
    frappe.has_permission(DT, "read", throw=True)
    scope = _require_view(branch, _("The open employee advances"))
    rows = frappe.get_all(DT, filters=dict(_scope_filters(scope), status="Paid"),
                          fields=["name", "employee", "employee_name", "branch", "amount", "deducted", "status"], limit_page_length=0)
    out = L.open_report(rows)
    waiting = frappe.get_all(DT, filters=dict(_scope_filters(scope), status=["in", ["Pending", "Approved", "Payment Pending"]]),
                             fields=["name", "employee_name", "branch", "amount", "status", "needs_owner"], order_by="creation asc", limit_page_length=0)
    out["waiting"] = [{"name": w.name, "employee_name": w.employee_name, "branch": w.branch, "amount": flt(w.amount), "status": w.status,
                       "needs_owner": cint(w.needs_owner)} for w in waiting]
    out["labels"] = AR
    return out


def cashflow_items(company, today=None, days=30):
    """F26 merge point (cash flow forecast): approved advances not paid yet, as money OUT on their date (today when it has passed):
    [{"kind": "advances", "date": date, "amount": float}]. Paid advances already left the cash; deductions lower the payroll the forecast does
    not hold yet. Read-only; the caller applies its own gate (CASHFLOW-VIEW)."""
    today = getdate(today or clock.today())
    rows = frappe.get_all(DT, filters={"company": company, "status": ["in", list(L.WAITING_PAYMENT)]}, fields=["status", "advance_date", "amount", "company"],
                          limit_page_length=0)
    for r in rows:
        r["advance_date"] = getdate(r["advance_date"])
    return L.cashflow_items(rows, today, days)


# ---------------------------------------------------------------- the owner's alert
def _owner_user():
    from paris_erp import owner

    u = owner.owner_account()
    if u and frappe.db.exists("User", u):
        return u
    return None if u else "Administrator"


def _alert_owner(doc):
    owner_user = _owner_user()
    subject = frappe.utils.escape_html(f"PARIS advance above your limit: {doc.name}")[:140]
    if owner_user and frappe.db.exists("Notification Log", {"for_user": owner_user, "subject": subject}):
        return          # one alert per advance (a repeated approval attempt does not flood his phone)
    try:
        frappe.db.savepoint("paris_advance_alert")
        if owner_user:
            n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner_user, "type": "Alert", "document_type": DT, "document_name": doc.name,
                                "subject": subject, "email_content": frappe.utils.escape_html(f"{doc.employee_name} {flt(doc.amount):,.2f} ({doc.branch})")})
            n.flags.ignore_permissions = True
            n.insert()
        phone = cstr(frappe.db.get_value("User", owner_user, "mobile_no") or "") if owner_user else ""
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone or "(no phone on file)", "customer_name": owner_user or "(owner)",
                            "message": L.owner_message({"name": doc.name, "employee_name": doc.employee_name, "branch": doc.branch, "amount": flt(doc.amount)},
                                                       settings().limit)[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_advance_alert")
        frappe.log_error(title="paris_erp advance alert", message=cstr(exc)[:300])


# ---------------------------------------------------------------- D-036 at every route (Frappe skips has_permission hooks for Administrator)
def refuse_request(user, path, fd):
    from paris_erp import blind

    if not user or user == "Guest" or not blind.owner_only_figures(user):
        return None
    fd = fd or {}
    path = cstr(path)
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    if fd.get("parent") in (DT, DED):
        named.add(fd.get("parent"))
    try:
        method = cstr(blind.method_of(path, fd))
    except Exception:  # noqa: BLE001
        method = ""
    if named & {DT, DED} or method.startswith("paris_erp.advances.") or path.strip("/") == PATH:
        frappe.local.message_log = []
        _throw("COMPANY_FIGURES", _("The employee advances (salaries: personal data) are for the owner and the accountants only (D-036)."),
               frappe.PermissionError)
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
    if path.startswith(("/api/", "/printview", "/app/", "/" + PATH)) or fd.get("cmd"):
        refuse_request(user, path, fd)


def after_auth():
    """The same check once an API key / token request is authenticated (its before_request ran as Guest; see blind.after_auth)."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()


# ---------------------------------------------------------------- the phone page /paris-advances
REFUSED_PAGE = ('<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
                '<title>PARIS</title></head><body style="font-family:system-ui,sans-serif;padding:30px;text-align:center">'
                '<p>الصفحة دي للمالك والحسابات بس، أو لحد المالك سمحله.</p><p><a href="/app">رجوع</a></p></body></html>')


def refusal(user):
    """True when the page must not open for this person (it holds no figure either way; the calls it makes check again)."""
    return _fixed_out(user) or _branches(user, "ADV-VIEW") == []


def _with_nav(html):
    """MENU (24 Dec): the fixed bar and «رجوع» (public/js/paris_nav.js, inlined with this page's nonce; paris_erp.menu.with_nav)."""
    from paris_erp import menu

    return menu.with_nav(html)


class AdvancesPage:
    """hooks.page_renderer: /paris-advances (the owner, the accountants, or a person the owner granted ADV-VIEW). The page holds no figure."""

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
        with open(frappe.get_app_path("paris_erp", "public", "html", "advances.html"), encoding="utf-8") as fh:
            body = _with_nav(fh.read()).replace("{{NONCE}}", nonce)
        return self._headers(Response(body, status=200, mimetype="text/html"), nonce)
