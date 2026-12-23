"""UPG-1664: small shims over ERPNext functions whose behaviour changed between v16.60.0 and v16.64.0.

mode_account(mode, company): the default account of a payment method in a company. On v16.60.0 this was
erpnext...sales_invoice.get_bank_cash_account, a plain lookup. On v16.64.0 that name became a permission-checked endpoint for the session user
(Company select, Mode of Payment list, Account select), and the plain lookup moved to get_mode_of_payment_account. PARIS calls it only on the
server, after its own gates (the till, the cash move, the deposit, the handover), so it keeps the plain lookup: the same behaviour as before."""


def mode_account(mode_of_payment, company):
    try:
        from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_mode_of_payment_account as lookup
    except ImportError:                       # ERPNext v16.60.0: the plain lookup still has its old name
        from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account as lookup
    return lookup(mode_of_payment, company)
