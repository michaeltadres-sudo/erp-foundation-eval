"""Pure arithmetic for the POS closing cash difference (no Frappe imports). Not implemented yet (T2: tests first)."""


def round_amount(value, precision):
    raise NotImplementedError


def expected_by_mode(opening, payments, precision):
    raise NotImplementedError


def reconcile(rows, server_opening, server_expected, precision, tolerance=0.01):
    raise NotImplementedError


def plan_postings(rows, difference_account, precision):
    raise NotImplementedError
