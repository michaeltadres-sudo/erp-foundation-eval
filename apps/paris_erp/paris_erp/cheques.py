"""F10 POST-DATED CHEQUES (owner decision D-083). The rules are in cheque_logic.py; this is the Frappe side.

Design (Fable design check of 11 Dec, see docs/features/F10.md):
- A cheque a branch manager registers is "Pending Confirmation" and touches no ledger: a branch manager could otherwise credit any customer or cover
  missing cash with a fake cheque. An accountant confirms it (or registers it himself): a Payment Entry moves the amount from the customer into the
  owner's "cheques under collection" account (received), or from the "cheques issued" account to the supplier (issued); reference no / date are
  the cheque's. Clearing is a Journal Entry dated that day to the real bank account (its clearance date set). A bounce, return or cancel is a NEW
  reversing Journal Entry dated that day: nothing posted is ever cancelled, so a closed period is never touched and invoices already settled stay
  settled; the debt simply comes back. A received bounce flags the customer (bounced count and date, read-only).
- The Payment Entry and Journal Entries of a cheque cannot be cancelled, deleted or changed except through the cheque (guard_ledger), so the cheque
  and the ledger never disagree.
- Who may do what is the owner's per-person choice (D-097, permission_rules): ACTIONS below are the defaults. Branch isolation is never configurable:
  a branch manager sees and registers only his own branches' cheques; a cashier nothing.
- Daily job: cheques due in the next N days (owner setting) raise one desk alert each to the owner and the branch's managers, and ONE WhatsApp message
  to the owner QUEUED as PARIS WhatsApp Message (Pending; nothing is sent here)."""
import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, getdate, now_datetime

from paris_erp import branch as B
from paris_erp import cheque_logic as Q
from paris_erp import clock
from paris_erp import permission_rules as PR
from paris_erp import settings_read

DT = "PARIS Cheque"
ACCOUNTANTS = ("Accounts Manager", "Accounts User")
# D-097: the actions of this feature and their DEFAULT roles; the owner changes them per person (PARIS Permission Rule)
ACTIONS = {
    "CHQ-VIEW": ("Accounts Manager", "Accounts User", "System Manager", B.MANAGER_ROLE),
    "CHQ-REGISTER": ACCOUNTANTS,                       # any cheque, received or issued, any branch; confirmed at once
    "CHQ-REGISTER-BRANCH": (B.MANAGER_ROLE,),           # a received cheque of one's own branch, waiting for an accountant
    "CHQ-CONFIRM": ACCOUNTANTS,
    "CHQ-DEPOSIT": ACCOUNTANTS,
    "CHQ-CLEAR": ACCOUNTANTS,
    "CHQ-BOUNCE": ACCOUNTANTS,
    "CHQ-RETURN": ACCOUNTANTS,                         # returned to the drawer, or cancelled as registered by mistake
}
ACTION_OF = {"In Hand": "CHQ-CONFIRM", "Deposited": "CHQ-DEPOSIT", "Cleared": "CHQ-CLEAR", "Bounced": "CHQ-BOUNCE", "Returned": "CHQ-RETURN",
             "Cancelled": "CHQ-RETURN"}
KNOWN_STATUSES = Q.STATUSES
LOCKED = ("direction", "party_type", "party", "party_name", "company", "branch", "cheque_no", "bank_name", "amount", "cheque_date", "received_on")
CONTROLLED = ("status", "payment_entry", "clear_journal", "reverse_journal", "confirmed_by", "confirmed_on", "deposited_on", "cleared_on",
              "closed_on", "closed_reason", "bank_account", "alerted_on", "registered_by")
SETTING_ACCOUNTS = ("cheque_collection_account", "cheque_issued_account")
CUSTOMER_FLAGS = ("paris_bounced_cheques", "paris_last_bounced_on")


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _allowed(action, user=None, branch=None):
    return PR.decide(user or frappe.session.user, action, ACTIONS[action], branch) == "Grant"


def _require(action, what, branch=None, name=None):
    return PR.require(action, ACTIONS[action], what, branch=branch, reference=(DT, name) if name else None)


# ---------------------------------------------------------------- settings
def settings():
    days = settings_read.raw("cheque_alert_days_ahead")
    return frappe._dict({"days_ahead": Q.days_ahead(days if days not in (None, "") else None),
                         "collection": cstr(settings_read.raw("cheque_collection_account") or "") or None,
                         "issued": cstr(settings_read.raw("cheque_issued_account") or "") or None})


def validate_settings(doc, method=None):
    try:
        Q.days_ahead(doc.get("cheque_alert_days_ahead") if doc.get("cheque_alert_days_ahead") not in (None, "") else None)
    except (TypeError, ValueError):
        frappe.throw(_("[BAD_PAYLOAD] cheque_alert_days_ahead must be between 0 and {0} days.").format(Q.MAX_DAYS_AHEAD), frappe.ValidationError)
    for f in SETTING_ACCOUNTS:
        acc = doc.get(f)
        if acc:
            a = frappe.db.get_value("Account", acc, ["account_type", "is_group"], as_dict=True)
            if not a or a.is_group or a.account_type not in ("Bank", "Cash"):
                frappe.throw(_("[BAD_PAYLOAD] {0} must be a ledger account of type Bank (a 'cheques' account, not a real bank account).").format(f),
                             frappe.ValidationError)
    if doc.get("cheque_collection_account") and doc.get("cheque_collection_account") == doc.get("cheque_issued_account"):
        frappe.throw(_("[BAD_PAYLOAD] The received and issued cheque accounts must be different."), frappe.ValidationError)


def _account(setting, company):
    acc = settings()[setting]
    if not acc or frappe.db.get_value("Account", acc, "company") != company:
        frappe.throw(_("[CHEQUE_SETUP] The owner has not set the cheques account for {0} (PARIS Settings: {1}).").format(company, setting),
                     frappe.ValidationError)
    return acc


# ---------------------------------------------------------------- the document
def before_validate(doc, method=None):
    """Runs before Frappe checks the links: a new cheque gets its party type from its direction, and the fields only the cheque actions
    write are wiped (a client cannot send a fake Payment Entry or status; it would otherwise fail the link check, or worse, pass it)."""
    if _skip() or not doc.is_new():
        return
    doc.party_type = "Customer" if doc.direction == "Received" else "Supplier" if doc.direction == "Issued" else None
    for f in CONTROLLED:
        doc.set(f, None)


def validate(doc, method=None):
    if _skip():
        return
    if doc.is_new():
        return _validate_new(doc)
    before = doc.get_doc_before_save() or frappe.get_doc(DT, doc.name)
    # only the amount is compared as a number ("000123" and "123" are different cheque numbers)
    changed = [f for f in LOCKED + CONTROLLED if cstr(doc.get(f)) != cstr(before.get(f)) and not (f == "amount" and _same_num(doc.get(f), before.get(f)))]
    locked = [f for f in changed if f in LOCKED]
    if locked or (changed and not doc.flags.get("paris_cheque")):
        from paris_erp import audit_log

        audit_log.defer("cheque_change_refused", DT, doc.name, reason=", ".join(changed),
                        details={"fields": changed, "before": {f: cstr(before.get(f)) for f in changed}, "after": {f: cstr(doc.get(f)) for f in changed}})
        frappe.throw(_("[CHEQUE_LOCKED] A registered cheque is not edited ({0}); its status changes only through the cheque actions.").format(", ".join(changed)),
                     frappe.PermissionError, title=_("PARIS cheques"))


def _same_num(a, b):
    try:
        return a not in (None, "") and b not in (None, "") and round(float(a), 6) == round(float(b), 6)
    except (TypeError, ValueError):
        return False


def _validate_new(doc):
    user = frappe.session.user
    doc.party_type = "Customer" if doc.direction == "Received" else "Supplier" if doc.direction == "Issued" else None
    doc.cheque_no = Q.norm_no(doc.cheque_no)
    doc.received_on = doc.received_on or clock.today()
    bad = Q.check_cheque(doc.as_dict())
    if bad:
        frappe.throw(_("[BAD_PAYLOAD] Check these fields of the cheque: {0}.").format(", ".join(bad)), frappe.ValidationError)
    if not doc.party or not frappe.db.exists(doc.party_type, doc.party):
        frappe.throw(_("[BAD_PAYLOAD] Unknown {0}.").format(doc.party_type), frappe.ValidationError)
    if doc.branch and not frappe.db.exists("Warehouse", doc.branch):
        frappe.throw(_("[BAD_PAYLOAD] Unknown branch."), frappe.ValidationError)
    if not _allowed("CHQ-REGISTER", user, doc.branch):
        own_branch = doc.direction == "Received" and bool(doc.branch) and doc.branch in B.user_branches(user)
        if own_branch:
            _require("CHQ-REGISTER-BRANCH", _("Registering a cheque received in your branch"), branch=doc.branch)
        else:
            _require("CHQ-REGISTER", _("Registering a cheque (another branch, no branch, or a cheque we issue)"), branch=doc.branch)
    if B.is_restricted(user) and (not doc.branch or doc.branch not in B.user_branches(user)):
        frappe.throw(_("[NOT_YOUR_BRANCH] A cheque of another branch."), frappe.PermissionError)          # branch isolation: never configurable
    # two registrations of the same cheque at the same moment: the party row is locked, so the second one sees the first
    frappe.db.sql("select `name` from `tabCustomer` where `name` = %(p)s for update" if doc.party_type == "Customer"
                  else "select `name` from `tabSupplier` where `name` = %(p)s for update", {"p": doc.party})
    dup = frappe.db.get_value(DT, {"direction": doc.direction, "party": doc.party, "cheque_no": doc.cheque_no, "bank_name": doc.bank_name,
                                   "status": ["in", list(Q.OPEN) + ["Cleared"]]}, "name")
    if dup:
        frappe.throw(_("[DUPLICATE] This cheque is already registered ({0}).").format(dup), frappe.ValidationError)
    for f in CONTROLLED:
        doc.set(f, None)
    doc.status = "Pending Confirmation"
    doc.registered_by = user
    doc.party_name = frappe.db.get_value(doc.party_type, doc.party, "customer_name" if doc.party_type == "Customer" else "supplier_name")
    doc.company = doc.company or frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company")
    if doc.branch:          # Fable review: the company is the branch's own, never another company's accounts through a typed company
        wh_company = frappe.db.get_value("Warehouse", doc.branch, "company")
        if wh_company and doc.company != wh_company:
            frappe.throw(_("[NOT_YOUR_BRANCH] The branch belongs to another company."), frappe.PermissionError)
    if not frappe.db.exists("Company", doc.company or ""):
        frappe.throw(_("[BAD_PAYLOAD] Unknown company."), frappe.ValidationError)


def after_insert(doc, method=None):
    from paris_erp import audit_log

    audit_log.log("cheque_registered", DT, doc.name, branch=doc.branch,
                  details={"direction": doc.direction, "party": doc.party, "amount": flt(doc.amount), "cheque_date": str(doc.cheque_date)})


def on_trash(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    frappe.throw(_("[CHEQUE_LOCKED] A cheque is never deleted: cancel it (with a reason) instead."), frappe.PermissionError)


def before_rename(doc, old, new, merge=False):
    frappe.throw(_("[CHEQUE_LOCKED] A cheque is not renamed."), frappe.PermissionError)


# ---------------------------------------------------------------- scope
def _view_ok(user, branch=None):
    return _allowed("CHQ-VIEW", user, branch)


def q_cheque(user=None, doctype=None):
    from paris_erp import blind

    blind.guard_aggregate_query(DT)
    user = user or frappe.session.user
    if not _view_ok(user):
        return "1=0"
    if not B.is_restricted(user):
        return ""
    allowed = B._in_list(B.user_branches(user))
    return f"`tabPARIS Cheque`.`branch` in ({allowed})" if allowed else "1=0"


def cheque_permission(doc, ptype=None, user=None, **kwargs):
    user = user or frappe.session.user
    if not _view_ok(user, doc.get("branch")):
        return False
    if not B.is_restricted(user):
        return True
    in_scope = bool(doc.get("branch")) and doc.get("branch") in B.user_branches(user)
    if ptype in (None, "read", "select", "print"):
        return in_scope
    if ptype == "create":
        return (not doc.get("branch")) or in_scope        # the insert itself checks the branch again (_validate_new)
    return False


# ---------------------------------------------------------------- the ledger
def _party_account(doc):
    """ERPNext's get_party_account (the party's own account for the company, else its group's, else the company default), read without its
    check that the session user may read the Account: a person the owner granted a cheque action (D-097) holds no Account permission, and the
    PARIS rules already decided he may move this cheque."""
    acc = frappe.db.get_value("Party Account", {"parenttype": doc.party_type, "parent": doc.party, "company": doc.company}, "account")
    if not acc:
        group_dt = "Customer Group" if doc.party_type == "Customer" else "Supplier Group"
        group = frappe.db.get_value(doc.party_type, doc.party, "customer_group" if doc.party_type == "Customer" else "supplier_group")
        acc = frappe.db.get_value("Party Account", {"parenttype": group_dt, "parent": group, "company": doc.company}, "account") if group else None
    if not acc:
        acc = frappe.get_cached_value("Company", doc.company, "default_receivable_account" if doc.party_type == "Customer" else "default_payable_account")
    if not acc:
        frappe.throw(_("[CHEQUE_SETUP] No receivable or payable account for {0} {1}.").format(doc.party_type, doc.party), frappe.ValidationError)
    return acc


def _post_payment(doc, today):
    # the PARIS rules (D-097) decided who may confirm: ERPNext's own account read checks must not undo a Grant
    had = frappe.flags.ignore_account_permission
    frappe.flags.ignore_account_permission = True
    try:
        return _post_payment_now(doc, today)
    finally:
        frappe.flags.ignore_account_permission = had


def _post_payment_now(doc, today):
    pe = frappe.new_doc("Payment Entry")
    pe.payment_type = "Receive" if doc.direction == "Received" else "Pay"
    pe.company = doc.company
    pe.posting_date = today
    pe.party_type, pe.party = doc.party_type, doc.party
    party_acc = _party_account(doc)
    if doc.direction == "Received":
        pe.paid_from, pe.paid_to = party_acc, _account("collection", doc.company)
    else:
        pe.paid_from, pe.paid_to = _account("issued", doc.company), party_acc
    if frappe.db.exists("Mode of Payment", "Cheque"):
        pe.mode_of_payment = "Cheque"
    pe.paid_amount = pe.received_amount = flt(doc.amount)
    pe.source_exchange_rate = pe.target_exchange_rate = 1
    pe.reference_no, pe.reference_date = doc.cheque_no, doc.cheque_date
    pe.remarks = cstr(f"PARIS cheque {doc.name}: {doc.cheque_no} {doc.bank_name}")[:500]
    pe.setup_party_account_field()
    # Every account field ERPNext would fill through its whitelisted look-ups (get_party_account, get_account_details) is set here
    # from the Account itself: those look-ups check that the session user may read the Account / the Payment Entry doctype, and the
    # PARIS rules (F10, D-097) have already decided who may move this cheque.
    company_currency = frappe.get_cached_value("Company", doc.company, "default_currency")
    pe.party_account = party_acc
    for side in ("paid_from", "paid_to"):
        acc = frappe.get_cached_value("Account", pe.get(side), ["account_currency", "account_type"], as_dict=True) or {}
        pe.set(f"{side}_account_currency", acc.get("account_currency") or company_currency)
        pe.set(f"{side}_account_type", acc.get("account_type") or "")
    pe.party_account_currency = pe.get("paid_from_account_currency" if doc.direction == "Received" else "paid_to_account_currency")
    if {pe.paid_from_account_currency, pe.paid_to_account_currency} != {company_currency}:      # Fable review: rates are 1 here
        frappe.throw(_("[CHEQUE_SETUP] Cheques are posted in {0} only; an account of this cheque is in another currency.").format(company_currency),
                     frappe.ValidationError)
    pe.set_missing_values()
    pe.paid_amount = pe.received_amount = flt(doc.amount)
    pe.base_paid_amount = pe.base_received_amount = flt(doc.amount)
    pe.flags.ignore_permissions = True
    pe.flags.paris_cheque_ledger = True
    pe.insert()
    pe.submit()
    return pe.name


def _held_accounts(doc):
    """The cheques account and the party account the cheque's own Payment Entry used: a later change of the owner's settings or of the
    party's default account must not split one cheque across two accounts (Fable review 11 Dec)."""
    if doc.payment_entry:
        pe = frappe.db.get_value("Payment Entry", doc.payment_entry, ["paid_from", "paid_to"], as_dict=True)
        if pe:
            return (pe.paid_to, pe.paid_from) if doc.direction == "Received" else (pe.paid_from, pe.paid_to)
    return _account("collection" if doc.direction == "Received" else "issued", doc.company), _party_account(doc)


def _journal(doc, action, today, bank=None, remark=""):
    had = frappe.flags.ignore_account_permission          # as for the Payment Entry: the PARIS rules decided who may move the cheque
    frappe.flags.ignore_account_permission = True
    try:
        return _journal_now(doc, action, today, bank, remark)
    finally:
        frappe.flags.ignore_account_permission = had


def _journal_now(doc, action, today, bank=None, remark=""):
    held, party_acc = _held_accounts(doc)
    lines = Q.journal_lines(doc.direction, action, flt(doc.amount), collection=held, issued=held, bank=bank,
                            party_account=party_acc, party_type=doc.party_type, party=doc.party)
    accounts = []
    for ln in lines:
        row = {"account": ln["account"], "debit_in_account_currency": ln["debit"], "credit_in_account_currency": ln["credit"]}
        if ln.get("party_type"):
            row.update(party_type=ln["party_type"], party=ln["party"])
        accounts.append(row)
    je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Bank Entry", "company": doc.company, "posting_date": today,
                         "cheque_no": doc.cheque_no, "cheque_date": doc.cheque_date, "user_remark": f"PARIS cheque {doc.name}: {remark}"[:500],
                         "accounts": accounts})
    je.flags.ignore_permissions = True
    je.flags.paris_cheque_ledger = True
    je.insert()
    je.submit()
    return je.name


PE_MONEY = ("company", "payment_type", "party_type", "party", "paid_from", "paid_to", "paid_amount", "received_amount", "posting_date",
            "reference_no", "reference_date", "docstatus")
JE_MONEY = ("company", "posting_date", "cheque_no", "cheque_date", "docstatus")


def _money_of(doc):
    if doc.doctype == "Payment Entry":
        return tuple(cstr(doc.get(f)) if f not in ("paid_amount", "received_amount") else round(flt(doc.get(f)), 2) for f in PE_MONEY)
    rows = sorted((cstr(r.get("account")), round(flt(r.get("debit_in_account_currency")), 2), round(flt(r.get("credit_in_account_currency")), 2),
                   cstr(r.get("party_type")), cstr(r.get("party"))) for r in doc.get("accounts") or [])
    return tuple(cstr(doc.get(f)) for f in JE_MONEY) + tuple(rows)


def guard_ledger(doc, method=None):
    """The Payment Entry and Journal Entries of a cheque change only through the cheque (cancel, delete: refused). A change after submit is
    refused only when it touches the money (party, accounts, amounts, dates, cheque no): matching the entry to invoices (Payment Reconciliation)
    still works (Fable review 11 Dec)."""
    if _skip() or doc.flags.get("paris_cheque_ledger"):
        return
    linked = frappe.db.sql("select `name` from `tabPARIS Cheque` where %(n)s in (`payment_entry`, `clear_journal`, `reverse_journal`) limit 1",
                           {"n": doc.name}) if doc.name else None
    if linked and method == "before_update_after_submit":
        before = doc.get_doc_before_save() or frappe.get_doc(doc.doctype, doc.name)
        if _money_of(before) == _money_of(doc):
            return
    if linked:
        frappe.throw(_("[CHEQUE_LEDGER] This entry belongs to cheque {0}: change the cheque (bounce, return, cancel), not the entry.").format(linked[0][0]),
                     frappe.PermissionError, title=_("PARIS cheques"))


# ---------------------------------------------------------------- the cheque actions
@frappe.whitelist(methods=["POST"])
def register(direction: str, party: str, amount: float, cheque_no: str, bank_name: str, cheque_date: str, branch: str | None = None,
             received_on: str | None = None, company: str | None = None, notes: str | None = None):
    """Registers a cheque. An accountant's (CHQ-REGISTER) is confirmed at once (ledger); a branch manager's waits for an accountant."""
    frappe.has_permission(DT, "read", throw=True)
    party_type = "Customer" if direction == "Received" else "Supplier" if direction == "Issued" else None
    doc = frappe.get_doc({"doctype": DT, "direction": direction, "party_type": party_type, "party": party, "amount": flt(amount), "cheque_no": cheque_no, "bank_name": bank_name,
                          "cheque_date": cheque_date, "branch": branch or None, "received_on": received_on or None, "company": company, "notes": notes})
    doc.flags.ignore_permissions = True          # the PARIS rules of _validate_new decide (D-097), not the doctype's role table
    doc.insert()
    user = frappe.session.user
    # confirmed at once only when the person may also confirm; otherwise it waits (an Ask or Block on CHQ-CONFIRM never undoes the registration)
    if _allowed("CHQ-REGISTER", user, doc.branch) and _allowed("CHQ-CONFIRM", user, doc.branch):
        _move(doc.name, "In Hand", None, None)
    return frappe.db.get_value(DT, doc.name, ["name", "status", "payment_entry"], as_dict=True)


@frappe.whitelist(methods=["POST"])
def set_status(name: str, status: str, reason: str | None = None, bank_account: str | None = None):
    """Moves a cheque on (confirm = In Hand, Deposited, Cleared, Bounced, Returned, Cancelled) with its ledger entry, as one transaction."""
    frappe.has_permission(DT, "read", doc=name, throw=True)
    return _move(name, status, reason, bank_account)


def _move(name, status, reason, bank_account):
    from paris_erp import audit_log

    status = cstr(status).strip()
    if status not in KNOWN_STATUSES:     # checked first: no unknown text reaches the log or the owner's alerts
        frappe.throw(_("[BAD_PAYLOAD] Unknown cheque status."), frappe.ValidationError)
    if status not in ACTION_OF:          # a real status that no action leads to (back to Pending Confirmation)
        frappe.throw(_("[BAD_MOVE] A cheque cannot be moved to {0}.").format(status), frappe.ValidationError)
    frappe.db.sql("select `name` from `tabPARIS Cheque` where `name` = %(n)s for update", {"n": name})     # one move at a time
    doc = frappe.get_doc(DT, name, for_update=True)        # the locking read is the one used (any isolation level)
    old = doc.status
    if B.is_restricted(frappe.session.user) and (not doc.branch or doc.branch not in B.user_branches(frappe.session.user)):
        frappe.throw(_("[NOT_YOUR_BRANCH] A cheque of another branch."), frappe.PermissionError)
    if not Q.can_move(doc.direction, old, status):
        frappe.throw(_("[BAD_MOVE] A cheque cannot go from {0} to {1}.").format(old, status), frappe.ValidationError)
    _require(ACTION_OF[status], _("Changing cheque {0} to {1}").format(name, status), branch=doc.branch, name=name)
    reason = cstr(reason).strip()
    if Q.needs_reason(status) and len(reason) < 10:
        frappe.throw(_("[REASON_REQUIRED] Give the reason (at least 10 characters)."), frappe.ValidationError)
    if status == "In Hand" and frappe.session.user == doc.registered_by and not _allowed("CHQ-REGISTER", None, doc.branch):
        frappe.throw(_("[FOUR_EYES] The person who registered a cheque does not confirm it."), frappe.PermissionError)
    today = clock.today()
    action = Q.ledger_action(old, status)
    if action == "post_payment":
        doc.payment_entry = _post_payment(doc, today)
        doc.confirmed_by, doc.confirmed_on = frappe.session.user, now_datetime()
    elif action == "transfer_to_bank":
        bank = bank_account or doc.bank_account
        a = frappe.db.get_value("Account", bank, ["account_type", "company", "is_group"], as_dict=True) if bank else None
        if not a or a.is_group or a.account_type != "Bank" or a.company != doc.company or bank in (settings().collection, settings().issued):
            frappe.throw(_("[BAD_PAYLOAD] Choose the real bank account of {0}.").format(doc.company), frappe.ValidationError)
        doc.bank_account = bank
        doc.clear_journal = _journal(doc, action, today, bank=bank, remark="cleared")
        frappe.db.set_value("Journal Entry", doc.clear_journal, "clearance_date", today, update_modified=False)
        doc.cleared_on = today
    elif action == "reverse":
        doc.reverse_journal = _journal(doc, action, today, remark=f"{status}: {reason}")
    if status == "Deposited":
        doc.deposited_on = today
        if bank_account:
            a = frappe.db.get_value("Account", bank_account, ["account_type", "company", "is_group"], as_dict=True)
            if not a or a.is_group or a.account_type != "Bank" or a.company != doc.company or bank_account in (settings().collection, settings().issued):
                frappe.throw(_("[BAD_PAYLOAD] Choose the real bank account of {0}.").format(doc.company), frappe.ValidationError)
            doc.bank_account = bank_account
    if status in Q.TERMINAL and status != "Cleared":
        doc.closed_on, doc.closed_reason = today, reason[:500]
    doc.status = status
    doc.flags.paris_cheque = True
    doc.flags.ignore_permissions = True
    doc.save()
    audit_log.log("cheque_" + status.lower().replace(" ", "_"), DT, name, reason=reason or None, branch=doc.branch,
                  details={"from": old, "to": status, "amount": flt(doc.amount), "party": doc.party, "entry": doc.payment_entry if action == "post_payment"
                           else doc.clear_journal if action == "transfer_to_bank" else doc.reverse_journal if action == "reverse" else None})
    if Q.flags_customer(doc.direction, status):
        _flag_customer(doc, today, reason)
    return {"name": name, "status": status, "payment_entry": doc.payment_entry, "clear_journal": doc.clear_journal, "reverse_journal": doc.reverse_journal}


def _flag_customer(doc, today, reason):
    frappe.db.sql("update `tabCustomer` set `paris_bounced_cheques` = ifnull(`paris_bounced_cheques`, 0) + 1, `paris_last_bounced_on` = %(d)s "
                  "where `name` = %(p)s", {"d": today, "p": doc.party})          # one statement: two bounces at once both count
    n = cint(frappe.db.get_value("Customer", doc.party, "paris_bounced_cheques"))
    text = f"PARIS - شيك مرتجع: {doc.party_name or doc.party} - {flt(doc.amount):,.2f} - شيك {doc.cheque_no} {doc.bank_name} (المرة رقم {n})"
    owner_user = _owner_user()
    if owner_user:
        _notify(owner_user, f"Bounced cheque: {doc.party_name or doc.party} {flt(doc.amount):,.2f} (#{n})", doc.name)
    for u in _managers_of(doc.branch) if doc.branch else []:
        _notify(u, f"Bounced cheque in {doc.branch}: {doc.party_name or doc.party} {flt(doc.amount):,.2f}", doc.name)
    _safe_whatsapp(owner_user, text)          # a failed queue row never undoes the bounce


def _flag(f, v):
    if f == "paris_bounced_cheques":
        return cint(v)
    return getdate(v) if v else None


def validate_customer(doc, method=None):
    """The bounced-cheque record of a customer is written by the cheque actions only (never typed, never cleared by hand)."""
    if _skip():
        return
    if doc.is_new():
        doc.paris_bounced_cheques, doc.paris_last_bounced_on = 0, None
        return
    before = doc.get_doc_before_save()
    if before is None:
        return
    changed = [f for f in CUSTOMER_FLAGS if _flag(f, doc.get(f)) != _flag(f, before.get(f))]
    if changed:
        frappe.throw(_("[CHEQUE_LOCKED] The bounced-cheque record of a customer is kept by the cheques, not typed ({0}).").format(", ".join(changed)),
                     frappe.PermissionError)


# ---------------------------------------------------------------- the due list and the daily alerts
def _open_rows(branches=None):
    filters = {"status": ["in", list(Q.OPEN)]}
    if branches is not None:
        if not branches:
            return []
        filters["branch"] = ["in", list(branches)]
    return frappe.get_all(DT, filters=filters, fields=["name", "direction", "party", "party_name", "amount", "cheque_no", "bank_name", "cheque_date",
                                                       "status", "branch", "alerted_on"], limit_page_length=0)


@frappe.whitelist(methods=["GET", "POST"])
def due_list(days: int | None = None):
    """Cheques due in the next N days (the owner's setting when not given), late ones included, as the caller may see them."""
    frappe.has_permission(DT, "read", throw=True)
    _require("CHQ-VIEW", _("The cheques due list"))
    user = frappe.session.user
    branches = B.user_branches(user) if B.is_restricted(user) else None
    if branches is None:
        from paris_erp import blind

        if blind.owner_only_figures(user):
            blind._closed(_("The cheques due across the whole chain"))
    try:
        ahead = Q.days_ahead(days) if days not in (None, "") else settings().days_ahead
    except (TypeError, ValueError):
        frappe.throw(_("[BAD_PAYLOAD] days must be between 0 and {0}.").format(Q.MAX_DAYS_AHEAD), frappe.ValidationError)
    today = clock.today()
    rows = Q.due(_open_rows(branches), today, ahead)
    for r in rows:
        r["cheque_date"] = str(r["cheque_date"])
        r["alerted_on"] = str(r["alerted_on"]) if r.get("alerted_on") else None
    rec = round(sum(flt(r["amount"]) for r in rows if r["direction"] == "Received"), 2)
    iss = round(sum(flt(r["amount"]) for r in rows if r["direction"] == "Issued"), 2)
    return {"rows": rows, "received_total": rec, "issued_total": iss, "days_ahead": ahead, "as_of": str(today)}


def _managers_of(branch):
    profiles = B.profiles_of_branches([branch])
    if not profiles:
        return []
    users = set(frappe.get_all("POS Profile User", filters={"parenttype": "POS Profile", "parent": ["in", profiles]}, pluck="user"))
    return [u for u in sorted(users) if u and frappe.db.get_value("User", u, "enabled") and B.MANAGER_ROLE in set(frappe.get_roles(u))
            and branch in B.user_branches(u)]


def _notify(user, subject, name=None):
    try:
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": user, "type": "Alert", "document_type": DT if name else None, "document_name": name,
                            "subject": frappe.utils.escape_html(subject)[:140], "email_content": frappe.utils.escape_html(subject)})
        n.flags.ignore_permissions = True
        n.insert()
        return True
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp cheque alert", message=cstr(exc)[:300])
        return False


def _owner_user():
    from paris_erp import owner

    u = owner.owner_account()
    if u and frappe.db.exists("User", u):
        return u
    return None if u else "Administrator"


def _queue_owner_whatsapp(owner_user, text):
    phone = cstr(frappe.db.get_value("User", owner_user, "mobile_no") or frappe.db.get_value("User", owner_user, "phone") or "") if owner_user else ""
    m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone or "(no phone on file)",
                        "customer_name": owner_user or "(owner)", "message": text[:1000]})
    m.flags.ignore_permissions = True
    m.flags.ignore_mandatory = True
    m.flags.ignore_links = True
    m.insert()
    return m.name


def _safe_whatsapp(owner_user, text):
    try:
        frappe.db.savepoint("paris_cheque_whatsapp")
        return _queue_owner_whatsapp(owner_user, text)
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_cheque_whatsapp")
        frappe.log_error(title="paris_erp cheque whatsapp", message=cstr(exc)[:300])
        return None


def run_alerts(today=None):
    """Raises the alerts of the cheques due in the next N days that were not alerted yet (once per cheque). Idempotent."""
    today = getdate(today or clock.today())
    s = settings()
    rows = Q.to_alert(_open_rows(), today, s.days_ahead)
    result = {"cheques": len(rows), "owner_notified": False, "managers_notified": [], "whatsapp": None}
    if not rows:
        return result
    owner_user = _owner_user()
    if owner_user:
        result["owner_notified"] = _notify(owner_user, f"Cheques due: {len(rows)} in the next {s.days_ahead} days", rows[0]["name"])
    by_branch = {}
    for r in rows:
        if r.get("branch"):
            by_branch.setdefault(r["branch"], []).append(r)
    for br, items in sorted(by_branch.items()):
        for u in _managers_of(br):
            if _notify(u, f"Cheques due in {br}: {len(items)}", items[0]["name"]):
                result["managers_notified"].append(u)
    result["whatsapp"] = _safe_whatsapp(owner_user, Q.owner_message(rows, today, s.days_ahead))
    # marked only once the owner's alert or message exists: a failed alert is raised again tomorrow
    if result["owner_notified"] or result["whatsapp"]:
        for r in rows:
            frappe.db.set_value(DT, r["name"], "alerted_on", today, update_modified=False)
    return result


def scheduled():
    try:
        run_alerts()
        frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp cheque alerts", message=cstr(exc)[:1000])


# ---------------------------------------------------------------- PILOT-GATE (F10): uncleared cheques and the credit limit
def credit_exposure_check(doc):
    """Sales Invoice before_submit (wired through overdue.before_submit_invoice): a credit sale is refused when the customer's received cheques
    not yet Cleared (In Hand / Deposited), added back to what the ledger shows, take him above his credit limit for the company (a bypass ticked
    by a manager on the customer is respected, as ERPNext does). A sale made offline and synced later is posted (D-008) and logged."""
    if cint(doc.get("is_return")) or not doc.get("customer") or not frappe.db.table_exists(DT):
        return
    new_amount = flt(doc.get("outstanding_amount"))
    if new_amount <= 0.01:
        return
    row = frappe.db.get_value("Customer Credit Limit", {"parent": doc.customer, "parenttype": "Customer", "company": doc.company},
                              ["credit_limit", "bypass_credit_limit_check"], as_dict=True)
    if not row or flt(row.credit_limit) <= 0 or cint(row.bypass_credit_limit_check):
        return
    uncleared = flt(frappe.db.sql("""select coalesce(sum(amount), 0) from `tabPARIS Cheque` where direction='Received' and party_type='Customer'
                                     and party=%s and company=%s and status in %s""", (doc.customer, doc.company, Q.UNCLEARED))[0][0], 2)
    if uncleared <= 0.01:
        return
    from erpnext.selling.doctype.customer.customer import get_customer_outstanding

    outstanding = flt(get_customer_outstanding(doc.customer, doc.company))
    why = Q.credit_exposure_problem(row.credit_limit, outstanding, uncleared, new_amount)
    if not why:
        return
    from paris_erp.audit_log import log

    if doc.flags.get("paris_offline_sync"):
        log("credit_limit_uncleared_offline", "Sales Invoice", doc.name, reason=why[:140], details={"customer": doc.customer, "uncleared": uncleared})
        return
    frappe.throw(_("[CREDIT_LIMIT_UNCLEARED] Customer {0}: {1}. Wait until the cheques clear, take payment now, or a manager raises the limit.")
                 .format(doc.customer, why), frappe.ValidationError, title=_("Credit limit"))
