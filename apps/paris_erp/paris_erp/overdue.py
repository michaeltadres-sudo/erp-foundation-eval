"""F7 OVERDUE RECEIVABLES ALERTS (owner decision D-082). The rules are in overdue_logic.py; this is the Frappe side.

- Sales Invoice before_submit: the due date is fixed (paris_due_date, read-only, never changed after submit); the owner's optional block of new
  credit sales above an overdue threshold (PARIS Settings, default OFF). A sale made offline and synced later is posted (D-008) and the bypass is
  logged.
- Customer validate: a change of the customer's credit days or alert interval is a manager's act with a fresh reason, logged (as credit limits,
  credit_guard.py: every cashier holds Sales User / Sales Manager, which may write Customer).
- Daily job: the overdue list from ERPNext's own outstanding amounts (payments and partial payments counted; an open credit note is taken off the
  invoice it returns, _open_credit_notes), alerts on the
  owner's schedule (weekly, monthly or every N days; per-customer override): PARIS Overdue Alert rows (read-only, scoped by branch), desk
  notifications to the owner (all) and to each branch manager (his branches only), and ONE WhatsApp message to the owner QUEUED as PARIS WhatsApp
  Message (status Pending; nothing is sent here, the official WhatsApp channel is a separate owner decision).
- Scope: chain-wide roles see every customer; a PARIS Branch Manager only the invoices sold in his own branches (a wholesale invoice with no POS
  Profile is chain-wide only); a cashier or any other branch-restricted user is refused."""
import json

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

from paris_erp import branch as B
from paris_erp import clock
from paris_erp import overdue_logic as O
from paris_erp import settings_read

SI = "Sales Invoice"
ALERT = "PARIS Overdue Alert"
CUSTOMER_FIELDS = ("paris_credit_days", "paris_overdue_alert_days")
TERMS_ROLES = ("PARIS Branch Manager", "Accounts Manager", "System Manager")      # the same people who set a credit limit (credit_guard.MANAGER_ROLES)
# the per-customer alert interval decides when the OWNER hears about a customer: a branch manager (or a non-accountant System Manager) may not
# silence it for a year; the owner and the accountants may (Fable review of 11 Dec)
ALERT_DAYS_ROLES = ("Accounts Manager",)
VIEW_ROLES = ("System Manager", "PARIS Owner", "Accounts Manager", "Accounts User", B.MANAGER_ROLE)      # the read roles of PARIS Overdue Alert
# D-097 (Michael, 11 Dec): who may do what is the owner's per-person choice (PARIS Permission Rule: Grant / Ask / Block); these are the defaults.
# Fixed whatever the rule: a branch manager sees only his own branches; D-036 company figures; the owner-only settings; logging.
ACTIONS = {"OVD-VIEW": VIEW_ROLES, "OVD-TERMS": TERMS_ROLES, "OVD-ALERT-DAYS": ALERT_DAYS_ROLES}


def _allowed(action, user=None):
    from paris_erp import permission_rules as PR

    return PR.decide(user or frappe.session.user, action, ACTIONS[action]) == "Grant"


def _require(action, what, reference=None):
    from paris_erp import permission_rules as PR

    return PR.require(action, ACTIONS[action], what, reference=reference, code="PERMISSION")
REASON_FIELD = "paris_credit_limit_reason"
NUMERIC_SETTINGS = ("overdue_default_credit_days", "overdue_alert_every_days", "overdue_block_credit_sales", "overdue_block_threshold")
TEXT_SETTINGS = ("overdue_alert_schedule",)

def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


# ---------------------------------------------------------------- settings (read raw: a missing row is the default, never an accidental 0)
def settings():
    def raw(f):
        return settings_read.raw(f)          # a read error is raised (fails closed): it never quietly switches the block off

    return frappe._dict({
        "default_days": cint(raw("overdue_default_credit_days") or 0),
        "schedule": O.normalize_schedule(raw("overdue_alert_schedule")),
        "every_days": cint(raw("overdue_alert_every_days") or 0),
        "block": cstr(raw("overdue_block_credit_sales")).strip() == "1",
        "threshold": max(0.0, flt(raw("overdue_block_threshold") or 0)),
    })


def validate_settings(doc, method=None):
    """PARIS Settings validate (after limits.validate_settings, which requires the reason and logs the change): the values must make sense."""
    for f in ("overdue_default_credit_days", "overdue_alert_every_days"):
        try:
            O.check_credit_days(doc.get(f))
        except ValueError:
            frappe.throw(_("[BAD_PAYLOAD] {0} must be between 0 and {1} days.").format(f, O.MAX_CREDIT_DAYS), frappe.ValidationError, title=_("PARIS limits"))
    if flt(doc.get("overdue_block_threshold")) < 0:
        frappe.throw(_("[BAD_PAYLOAD] overdue_block_threshold cannot be negative."), frappe.ValidationError, title=_("PARIS limits"))
    if doc.get("overdue_alert_schedule") and doc.get("overdue_alert_schedule") not in O.SCHEDULES:
        frappe.throw(_("[BAD_PAYLOAD] overdue_alert_schedule must be one of {0}.").format(", ".join(O.SCHEDULES)), frappe.ValidationError, title=_("PARIS limits"))


def text_setting_changes(doc, before):
    """The text controls (the alert schedule) changed by this save, for limits.validate_settings: [before, after]."""
    out = {}
    for f in TEXT_SETTINGS:
        default = cstr((doc.meta.get_field(f) or frappe._dict()).get("default"))
        old = cstr(before.get(f)) if before is not None and before.get(f) not in (None, "") else default
        new = cstr(doc.get(f)) or default
        if old != new:
            out[f] = [old, new]
    return out


# ---------------------------------------------------------------- Customer: credit days and alert interval
def validate_customer(doc, method=None):
    if _skip():
        return
    for f in CUSTOMER_FIELDS:
        try:
            O.check_credit_days(doc.get(f))
        except ValueError:
            frappe.throw(_("[BAD_PAYLOAD] {0} must be between 0 and {1} days.").format(f, O.MAX_CREDIT_DAYS), frappe.ValidationError)
    before = doc.get_doc_before_save() if not doc.is_new() else None
    changed = {f: [cint(before.get(f)) if before else 0, cint(doc.get(f))] for f in CUSTOMER_FIELDS
               if cint(doc.get(f)) != (cint(before.get(f)) if before else 0)}
    if not changed:
        return
    user = frappe.session.user
    ref = ("Customer", doc.name) if not doc.is_new() else None
    _require("OVD-TERMS", _("Setting a customer's credit days and overdue alert interval"), ref)        # D-097; default: a manager
    if "paris_overdue_alert_days" in changed:
        # default: the owner or an accountant (how often the OWNER hears about a customer, Fable review of 11 Dec)
        _require("OVD-ALERT-DAYS", _("Changing how often the owner is alerted about a customer"), ref)
    from paris_erp import credit_guard

    reason = credit_guard._reason(doc, before, user)
    from paris_erp.audit_log import log

    log("credit_terms_change", "Customer", doc.name, reason=reason, sensitivity="sensitive",
        details={"customer_name": doc.get("customer_name"), "fields": list(changed), "before": {f: v[0] for f, v in changed.items()},
                 "after": {f: v[1] for f, v in changed.items()}})


# ---------------------------------------------------------------- Sales Invoice: due date and the optional block
def _customer_days(customer):
    if not customer:
        return 0
    return cint(frappe.db.get_value("Customer", customer, "paris_credit_days") or 0)


def set_due_date(doc, s=None):
    s = s or settings()
    days = O.credit_days(_customer_days(doc.customer), s.default_days)
    doc.paris_due_date = O.due_date(doc.posting_date, days, doc.get("due_date"), bool(doc.get("payment_terms_template")))


def before_submit_invoice(doc, method=None):
    if cint(doc.get("is_return")):
        return
    s = settings()
    set_due_date(doc, s)
    from paris_erp import cheques

    cheques.credit_exposure_check(doc)          # PILOT-GATE (F10): received cheques not yet cleared still count against the credit limit
    if not s.block or not doc.customer:
        return
    credit_sale = flt(doc.get("outstanding_amount")) > O.TOL
    if not credit_sale:
        return
    amount = O.customer_totals(overdue_rows(customers=[doc.customer])).get(doc.customer, 0.0)
    block, note = O.block_decision(s.block, s.threshold, amount, credit_sale, bool(doc.flags.get("paris_offline_sync")))
    if block:
        frappe.throw(_("[OVERDUE_BLOCK] Customer {0}: {1}. New credit sales are refused until the overdue invoices are paid "
                       "(owner setting in PARIS Settings).").format(doc.customer, note), frappe.ValidationError, title=_("Overdue receivables"))
    if note:
        from paris_erp.audit_log import log

        log("overdue_block_offline", SI, doc.name, reason=note, pos_profile=doc.get("pos_profile"),
            details={"customer": doc.customer, "overdue_amount": amount, "threshold": s.threshold, "unpaid": flt(doc.get("outstanding_amount"))})


def block_reason(customer):
    """For the cashier API (online sale): the refusal text when the owner's rule refuses a new credit sale to this customer, else None."""
    s = settings()
    if not s.block or not customer:
        return None
    amount = O.customer_totals(overdue_rows(customers=[customer])).get(customer, 0.0)
    block, why = O.block_decision(s.block, s.threshold, amount, True, False)
    if not block:
        return None
    from paris_erp.audit_log import log

    log("overdue_block_refused", "Customer", customer, sensitivity="sensitive", details={"why": why})    # the figures stay in the log
    # the cashier sees no amount: the customer's chain-wide overdue total and the owner's threshold are not his to read
    return "the customer has overdue invoices above the owner's limit"


# ---------------------------------------------------------------- the overdue list
def _open_invoices(customers=None, profiles=None):
    filters = {"docstatus": 1, "outstanding_amount": [">", O.TOL]}
    if customers is not None:
        filters["customer"] = ["in", list(customers) or [""]]
    if profiles is not None:
        if not profiles:
            return []
        filters["pos_profile"] = ["in", list(profiles)]
    return frappe.get_all(SI, filters=filters, fields=["name", "customer", "customer_name", "posting_date", "due_date", "payment_terms_template",
                                                        "paris_due_date", "outstanding_amount", "pos_profile"], order_by="posting_date asc, name asc")


def _open_credit_notes(names):
    """ERPNext 15+ keeps a credit note's open amount on the credit note itself when 'Update Outstanding for Self' is ticked (the default): the
    original invoice then still shows its full outstanding. The open credit of each credit note is taken off the invoice it returns."""
    if not names:
        return {}
    out = {}
    for r in frappe.get_all(SI, filters={"docstatus": 1, "is_return": 1, "return_against": ["in", list(names)], "outstanding_amount": ["<", -O.TOL]},
                            fields=["return_against", "outstanding_amount"]):
        out[r.return_against] = out.get(r.return_against, 0.0) - flt(r.outstanding_amount)
    return out


def _unallocated_credit(customers):
    """Money the customer has paid or been credited that is not set against an invoice yet (a payment or journal entry on account, a credit
    note whose own outstanding is negative): per voucher from the Payment Ledger, the open negative balances, per customer."""
    if not customers:
        return {}
    out = {}
    for party, vtype, vno, amount in frappe.db.sql(
            "select `party`, `against_voucher_type`, `against_voucher_no`, sum(`amount`) from `tabPayment Ledger Entry` where `party_type` = 'Customer' "
            "and `delinked` = 0 and `party` in %(parties)s group by `party`, `against_voucher_type`, `against_voucher_no` having sum(`amount`) < %(tol)s",
            {"parties": tuple(customers), "tol": -O.TOL}):
        out.setdefault(party, []).append((vtype, vno, -flt(amount)))
    return out


def _apply_credit(invs):
    """Takes every open credit off the customer's invoices: a credit note off the invoice it returns first, then whatever credit is left
    (payments on account, other credit notes) off his oldest invoices. Works chain-wide, so a branch view shows the same net amounts."""
    returned = _open_credit_notes([i.name for i in invs])
    names = {i.name for i in invs}
    by_customer = {}
    for i in invs:
        i.outstanding_amount = flt(i.outstanding_amount)
        by_customer.setdefault(i.customer, []).append(i)
    credits = _unallocated_credit(sorted(by_customer))
    for cust, rows in by_customer.items():
        notes_used = {r.name for r in rows if r.name in returned}
        left = 0.0
        for vtype, vno, amount in credits.get(cust, []):
            left += amount
        # the credit notes netted against the invoice they return are part of the ledger's open credit: counted once
        left -= sum(returned[n] for n in notes_used)
        for r in rows:
            if r.name in returned:
                r.outstanding_amount -= returned[r.name]
        for r in sorted(rows, key=lambda x: (str(x.posting_date), x.name)):
            if left <= O.TOL:
                break
            if r.outstanding_amount <= O.TOL:
                continue
            take = min(left, r.outstanding_amount)
            r.outstanding_amount -= take
            left -= take
    return [i for i in invs if i.name in names and i.outstanding_amount > O.TOL]


def _last_payments(customers):
    if not customers:
        return {}
    return {p: d for p, d in frappe.db.sql(
        "select `party`, max(`posting_date`) from `tabPayment Ledger Entry` where `party_type` = 'Customer' and `delinked` = 0 and `amount` < 0 "
        "and `voucher_type` in ('Payment Entry', 'Journal Entry') and `party` in %(parties)s group by `party`", {"parties": tuple(customers)})}


def overdue_rows(today=None, customers=None, branches=None):
    """The overdue rows (overdue_logic.build_overdue). branches None = every invoice; a list = only invoices of those branches' POS Profiles."""
    today = today or clock.today()
    s = settings()
    profiles = B.profiles_of_branches(branches) if branches is not None else None
    scoped = _open_invoices(customers, profiles)
    keep = {i.name for i in scoped}
    # the credit is applied over ALL the customer's open invoices (chain-wide), then the branch's own invoices are kept
    invs = _open_invoices(sorted({i.customer for i in scoped}), None) if profiles is not None else scoped
    invs = [i for i in _apply_credit(invs) if i.name in keep]
    names = sorted({i.customer for i in invs})
    days = dict(frappe.get_all("Customer", filters={"name": ["in", names]}, fields=["name", "paris_credit_days"], as_list=True)) if names else {}
    rows = [{"name": i.name, "customer": i.customer, "customer_name": i.customer_name, "branch": B.branch_of_profile(i.pos_profile),
             "outstanding": flt(i.outstanding_amount), "posting_date": i.posting_date,
             "due": O.invoice_due(i, O.credit_days(days.get(i.customer), s.default_days))} for i in invs]
    out = O.build_overdue(rows, today, _last_payments(names))
    return O.scope_rows(out, branches) if branches is not None else out


def scope_of(user=None):
    """None = every customer (chain-wide); a list = the manager's own branches; PermissionError for everyone else."""
    user = user or frappe.session.user
    mode = O.scope_mode(chain_wide=not B.is_restricted(user), manager=B.MANAGER_ROLE in set(frappe.get_roles(user)))
    if mode == "all":
        return None
    if mode == "branches":
        return B.user_branches(user)
    frappe.throw(_("[PERMISSION] The overdue receivables are for the owner, the accountants and the branch managers (their own branches)."),
                 frappe.PermissionError)


def _company_figures_check(user, branches):
    """D-036: the chain-wide total is a company-wide figure: refused to a non-owner System Manager or Administrator who is no accountant."""
    if branches is None:
        from paris_erp import blind

        if blind.owner_only_figures(user):
            blind._closed(_("The overdue receivables of the whole chain"))


@frappe.whitelist(methods=["GET", "POST"])
def overdue_list(customer: str | None = None):
    """The overdue list as the caller may see it: rows (customer, branch, invoices, amount, buckets, days, last payment) and the total."""
    frappe.has_permission(ALERT, "read", throw=True)
    _require("OVD-VIEW", _("The overdue receivables list"))
    user = frappe.session.user
    branches = scope_of(user)
    _company_figures_check(user, branches)
    rows = overdue_rows(customers=[customer] if customer else None, branches=branches)
    for r in rows:
        r["last_payment_date"] = str(r["last_payment_date"]) if r["last_payment_date"] else None
    return {"rows": rows, "total": round(sum(r["overdue_amount"] for r in rows), 2), "as_of": str(clock.today())}


# ---------------------------------------------------------------- alert rows: permissions (read-only, branch-scoped)
def _closed_to(user):
    from paris_erp import blind

    return blind.owner_only_figures(user)          # D-036: a non-owner System Manager / Administrator who is no accountant


def q_alert(user=None, doctype=None):
    user = user or frappe.session.user
    if _closed_to(user) or not _allowed("OVD-VIEW", user):
        return "1=0"
    if not B.is_restricted(user):
        return ""
    if B.MANAGER_ROLE not in set(frappe.get_roles(user)):
        return "1=0"
    allowed = B._in_list(B.user_branches(user))
    return f"`tabPARIS Overdue Alert`.`branch` in ({allowed})" if allowed else "1=0"


def alert_permission(doc, ptype=None, user=None, **kwargs):
    user = user or frappe.session.user
    if _closed_to(user) or not _allowed("OVD-VIEW", user):
        return False
    if not B.is_restricted(user):
        return True
    if ptype not in (None, "read", "select", "print"):
        return False
    return bool(doc.get("branch")) and B.manages_branch(doc.get("branch"), user)


# ---------------------------------------------------------------- the scheduled alerts
def _last_alerts(customers):
    if not customers:
        return {}
    return {c: d for c, d in frappe.db.sql(
        "select `customer`, max(`run_date`) from `tabPARIS Overdue Alert` where `customer` in %(customers)s group by `customer`",
        {"customers": tuple(customers)})}


def _managers_of(branch):
    profiles = B.profiles_of_branches([branch])
    if not profiles:
        return []
    users = set(frappe.get_all("POS Profile User", filters={"parenttype": "POS Profile", "parent": ["in", profiles]}, pluck="user"))
    out = []
    for u in sorted(users):
        # the same test as the manager's own scope (enabled profiles only), so a manager left on a disabled profile hears nothing of it
        if u and frappe.db.get_value("User", u, "enabled") and B.MANAGER_ROLE in set(frappe.get_roles(u)) and B.manages_branch(branch, u):
            out.append(u)
    return out


def _notify(user, subject, name=None):
    try:
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": user, "type": "Alert", "document_type": ALERT if name else None,
                            "document_name": name, "subject": frappe.utils.escape_html(subject)[:140], "email_content": frappe.utils.escape_html(subject)})
        n.flags.ignore_permissions = True
        n.insert()
        return True
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp overdue alert", message=cstr(exc)[:300])
        return False


def _owner_user():
    from paris_erp import owner

    u = owner.owner_account()
    if u and frappe.db.exists("User", u):
        return u
    return None if u else "Administrator"          # no designation (D-033): Administrator is the owner; damaged settings: nobody


def _queue_owner_whatsapp(owner_user, text):
    phone = cstr(frappe.db.get_value("User", owner_user, "mobile_no") or frappe.db.get_value("User", owner_user, "phone") or "") if owner_user else ""
    m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone or "(no phone on file)",
                        "customer_name": owner_user or "(owner)", "message": text[:1000]})
    m.flags.ignore_permissions = True
    m.flags.ignore_mandatory = True
    m.flags.ignore_links = True
    m.insert()
    return m.name


def run_alerts(today=None):
    """Builds the overdue list and raises the alerts that are due today. Idempotent per day (a customer already alerted today is not again)."""
    today = today or clock.today()
    s = settings()
    rows = overdue_rows(today)
    customers = sorted({r["customer"] for r in rows})
    last = _last_alerts(customers)
    override = dict(frappe.get_all("Customer", filters={"name": ["in", customers]}, fields=["name", "paris_overdue_alert_days"], as_list=True)) if customers else {}
    due = [r for r in rows if O.is_due(s.schedule, s.every_days, last.get(r["customer"]), today, override.get(r["customer"]))]
    made = []
    for r in due:
        doc = frappe.get_doc({"doctype": ALERT, "run_date": today, "customer": r["customer"], "customer_name": r["customer_name"], "branch": r["branch"],
                              "invoice_count": r["invoice_count"], "invoices": json.dumps(r["invoices"]), "overdue_amount": r["overdue_amount"],
                              "b_1_30": r["b_1_30"], "b_31_60": r["b_31_60"], "b_61_90": r["b_61_90"], "b_90_plus": r["b_90_plus"],
                              "max_days_overdue": r["max_days_overdue"], "last_payment_date": r["last_payment_date"]})
        doc.flags.ignore_permissions = True
        doc.flags.paris_overdue_alert = True
        doc.insert()
        made.append((r, doc.name))
    result = {"rows": len(rows), "alerts": len(made), "owner_notified": False, "managers_notified": [], "whatsapp": None}
    if not made:
        return result
    owner_user = _owner_user()
    alerted = [r for r, _n in made]
    total = round(sum(r["overdue_amount"] for r in alerted), 2)
    if owner_user:
        result["owner_notified"] = _notify(owner_user, f"Overdue receivables: {len({r['customer'] for r in alerted})} customers, {total:,.2f}", made[0][1])
    by_branch = {}
    for r, name in made:
        if r["branch"]:
            by_branch.setdefault(r["branch"], []).append((r, name))
    for br, items in sorted(by_branch.items()):
        amount = round(sum(r["overdue_amount"] for r, _n in items), 2)
        for u in _managers_of(br):
            if _notify(u, f"Overdue receivables in {br}: {len(items)} customers, {amount:,.2f}", items[0][1]):
                result["managers_notified"].append(u)
    result["whatsapp"] = _queue_owner_whatsapp(owner_user, O.owner_message(alerted, today))
    return result


def scheduled():
    try:
        run_alerts()
        frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp overdue alerts", message=cstr(exc)[:1000])
