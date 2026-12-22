"""F12 BRANCH EXPENSES WITH A RECEIPT PHOTO (owner decision D-083). The rules are in expense_logic.py; this is the Frappe side.

Design (see docs/features/F12.md):
- A branch manager records an expense of his own branch: a category from the owner's list (PARIS Expense Category), the amount, the day the
  cash was paid, a note and a MANDATORY receipt photo: a private image file he uploaded himself, never used by another expense. It is paid from
  the branch's own cash account only (the cash account of the branch's POS Profiles), never another branch's.
- At or below the owner's limit for the category (and within the category's monthly cap for the branch, so a large expense is not split into
  small ones) it is approved and posted at once: a Journal Entry dated the day the cash was paid, debit the category's expense account, credit
  the branch cash. PILOT-GATE (outside reviews, 21 Dec): "the branch cash" is the branch's PETTY CASH / safe account
  (POS Profile.paris_petty_cash_account), never a till's drawer account: the drawer's expected cash at the closing knows only the shift's own
  moves (drawer.drawer_extras), so an expense credited to the drawer showed as a false shortage and, with the cash-difference posting,
  credited the same cash twice (docs/reviews/PILOT_GATE_assessment.md F12). Above it, it waits for the owner (desk alert, one WhatsApp message QUEUED as PARIS WhatsApp Message, never sent here), or for a
  person the owner grants EXP-APPROVE (D-097). The person who recorded an expense never approves it (four eyes), whatever his grant.
- A recorded expense is never edited (Administrator included) and never deleted or renamed. Pending: the owner rejects it or its recorder
  withdraws it, with a reason. Posted: the owner (or a person he grants EXP-CANCEL) cancels it with a reason: a NEW reversing Journal Entry
  dated that day; the posted entry is never cancelled, and it cannot be cancelled, deleted or changed from the ledger side (guard_ledger).
- The receipt file stays private, on its expense, and is never deleted (every route, the owner included: Frappe removes the bytes from disk
  before a refusal can run), moved, made public or shared; it is read only by who may view its expense (list, permission, every route by its
  normalised path; a File row pointing at a receipt's path is refused). Version rows of the expenses and categories are the owner's.
- The owner's categories and limits: the designated owner only (his own session, a step-up code in enforce mode), a fresh reason, logged before
  and after. A branch manager does not read the limits (permission level 1).
- Monthly report per branch and category against the previous month: a branch manager his own branches only; the company-wide figures are
  closed to a non-owner System Manager / Administrator (D-036)."""
import json
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, getdate, now_datetime

from paris_erp import branch as B
from paris_erp import clock
from paris_erp import expense_logic as L
from paris_erp import permission_rules as PR

DT = "PARIS Branch Expense"
CAT = "PARIS Expense Category"
ACCOUNTANTS = ("Accounts Manager", "Accounts User")
# D-119 (Michael, 15 Dec): the desk screen of PARIS Branch Expense (list, form, new, print: every REST / client / reportview route of the doctype)
# and the desk script report are actions of their own, so a grant of the branch-expense actions (record, view, report, approve...) to a person
# outside the default roles (a cashier) never opens them; the owner grants them per person (D-097). Their defaults are the roles that had the
# screen and the report before D-119 (no change for a branch manager or an accountant); a cashier never by default.
DESK_ROLES = (B.MANAGER_ROLE,) + ACCOUNTANTS
REPORT = "PARIS Monthly Branch Expenses"
# D-097: the actions of this feature and their DEFAULT roles; the owner changes them per person (PARIS Permission Rule). Approving and
# cancelling are the owner's unless he grants them; the categories and limits are the owner's alone (not configurable).
ACTIONS = {
    "EXP-VIEW": (B.MANAGER_ROLE,) + ACCOUNTANTS,
    "EXP-RECORD": (B.MANAGER_ROLE,) + ACCOUNTANTS,
    "EXP-APPROVE": (),
    "EXP-CANCEL": (),
    "EXP-REPORT": (B.MANAGER_ROLE,) + ACCOUNTANTS,
    "EXP-DESK": DESK_ROLES,
    "EXP-DESK-REPORT": DESK_ROLES,
}
WHAT = {"EXP-VIEW": "Viewing branch expenses", "EXP-RECORD": "Recording a branch expense", "EXP-APPROVE": "Approving a branch expense",
        "EXP-CANCEL": "Cancelling a posted branch expense", "EXP-REPORT": "The monthly branch expenses report",
        "EXP-DESK": "The branch expenses screen in the desk", "EXP-DESK-REPORT": "The monthly branch expenses report in the desk"}
LOCKED = ("branch", "category", "amount", "expense_date", "cash_account", "receipt", "note", "company")
CONTROLLED = ("status", "approval_kind", "recorded_by", "recorded_on", "approved_by", "approved_on", "journal_entry", "reverse_journal",
              "closed_by", "closed_on", "closed_reason")
CAT_FIELDS = ("category_name", "enabled", "description", "expense_account", "auto_approve_limit", "monthly_auto_cap")
READ_TYPES = (None, "read", "select", "print", "email")
VERSION_HIDDEN = (DT, CAT)


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


# ================================================================ who
def _owner_view(user):
    from paris_erp.owner import is_owner, owner_account

    return bool(is_owner(user)) or (user == "Administrator" and not owner_account())


def _fixed_out(user):
    """Never, whatever the owner's rule: Guest, D-036 (a System Manager / Administrator who is not the owner)."""
    from paris_erp import blind

    return not user or user == "Guest" or bool(blind.owner_only_figures(user))


PETTY = "paris_petty_cash_account"


def _drawer_accounts():
    """Every till's drawer cash account (any POS Profile, disabled ones too)."""
    return {a for a in frappe.get_all("POS Profile", pluck="account_for_change_amount") if a}


def branch_accounts(branch):
    """A branch's petty cash / safe account(s): POS Profile.paris_petty_cash_account of the branch's enabled profiles (PILOT-GATE F12), never an
    account that is any till's drawer (L.petty_accounts)."""
    if not branch or not frappe.get_meta("POS Profile").has_field(PETTY):
        return []
    rows = frappe.get_all("POS Profile", filters={"warehouse": branch, "disabled": 0}, fields=[PETTY, "account_for_change_amount"])
    return L.petty_accounts([(r.get(PETTY), r.account_for_change_amount) for r in rows], _drawer_accounts())


def _cash_refusal(doc, cash):
    problem = L.cash_account_problem(doc.cash_account, cash, _drawer_accounts())
    if problem == "DRAWER_ACCOUNT":
        _refuse("DRAWER_ACCOUNT", _("An expense is never paid from a till's drawer account: pay it from the branch petty cash (safe) account. "
                                    "Drawer cash leaves only through a cash move of the open shift."))
    if problem:
        _refuse("NOT_YOUR_BRANCH_CASH", _("An expense is paid from its own branch's petty cash account only."))


def allowed(user, action, branch=None):
    user = user or frappe.session.user
    if _fixed_out(user):
        return False
    if _owner_view(user):
        return True
    if B.is_restricted(user) and (not branch or branch not in B.user_branches(user)):
        return False                 # branch isolation: never configurable
    return PR.decide(user, action, ACTIONS[action], branch) == "Grant"


def _require(action, branch=None, name=None, what=None):
    return PR.require(action, ACTIONS[action], what or _(WHAT[action]), branch=branch, reference=(DT, name) if name else None)


def _refuse(code, text, exc=frappe.PermissionError):
    frappe.throw(_("[{0}] {1}").format(code, text), exc, title=_("PARIS branch expenses"))


def _scope(user, action, branch):
    """The refusals in their order: D-036, branch isolation, then the owner's rule (D-097)."""
    if _fixed_out(user):
        _refuse("NOT_ALLOWED", _("{0}: not open to you.").format(_(WHAT[action])))
    if not _owner_view(user) and B.is_restricted(user) and (not branch or branch not in B.user_branches(user)):
        _refuse("NOT_YOUR_BRANCH", _("An expense of another branch."))


def _visible_branches(user, action="EXP-VIEW"):
    """None: every branch; else the list of branches the user may see."""
    if _fixed_out(user):
        return []
    if _owner_view(user):
        return None
    if not B.is_restricted(user) and PR.decide(user, action, ACTIONS[action], None) == "Grant":
        # a chain-wide person granted in general; a branch rule Block / Ask still closes that branch
        closed = [b for b in _rule_branches(user, action) if PR.decide(user, action, ACTIONS[action], b) != "Grant"]
        if not closed:
            return None
        return [b for b in _all_branches() if b not in closed]
    pool = B.user_branches(user) if B.is_restricted(user) else _all_branches()
    return [b for b in pool if PR.decide(user, action, ACTIONS[action], b) == "Grant"]


def _holds(user, action):
    """Does the person hold the action for at least one branch (the owner always; D-036 never)?"""
    if _fixed_out(user):
        return False
    branches = _visible_branches(user, action)
    return branches is None or bool(branches)


def _both(a, b):
    """The branches in both lists (None = every branch)."""
    if a is None:
        return b
    if b is None:
        return a
    return [x for x in a if x in b]


def _rule_branches(user, action):
    return [b for b in frappe.get_all("PARIS Permission Rule", filters={"user": user, "action": action, "branch": ["is", "set"]}, pluck="branch") if b]


def _all_branches():
    return [b for b in frappe.db.sql_list("select distinct `branch` from `tabPARIS Branch Expense` where ifnull(`branch`, '') != ''")]


def _scope_condition(user, desk=False):
    branches = _visible_branches(user)
    if desk:            # D-119: the desk screen shows the expenses the person may view AND where he holds the desk
        branches = _both(branches, _visible_branches(user, "EXP-DESK"))
    if branches is None:
        return ""
    allowed_list = B._in_list(branches)
    return f"`tabPARIS Branch Expense`.`branch` in ({allowed_list})" if allowed_list else "1=0"


def q_expense(user=None, doctype=None):
    from paris_erp import blind

    blind.guard_aggregate_query(DT)
    return _scope_condition(user or frappe.session.user, desk=True)       # the list condition: the desk screen (D-119)


def expense_permission(doc, ptype=None, user=None, **kwargs):
    """Frappe 16 has_permission hook (True = no objection, False = refuse; Administrator skips it: the route guard covers him)."""
    user = user or frappe.session.user
    if ptype in ("delete", "cancel", "submit", "amend", "share", "export", "import", "write"):
        return False                 # an expense changes only through its actions (they save with the PARIS rules, not the role table)
    if doc is None or not hasattr(doc, "get"):
        return not _fixed_out(user)
    # D-119: this hook judges the desk screen and its routes (the expense methods do not use it): the person's EXP-DESK as well
    if ptype == "create":
        # the insert itself checks the person, the branch, the cash account and the receipt (_validate_new)
        return not _fixed_out(user) and (allowed(user, "EXP-DESK", doc.get("branch")) if doc.get("branch") else _holds(user, "EXP-DESK"))
    return allowed(user, "EXP-VIEW", doc.get("branch")) and allowed(user, "EXP-DESK", doc.get("branch"))


def has_permission(action, branch=None, doc=None):
    """The permission gate of the expense methods (D-097, V12 claim 3): the person's PARIS rule decides, not the DocType's role table, which only
    knows the default roles (so the owner's Grant to a person without them, a cashier for instance, never worked). With a document: may this
    person view it (EXP-VIEW, exactly as the has_permission hook decides). With a branch: may he do the action there (branch isolation stays fixed).
    Without either: does he hold the action for at least one branch (the method then checks the branch itself)."""
    user = frappe.session.user
    if doc is not None:
        if not allowed(user, "EXP-VIEW", doc.get("branch")):
            _refuse("NOT_ALLOWED", _("{0}: not open to you.").format(_(WHAT["EXP-VIEW"])))
        return True
    if _fixed_out(user):
        _refuse("NOT_ALLOWED", _("{0}: not open to you.").format(_(WHAT[action])))
    if _owner_view(user):
        return True
    if branch:
        if B.is_restricted(user) and branch not in B.user_branches(user):
            _refuse("NOT_YOUR_BRANCH", _("An expense of another branch."))
        if not allowed(user, action, branch):
            _require(action, branch=branch)
        return True
    branches = _visible_branches(user, action)
    if branches is None or branches:
        return True
    _require(action)            # Ask / Block: the owner's own answer (logged; Ask alerts him)
    _refuse("NOT_ALLOWED", _("{0}: not open to you.").format(_(WHAT[action])))


def _can_view(user, name):
    branch = frappe.db.get_value(DT, name, "branch")
    return branch is not None and allowed(user, "EXP-VIEW", branch)


# ================================================================ the document
def before_validate(doc, method=None):
    """Runs before Frappe checks the links: the fields only the expense actions write are wiped on a new expense (a client cannot send a status,
    an approval or a Journal Entry)."""
    if _skip() or not doc.is_new():
        return
    for f in CONTROLLED:
        doc.set(f, None)
    doc.receipt = cstr(doc.receipt).strip() or None


def validate(doc, method=None):
    if _skip():
        return
    if doc.is_new():
        return _validate_new(doc)
    before = doc.get_doc_before_save() or frappe.get_doc(DT, doc.name)
    changed = [f for f in LOCKED + CONTROLLED if not _same(doc.meta.get_field(f), doc.get(f), before.get(f))]
    locked = [f for f in changed if f in LOCKED]
    if locked or (changed and not doc.flags.get("paris_expense")):
        from paris_erp import audit_log

        audit_log.defer("expense_change_refused", DT, doc.name, reason=", ".join(changed), branch=before.get("branch"),
                        details={"fields": changed, "before": {f: cstr(before.get(f)) for f in changed}, "after": {f: cstr(doc.get(f)) for f in changed}})
        _refuse("EXPENSE_LOCKED", _("A recorded expense is not edited ({0}); it moves only through its actions (approve, reject, withdraw, cancel).").format(
            ", ".join(changed)))


def _same(df, a, b):
    if df and df.fieldtype in ("Currency", "Float", "Int", "Check"):
        return round(flt(a), 6) == round(flt(b), 6)
    if df and df.fieldtype in ("Date", "Datetime"):
        return cstr(a)[:19] == cstr(b)[:19]
    return cstr(a) == cstr(b)


def _validate_new(doc):
    user = frappe.session.user
    if _fixed_out(user):
        _refuse("NOT_ALLOWED", _("Recording a branch expense: not open to you."))
    if not doc.branch or not frappe.db.exists("Warehouse", doc.branch):
        _refuse("BAD_PAYLOAD", _("Unknown branch."), frappe.ValidationError)
    if not _owner_view(user):
        _require("EXP-RECORD", branch=doc.branch)
    if not _owner_view(user) and B.is_restricted(user) and doc.branch not in B.user_branches(user):
        _refuse("NOT_YOUR_BRANCH", _("An expense of another branch."))      # branch isolation: never configurable
    company = frappe.db.get_value("Warehouse", doc.branch, "company")
    cat = frappe.db.get_value(CAT, doc.category, ["enabled", "expense_account"], as_dict=True) if doc.category else None
    if not cat or not cint(cat.enabled):
        _refuse("BAD_PAYLOAD", _("Choose one of the owner's expense categories."), frappe.ValidationError)
    if not cat.expense_account or frappe.db.get_value("Account", cat.expense_account, "company") != company:
        _refuse("EXPENSE_SETUP", _("The owner has not set the expense account of category {0} for {1}.").format(doc.category, company), frappe.ValidationError)
    today = getdate(clock.today())
    doc.expense_date = doc.expense_date or today
    if L.date_error(doc.expense_date, today):
        _refuse("BAD_PAYLOAD", _("The day the cash was paid: not in the future, not older than {0} days.").format(L.MAX_AGE_DAYS), frappe.ValidationError)
    if L.amount_error(doc.amount):
        _refuse("BAD_PAYLOAD", _("The amount must be more than 0 and at most {0}.").format(L.MAX_AMOUNT), frappe.ValidationError)
    doc.amount = L.money(doc.amount)
    cash = branch_accounts(doc.branch)
    if doc.cash_account:
        _cash_refusal(doc, cash)
    elif len(cash) == 1:
        doc.cash_account = cash[0]
    elif not cash:
        _refuse("EXPENSE_SETUP", _("Branch {0} has no petty cash account (POS Profile: PARIS petty cash account).").format(doc.branch),
                frappe.ValidationError)
    else:
        _refuse("BAD_PAYLOAD", _("Choose the branch cash account the expense was paid from."), frappe.ValidationError)
    _check_receipt(doc, user)
    for f in CONTROLLED:
        doc.set(f, None)
    doc.company = company
    doc.status = "Pending Approval"
    doc.recorded_by = user
    doc.recorded_on = now_datetime()


def _check_receipt(doc, user):
    from paris_erp.owner import same_user

    url = cstr(doc.receipt).strip()
    if not url:
        _refuse("RECEIPT_REQUIRED", _("Take a photo of the receipt: an expense is not recorded without it."), frappe.ValidationError)
    if not L.is_private_url(url):
        _refuse("RECEIPT_PRIVATE", _("The receipt photo must be a private file."), frappe.ValidationError)
    if not L.receipt_type_ok(url):
        _refuse("RECEIPT_TYPE", _("The receipt must be a photo (jpg, png, webp, heic)."), frappe.ValidationError)
    names = frappe.get_all("File", filters={"file_url": url}, pluck="name", order_by="name asc")
    if not names:
        _refuse("RECEIPT_REQUIRED", _("The receipt photo was not found: upload it again."), frappe.ValidationError)
    # V12 claim 1: two expenses recorded at the same moment with the same photo. The photo's File rows are locked (by their primary key, in a
    # fixed order: no other row is locked) until this expense is committed, and read again under the lock: a locking read sees what the other
    # request committed, not this transaction's snapshot. The second request waits here, then finds the rows attached to the first expense.
    rows = frappe.db.sql("""select `name`, `owner`, `is_private`, `attached_to_doctype`, `attached_to_name` from `tabFile`
                            where `name` in %(n)s order by `name` for update""", {"n": tuple(names)}, as_dict=True)
    temp = cstr(doc.get("__temporary_name"))
    taken = [r.attached_to_name for r in rows if r.attached_to_doctype == DT and r.attached_to_name and r.attached_to_name != temp
             and frappe.db.sql("select `name` from `tabPARIS Branch Expense` where `name` = %(n)s lock in share mode", {"n": r.attached_to_name})]
    used = taken or frappe.db.get_value(DT, {"receipt": url}, "name") or _expenses_of_url(url)
    if used:
        _refuse("RECEIPT_USED", _("This receipt photo belongs to another expense."), frappe.ValidationError)
    for r in rows:
        mine = same_user(r.owner, user) and cint(r.is_private)
        free = not r.attached_to_doctype or (r.attached_to_doctype == DT and (r.attached_to_name == temp or not frappe.db.exists(DT, r.attached_to_name)))
        if not (mine and free):
            _refuse("RECEIPT_NOT_YOURS", _("The receipt must be a photo you uploaded yourself for this expense."))


def _attach_receipt(doc):
    """The receipt file(s) of this url become this expense's attachment (Frappe's own attach on save then finds them attached)."""
    frappe.db.sql("""update `tabFile` set `attached_to_doctype` = %(dt)s, `attached_to_name` = %(n)s, `attached_to_field` = 'receipt', `is_private` = 1
                     where `file_url` = %(u)s""", {"dt": DT, "n": doc.name, "u": doc.receipt})


def after_insert(doc, method=None):
    from paris_erp import audit_log

    _attach_receipt(doc)
    audit_log.log("expense_recorded", DT, doc.name, branch=doc.branch,
                  details={"category": doc.category, "amount": flt(doc.amount), "cash_account": doc.cash_account, "expense_date": str(doc.expense_date),
                           "receipt": doc.receipt})
    # two expenses of the same category recorded at the same moment: the category row is locked, so the second sees the first in the month total
    frappe.db.sql("select `name` from `tabPARIS Expense Category` where `name` = %(c)s for update", {"c": doc.category})
    if _owner_view(doc.recorded_by):
        _post(doc, "Owner", doc.recorded_by)
        return
    cat = frappe.db.get_value(CAT, doc.category, ["auto_approve_limit", "monthly_auto_cap"], as_dict=True) or frappe._dict()
    category_ok = L.auto_approved(doc.amount, cat.auto_approve_limit, cat.monthly_auto_cap, _month_auto_total(doc))
    if category_ok and _allowance_allows(doc):          # D-138 (1): within the category rule AND the cashier's allowance
        _post(doc, "Auto", None)
        return
    _alert_owner(doc)


# ================================================================ D-138 (1): each cashier's expense allowance (the owner sets it)
ALLOWANCE = "PARIS Expense Allowance"
ALLOWANCE_FIELD = "expense_allowances"
ALLOWANCE_COLS = ["user", "branch", "kind", "value", "enabled"]


def _has_allowances():
    return frappe.get_meta("PARIS Settings").has_field(ALLOWANCE_FIELD)


def _allowance_rows(user=None):
    if not _has_allowances():
        return []
    filters = {"parent": "PARIS Settings", "parenttype": "PARIS Settings", "parentfield": ALLOWANCE_FIELD}
    if user:
        filters["user"] = user
    return frappe.get_all(ALLOWANCE, filters=filters, fields=ALLOWANCE_COLS, order_by="idx asc", ignore_permissions=True)


def _bad_row(text):
    frappe.throw(_("[BAD_PAYLOAD] Cashier expense allowances: {0}").format(text), frappe.ValidationError, title=_("PARIS limits"))


def allowance_changes(doc, before):
    """For paris_erp.limits._owner_changes: {"expense_allowances": [before, after]} when the table changed (after checking each row),
    else {}. The owner check, the fresh reason and the log are limits.py's, like every owner setting."""
    if not _has_allowances():
        return {}
    new_rows = [{c: r.get(c) for c in ALLOWANCE_COLS} for r in (doc.get(ALLOWANCE_FIELD) or [])]
    old_src = before.get(ALLOWANCE_FIELD) if hasattr(before, "get") else None
    old_rows = ([{c: r.get(c) for c in ALLOWANCE_COLS} for r in old_src] if old_src is not None and not isinstance(before, frappe._dict)
                else _allowance_rows())
    a, b = L.allowance_fingerprint(old_rows), L.allowance_fingerprint(new_rows)
    if a == b:
        return {}
    seen = set()
    for r in new_rows:
        if not r.get("user") or not frappe.db.exists("User", r["user"]):
            _bad_row(_("unknown cashier {0}.").format(r.get("user")))
        if r.get("branch") and not frappe.db.exists("Warehouse", r["branch"]):
            _bad_row(_("unknown branch {0}.").format(r.get("branch")))
        err = L.allowance_error(r.get("kind"), r.get("value"))
        if err:
            _bad_row(_("{0}: the amount must be more than 0, a percent at most 100.").format(r.get("user")))
        key = (r["user"], r.get("branch") or "")
        if key in seen:
            _bad_row(_("{0} has two rows for the same branch.").format(r["user"]))
        seen.add(key)
    return {ALLOWANCE_FIELD: [a, b]}


def _profiles_of(branch):
    return frappe.get_all("POS Profile", filters={"warehouse": branch}, pluck="name") if branch else []


def _own_sales(user, start, end, branch=None):
    """The cashier's own net sales of the period (submitted invoices he made; returns count against them), of one branch when the row has one."""
    args = {"u": user, "s": start, "e": end}
    if branch:
        args["p"] = tuple(_profiles_of(branch))
        if not args["p"]:
            return 0.0
    return flt(frappe.db.sql("""select ifnull(sum(`base_net_total`), 0) from `tabSales Invoice` where `docstatus` = 1 and `owner` = %(u)s
                                and `posting_date` between %(s)s and %(e)s and `pos_profile` in %(p)s""" if branch else
                             """select ifnull(sum(`base_net_total`), 0) from `tabSales Invoice` where `docstatus` = 1 and `owner` = %(u)s
                                and `posting_date` between %(s)s and %(e)s""", args)[0][0])


def _allowance_used(user, start, end, branch=None, exclude=None):
    return flt(frappe.db.sql("""select ifnull(sum(`amount`), 0) from `tabPARIS Branch Expense` where `recorded_by` = %(u)s and `status` = 'Posted'
                                and `approval_kind` = 'Auto' and `expense_date` between %(s)s and %(e)s and `name` != %(n)s
                                and (%(b)s = '' or `branch` = %(b)s)""",
                             {"u": user, "s": start, "e": end, "b": branch or "", "n": exclude or ""})[0][0])


def _allowance_state(user, branch, day):
    row = L.pick_allowance(_allowance_rows(user), branch)
    y, m = L.month_of(getdate(day))
    start, end = L.month_bounds(y, m)
    if row is None:
        return None, 0.0, start, end
    sales = _own_sales(user, start, end, row.get("branch")) if row.get("kind") == "Percent of own sales" else 0.0
    return row, L.allowance_limit(row.get("kind"), row.get("value"), sales), start, end


def _allowance_allows(doc):
    """D-138 (1): with an allowance row, the cashier's auto-posted expenses of the month (with this one) stay within it; a cashier with no row
    waits for the owner; anybody else without a row keeps the category rule alone."""
    user = doc.recorded_by
    frappe.db.sql("select `name` from `tabUser` where `name` = %(u)s for update", {"u": user})    # two expenses of one cashier at once
    row, limit, start, end = _allowance_state(user, doc.branch, doc.expense_date)
    used = _allowance_used(user, start, end, row.get("branch") if row else None, exclude=doc.name) if row else 0.0
    ok = L.auto_with_allowance(True, L.needs_allowance(frappe.get_roles(user)), row, limit, used, doc.amount)
    if not ok:
        from paris_erp import audit_log

        audit_log.log("expense_above_allowance", DT, doc.name, branch=doc.branch,
                      details={"allowance": bool(row), "limit": flt(limit), "used": flt(used), "amount": flt(doc.amount)})
    return ok


@frappe.whitelist()
def my_allowance(branch: str | None = None):
    """The cashier's own allowance of this month: the limit, what was posted from it and what is left (his own row only)."""
    has_permission("EXP-RECORD", branch=branch)
    user = frappe.session.user
    row, limit, start, end = _allowance_state(user, branch, clock.today())
    if row is None:
        return {"allowance": 0, "needs_owner": int(L.needs_allowance(frappe.get_roles(user))), "month": str(start)[:7]}
    used = _allowance_used(user, start, end, row.get("branch"))
    return {"allowance": 1, "kind": row.get("kind"), "value": flt(row.get("value")), "limit": flt(limit), "used": used,
            "left": max(flt(limit) - used, 0.0), "month": str(start)[:7]}


def _month_auto_total(doc):
    y, m = L.month_of(getdate(doc.expense_date))
    start, end = L.month_bounds(y, m)
    return flt(frappe.db.sql("""select ifnull(sum(`amount`), 0) from `tabPARIS Branch Expense` where `branch` = %(b)s and `category` = %(c)s
                                and `status` = 'Posted' and `approval_kind` = 'Auto' and `expense_date` between %(s)s and %(e)s and `name` != %(n)s""",
                             {"b": doc.branch, "c": doc.category, "s": start, "e": end, "n": doc.name})[0][0])


def on_trash(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    _refuse("EXPENSE_LOCKED", _("An expense is never deleted: the owner rejects or cancels it (with a reason)."))


def before_rename(doc, old, new, merge=False):
    _refuse("EXPENSE_LOCKED", _("An expense is not renamed."))


# ================================================================ the ledger
def _cost_center(doc):
    cc = (frappe.db.get_value("POS Profile", {"warehouse": doc.branch, "disabled": 0, PETTY: doc.cash_account}, "cost_center")
          if frappe.get_meta("POS Profile").has_field(PETTY) else None)
    cc = cc or frappe.db.get_value("POS Profile", {"warehouse": doc.branch, "disabled": 0, "account_for_change_amount": doc.cash_account}, "cost_center")
    return cc or frappe.get_cached_value("Company", doc.company, "cost_center")


def _journal(doc, posting_date, reverse=False, remark=""):
    had = frappe.flags.ignore_account_permission          # the PARIS rules decided who may post; ERPNext's account read checks must not undo a Grant
    frappe.flags.ignore_account_permission = True
    try:
        exp = frappe.db.get_value(CAT, doc.category, "expense_account")
        if reverse:      # the reversal uses the accounts of the posted entry itself, whatever the owner changed since
            rows = frappe.get_all("Journal Entry Account", filters={"parent": doc.journal_entry, "parenttype": "Journal Entry"},
                                  fields=["account", "debit_in_account_currency"])
            exp = next((r.account for r in rows if flt(r.debit_in_account_currency) > 0), exp)
        cc = _cost_center(doc)
        lines = L.journal_lines(flt(doc.amount), exp, doc.cash_account, reverse=reverse)
        je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": doc.company, "posting_date": posting_date,
                             "user_remark": cstr(f"PARIS branch expense {doc.name} ({doc.branch}, {doc.category}){': ' + remark if remark else ''}")[:500],
                             "accounts": [{"account": ln["account"], "debit_in_account_currency": ln["debit"], "credit_in_account_currency": ln["credit"],
                                           "cost_center": cc} for ln in lines]})
        je.flags.ignore_permissions = True
        je.flags.paris_expense_ledger = True
        je.insert()
        je.submit()
        return je.name
    finally:
        frappe.flags.ignore_account_permission = had


def _set(doc, **values):
    frappe.db.set_value(DT, doc.name, values)
    doc.update(values)


def _post(doc, kind, approver):
    from paris_erp import audit_log

    _cash_refusal(doc, branch_accounts(doc.branch))                # checked again at the moment the cash leaves the books
    je = _journal(doc, getdate(doc.expense_date))
    _set(doc, status="Posted", approval_kind=kind, approved_by=approver, approved_on=now_datetime(), journal_entry=je)
    audit_log.log("expense_approved", DT, doc.name, branch=doc.branch,
                  details={"kind": kind, "approved_by": approver, "amount": flt(doc.amount), "journal_entry": je, "cash_account": doc.cash_account})
    if kind != "Auto" and doc.recorded_by and doc.recorded_by != approver:
        _notify(doc.recorded_by, f"Expense {doc.name} approved: {doc.category} {flt(doc.amount):,.2f}", doc.name)


JE_MONEY = ("company", "posting_date", "docstatus")


def _money_of(doc):
    rows = sorted((cstr(r.get("account")), round(flt(r.get("debit_in_account_currency")), 2), round(flt(r.get("credit_in_account_currency")), 2))
                  for r in doc.get("accounts") or [])
    return tuple(cstr(doc.get(f)) for f in JE_MONEY) + tuple(rows)


def guard_ledger(doc, method=None):
    """The Journal Entries of an expense change only through the expense (cancel, delete: refused; a change after submit that touches the money:
    refused)."""
    if _skip() or doc.flags.get("paris_expense_ledger") or not doc.name:
        return
    linked = frappe.db.sql("select `name` from `tabPARIS Branch Expense` where %(n)s in (`journal_entry`, `reverse_journal`) limit 1", {"n": doc.name})
    if not linked:
        return
    if method == "before_update_after_submit":
        before = doc.get_doc_before_save() or frappe.get_doc(doc.doctype, doc.name)
        if _money_of(before) == _money_of(doc):
            return
    _refuse("EXPENSE_LEDGER", _("This entry belongs to branch expense {0}: the owner cancels the expense (a reversing entry), not the entry.").format(linked[0][0]))


# ================================================================ the actions
@frappe.whitelist(methods=["POST"])
def record(branch: str, category: str, amount: float, receipt: str | None = None, expense_date: str | None = None, cash_account: str | None = None,
           note: str | None = None):
    """Records an expense of one's branch (the PARIS rules of _validate_new decide, not the doctype's role table). Approved at once below the
    owner's limit; otherwise it waits for the owner."""
    if not _owner_view(frappe.session.user):
        _require("EXP-RECORD", branch=branch)          # the owner's rule first, with its own answer (D-097)
    has_permission("EXP-RECORD", branch=branch)        # the PARIS rule, not the role table (D-097); _validate_new checks the rest
    doc = frappe.get_doc({"doctype": DT, "branch": branch, "category": category, "amount": amount, "receipt": receipt, "expense_date": expense_date or None,
                          "cash_account": cash_account or None, "note": note})
    doc.flags.ignore_permissions = True
    doc.insert()
    return _answer(doc.name)


def _answer(name):
    return frappe.db.get_value(DT, name, ["name", "status", "approval_kind", "journal_entry", "reverse_journal"], as_dict=True)


def _load(name):
    if not isinstance(name, str) or not frappe.db.exists(DT, name):
        _refuse("BAD_PAYLOAD", _("Unknown expense."), frappe.ValidationError)
    frappe.db.sql("select `name` from `tabPARIS Branch Expense` where `name` = %(n)s for update", {"n": name})     # one action at a time
    return frappe.get_doc(DT, name, for_update=True)


def _owner_session(action, step_up=False):
    """The owner acts through his own session (not an API key or token), and for a cancel with a fresh step-up code (enforce mode)."""
    from paris_erp import access_control as AC
    from paris_erp import owner_guard
    from paris_erp.owner import is_owner, owner_account

    if not owner_account() or not is_owner(frappe.session.user) or AC.mode() != "enforce" or owner_guard._console():
        return
    if not AC._owner_himself():
        AC._refuse_direct("AC-STEPUP", action, why="owner session required")
    if step_up and AC._stepup_needed():
        AC._refuse_direct("AC-STEPUP", action, why="step-up required")


def _reason(reason):
    reason = cstr(reason).strip()
    if not L.reason_ok(reason):
        _refuse("REASON_REQUIRED", _("Give the reason (at least {0} characters).").format(L.MIN_REASON), frappe.ValidationError)
    return reason[:500]


def _move_check(doc, new):
    if not L.can_move(doc.status, new):
        _refuse("BAD_MOVE", _("An expense cannot go from {0} to {1}.").format(doc.status, new), frappe.ValidationError)


@frappe.whitelist(methods=["POST"])
def approve(name: str, note: str | None = None):
    from paris_erp.owner import is_owner, same_user

    doc = _load(name)
    user = frappe.session.user
    _scope(user, "EXP-APPROVE", doc.branch)
    _move_check(doc, "Posted")
    _require("EXP-APPROVE", branch=doc.branch, name=doc.name, what=_("Approving branch expense {0}").format(doc.name))
    owner = is_owner(user) or _owner_view(user)
    if not owner and same_user(doc.recorded_by, user):
        _refuse("FOUR_EYES", _("The person who recorded an expense does not approve it."))
    _owner_session(f"approval of branch expense {doc.name}")
    has_permission("EXP-VIEW", doc=doc)              # the PARIS rule, not the role table (D-097)
    _post(doc, "Owner" if owner else "Granted", user)
    return _answer(doc.name)


@frappe.whitelist(methods=["POST"])
def reject(name: str, reason: str | None = None):
    from paris_erp import audit_log

    doc = _load(name)
    user = frappe.session.user
    _scope(user, "EXP-APPROVE", doc.branch)
    _move_check(doc, "Rejected")
    _require("EXP-APPROVE", branch=doc.branch, name=doc.name, what=_("Rejecting branch expense {0}").format(doc.name))
    reason = _reason(reason)
    _owner_session(f"rejection of branch expense {doc.name}")
    has_permission("EXP-VIEW", doc=doc)              # the PARIS rule, not the role table (D-097)
    _set(doc, status="Rejected", closed_by=user, closed_on=now_datetime(), closed_reason=reason)
    audit_log.log("expense_rejected", DT, doc.name, reason=reason, branch=doc.branch, details={"amount": flt(doc.amount), "category": doc.category})
    if doc.recorded_by and doc.recorded_by != user:
        _notify(doc.recorded_by, f"Expense {doc.name} rejected: {reason}", doc.name)
    return _answer(doc.name)


@frappe.whitelist(methods=["POST"])
def withdraw(name: str, reason: str | None = None):
    """The recorder takes back his own expense while it waits (typed wrong): never anyone else's."""
    from paris_erp import audit_log
    from paris_erp.owner import same_user

    doc = _load(name)
    user = frappe.session.user
    _scope(user, "EXP-RECORD", doc.branch)
    if not same_user(doc.recorded_by, user):
        _refuse("NOT_ALLOWED", _("Only the person who recorded an expense withdraws it."))
    _move_check(doc, "Withdrawn")
    reason = _reason(reason)
    has_permission("EXP-VIEW", doc=doc)              # the PARIS rule, not the role table (D-097)
    _set(doc, status="Withdrawn", closed_by=user, closed_on=now_datetime(), closed_reason=reason)
    audit_log.log("expense_withdrawn", DT, doc.name, reason=reason, branch=doc.branch, details={"amount": flt(doc.amount), "category": doc.category})
    return _answer(doc.name)


@frappe.whitelist(methods=["POST"])
def cancel(name: str, reason: str | None = None):
    """A posted expense is cancelled with a NEW reversing Journal Entry dated today; the posted entry stays."""
    from paris_erp import audit_log
    from paris_erp.owner import is_owner, same_user

    doc = _load(name)
    user = frappe.session.user
    _scope(user, "EXP-CANCEL", doc.branch)
    _move_check(doc, "Cancelled")
    _require("EXP-CANCEL", branch=doc.branch, name=doc.name, what=_("Cancelling branch expense {0}").format(doc.name))
    if not (is_owner(user) or _owner_view(user)) and same_user(doc.recorded_by, user):
        _refuse("FOUR_EYES", _("The person who recorded an expense does not cancel it."))
    reason = _reason(reason)
    _owner_session(f"cancel of branch expense {doc.name}", step_up=True)
    has_permission("EXP-VIEW", doc=doc)              # the PARIS rule, not the role table (D-097)
    rev = _journal(doc, getdate(clock.today()), reverse=True, remark=f"cancelled: {reason}")
    _set(doc, status="Cancelled", reverse_journal=rev, closed_by=user, closed_on=now_datetime(), closed_reason=reason)
    audit_log.log("expense_cancelled", DT, doc.name, reason=reason, branch=doc.branch,
                  details={"amount": flt(doc.amount), "journal_entry": doc.journal_entry, "reverse_journal": rev})
    return _answer(doc.name)


# ================================================================ alerts (the WhatsApp message is only queued, never sent)
def _notify(user, subject, name=None):
    try:
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": user, "type": "Alert", "document_type": DT if name else None, "document_name": name,
                            "subject": frappe.utils.escape_html(subject)[:140], "email_content": frappe.utils.escape_html(subject)})
        n.flags.ignore_permissions = True
        n.insert()
        return True
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp expense alert", message=cstr(exc)[:300])
        return False


def _owner_user():
    from paris_erp import owner

    u = owner.owner_account()
    if u and frappe.db.exists("User", u):
        return u
    return None if u else "Administrator"


def _alert_owner(doc):
    owner_user = _owner_user()
    if owner_user:
        _notify(owner_user, f"Branch expense waiting: {doc.branch} {doc.category} {flt(doc.amount):,.2f}", doc.name)
    try:
        frappe.db.savepoint("paris_expense_whatsapp")
        phone = cstr(frappe.db.get_value("User", owner_user, "mobile_no") or frappe.db.get_value("User", owner_user, "phone") or "") if owner_user else ""
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone or "(no phone on file)",
                            "customer_name": owner_user or "(owner)",
                            "message": L.owner_message(doc.name, doc.branch, doc.category, doc.amount, doc.recorded_by)[:1000]})
        m.flags.ignore_permissions = True
        m.flags.ignore_mandatory = True
        m.flags.ignore_links = True
        m.insert()
    except Exception as exc:  # noqa: BLE001  (a failed queue row never undoes the expense)
        frappe.db.rollback(save_point="paris_expense_whatsapp")
        frappe.log_error(title="paris_erp expense whatsapp", message=cstr(exc)[:300])


# ================================================================ the owner's categories and limits
def validate_category(doc, method=None):
    from paris_erp import limits
    from paris_erp import reason as RQ
    from paris_erp.owner import is_owner

    if _skip():
        return
    if not (is_owner(frappe.session.user) or _owner_view(frappe.session.user)):
        limits._refuse_owner(_("Changing the branch expense categories and their limits"))
    _owner_session("change of the branch expense categories", step_up=True)
    for f in ("auto_approve_limit", "monthly_auto_cap"):
        if L.limit_error(doc.get(f)):
            _refuse("BAD_PAYLOAD", _("{0} must be 0 or more.").format(f), frappe.ValidationError)
        doc.set(f, L.limit_value(doc.get(f)))
    acc = frappe.db.get_value("Account", doc.expense_account, ["is_group", "root_type"], as_dict=True) if doc.expense_account else None
    if not acc or cint(acc.is_group) or acc.root_type != "Expense":
        _refuse("BAD_PAYLOAD", _("The expense account must be a ledger account of the Expense type."), frappe.ValidationError)
    before = None if doc.is_new() else doc.get_doc_before_save()
    changes = {f: [cstr(before.get(f)) if before else "", cstr(doc.get(f))] for f in CAT_FIELDS
               if before is None or not _same(doc.meta.get_field(f), doc.get(f), before.get(f))}
    if not changes:
        return
    reason = limits._fresh_reason(doc, "change_reason", before)
    if not reason:
        _refuse("LIMIT_REASON_REQUIRED", _("A change of the expense categories is logged for the owner; write a new reason in the field change_reason."),
                frappe.ValidationError)
    RQ.check(reason, 10, _("Branch expense categories"), CAT, doc.name)
    doc.flags.paris_category_change = {"changes": changes, "reason": reason}


def on_update_category(doc, method=None):
    from paris_erp import audit_log

    ch = doc.flags.get("paris_category_change")
    if not ch:
        return
    audit_log.log("expense_category_change", CAT, doc.name, reason=ch["reason"],
                  details={"before": {f: v[0] for f, v in ch["changes"].items()}, "after": {f: v[1] for f, v in ch["changes"].items()}})


def on_trash_category(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    _refuse("EXPENSE_LOCKED", _("An expense category is never deleted (its expenses keep it): the owner disables it."))


def before_rename_category(doc, old, new, merge=False):
    _refuse("EXPENSE_LOCKED", _("An expense category is not renamed: the owner disables it and adds a new one."))


# ================================================================ the monthly report
@frappe.whitelist(methods=["GET", "POST"])
def monthly_report(month: str | None = None, branch: str | None = None):
    """Posted expenses per branch and category, this month against the previous month, for the branches the caller may see."""
    from paris_erp import blind

    user = frappe.session.user
    if not user or user == "Guest":
        _refuse("NOT_ALLOWED", _("The monthly branch expenses report: not open to you."))
    if blind.owner_only_figures(user):
        blind._closed(_("The monthly branch expenses of the whole chain"))
    has_permission("EXP-REPORT", branch=branch)
    try:
        y, m = L.parse_month(month) if month else L.month_of(getdate(clock.today()))
    except (TypeError, ValueError):
        _refuse("BAD_PAYLOAD", _("month is YYYY-MM."), frappe.ValidationError)
    branches = _visible_branches(user, "EXP-REPORT")
    if branch:
        if B.is_restricted(user) and not _owner_view(user) and branch not in B.user_branches(user):
            _refuse("NOT_YOUR_BRANCH", _("The expenses of another branch."))
        if branches is not None and branch not in branches:
            _require("EXP-REPORT", branch=branch)
        branches = [branch]
    elif branches is not None and not branches:
        _require("EXP-REPORT")
        _refuse("NOT_ALLOWED", _("The monthly branch expenses report: not open to you."))
    py, pm = L.previous_month(y, m)
    return L.report(_totals(y, m, branches), _totals(py, pm, branches))


def desk_report(month=None, branch=None):
    """D-119: the script report in the desk (PARIS Monthly Branch Expenses). Its own action EXP-DESK-REPORT (a grant of EXP-REPORT, the
    method, does not open it), on top of the same scope as the method (EXP-REPORT, branch isolation, D-036): the rows of the branches where
    the person holds both."""
    from paris_erp import blind

    user = frappe.session.user
    if not user or user == "Guest":
        _refuse("NOT_ALLOWED", _("{0}: not open to you.").format(_(WHAT["EXP-DESK-REPORT"])))
    if blind.owner_only_figures(user):
        blind._closed(_("The monthly branch expenses of the whole chain"))
    has_permission("EXP-DESK-REPORT", branch=branch)
    r = monthly_report(month=month, branch=branch)
    shown = _visible_branches(user, "EXP-DESK-REPORT")
    if shown is None:
        return r
    return {"rows": [x for x in r["rows"] if x.get("branch") in shown]}


def _totals(y, m, branches):
    start, end = L.month_bounds(y, m)
    if branches is None:
        return frappe.db.sql("""select `branch`, `category`, sum(`amount`) as `total`, count(*) as `count` from `tabPARIS Branch Expense`
                                where `status` = 'Posted' and `expense_date` between %(s)s and %(e)s group by `branch`, `category`""",
                             {"s": start, "e": end}, as_dict=True)
    return frappe.db.sql("""select `branch`, `category`, sum(`amount`) as `total`, count(*) as `count` from `tabPARIS Branch Expense`
                            where `status` = 'Posted' and `expense_date` between %(s)s and %(e)s and `branch` in %(b)s group by `branch`, `category`""",
                         {"s": start, "e": end, "b": tuple(branches)}, as_dict=True)


# ================================================================ the receipt file: permission, list, events
def _expenses_of_url(url):
    """The expenses whose receipt is this file (by its normalised name: case, encoding and dot segments do not hide it)."""
    base = L.file_basename(url)
    if not base or not L.is_file_path(L.norm_file_path(url)):
        return []
    rows = frappe.db.sql("""select `name` from `tabPARIS Branch Expense` where lower(substring_index(`receipt`, '/', -1)) = %(b)s
                            union select `attached_to_name` from `tabFile` where `attached_to_doctype` = %(dt)s
                            and lower(substring_index(`file_url`, '/', -1)) = %(b)s""", {"b": base, "dt": DT})
    return [r[0] for r in rows if r[0] and frappe.db.exists(DT, r[0])]


def _expenses_of_file(doc):
    names = set(_expenses_of_url(doc.get("file_url")))
    if doc.get("attached_to_doctype") == DT and doc.get("attached_to_name") and frappe.db.exists(DT, doc.get("attached_to_name")):
        names.add(doc.get("attached_to_name"))
    return sorted(names)


def file_permission(doc, ptype=None, user=None, **kwargs):
    """File has_permission hook: a receipt is open only to who may view its expense (its uploader included: a blocked uploader loses it; a
    File row pointing at its path opens nothing), and never deleted."""
    if doc is None or not hasattr(doc, "get"):
        return True
    user = user or frappe.session.user
    names = _expenses_of_file(doc)
    if not names:
        return True
    if any(not _can_view(user, n) for n in names):
        return False
    if ptype == "delete":
        return False         # never, the owner included: Frappe's File.on_trash removes the bytes before any refusal can run
    return ptype in READ_TYPES or _owner_view(user)


def q_file(user=None, doctype=None):
    """File list condition: the branch rule (branch.q_file) and the receipts only for who may view their expense."""
    user = user or frappe.session.user
    base = B.q_file(user, doctype)
    own = _scope_condition(user)
    if own == "1=0":
        mine = "ifnull(`tabFile`.`attached_to_doctype`, '') != 'PARIS Branch Expense'"
    elif own:
        mine = (f"(ifnull(`tabFile`.`attached_to_doctype`, '') != 'PARIS Branch Expense' or `tabFile`.`attached_to_name` in "
                f"(select `tabPARIS Branch Expense`.`name` from `tabPARIS Branch Expense` where {own}))")
    else:
        mine = ""
    # V12 claim 2: a File row that is not attached to the expense (unattached, attached elsewhere) but points at its receipt (same file name, any
    # case: as _expenses_of_url and file_permission match it) is listed only to who may view that expense
    if own:
        others = "" if own == "1=0" else f" and not ({own})"
        mine = " and ".join(x for x in (mine, (
            "lower(substring_index(ifnull(`tabFile`.`file_url`, ''), '/', -1)) not in (select lower(substring_index(`tabPARIS Branch Expense`.`receipt`, '/', -1)) "
            f"from `tabPARIS Branch Expense` where ifnull(`tabPARIS Branch Expense`.`receipt`, '') != ''{others})")) if x)
    return " and ".join(f"({x})" for x in (base, mine) if x)


def _refuse_file(what):
    _refuse("EXPENSE_RECEIPT_LOCKED", _("{0}: a receipt photo stays private, on its expense, and is never deleted.").format(what))


def guard_file(doc, method=None):
    """File before_insert / before_validate / on_trash. before_validate runs ahead of File.validate, which would already move the file on disk
    to the public folder when its privacy changes."""
    if _skip() or doc.flags.get("paris_expense"):
        return
    if method == "on_trash":
        if _expenses_of_file(doc):
            _refuse_file(_("Deleting it"))
        return
    if method == "before_insert":
        if doc.get("attached_to_doctype") == DT and doc.get("attached_to_name") and frappe.db.exists(DT, doc.get("attached_to_name")):
            _refuse_file(_("A second file on a recorded expense"))
        if doc.get("file_url") and _expenses_of_url(doc.get("file_url")):
            _refuse_file(_("Another file row pointing at a receipt"))
        return
    if doc.get("attached_to_doctype") == DT and not cint(doc.get("is_private")):
        _refuse_file(_("A public file on an expense"))
    before = None if doc.is_new() else doc.get_doc_before_save()
    if before is not None and _expenses_of_file(before):
        if not cint(doc.get("is_private")):
            _refuse_file(_("Making it public"))
        if doc.get("attached_to_doctype") != before.get("attached_to_doctype") or doc.get("attached_to_name") != before.get("attached_to_name"):
            _refuse_file(_("Moving it to another record"))
        if cstr(doc.get("file_url")) != cstr(before.get("file_url")):
            _refuse_file(_("Changing its path"))


def guard_share(doc, method=None):
    """DocShare: Frappe opens a shared document whatever its has_permission hook says, so an expense, a category and a receipt are never shared
    (to a person or to everyone); who may see them is the D-097 rule alone."""
    dt, name = doc.get("share_doctype"), doc.get("share_name")
    blocked = dt in (DT, CAT)
    if dt == "File" and name:
        row = frappe.db.get_value("File", name, ["attached_to_doctype", "attached_to_name", "file_url"], as_dict=True)
        blocked = bool(row) and bool(_expenses_of_file(row))
    if blocked:
        _refuse("EXPENSE_NO_SHARE", _("A branch expense and its receipt are not shared; the owner gives access with a permission rule."))


# ================================================================ Version rows
def q_version(user=None, doctype=None):
    """Version rows of the expenses and categories (none are written: track_changes 0; this covers any): the owner alone. Frappe applies this
    condition to Administrator too."""
    if _owner_view(user or frappe.session.user):
        return ""
    return "ifnull(`tabVersion`.`ref_doctype`, '') not in ({0})".format(", ".join(frappe.db.escape(x) for x in VERSION_HIDDEN))


def version_permission(doc, ptype=None, user=None, **kwargs):
    if doc is None or not hasattr(doc, "get"):
        return True
    return not (doc.get("ref_doctype") in VERSION_HIDDEN and not _owner_view(user or frappe.session.user))


# ================================================================ the route guard
def _files_param(v):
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


def _names_after(path, doctype):
    out = []
    for prefix in (f"/api/resource/{doctype}/", f"/api/v1/resource/{doctype}/", f"/api/v2/document/{doctype}/"):
        if path.startswith(prefix):
            out.append(unquote(path[len(prefix):].split("/")[0]))
    return out


def _file_names_of(path, fd):
    names = _names_after(path, "File")
    if fd.get("doctype") == "File" and isinstance(fd.get("name"), str):
        names.append(fd.get("name"))
    if fd.get("files"):
        names += _files_param(fd.get("files"))[0]
    return [n for n in names if n]


def _refuse_receipt_delete(path, fd, method):
    """A receipt is never deleted, by anyone (the owner and Administrator included): refused before the request reaches Frappe."""
    words = f"{path} {cstr(fd.get('cmd'))}".lower()
    if not (cstr(method).upper() == "DELETE" or any(w in words for w in ("delete", "remove_attach", "remove_file"))):
        return
    names = _file_names_of(path, fd) + [v for v in (fd.get("fid"),) if isinstance(v, str)]
    if fd.get("doctype") == "File" and fd.get("items"):
        names += _files_param(fd.get("items"))[0]
    for n in names:
        row = frappe.db.get_value("File", n, ["attached_to_doctype", "attached_to_name", "file_url"], as_dict=True)
        if row and _expenses_of_file(row):
            _refuse_file(_("Deleting it"))


def _refuse_version(path, fd, named):
    if "Version" not in named and not path.startswith(("/api/resource/Version", "/api/v1/resource/Version", "/api/v2/document/Version")):
        return
    texts = " ".join([path] + [v for v in fd.values() if isinstance(v, str)]).lower()
    if any(m in texts for m in ("paris branch expense", "paris expense category")):
        _refuse("NOT_ALLOWED", _("The branch expenses' history is not open to you."))
    names = _names_after(path, "Version") + [fd.get(k) for k in ("name", "docname") if isinstance(fd.get(k), str)]
    for n in names:
        if n and frappe.db.get_value("Version", n, "ref_doctype") in VERSION_HIDDEN:
            _refuse("NOT_ALLOWED", _("The branch expenses' history is not open to you."))


def refuse_request(user, path, fd, method=None):
    """D-036 on every route (Frappe skips has_permission hooks for Administrator), the receipts by their normalised path in the request path or
    any parameter, and their delete on every route."""
    from paris_erp import blind

    if not user or user == "Guest":
        return
    fd = fd or {}
    path = path or ""
    _refuse_receipt_delete(path, fd, method)
    if _owner_view(user):
        return
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    if fd.get("parent") == DT:
        named.add(DT)
    if DT in named and blind.owner_only_figures(user):
        _refuse("COMPANY_FIGURES", _("The branch expenses are for the designated owner account only."))
    # D-119: the desk screen (every route that names the doctype) and the desk report are actions of their own; a grant of the branch-expense
    # actions does not carry them (the methods paris_erp.expenses.* name no doctype and stay open to such a grant)
    if DT in named and not _holds(user, "EXP-DESK"):
        _refuse("NOT_ALLOWED", _("{0}: not open to you.").format(_(WHAT["EXP-DESK"])))
    if REPORT in {cstr(fd.get(k)) for k in ("report_name", "report")} and not _holds(user, "EXP-DESK-REPORT"):
        _refuse("NOT_ALLOWED", _("{0}: not open to you.").format(_(WHAT["EXP-DESK-REPORT"])))
    _refuse_version(path, fd, named)
    candidates = [path] + [v for v in fd.values() if isinstance(v, str)]
    if fd.get("files"):
        candidates += _files_param(fd.get("files"))[1]
    for c in candidates:
        if not L.is_file_path(L.norm_file_path(c)):
            continue
        if any(not _can_view(user, n) for n in _expenses_of_url(c)):
            _refuse("NOT_ALLOWED", _("This file is not open to you."))
    for n in _file_names_of(path, fd):
        row = frappe.db.get_value("File", n, ["attached_to_doctype", "attached_to_name", "file_url"], as_dict=True)
        if row and any(not _can_view(user, x) for x in _expenses_of_file(row)):
            _refuse("NOT_ALLOWED", _("This file is not open to you."))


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
    if path.startswith(("/api/", "/printview", "/app/", "/private/", "/files/")) or fd.get("cmd") or "files" in path:
        refuse_request(user, path, fd, method=getattr(request, "method", None))


def after_auth():
    """ARCH-1 (as blind.after_auth): an API key / token request is authenticated after before_request; the same guard then."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()
