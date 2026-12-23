"""F25 CASH HANDOVER FROM BRANCHES TO THE MAIN TREASURY (owner decision D-085). The rules are in handover_logic.py; this is the Frappe side.

Design (docs/features/F25.md):
- Every cash movement out of a branch (main treasury, owner, bank deposit, courier) is a PARIS Cash Handover: amount, from (the branch's
  cash account, read from its POS Profiles, never typed; the sender), to (the named receiver and his account), time.
- NOTHING POSTS TO THE LEDGER UNTIL THE RECEIVER CONFIRMS. A handover is not a submittable document and makes no Journal Entry when it is sent
  (status Pending). The one Journal Entry (receiving account debit, branch cash credit) is made inside confirm(), which only the NAMED
  receiver may call, in the same transaction that sets the status, under a row lock: so the branch's cash balance decreases only on a
  confirmed handover, by the amount the receiver COUNTED (the cash that really arrived). A difference (counted != sent) is flagged on the
  handover, logged, and the owner alerted (desk + WhatsApp queued Pending); the sender is told. A rejection or a cancel posts nothing.
- Fixed guards (D-097: never configurable): only the named receiver confirms or rejects (not the sender, not an accountant, not the owner);
  the sender is never the receiver; a branch-restricted user sends from his own branches only; the "Owner" destination is the owner himself;
  D-036 (Administrator / a non-accountant System Manager once an owner is designated) reaches nothing of it and is never a receiver; a
  handover is written only by this module (no insert, edit, delete or rename by any route, Administrator included); a confirmed handover is
  never cancelled, edited or confirmed twice; its Journal Entry is never cancelled, deleted or changed on its own; no DocShare, no Version
  rows (track_changes 0; any older one is the owner's), no attachments.
- Who may do what else is the owner's per-person choice (D-097, permission_rules): ACTIONS below are the defaults.
- Every morning: the unconfirmed handovers older than the owner's hours (default 24) raise one desk alert and ONE WhatsApp message to the
  owner (queued Pending; nothing is sent here) and a desk alert to each receiver; repeated every morning until answered.
- X25 (D-121, fix for RF25 Q1): a confirmed DIFFERENCE is booked in the same transaction as the confirmation. A shortage: a second Journal
  Entry debits the owner's staff-shortage account with the SENDER as the Employee party (his employee record in the handover's company) and
  credits the branch cash, so the branch cash in the books is what is physically left and the sender owes the shortage; F16 reads it as an
  amount to deduct from his pay (payroll_deductions). An excess: branch cash debit, cash-over credit. A difference that cannot be booked (no
  employee record of the sender, an account the owner has not set) stays 'Not Booked' (the confirmation still stands), the owner is alerted
  and F17 month close lists it (unbooked_differences); someone the owner allows (HO-BOOK, never the sender) books it later. The owner alone,
  signed in as himself with his step-up code and a written reason, WAIVES a shortage: a third entry puts it on the cash-shortage expense (off
  the employee, or straight from the branch cash if it was never booked); never twice; logged. Every one of these entries is as final as the
  handover's own."""
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.utils import cstr, flt, getdate, now_datetime

from paris_erp import branch as B
from paris_erp import clock
from paris_erp import handover_logic as H
from paris_erp import permission_rules as PR
from paris_erp import settings_read
from paris_erp.owner import is_owner, same_user

DT = "PARIS Cash Handover"
DTS = (DT,)
ACCOUNTANTS = ("Accounts Manager", "Accounts User")
# D-097: the actions of this feature and their DEFAULT roles; the owner changes them per person (PARIS Permission Rule). The owner: always Grant.
ACTIONS = {
    "HO-VIEW": ("Accounts Manager", "Accounts User", "System Manager", B.MANAGER_ROLE),     # the handovers of the branches one may see
    "HO-SEND": ("Accounts Manager", "Accounts User", B.MANAGER_ROLE),                       # hand over a branch's cash (own branches only)
    "HO-RECEIVE": ACCOUNTANTS,                                                              # be named as receiver, and confirm or reject
    "HO-CANCEL": ("Accounts Manager",),                                                     # cancel someone else's pending handover
    "HO-BOOK": ("Accounts Manager",),                                                       # X25: book a difference that could not be booked
}
WHAT = {"HO-VIEW": "Seeing cash handovers", "HO-SEND": "Handing over a branch's cash", "HO-RECEIVE": "Receiving a cash handover",
        "HO-CANCEL": "Cancelling a pending cash handover", "HO-BOOK": "Booking a cash handover difference"}
READ_TYPES = (None, "read", "select", "print")
LOCKED = ("branch", "company", "from_account", "from_user", "sent_on", "to_kind", "to_user", "to_account", "amount", "note")
CONTROLLED = ("status", "amount_received", "difference", "confirmed_on", "bank_ref", "receiver_note", "journal_entry", "closed_by", "closed_on",
              "closed_reason", "alerted_on", "difference_status", "difference_entry", "difference_employee", "difference_note", "waived_by", "waived_on",
              "waive_reason", "waive_entry")
NUMBERS = ("amount", "amount_received", "difference")
SETTING_ACCOUNTS = ("handover_treasury_account", "handover_owner_account", "handover_transit_account")
DIFF_SETTING_ACCOUNTS = ("handover_shortage_account", "handover_cash_over_account", "handover_shortage_expense_account")      # X25 (D-121)
DIFF_FIELDS = ["name", "branch", "company", "amount", "amount_received", "difference", "difference_status", "difference_employee", "difference_entry",
               "difference_note", "from_user", "to_user", "confirmed_on", "waived_by", "waived_on", "waive_reason", "status"]
FIELDS = ["name", "branch", "amount", "to_kind", "to_user", "from_user", "sent_on", "status", "alerted_on"]


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _bad(msg, code="BAD_PAYLOAD"):
    frappe.throw(_("[{0}] {1}").format(code, msg), frappe.ValidationError, title=_("PARIS cash handover"))


def _deny(msg, code):
    frappe.throw(_("[{0}] {1}").format(code, msg), frappe.PermissionError, title=_("PARIS cash handover"))


def _allowed(action, user=None, branch=None):
    return PR.decide(user or frappe.session.user, action, ACTIONS[action], branch) == "Grant"


def has_permission(action, branch=None, name=None):
    """The D-097 gate of the actions here (Grant / Ask / Block per person; the owner always Grant): refuses unless Grant."""
    return PR.require(action, ACTIONS[action], _(WHAT[action]), branch=branch, reference=(DT, name) if name else None)


def _owner_view(user):
    return bool(user) and user != "Guest" and bool(is_owner(user))


def _blind(user):
    from paris_erp import blind

    return bool(blind.owner_only_figures(user))


def _not_blind(user, what):
    """D-036: once an owner is designated, Administrator and a System Manager who is no accountant reach nothing of the handovers."""
    if _blind(user):
        from paris_erp import blind

        blind._closed(what)


# ---------------------------------------------------------------- settings
def settings():
    def acc(f):
        return cstr(settings_read.raw(f) or "") or None

    try:
        hours = H.late_hours(settings_read.raw("handover_late_hours") or None)
    except ValueError:
        hours = H.DEFAULT_LATE_HOURS
    return frappe._dict({"treasury": acc("handover_treasury_account"), "owner": acc("handover_owner_account"),
                         "transit": acc("handover_transit_account"), "late_hours": hours, "shortage": acc("handover_shortage_account"),
                         "cash_over": acc("handover_cash_over_account"), "shortage_expense": acc("handover_shortage_expense_account")})


def validate_settings(doc, method=None):
    """PARIS Settings validate: the owner's handover settings are sane (who may change them: limits._handover_changes)."""
    try:
        H.late_hours(doc.get("handover_late_hours") if doc.get("handover_late_hours") not in (None, "", 0) else None)
    except ValueError:
        _bad(_("handover_late_hours must be between 1 and {0} hours.").format(H.MAX_LATE_HOURS))
    branch_cash = _all_branch_cash() if any(doc.get(f) for f in SETTING_ACCOUNTS) else set()
    for f in SETTING_ACCOUNTS:
        acc = doc.get(f)
        if not acc:
            continue
        a = frappe.db.get_value("Account", acc, ["account_type", "is_group"], as_dict=True)
        if not a or a.is_group or a.account_type not in ("Cash", "Bank"):
            _bad(_("{0} must be a ledger account of type Cash or Bank.").format(f))
        if acc in branch_cash:
            _bad(_("{0} is the cash account of a branch: a handover would go from the branch to itself.").format(f))
    _validate_difference_accounts(doc)


def _validate_difference_accounts(doc):
    """X25 (D-121): the staff-shortage account takes the sender as an Employee party (a Receivable / Payable ledger of the Employee party
    type's account type, Asset or Liability); the cash-over account is an Income ledger; the cash-shortage expense an Expense ledger."""
    party_type = frappe.db.get_value("Party Type", H.PARTY, "account_type") if frappe.db.exists("Party Type", H.PARTY) else None
    for f in DIFF_SETTING_ACCOUNTS:
        acc = doc.get(f)
        if not acc:
            continue
        a = frappe.db.get_value("Account", acc, ["account_type", "is_group", "root_type"], as_dict=True)
        if not a or a.is_group:
            _bad(_("{0} must be a ledger account.").format(f))
        if f == "handover_shortage_account":
            ok = a.account_type in ("Receivable", "Payable") and a.root_type in ("Asset", "Liability") and (not party_type or a.account_type == party_type)
            if not ok:
                _bad(_("{0} must be a {1} ledger (the Employee party's account type), Asset or Liability.").format(f, party_type or "Receivable / Payable"))
        elif f == "handover_cash_over_account" and (a.root_type != "Income" or a.account_type in ("Cash", "Bank", "Receivable", "Payable")):
            _bad(_("{0} must be an Income ledger.").format(f))
        elif f == "handover_shortage_expense_account" and (a.root_type != "Expense" or a.account_type in ("Cash", "Bank", "Receivable", "Payable")):
            _bad(_("{0} must be an Expense ledger.").format(f))


def _all_branch_cash():
    out = set()
    for p in frappe.get_all("POS Profile", filters={"disabled": 0}, fields=["name", "company"]):
        out |= set(_cash_accounts_of_profiles([p.name], p.company))
    return out


# ---------------------------------------------------------------- the document: written by this module only
def before_insert(doc, method=None):
    if _skip():
        return
    if not doc.flags.get("paris_handover"):
        _locked(doc, ["insert"])


def validate(doc, method=None):
    if _skip():
        return
    if doc.is_new():
        if not doc.flags.get("paris_handover"):
            _locked(doc, ["insert"])
        return
    before = doc.get_doc_before_save() or frappe.get_doc(DT, doc.name)
    changed = [f for f in LOCKED + CONTROLLED if not _same(f, doc.get(f), before.get(f))]
    if [f for f in changed if f in LOCKED] or (changed and not doc.flags.get("paris_handover")):
        _locked(doc, changed, before)


def _same(f, a, b):
    if f in NUMBERS:
        return round(flt(a), 2) == round(flt(b), 2)
    return cstr(a) == cstr(b)


def _locked(doc, changed, before=None):
    from paris_erp import audit_log

    audit_log.defer("handover_change_refused", DT, doc.name, reason=", ".join(changed)[:140],
                    details={"fields": changed, "before": {f: cstr(before.get(f)) for f in changed} if before else None,
                             "after": {f: cstr(doc.get(f)) for f in changed if f != "insert"}})
    frappe.local.message_log = []
    _deny(_("A cash handover is written only by its own actions (send, confirm, reject, cancel); it is never edited ({0}).").format(", ".join(changed)),
          "HANDOVER_LOCKED")


def on_trash(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    _deny(_("A cash handover is never deleted: cancel a pending one (with a reason)."), "HANDOVER_LOCKED")


def before_rename(doc, old, new, merge=False):
    _deny(_("A cash handover is not renamed."), "HANDOVER_LOCKED")


# ---------------------------------------------------------------- scope (list / document)
def _view_rule_branches(user):
    return {b for b in frappe.get_all(PR.DT, filters={"user": user, "action": "HO-VIEW", "branch": ["is", "set"]}, pluck="branch") if b}


def q_handover(user=None, doctype=None):
    """The handovers a person lists: his own (as sender or receiver), and those of the branches the D-097 HO-VIEW decision opens (a
    branch-restricted user: his own branches only)."""
    from paris_erp import blind

    blind.guard_aggregate_query(DT)
    user = user or frappe.session.user
    if _owner_view(user):
        return ""
    if not user or user == "Guest" or _blind(user):
        return "1=0"
    me = frappe.db.escape(user)
    t = "`tabPARIS Cash Handover`"
    parties = f"({t}.`from_user` = {me} or {t}.`to_user` = {me})"
    col = f"{t}.`branch`"
    if B.is_restricted(user):
        allowed = B._in_list([b for b in B.user_branches(user) if _allowed("HO-VIEW", user, b)])
        return f"({col} in ({allowed}) or {parties})" if allowed else parties
    ruled = _view_rule_branches(user)
    if _allowed("HO-VIEW", user):
        hidden = B._in_list(sorted(b for b in ruled if not _allowed("HO-VIEW", user, b)))
        return f"(ifnull({col}, '') not in ({hidden}) or {parties})" if hidden else ""
    allowed = B._in_list(sorted(b for b in ruled if _allowed("HO-VIEW", user, b)))
    return f"({col} in ({allowed}) or {parties})" if allowed else parties


def _can_view(user, doc):
    if _owner_view(user):
        return True
    if not user or user == "Guest" or _blind(user):
        return False
    if same_user(user, doc.get("from_user")) or same_user(user, doc.get("to_user")):
        return True
    br = doc.get("branch")
    return _allowed("HO-VIEW", user, br) and (not B.is_restricted(user) or (bool(br) and br in B.user_branches(user)))


def handover_permission(doc, ptype=None, user=None, **kwargs):
    """Frappe 16 has_permission hook (True = no objection, False = refuse; Administrator skips it: the route guard covers him). Read only:
    every write goes through this module's actions."""
    user = user or frappe.session.user
    if ptype not in READ_TYPES:
        return False
    if doc is None or not hasattr(doc, "get"):
        return _owner_view(user) or not (not user or user == "Guest" or _blind(user))
    return _can_view(user, doc)


# ---------------------------------------------------------------- accounts
def _cash_accounts_of_profiles(profiles, company):
    from paris_erp.erp_compat import mode_account as get_bank_cash_account   # UPG-1664: the plain lookup (erp_compat)

    out = []
    for p in profiles:
        for row in frappe.get_all("POS Payment Method", filters={"parent": p, "parenttype": "POS Profile"}, pluck="mode_of_payment"):
            if frappe.db.get_value("Mode of Payment", row, "type") != "Cash":
                continue
            acc = (get_bank_cash_account(row, company) or {}).get("account")
            if acc and acc not in out:
                out.append(acc)
    return out


def _branch_cash(branch, company, wanted=None):
    """The branch's cash account: the account of the cash mode of payment of its POS Profiles (never typed freely: a typed one must be one
    of them)."""
    accounts = _cash_accounts_of_profiles(B.profiles_of_branches([branch]), company)
    if wanted:
        if wanted not in accounts:
            _bad(_("{0} is not a cash account of branch {1}.").format(wanted, branch))
        return wanted
    if not accounts:
        _bad(_("Branch {0} has no cash mode of payment on its POS Profiles.").format(branch), "HANDOVER_SETUP")
    if len(accounts) > 1:
        _bad(_("Branch {0} has several cash accounts: choose the one the cash comes from ({1}).").format(branch, ", ".join(accounts)))
    return accounts[0]


def _receiving_account(kind, company, to_account, branch_cash):
    s = settings()
    if H.setting_of(kind) is None:          # a bank deposit: a real bank account of the company, chosen when sending
        a = frappe.db.get_value("Account", to_account, ["account_type", "company", "is_group"], as_dict=True) if to_account else None
        if not a or a.is_group or a.account_type != "Bank" or a.company != company or to_account in (s.treasury, s.owner, s.transit):
            _bad(_("Choose the bank account of {0} the cash is deposited into.").format(company))
        acc = to_account
    else:
        acc = {"Main Treasury": s.treasury, "Owner": s.owner, "Courier": s.transit}[kind]
        if not acc or frappe.db.get_value("Account", acc, "company") != company:
            _bad(_("The owner has not set the account for '{0}' in {1} (PARIS Settings).").format(kind, company), "HANDOVER_SETUP")
        if to_account and to_account != acc:
            _bad(_("The receiving account of '{0}' is the owner's setting, not chosen when sending.").format(kind))
    if acc == branch_cash:
        _bad(_("The receiving account is the branch's own cash account."))
    currency = frappe.get_cached_value("Company", company, "default_currency")
    for x in (acc, branch_cash):
        if (frappe.get_cached_value("Account", x, "account_currency") or currency) != currency:
            _bad(_("Cash handovers are in {0} only; {1} is in another currency.").format(currency, x), "HANDOVER_SETUP")
    return acc


def _check_receiver(user, to_user, kind, branch):
    to_user = cstr(to_user).strip()
    if not to_user or not frappe.db.get_value("User", to_user, "enabled"):
        _deny(_("Choose an active user as the receiver."), "BAD_RECEIVER")
    if same_user(user, to_user):
        _deny(_("The sender is never the receiver: name the person who will count the money."), "FOUR_EYES")
    if _blind(to_user):
        _deny(_("This account cannot receive cash handovers (D-036)."), "BAD_RECEIVER")
    if kind == "Owner" and not is_owner(to_user):
        _deny(_("A handover to the owner is received by the owner himself."), "BAD_RECEIVER")
    if not _allowed("HO-RECEIVE", to_user, branch):
        _deny(_("{0} may not receive cash handovers (the owner can give it).").format(to_user), "BAD_RECEIVER")
    return frappe.db.get_value("User", to_user, "name")


# ---------------------------------------------------------------- the actions
@frappe.whitelist(methods=["POST"])
def send(branch: str, amount, to_kind: str, to_user: str, to_account: str | None = None, from_account: str | None = None, note: str | None = None):
    """Hands over a branch's cash to a named receiver. Pending: nothing is posted until he confirms."""
    user = frappe.session.user
    _not_blind(user, "Cash handovers")
    frappe.has_permission(DT, "read", throw=True)
    branch = cstr(branch).strip()
    if not branch or not frappe.db.exists("Warehouse", branch) or not B.profiles_of_branches([branch]):
        _bad(_("Unknown branch."))
    has_permission("HO-SEND", branch=branch)
    if B.is_restricted(user) and branch not in B.user_branches(user):        # branch isolation: never configurable
        _deny(_("The cash of another branch."), "NOT_YOUR_BRANCH")
    try:
        value = H.amount(amount)
        H.setting_of(to_kind)
    except ValueError:
        _bad(_("Check the amount (more than 0, at most two decimals) and the destination ({0}).").format(" / ".join(H.KINDS)))
    company = frappe.db.get_value("Warehouse", branch, "company")
    to_user = _check_receiver(user, to_user, to_kind, branch)
    cash = _branch_cash(branch, company, cstr(from_account).strip() or None)
    acc = _receiving_account(to_kind, company, cstr(to_account).strip() or None, cash)
    over = _branch_cash_left(cash, value, branch, user)
    doc = frappe.get_doc({"doctype": DT, "branch": branch, "company": company, "from_account": cash, "from_user": user, "sent_on": now_datetime(),
                          "to_kind": to_kind, "to_user": to_user, "to_account": acc, "amount": value, "note": cstr(note).strip()[:500] or None,
                          "status": "Pending"})
    doc.flags.paris_handover = True
    doc.flags.ignore_permissions = True          # the PARIS rules above decided (D-097), not the doctype's role table
    doc.insert()
    from paris_erp import audit_log

    audit_log.log("handover_sent", DT, doc.name, branch=branch, target_user=to_user,
                  details={"amount": value, "to_kind": to_kind, "to_user": to_user, "from_account": cash, "to_account": acc})
    _notify(to_user, f"تسليم نقدية ينتظر تأكيدك: {doc.name} من {branch} - {value:,.2f}", doc.name)
    if not over:
        return {"name": doc.name, "status": doc.status}
    # D-113 (Michael, 13 Dec 2026): kept, and the owner is alerted; the sender is told it is over, never the balance (D-035)
    audit_log.log("handover_over_cash", DT, doc.name, reason="more than the branch cash in the books (D-113: alert)", branch=branch,
                  details={"user": user, "amount": value, "from_account": cash})
    _alert_over_cash(doc)
    return {"name": doc.name, "status": doc.status, "over_branch_cash": True}


def _branch_cash_left(cash, value, branch, user):
    """V25 (claim 3) and D-113: True when the handovers of a cash account still pending, with this one, exceed the cash its books show.
    Since D-113 such a send is kept and the owner is alerted (no refusal). One send per cash account at a time (the account row is locked
    until the send commits) and every figure is read with a locking read, so of two sends at the same moment the second sees the first:
    the alert is exact."""
    frappe.db.sql("select `name` from `tabAccount` where `name` = %(a)s for update", {"a": cash})
    pending = frappe.db.sql("select coalesce(sum(`amount`), 0) from `tabPARIS Cash Handover` where `from_account` = %(a)s and `status` = 'Pending' "
                            "for update", {"a": cash})[0][0]
    book = frappe.db.sql("select coalesce(sum(`debit`), 0) - coalesce(sum(`credit`), 0) from `tabGL Entry` where `account` = %(a)s and `is_cancelled` = 0 "
                         "and `posting_date` <= %(d)s lock in share mode", {"a": cash, "d": clock.today()})[0][0]
    return bool(H.over_cash(book, pending, value))


def _alert_over_cash(doc):
    """D-113: desk alert to the owner and a WhatsApp message queued for him (Pending, never sent)."""
    owner_user = _owner_user()
    text = (f"تسليم نقدية أكتر من نقدية الفرع في الدفاتر: {doc.name} من {doc.branch} بمبلغ {flt(doc.amount):,.2f}، "
            f"المرسل {doc.from_user} والمستلم {doc.to_user}.")
    _notify(owner_user, f"Over branch cash {doc.name}: {doc.branch} {flt(doc.amount):,.2f}", doc.name)
    _safe_whatsapp(owner_user, text)

def _lock(name):
    frappe.db.sql("select `name` from `tabPARIS Cash Handover` where `name` = %(n)s for update", {"n": name})     # one action at a time
    if not frappe.db.exists(DT, name):
        _bad(_("Unknown handover."))
    return frappe.get_doc(DT, name, for_update=True)


def _receiver_only(doc, what):
    """Only the NAMED receiver confirms or rejects: not the sender, not an accountant, not the owner (fixed, D-097)."""
    user = frappe.session.user
    if not same_user(user, doc.to_user):
        from paris_erp import audit_log

        audit_log.defer("handover_refused", DT, doc.name, reason=what, branch=doc.branch, details={"user": user, "receiver": doc.to_user, "attempt": what})
        _deny(_("Only the named receiver ({0}) confirms or rejects this handover.").format(doc.to_user), "NOT_RECEIVER")


@frappe.whitelist(methods=["POST"])
def confirm(name: str, amount_received, bank_ref: str | None = None, note: str | None = None):
    """The named receiver confirms the amount he COUNTED. This is the only place a handover reaches the ledger."""
    _not_blind(frappe.session.user, "Cash handovers")
    frappe.has_permission(DT, "read", doc=name, throw=True)
    doc = _lock(name)
    _receiver_only(doc, "confirm")
    if not H.can_move(doc.status, "Confirmed"):
        _bad(_("This handover is already {0}.").format(doc.status), "BAD_MOVE")
    has_permission("HO-RECEIVE", branch=doc.branch, name=doc.name)
    try:
        counted = H.amount(amount_received)
    except ValueError:
        _bad(_("Enter the amount you counted (more than 0; if nothing arrived, reject the handover)."))
    bank_ref = cstr(bank_ref).strip()
    if H.needs_bank_ref(doc.to_kind) and len(bank_ref) < 3:
        _bad(_("Enter the bank deposit slip number."))
    status, diff = H.outcome(doc.amount, counted)
    doc.bank_ref = bank_ref[:140] or None
    doc.journal_entry = _post(doc, counted)
    doc.status, doc.amount_received, doc.difference = status, counted, diff
    doc.confirmed_on, doc.receiver_note = now_datetime(), cstr(note).strip()[:500] or None
    if diff:
        _book(doc, diff)                     # X25 (D-121): the difference is booked in the same transaction, or left Not Booked (listed by F17)
    _save(doc)
    from paris_erp import audit_log

    audit_log.log("handover_confirmed", DT, doc.name, branch=doc.branch,
                  details={"amount": flt(doc.amount), "counted": counted, "difference": diff, "journal_entry": doc.journal_entry})
    if diff:
        audit_log.log("handover_difference", DT, doc.name, reason=cstr(note)[:140] or None, branch=doc.branch,
                      details={"sent": flt(doc.amount), "counted": counted, "difference": diff, "sender": doc.from_user, "receiver": doc.to_user})
        _log_booking(doc)
        _alert_owner(doc, counted)
        extra = " واتسجل عليك عجز يتخصم من المرتب" if doc.difference_status == "Booked to Employee" else ""
        _notify(doc.from_user, f"فرق في تسليم {doc.name}: أرسلت {flt(doc.amount):,.2f} والمستلم {counted:,.2f}{extra}", doc.name)
    return {"name": doc.name, "status": status, "journal_entry": doc.journal_entry, "difference": diff,
            "difference_status": doc.get("difference_status") or None}


@frappe.whitelist(methods=["POST"])
def reject(name: str, reason: str):
    """The named receiver says the money did not arrive (or not as sent and he will not count it): nothing is posted, the owner is alerted."""
    _not_blind(frappe.session.user, "Cash handovers")
    frappe.has_permission(DT, "read", doc=name, throw=True)
    doc = _lock(name)
    _receiver_only(doc, "reject")
    if not H.can_move(doc.status, "Rejected"):
        _bad(_("This handover is already {0}.").format(doc.status), "BAD_MOVE")
    reason = _reason(reason)
    _close(doc, "Rejected", reason)
    _alert_owner(doc, None)
    _notify(doc.from_user, f"رفض استلام التسليم {doc.name}: {reason[:80]}", doc.name)
    return {"name": doc.name, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def cancel(name: str, reason: str):
    """Withdraws a PENDING handover (nothing was posted): its sender, or someone the owner allows (HO-CANCEL) within his branches."""
    user = frappe.session.user
    _not_blind(user, "Cash handovers")
    frappe.has_permission(DT, "read", doc=name, throw=True)
    doc = _lock(name)
    if not H.can_move(doc.status, "Cancelled"):
        _bad(_("A {0} handover is not cancelled (a confirmed one is final).").format(doc.status), "BAD_MOVE")
    if not same_user(user, doc.from_user):
        has_permission("HO-CANCEL", branch=doc.branch, name=doc.name)
        if B.is_restricted(user) and doc.branch not in B.user_branches(user):
            _deny(_("A handover of another branch."), "NOT_YOUR_BRANCH")
    reason = _reason(reason)
    _close(doc, "Cancelled", reason)
    _notify(doc.to_user, f"ألغي التسليم {doc.name}: {reason[:80]}", doc.name)
    return {"name": doc.name, "status": doc.status}


def _reason(reason):
    reason = cstr(reason).strip()
    if len(reason) < 10:
        _bad(_("Give the reason (at least 10 characters)."), "REASON_REQUIRED")
    return reason[:500]


def _close(doc, status, reason):
    doc.status, doc.closed_by, doc.closed_on, doc.closed_reason = status, frappe.session.user, now_datetime(), reason
    _save(doc)
    from paris_erp import audit_log

    audit_log.log("handover_" + status.lower(), DT, doc.name, reason=reason, branch=doc.branch,
                  details={"amount": flt(doc.amount), "sender": doc.from_user, "receiver": doc.to_user})


def _save(doc):
    doc.flags.paris_handover = True
    doc.flags.ignore_permissions = True
    doc.save()


# ---------------------------------------------------------------- the ledger
def _cost_center(doc):
    cc = None
    for p in B.profiles_of_branches([doc.branch]):
        cc = frappe.db.get_value("POS Profile", p, "cost_center")
        if cc:
            break
    return cc or frappe.get_cached_value("Company", doc.company, "cost_center")


def _journal(doc, lines, remark, bank_ref=None):
    """One submitted Journal Entry of a handover (its lines from handover_logic; party lines carry the Employee party)."""
    had = frappe.flags.ignore_account_permission          # the PARIS rules decided who acts (D-097); ERPNext's Account read checks must not undo it
    frappe.flags.ignore_account_permission = True
    try:
        rows = []
        for ln in lines:
            row = {"account": ln["account"], "debit_in_account_currency": ln["debit"], "credit_in_account_currency": ln["credit"], "cost_center": ln["cost_center"]}
            if ln.get("party"):
                row.update({"party_type": ln["party_type"], "party": ln["party"]})
            rows.append(row)
        je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": doc.company, "posting_date": clock.today(),
                             "cheque_no": bank_ref or None, "cheque_date": clock.today() if bank_ref else None, "user_remark": cstr(remark)[:500],
                             "accounts": rows})
        je.flags.ignore_permissions = True
        je.flags.paris_handover_ledger = True
        je.insert()
        je.submit()
        return je.name
    finally:
        frappe.flags.ignore_account_permission = had


def _post(doc, counted):
    lines = H.journal_lines(doc.from_account, doc.to_account, counted, cost_center=_cost_center(doc))
    return _journal(doc, lines, f"PARIS cash handover {doc.name}: {doc.branch} to {doc.to_kind} ({doc.to_user})", cstr(doc.get("bank_ref")) or None)


# ---------------------------------------------------------------- X25 (D-121): booking and waiving a difference
def _company_account(acc, company):
    return acc if acc and frappe.db.get_value("Account", acc, "company") == company else None


def _sender_employee(user, company):
    """The sender's own employee record in the handover's company (Active): linked by its User field, or by its company email = his email.
    The email is the way for staff on a sales screen: ERPNext gives the Employee role to a user linked by the User field, and D-032 (the
    allow-list of roles on a POS Profile) refuses that role there (proven in X25's run 49717929954). None, or more than one record: not
    booked (never charged to a guessed person)."""
    email = frappe.db.get_value("User", user, "email") or user
    found = set()
    for field, value in (("user_id", user), ("company_email", email)):
        found |= set(frappe.get_all("Employee", filters={field: value, "status": "Active", "company": company}, pluck="name", limit=3))
    return found.pop() if len(found) == 1 else None


def _book(doc, diff):
    """Books a difference (D-121) on the in-memory handover: shortage -> staff-shortage account with the sender as Employee party, branch cash
    credit; excess -> branch cash debit, cash over credit. What cannot be booked stays Not Booked with the reason (never undoes the confirmation:
    the cash that arrived is posted either way)."""
    kind = H.difference_kind(diff)
    if not kind:
        return None
    s = settings()
    short, over = _company_account(s.shortage, doc.company), _company_account(s.cash_over, doc.company)
    emp = _sender_employee(doc.from_user, doc.company) if kind == "shortage" else None
    why = H.why_not_booked(diff, short, emp, over)
    if why:
        detail = {"no_employee": f"no single active employee record of {doc.from_user} in {doc.company} (its User or company email)",
                  "no_shortage_account": f"the owner has not set the staff shortage account for {doc.company}",
                  "no_cash_over_account": f"the owner has not set the cash over account for {doc.company}"}.get(why, why)
        doc.difference_status, doc.difference_note = H.UNBOOKED, f"{why}: {detail}"[:500]
        return None
    lines = H.booking_lines(diff, doc.from_account, shortage_account=short, employee=emp, cash_over_account=over, cost_center=_cost_center(doc))
    what = "shortage charged to the sender" if kind == "shortage" else "cash over"
    log_len = len(frappe.local.message_log or [])
    try:
        frappe.db.savepoint("paris_handover_book")
        je = _journal(doc, lines, f"PARIS cash handover {doc.name}: {what} {abs(flt(diff)):,.2f} ({doc.branch}, sent by {doc.from_user})")
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_handover_book")
        frappe.local.message_log = (frappe.local.message_log or [])[:log_len]
        frappe.log_error(title="paris_erp handover difference booking", message=cstr(exc)[:500])
        doc.difference_status, doc.difference_note = H.UNBOOKED, f"booking_failed: {cstr(exc)[:400]}"
        return None
    doc.difference_status = "Booked to Employee" if kind == "shortage" else "Booked to Cash Over"
    doc.difference_employee, doc.difference_entry, doc.difference_note = emp, je, None
    return je


def _log_booking(doc):
    from paris_erp import audit_log

    if doc.difference_status == H.UNBOOKED:
        audit_log.log("handover_difference_not_booked", DT, doc.name, reason=cstr(doc.difference_note)[:140], branch=doc.branch,
                      details={"difference": flt(doc.difference), "sender": doc.from_user, "why": doc.difference_note})
        _notify(_owner_user(), f"Handover difference not booked {doc.name}: {cstr(doc.difference_note)[:80]}", doc.name)
    elif doc.difference_status in ("Booked to Employee", "Booked to Cash Over"):
        audit_log.log("handover_difference_booked", DT, doc.name, branch=doc.branch,
                      details={"difference": flt(doc.difference), "as": doc.difference_status, "employee": doc.difference_employee,
                               "journal_entry": doc.difference_entry, "sender": doc.from_user})


@frappe.whitelist(methods=["POST"])
def book_difference(name: str):
    """Books a difference left Not Booked (once the sender's employee record or the owner's account exists). HO-BOOK (default: Accounts
    Manager), within his branches; never the sender himself."""
    user = frappe.session.user
    _not_blind(user, "Cash handovers")
    frappe.has_permission(DT, "read", doc=name, throw=True)
    doc = _lock(name)
    code = H.book_refusal(doc.status, doc.difference_status, doc.difference)
    if code:
        _bad(_("This handover has no difference waiting to be booked ({0}).").format(doc.difference_status or doc.status), code)
    if same_user(user, doc.from_user):
        _deny(_("The sender does not book his own difference."), "FOUR_EYES")
    has_permission("HO-BOOK", branch=doc.branch, name=doc.name)
    if B.is_restricted(user) and doc.branch not in B.user_branches(user):
        _deny(_("A handover of another branch."), "NOT_YOUR_BRANCH")
    _book(doc, flt(doc.difference))
    if doc.difference_status == H.UNBOOKED:
        _bad(_("The difference still cannot be booked: {0}").format(doc.difference_note), "NOT_BOOKED")
    _save(doc)
    _log_booking(doc)
    if doc.difference_status == "Booked to Employee":
        _notify(doc.from_user, f"اتسجل عليك عجز تسليم {doc.name}: {flt(doc.difference):,.2f} يتخصم من المرتب", doc.name)
    return {"name": doc.name, "difference_status": doc.difference_status, "difference_entry": doc.difference_entry}


def _owner_gate(name, what):
    """The waiver is the owner's own act: signed in as himself (no API key / token / other session) with a fresh step-up code once an owner
    is designated in enforce mode. Fixed: no permission rule hands it over (D-121: owner-only)."""
    from paris_erp import access_control as AC
    from paris_erp import audit_log
    from paris_erp.owner import owner_account

    user = frappe.session.user
    if not is_owner(user):
        audit_log.defer("handover_refused", DT, name, reason=what, details={"user": user, "attempt": what, "fixed": "owner step-up"})
        frappe.local.message_log = []
        _deny(_("{0}: the owner does this himself, with his step-up code (a permission rule cannot hand it over).").format(what), "OWNER_STEPUP")
    if owner_account() and AC.mode() == "enforce":
        if not AC._owner_himself():
            _deny(_("{0}: the owner signed in as himself only (no API key, token or other session).").format(what), "OWNER_ONLY")
        if AC._stepup_needed():
            AC._refuse_direct("AC-STEPUP", what, why="step-up required")


def _employee_holds(account, employee):
    return flt(frappe.db.sql("select coalesce(sum(`debit`), 0) - coalesce(sum(`credit`), 0) from `tabGL Entry` where `account` = %(a)s and "
                             "`party_type` = %(t)s and `party` = %(p)s and `is_cancelled` = 0", {"a": account, "t": H.PARTY, "p": employee})[0][0])


def _shortage_account_of(doc):
    return frappe.db.get_value("Journal Entry Account", {"parent": doc.difference_entry, "party_type": H.PARTY, "party": doc.difference_employee}, "account")


@frappe.whitelist(methods=["POST"])
def waive_difference(name: str, reason: str):
    """The owner waives a shortage (D-121): booked to the cash-shortage expense instead of the employee. Owner only, step-up, a written
    reason, logged; never twice; not once the employee's account no longer holds it (deducted from his pay)."""
    user = frappe.session.user
    _not_blind(user, "Cash handovers")
    frappe.has_permission(DT, "read", doc=name, throw=True)
    _owner_gate(name, "Waiving a cash handover shortage")
    reason = _reason(reason)
    doc = _lock(name)
    code = H.waive_refusal(doc.status, doc.difference_status, doc.difference)
    if code:
        _bad(_("This handover has no shortage to waive ({0}).").format(doc.difference_status or doc.status), code)
    expense = _company_account(settings().shortage_expense, doc.company)
    if not expense:
        _bad(_("The owner has not set the cash shortage expense account for {0} (PARIS Settings).").format(doc.company), "HANDOVER_SETUP")
    short = None
    if doc.difference_status == "Booked to Employee":
        short = _shortage_account_of(doc)
        if not short or not H.still_owed(doc.difference, _employee_holds(short, doc.difference_employee)):
            _bad(_("The employee's account no longer holds this shortage (deducted already?): nothing is waived."), "ALREADY_DEDUCTED")
    try:
        lines = H.waive_lines(doc.difference_status, doc.difference, doc.from_account, shortage_account=short, employee=doc.difference_employee,
                              expense_account=expense, cost_center=_cost_center(doc))
    except ValueError:
        _bad(_("This shortage cannot be waived with the accounts set."), "HANDOVER_SETUP")
    doc.waive_entry = _journal(doc, lines, f"PARIS cash handover {doc.name}: shortage {flt(doc.difference):,.2f} waived by the owner ({doc.branch})")
    doc.difference_status, doc.waived_by, doc.waived_on, doc.waive_reason = "Waived", user, now_datetime(), reason
    _save(doc)
    from paris_erp import audit_log

    audit_log.log("handover_difference_waived", DT, doc.name, reason=reason[:140], branch=doc.branch,
                  details={"difference": flt(doc.difference), "employee": doc.difference_employee, "journal_entry": doc.waive_entry,
                           "expense_account": expense, "sender": doc.from_user})
    _notify(doc.from_user, f"إعفاء من عجز التسليم {doc.name}: {flt(doc.difference):,.2f} مش هيتخصم من المرتب", doc.name)
    return {"name": doc.name, "difference_status": doc.difference_status, "waive_entry": doc.waive_entry}


JE_MONEY = ("company", "posting_date", "docstatus")


def _money_of(doc):
    rows = sorted((cstr(r.get("account")), round(flt(r.get("debit_in_account_currency")), 2), round(flt(r.get("credit_in_account_currency")), 2))
                  for r in doc.get("accounts") or [])
    return tuple(cstr(doc.get(f)) for f in JE_MONEY) + tuple(rows)


def guard_ledger(doc, method=None, *args, **kwargs):
    """Journal Entry before_cancel / on_trash / before_update_after_submit: the entry of a handover is never cancelled, deleted or changed in its
    money on its own, whoever asks (Administrator and the owner included): a confirmed handover is final."""
    if _skip() or doc.flags.get("paris_handover_ledger") or not doc.get("name") or not frappe.db.table_exists(DT):
        return
    hit = frappe.db.sql("select `name` from `tabPARIS Cash Handover` where `journal_entry` = %(n)s or `difference_entry` = %(n)s or `waive_entry` = %(n)s "
                        "limit 1", {"n": doc.name})       # X25: the difference and waiver entries are as final as the handover's own
    if not hit:
        return
    if method == "before_update_after_submit":
        before = doc.get_doc_before_save() or frappe.get_doc(doc.doctype, doc.name)
        if _money_of(before) == _money_of(doc):
            return
    frappe.local.message_log = []
    _deny(_("Journal Entry {0} belongs to cash handover {1}: it is never cancelled, changed or deleted.").format(doc.name, hit[0][0]), "HANDOVER_LEDGER")


# ---------------------------------------------------------------- the lists
def _rows(filters):
    return frappe.get_all(DT, filters=filters, fields=FIELDS, order_by="sent_on asc", limit_page_length=500)


@frappe.whitelist(methods=["GET", "POST"])
def my_list():
    """What waits for my confirmation, and what I sent in the last 30 days."""
    user = frappe.session.user
    _not_blind(user, "Cash handovers")
    frappe.has_permission(DT, "read", throw=True)
    now = now_datetime()
    waits = H.pending(_rows({"to_user": user, "status": "Pending"}), now, settings().late_hours)
    sent = frappe.get_all(DT, filters={"from_user": user, "sent_on": [">=", frappe.utils.add_days(now, -30)]},
                          fields=FIELDS + ["amount_received", "difference"], order_by="sent_on desc", limit_page_length=50)
    for r in sent:
        r["sent_on"] = str(r["sent_on"])
        r["alerted_on"] = str(r["alerted_on"]) if r.get("alerted_on") else None
    for r in waits:
        r["alerted_on"] = str(r["alerted_on"]) if r.get("alerted_on") else None
    return {"to_confirm": waits, "sent": sent, "as_of": str(now)}


@frappe.whitelist(methods=["GET", "POST"])
def pending_list(branch: str | None = None):
    """The daily list: every unconfirmed handover the caller may see, oldest first, with its age in hours and late flag."""
    user = frappe.session.user
    _not_blind(user, "The unconfirmed cash handovers")
    frappe.has_permission(DT, "read", throw=True)
    branch = cstr(branch).strip() or None
    if branch and B.is_restricted(user) and not _owner_view(user) and branch not in B.user_branches(user):       # V25 claim 4: refused, not an empty list
        _deny(_("The handovers of another branch."), "NOT_YOUR_BRANCH")
    has_permission("HO-VIEW", branch=branch)
    filters = {"status": "Pending"}
    if B.is_restricted(user):
        mine = [b for b in B.user_branches(user) if _allowed("HO-VIEW", user, b)]
        if branch:
            mine = [b for b in mine if b == branch]
        if not mine:
            return {"rows": [], "as_of": str(now_datetime()), "late_hours": settings().late_hours}
        filters["branch"] = ["in", mine]
    elif branch:
        filters["branch"] = branch
    now = now_datetime()
    s = settings()
    rows = [r for r in H.pending(_rows(filters), now, s.late_hours) if _owner_view(user) or _allowed("HO-VIEW", user, r["branch"])]
    for r in rows:
        r["alerted_on"] = str(r["alerted_on"]) if r.get("alerted_on") else None
    return {"rows": rows, "as_of": str(now), "late_hours": s.late_hours}


def _scope_branches(user, branch=None):
    """X25 lists: None = every branch (the owner, a chain-wide reader); else the branches the caller may see (HO-VIEW, his own branches when
    branch-restricted). Asking for another branch is refused (as pending_list, V25 claim 4)."""
    branch = cstr(branch).strip() or None
    if branch and B.is_restricted(user) and not _owner_view(user) and branch not in B.user_branches(user):
        _deny(_("The handovers of another branch."), "NOT_YOUR_BRANCH")
    has_permission("HO-VIEW", branch=branch)
    if not _owner_view(user) and B.is_restricted(user):
        return [b for b in B.user_branches(user) if _allowed("HO-VIEW", user, b) and (not branch or b == branch)]
    return [branch] if branch else None


def _diff_rows(user, filters, branches, limit=2000):
    if branches is not None:
        if not branches:
            return []
        filters["branch"] = ["in", branches]
    rows = frappe.get_all(DT, filters=filters, fields=DIFF_FIELDS, order_by="confirmed_on desc", limit_page_length=limit)
    return [r for r in rows if _owner_view(user) or _allowed("HO-VIEW", user, r.branch)]


def _plain(rows):
    for r in rows:
        for f in ("confirmed_on", "waived_on"):
            r[f] = str(r[f]) if r.get(f) else None
        for f in ("amount", "amount_received", "difference"):
            r[f] = round(flt(r.get(f)), 2)
        r["kind"] = H.difference_kind(r.get("difference"))
    return rows


@frappe.whitelist(methods=["GET", "POST"])
def payroll_deductions(employee: str | None = None, branch: str | None = None):
    """X25 (D-121), the F16 link: per employee, the cash handover shortages booked to him that his account still holds = what to deduct from
    his pay (F16's payroll sheet adds this line). Scope as the handovers (HO-VIEW; a branch manager his branches only)."""
    user = frappe.session.user
    _not_blind(user, "The cash shortages to deduct")
    frappe.has_permission(DT, "read", throw=True)
    branches = _scope_branches(user, branch)
    filters = {"status": "Confirmed with Difference", "difference_status": "Booked to Employee"}
    if cstr(employee).strip():
        filters["difference_employee"] = cstr(employee).strip()
    rows = _diff_rows(user, filters, branches)
    balances = {}
    for emp in {r.difference_employee for r in rows if r.difference_employee}:
        accounts = {a for a in frappe.get_all("Journal Entry Account", filters={"parent": ["in", [r.difference_entry for r in rows if r.difference_employee == emp]],
                                                                               "party_type": H.PARTY, "party": emp}, pluck="account") if a}
        balances[emp] = sum(_employee_holds(a, emp) for a in accounts)
    out = H.deductions([dict(r) for r in rows], balances)
    for r in out:
        r["employee_name"] = frappe.db.get_value("Employee", r["employee"], "employee_name") or r["employee"]
        r["user"] = frappe.db.get_value("Employee", r["employee"], "user_id")
    return {"rows": out, "total": round(sum(r["to_deduct"] for r in out), 2), "as_of": str(now_datetime())}


@frappe.whitelist(methods=["GET", "POST"])
def unbooked_differences(company: str | None = None, start: str | None = None, end: str | None = None, branch: str | None = None):
    """X25 (D-121), the F17 link: the confirmed differences not booked yet (month close lists them; confirmed between start and end, both
    included, when given). Scope as the handovers."""
    user = frappe.session.user
    _not_blind(user, "The cash handover differences")
    frappe.has_permission(DT, "read", throw=True)
    branches = _scope_branches(user, branch)
    filters = {"status": "Confirmed with Difference", "difference_status": H.UNBOOKED}
    if cstr(company).strip():
        filters["company"] = cstr(company).strip()
    try:
        s, e = (getdate(start) if start else None), (getdate(end) if end else None)
    except Exception:  # noqa: BLE001
        _bad(_("start and end are dates (YYYY-MM-DD)."))
    if s and e:
        filters["confirmed_on"] = ["between", [f"{s} 00:00:00", f"{e} 23:59:59.999999"]]
    elif s:
        filters["confirmed_on"] = [">=", f"{s} 00:00:00"]
    elif e:
        filters["confirmed_on"] = ["<=", f"{e} 23:59:59.999999"]
    rows = _plain(H.unbooked([dict(r) for r in _diff_rows(user, filters, branches)]))
    return {"rows": rows, "count": len(rows), "total": round(sum(abs(r["difference"]) for r in rows), 2)}


@frappe.whitelist(methods=["GET", "POST"])
def difference_list(days: int | None = None):
    """X25: the confirmed differences of the last days (default 90) the caller may see, with what he may do: the owner waives a shortage,
    someone with HO-BOOK (not the sender) books one left Not Booked."""
    user = frappe.session.user
    _not_blind(user, "The cash handover differences")
    frappe.has_permission(DT, "read", throw=True)
    branches = _scope_branches(user)
    n = min(max(int(flt(days) or 90), 1), 400)
    rows = _plain(_diff_rows(user, {"status": "Confirmed with Difference", "confirmed_on": [">=", frappe.utils.add_days(now_datetime(), -n)]}, branches, 500))
    owner = bool(is_owner(user))
    for r in rows:
        r["can_waive"] = owner and H.waive_refusal("Confirmed with Difference", r.get("difference_status"), r["difference"]) is None
        r["can_book"] = (H.book_refusal("Confirmed with Difference", r.get("difference_status"), r["difference"]) is None and not same_user(user, r.get("from_user"))
                         and _allowed("HO-BOOK", user, r.get("branch")))
    return {"rows": rows, "is_owner": owner}


@frappe.whitelist(methods=["GET", "POST"])
def options():
    """What the phone page needs to send: the branches the caller may send from, the people who may receive, the bank accounts."""
    user = frappe.session.user
    _not_blind(user, "Cash handovers")
    frappe.has_permission(DT, "read", throw=True)
    if B.is_restricted(user):
        branches = [b for b in B.user_branches(user) if _allowed("HO-SEND", user, b)]
    else:
        branches = sorted({b for b in frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="warehouse") if b and _allowed("HO-SEND", user, b)})
    people = set(frappe.get_all("Has Role", filters={"parenttype": "User", "role": ["in", list(ACTIONS["HO-RECEIVE"])]}, pluck="parent"))
    people |= set(frappe.get_all(PR.DT, filters={"action": "HO-RECEIVE", "decision": "Grant"}, pluck="user"))
    from paris_erp import owner

    if owner.owner_account():
        people.add(owner.owner_account())
    receivers = []
    for u in sorted(p for p in people if p and p != "Guest"):
        if same_user(u, user) or not frappe.db.get_value("User", u, "enabled") or _blind(u) or not _allowed("HO-RECEIVE", u):
            continue
        receivers.append({"user": u, "full_name": frappe.db.get_value("User", u, "full_name") or u, "owner": bool(is_owner(u))})
    companies = {frappe.db.get_value("Warehouse", b, "company") for b in branches}
    banks = frappe.get_all("Account", filters={"account_type": "Bank", "is_group": 0, "company": ["in", list(companies) or [""]]}, pluck="name")
    s = settings()
    banks = [b for b in banks if b not in (s.treasury, s.owner, s.transit)]
    return {"branches": branches, "receivers": receivers, "kinds": list(H.KINDS), "bank_accounts": banks}


# ---------------------------------------------------------------- alerts
def _owner_user():
    from paris_erp import owner

    u = owner.owner_account()
    if u and frappe.db.exists("User", u):
        return u
    return None if u else "Administrator"


def _notify(user, subject, name=None):
    if not user:
        return False
    try:
        frappe.db.savepoint("paris_handover_notify")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": user, "type": "Alert", "document_type": DT if name else None, "document_name": name,
                            "subject": frappe.utils.escape_html(subject)[:140], "email_content": frappe.utils.escape_html(subject)})
        n.flags.ignore_permissions = True
        n.insert()
        return True
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_handover_notify")
        frappe.log_error(title="paris_erp handover alert", message=cstr(exc)[:300])
        return False


def _safe_whatsapp(owner_user, text):
    try:
        frappe.db.savepoint("paris_handover_whatsapp")
        phone = cstr(frappe.db.get_value("User", owner_user, "mobile_no") or frappe.db.get_value("User", owner_user, "phone") or "") if owner_user else ""
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone or "(no phone on file)",
                            "customer_name": owner_user or "(owner)", "message": text[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
        return m.name
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_handover_whatsapp")
        frappe.log_error(title="paris_erp handover whatsapp", message=cstr(exc)[:300])
        return None


def _alert_owner(doc, counted):
    owner_user = _owner_user()
    text = H.difference_message(doc.name, doc.branch, flt(doc.amount), counted, doc.from_user, doc.to_user)
    kind = "Rejected handover" if counted is None else "Handover difference"
    _notify(owner_user, f"{kind} {doc.name}: {doc.branch} {flt(doc.amount):,.2f}" + ("" if counted is None else f" / {counted:,.2f}"), doc.name)
    _safe_whatsapp(owner_user, text)          # a failed queue row never undoes the confirmation


def run_alerts(now=None):
    """The morning alert of the late unconfirmed handovers (once a day each, until answered). Idempotent within a day."""
    now = now or now_datetime()
    s = settings()
    rows = H.to_alert(_rows({"status": "Pending"}), now, s.late_hours)
    result = {"handovers": len(rows), "owner_notified": False, "receivers_notified": [], "whatsapp": None}
    if not rows:
        return result
    owner_user = _owner_user()
    result["owner_notified"] = _notify(owner_user, f"Unconfirmed cash handovers: {len(rows)} older than {s.late_hours} hours", rows[0]["name"])
    for r in rows:
        if _notify(r["to_user"], f"تسليم نقدية ينتظر تأكيدك منذ {r['age_hours']:g} ساعة: {r['name']} - {r['amount']:,.2f}", r["name"]):
            result["receivers_notified"].append(r["to_user"])
    result["whatsapp"] = _safe_whatsapp(owner_user, H.owner_message(rows, now))
    if result["owner_notified"] or result["whatsapp"]:          # marked only once the owner's alert exists: a failed one is raised again
        day = getdate(now)
        for r in rows:
            frappe.db.set_value(DT, r["name"], "alerted_on", day, update_modified=False)
    return result


def scheduled():
    try:
        run_alerts()
        frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp handover alerts", message=cstr(exc)[:1000])


# ---------------------------------------------------------------- DocShare, attachments, Version rows
def guard_share(doc, method=None, *args, **kwargs):
    """DocShare validate: Frappe opens a shared document whatever its has_permission hook says, so a handover (and a Version row of one) is
    never shared; who sees it is the D-097 rule and the parties alone."""
    dt, name = doc.get("share_doctype"), cstr(doc.get("share_name"))
    blocked = dt in DTS or (dt == "Version" and bool(name) and frappe.db.get_value("Version", name, "ref_doctype") in DTS)
    if blocked:
        frappe.local.message_log = []
        _deny(_("A cash handover is not shared; the owner gives access with a permission rule."), "HANDOVER_NO_SHARE")


def guard_file(doc, method=None, *args, **kwargs):
    """File before_insert: nothing is attached to a handover (no file can then leak through, or be deleted from, one)."""
    if _skip():
        return
    if doc.get("attached_to_doctype") in DTS:
        frappe.local.message_log = []
        _deny(_("Nothing is attached to a cash handover (the bank slip number is typed on the confirmation)."), "HANDOVER_NO_FILE")


def q_version(user=None, doctype=None):
    if _owner_view(user or frappe.session.user):
        return ""
    return "ifnull(`tabVersion`.`ref_doctype`, '') not in ({0})".format(", ".join(frappe.db.escape(x) for x in DTS))


def version_permission(doc, ptype=None, user=None, **kwargs):
    if doc is None or not hasattr(doc, "get"):
        return True
    return not (doc.get("ref_doctype") in DTS and not _owner_view(user or frappe.session.user))


# ---------------------------------------------------------------- the route guard (Administrator skips has_permission hooks: D-036)
def _names_in_path(path, doctype):
    out = []
    p = unquote(cstr(path))
    for prefix in (f"/api/resource/{doctype}/", f"/api/v1/resource/{doctype}/", f"/api/v2/document/{doctype}/"):
        if p.startswith(prefix):
            out.append(p[len(prefix):].split("/")[0].split("?")[0])
    return [n for n in out if n]


def _refuse_version(path, fd, named):
    if "Version" not in named and not _names_in_path(path, "Version"):
        return
    texts = [unquote(cstr(path))] + [v for v in fd.values() if isinstance(v, str)]
    if any(m in " ".join(texts).lower() for m in ("paris cash handover", "paris%20cash%20handover")):
        _deny(_("The cash handovers' history is not open to you."), "PERMISSION")
    for n in _names_in_path(path, "Version") + [v for k, v in fd.items() if k in ("name", "docname") and isinstance(v, str)]:
        if frappe.db.get_value("Version", n, "ref_doctype") in DTS:
            _deny(_("The cash handovers' history is not open to you."), "PERMISSION")


def refuse_request(user, path, fd, method=None):
    """Every route: D-036 (Administrator / a System Manager who is no accountant, once an owner is designated) reaches nothing of the
    handovers (documents, lists, prints, this module's methods); a Version row of a handover is the owner's alone."""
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
    cmd = cstr(fd.get("cmd") or (path.split("/api/method/", 1)[1] if "/api/method/" in path else ""))
    hit = bool(named & set(DTS)) or cmd.startswith("paris_erp.cash_handover.") or DT.lower() in unquote(path).lower()
    if hit and _blind(user):
        frappe.local.message_log = []
        _deny(_("The cash handovers are not open to you (D-036)."), "COMPANY_FIGURES")
    _refuse_version(path, fd, named)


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
    """ARCH-1 (as blind.after_auth): an API key / token request is authenticated after before_request; the same guard then."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()
