"""Thin hooks layer: post a POS Closing Entry's cash difference to the ledger (docs/PARIS_APP_PLAN.md, section 2).
The arithmetic lives in cash_logic.py (pure, unit-tested); this file only reads and writes ERPNext documents.

Why the Journal Entry is made in before_submit and not in on_submit (checked in the v16.60.0 / v16.60.2 source):
- Frappe runs doc_events handlers after the controller's own method (Document.hook / compose in frappe/model/document.py).
- ERPNext's POSClosingEntry.on_submit calls consolidate_pos_invoices -> create_merge_logs, which ends with
  `finally: frappe.db.commit()` outside tests (accounts/doctype/pos_invoice_merge_log/pos_invoice_merge_log.py).
So an on_submit handler would run after the closing is already committed; a failure there would leave a submitted
closing without its entry. In before_submit the Journal Entry is committed with the closing or rolled back with it.
The same reasoning puts the Journal Entry cancel in before_cancel (cancel_merge_logs also commits in on_cancel)."""
import frappe
from frappe import _
from frappe.utils import cint, flt

from paris_erp import cash_logic

SETTINGS = "PARIS Settings"
FEATURE = "enable_cash_difference_posting"
ACCOUNT_FIELD = "paris_cash_difference_account"
ACCOUNT_LABEL = "PARIS Cash Difference Account"
CLOSING_LINK = "paris_cash_difference_je"      # POS Closing Entry -> Journal Entry
JE_LINK = "paris_pos_closing_entry"            # Journal Entry -> POS Closing Entry
TOLERANCE = 0.01


def feature_enabled():
    """PARIS Settings > Post POS cash difference. A Single has no stored row until first saved: default on."""
    stored = frappe.db.sql("select value from `tabSingles` where doctype=%s and field=%s", (SETTINGS, FEATURE))
    return True if not stored else bool(cint(stored[0][0]))


def _precision(company):
    from frappe.model.meta import get_field_precision

    df = frappe.get_meta("POS Closing Entry Detail").get_field("difference")
    return cint(get_field_precision(df, currency=frappe.get_cached_value("Company", company, "default_currency")))


def _mode_type(mode):
    return frappe.get_cached_value("Mode of Payment", mode, "type")


def _difference_account(company):
    account = frappe.db.get_value("Company", company, ACCOUNT_FIELD)
    if not account:
        frappe.throw(_("Set the {0} on Company {1} before closing a POS session, or switch off "
                       "PARIS Settings > Post POS cash difference to the ledger.").format(ACCOUNT_LABEL, frappe.bold(company)),
                     title=_("Missing {0}").format(ACCOUNT_LABEL))
    acc = frappe.db.get_value("Account", account, ["company", "is_group", "disabled", "root_type", "account_currency"], as_dict=True)
    if not acc or acc.company != company or cint(acc.is_group) or cint(acc.disabled):
        frappe.throw(_("The {0} {1} must be an enabled ledger (not a group) account of company {2}.").format(
            ACCOUNT_LABEL, frappe.bold(account), frappe.bold(company)), title=_("Invalid {0}").format(ACCOUNT_LABEL))
    if acc.root_type != "Expense":
        # Shortages are a cost and excesses reduce it; an Income, Asset or Liability account would misstate the books.
        frappe.throw(_("PARIS ERP: the {0} {1} is a {2} account; it must be an Expense account.").format(
            ACCOUNT_LABEL, frappe.bold(account), acc.root_type), title=_("Invalid {0}").format(ACCOUNT_LABEL))
    _check_account_currency(account, acc.account_currency, company, ACCOUNT_LABEL)
    return account


def _check_account_currency(account, account_currency, company, what):
    """A Journal Entry on an account in another currency would be converted at some exchange rate: refuse instead."""
    company_currency = frappe.get_cached_value("Company", company, "default_currency")
    if (account_currency or company_currency) != company_currency:
        frappe.throw(_("PARIS ERP: the {0} {1} is in {2} but company {3} keeps its books in {4}. Cash differences are posted "
                       "only to accounts in the company currency.").format(what, frappe.bold(account), account_currency,
                                                                         frappe.bold(company), company_currency),
                     title=_("Currency not supported"))


def _check_currency(doc):
    company_currency = frappe.get_cached_value("Company", doc.company, "default_currency")
    profile_currency = frappe.db.get_value("POS Profile", doc.pos_profile, "currency") or company_currency
    if profile_currency != company_currency:
        frappe.throw(_("POS Profile {0} uses currency {1} but company {2} keeps its books in {3}. PARIS ERP does not post "
                       "cash differences in another currency; switch off PARIS Settings > Post POS cash difference to the "
                       "ledger to close this session.").format(frappe.bold(doc.pos_profile), profile_currency,
                                                               frappe.bold(doc.company), company_currency),
                     title=_("Currency not supported"))


def _server_numbers(doc, precision):
    """Opening amounts from the POS Opening Entry and expected amounts = opening + payments of the invoices this
    closing lists, summed by ERPNext's own get_payments (which also nets out the change given)."""
    from erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry import get_payments

    opening = {}
    for r in frappe.get_doc("POS Opening Entry", doc.pos_opening_entry).balance_details:
        opening[r.mode_of_payment] = flt(opening.get(r.mode_of_payment)) + flt(r.opening_amount)
    invoices = []
    for doctype, table, field in (("POS Invoice", "pos_invoices", "pos_invoice"), ("Sales Invoice", "sales_invoices", "sales_invoice")):
        names = [r.get(field) for r in (doc.get(table) or []) if r.get(field)]
        if names:
            for inv in frappe.get_all(doctype, filters={"name": ["in", names]}, fields=["name", "change_amount", "account_for_change_amount"]):
                inv["doctype"] = doctype
                invoices.append(inv)
    payments = {}
    for p in get_payments(invoices):
        payments[p.mode_of_payment] = flt(payments.get(p.mode_of_payment)) + flt(p.amount)
    # Cash moves and gift cards sold in the shift are drawer money too (docs/PARIS_POS_API.md, V9).
    from paris_erp.drawer import drawer_extras

    for mode, amount in drawer_extras(doc.pos_opening_entry).items():
        payments[mode] = flt(payments.get(mode)) + flt(amount)
    return opening, cash_logic.expected_by_mode(opening, payments, precision)


def _checked_rows(doc):
    """All refusals, then the server's corrected rows. Returns (account, precision, corrected rows)."""
    _check_currency(doc)
    account = _difference_account(doc.company)
    precision = _precision(doc.company)
    opening, expected = _server_numbers(doc, precision)
    rows = [{"mode_of_payment": r.mode_of_payment, "expected_amount": r.expected_amount, "closing_amount": r.closing_amount}
            for r in doc.payment_reconciliation]
    errors, corrected = cash_logic.reconcile(rows, opening, expected, precision, TOLERANCE)
    if errors:
        frappe.throw("<br>".join([_("The closing amounts do not match what the server calculated:")] + errors),
                     title=_("Expected amount mismatch"))
    return account, precision, corrected


def _active_jes(closing_name):
    """Submitted entries linked to the closing. A locking read (FOR UPDATE): under MariaDB's REPEATABLE READ a plain
    read could miss an entry that a concurrent request committed after this transaction's snapshot was taken."""
    return [r[0] for r in frappe.db.sql(
        "select name from `tabJournal Entry` where `{0}`=%s and docstatus=1 order by creation for update".format(JE_LINK), closing_name)]


def _post(doc, account, precision, rows):
    """Create and submit at most one Journal Entry for the closing. Idempotent: an existing one is returned."""
    existing = _active_jes(doc.name)
    if existing:
        return existing[0]
    from erpnext.accounts.doctype.accounting_dimension.accounting_dimension import get_accounting_dimensions
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account

    half = cash_logic.half_unit(precision)
    plan_rows = []
    for r in rows:
        mode_type = _mode_type(r["mode_of_payment"])
        cash_account = None
        if mode_type == "Cash" and abs(flt(r["difference"])) >= half:
            cash_account = get_bank_cash_account(r["mode_of_payment"], doc.company)["account"]
            _check_account_currency(cash_account, frappe.db.get_value("Account", cash_account, "account_currency"), doc.company,
                                    _("cash account of {0}").format(r["mode_of_payment"]))
        plan_rows.append({"mode_of_payment": r["mode_of_payment"], "mode_type": mode_type, "account": cash_account, "difference": r["difference"]})
    plan = cash_logic.plan_postings(plan_rows, account, precision)
    if not plan["lines"]:
        return None
    profile = frappe.get_cached_doc("POS Profile", doc.pos_profile)
    cost_center = profile.get("cost_center") or frappe.get_cached_value("Company", doc.company, "cost_center")
    dimensions = {d: profile.get(d) for d in get_accounting_dimensions() if profile.get(d)}
    je = frappe.new_doc("Journal Entry")
    je.update({"voucher_type": "Cash Entry", "company": doc.company, "posting_date": doc.posting_date,
               "user_remark": _("POS cash difference of {0} ({1})").format(doc.name, doc.pos_profile)})
    for line in plan["lines"]:
        je.append("accounts", {"account": line["account"], "debit_in_account_currency": line["debit"],
                               "credit_in_account_currency": line["credit"], "cost_center": cost_center,
                               "user_remark": line["mode_of_payment"], **dimensions})
    je.flags.ignore_permissions = True   # the cashier closes the session; only this generated entry skips permissions
    je.insert()
    je.submit()
    # Set after submit, without link validation: on the insert-and-submit path the closing row is not in the
    # database yet (Frappe runs before_submit before db_insert); both rows are committed together.
    frappe.db.set_value("Journal Entry", je.name, JE_LINK, doc.name, update_modified=False)
    return je.name


# ---------------- POS Closing Entry hooks ----------------
def _lock_session(doc):
    """Serialise closings of one POS session. ERPNext's own check that the opening is still Open is a plain read, so two
    concurrent closings of the same opening could both pass it. Lock the opening row, then re-read with locking reads."""
    status = frappe.db.get_value("POS Opening Entry", doc.pos_opening_entry, "status", for_update=True)
    others = frappe.db.sql("select name from `tabPOS Closing Entry` where pos_opening_entry=%s and docstatus=1 and name!=%s for update",
                           (doc.pos_opening_entry, doc.name))
    if status != "Open" or others:
        frappe.throw(_("PARIS ERP: POS Opening Entry {0} is already closed{1}.").format(
            frappe.bold(doc.pos_opening_entry), (" " + _("by {0}").format(frappe.bold(others[0][0]))) if others else ""),
            title=_("Session already closed"))


def before_submit(doc, method=None):
    if not feature_enabled():
        return
    _lock_session(doc)
    account, precision, corrected = _checked_rows(doc)
    for row, fixed in zip(doc.payment_reconciliation, corrected):
        row.opening_amount = fixed["opening_amount"]
        row.expected_amount = fixed["expected_amount"]
        row.difference = fixed["difference"]   # the client's difference is never trusted
    je = _post(doc, account, precision, corrected)
    if je:
        doc.set(CLOSING_LINK, je)


def on_submit(doc, method=None):
    """Card/bank differences are not posted (the card statement settles them); leave a comment instead."""
    if not feature_enabled():
        return
    precision = _precision(doc.company)
    rows = [{"mode_of_payment": r.mode_of_payment, "mode_type": _mode_type(r.mode_of_payment), "account": None,
             "difference": r.difference} for r in doc.payment_reconciliation]
    for item in cash_logic.plan_postings(rows, None, precision)["non_cash"]:
        text = _("PARIS ERP: the {0} difference of {1} was not posted to the ledger because {0} is not a Cash mode of "
                 "payment. Check it against the card or bank statement.").format(item["mode_of_payment"], item["difference"])
        if not frappe.db.exists("Comment", {"reference_doctype": doc.doctype, "reference_name": doc.name,
                                            "comment_type": "Comment", "content": text}):
            doc.add_comment("Comment", text)


def _cancel_linked(doc):
    if not frappe.db.has_column("Journal Entry", JE_LINK):
        return
    for name in _active_jes(doc.name):
        je = frappe.get_doc("Journal Entry", name)
        je.flags.paris_cancel_from_closing = True
        je.flags.ignore_permissions = True
        # The closing still links this entry while it is being cancelled; ERPNext's JE.on_cancel adds these doctypes
        # to its own ignore list (from_doc_events), so the back-link check does not stop the cancel.
        je.ignore_linked_doctypes = ("POS Closing Entry",)
        je.cancel()


def before_cancel(doc, method=None):
    _cancel_linked(doc)


def on_cancel(doc, method=None):
    _cancel_linked(doc)   # normally a no-op: before_cancel already cancelled it


# ---------------- Journal Entry hook ----------------
def block_direct_je_cancel(doc, method=None):
    closing = doc.get(JE_LINK)
    if closing and not doc.flags.get("paris_cancel_from_closing"):
        frappe.throw(_("Journal Entry {0} posts the cash difference of POS Closing Entry {1}. Cancel the POS Closing Entry "
                       "instead; this entry is cancelled with it.").format(doc.name, frappe.bold(closing)),
                     title=_("Cancel the POS Closing Entry instead"))


# ---------------- repair / re-post ----------------
@frappe.whitelist(methods=["POST"])
def repost_cash_difference(closing):
    """Post the cash difference of a submitted closing that has none (e.g. closed while the feature was off).
    Idempotent: if an active entry exists it is returned and nothing new is posted."""
    frappe.only_for(("System Manager", "Accounts Manager"))
    # Serialise reposts of one closing; _active_jes below then sees an entry a concurrent repost committed meanwhile.
    frappe.db.get_value("POS Closing Entry", closing, "name", for_update=True)
    doc = frappe.get_doc("POS Closing Entry", closing)
    if doc.docstatus != 1:
        frappe.throw(_("Only a submitted POS Closing Entry can be posted."))
    existing = _active_jes(doc.name)
    if existing:
        return existing[0]
    if not feature_enabled():
        frappe.throw(_("Switch on PARIS Settings > Post POS cash difference to the ledger first."))
    account, precision, corrected = _checked_rows(doc)
    je = _post(doc, account, precision, corrected)
    if je:
        doc.db_set(CLOSING_LINK, je, update_modified=False)
    return je
