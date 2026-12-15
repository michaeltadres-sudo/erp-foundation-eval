"""D-114 (Michael, 15 Dec 2026): seeing every branch is no longer built into the accountant roles (Accounts Manager, Accounts User); it is the D-097
per-person permission ACC-ALL-BRANCHES that the owner switches on or off (PARIS Permission Rule, Grant / Ask / Block). Pure Python (no Frappe), so the
rules are unit-tested in tests/paris/test_d114_accounts_scope.py; paris_erp/branch.py reads the rules and the branches and applies the result.

The rule of one person (only the owner writes rules, nobody one for himself: the PARIS Permission Rule controller):
  no rule, Block, Ask, an expired rule    not granted (default): the branches he works in (listed on a POS Profile of the branch, as a branch
                                          manager; an accountant is never listed, D-026 / D-032, so on the core he works in none)
  Grant, no branch                        every branch (chain-wide, as before D-114)
  Grant, for one branch                   that branch is added
  Grant for every branch + Block / Ask for one branch    every branch but that one
Two rows of one level (only a race can make them) count as the strictest, as in permission_rules.decide.

A limited accountant (not granted every branch) reads, of the accounting documents (condition / ACCOUNTS_SCOPED_DOCTYPES):
  Purchase Invoice / Receipt / Order      when every warehouse on it is one of his branches and it has one (a purchase of no branch is chain level)
  Payment Entry                           when it pays at least one invoice and every invoice it pays is of his branches
  GL Entry / Payment Ledger Entry         the rows of a voucher of his branches (sale, POS invoice, payment, purchase invoice / receipt)
  Journal Entry and the other chain-level accounting documents (CHAIN_LEVEL_DOCTYPES): none
The branch documents of every branch-restricted user (Sales Invoice by POS Profile, stock documents by warehouse, POS shifts, cash moves, gift
cards, ...) are limited by paris_erp.branch as before, now also for him."""

ACC_ALL_BRANCHES = "ACC-ALL-BRANCHES"
ACCOUNTS_ROLES = ("Accounts Manager", "Accounts User")
ORDER = ("Grant", "Ask", "Block")

WAREHOUSE_SCOPED = {   # doctype: (header warehouse fields, item table, item warehouse fields)
    "Purchase Invoice": (("set_warehouse",), "Purchase Invoice Item", ("warehouse",)),
    "Purchase Receipt": (("set_warehouse",), "Purchase Receipt Item", ("warehouse",)),
    "Purchase Order": (("set_warehouse",), "Purchase Order Item", ("warehouse",)),
}
LEDGER_SCOPED = ("GL Entry", "Payment Ledger Entry")
# money documents of the whole chain (no branch on them): read only with every branch
CHAIN_LEVEL_DOCTYPES = ("Journal Entry", "Bank Transaction", "Payment Request", "Period Closing Voucher", "Account Closing Balance",
                        "Exchange Rate Revaluation", "Invoice Discounting", "Dunning", "Payment Order", "Process Statement Of Accounts", "Subscription",
                        "Advance Payment Ledger Entry", "Unreconcile Payment", "Process Payment Reconciliation", "Landed Cost Voucher",
                        "POS Invoice Merge Log", "Loyalty Point Entry", "Bank Guarantee")
ACCOUNTS_SCOPED_DOCTYPES = tuple(WAREHOUSE_SCOPED) + ("Payment Entry",) + LEDGER_SCOPED + CHAIN_LEVEL_DOCTYPES


def strictest(decisions):
    return max(decisions, key=ORDER.index)


def accounts_scope(rules, works_in=(), all_branches=()):
    """rules: the person's LIVE ACC-ALL-BRANCHES rules, each {"decision", "branch"}. Returns (chain_wide, branches): chain_wide True means every
    branch, now and later; else the frozenset of branches (warehouses) he may read."""
    general, per = [], {}
    for r in rules or ():
        d = r.get("decision")
        if d not in ORDER:
            continue
        if r.get("branch"):
            per.setdefault(r["branch"], []).append(d)
        else:
            general.append(d)
    per = {b: strictest(ds) for b, ds in per.items()}
    granted = {b for b, d in per.items() if d == "Grant"}
    refused = {b for b, d in per.items() if d != "Grant"}
    own = set(works_in or ())
    if general and strictest(general) == "Grant":
        if not refused:
            return True, frozenset(set(all_branches or ()) | own)
        return False, frozenset(own | (set(all_branches or ()) - refused) | granted)
    return False, frozenset(own | granted)


def warehouses_in_scope(warehouses, branches):
    """A document scoped by warehouse: it has at least one, and every one is a branch of the person."""
    whs = {w for w in (warehouses or ()) if w}
    return bool(whs) and whs <= set(branches or ())


def _wh_condition(doctype, t, branches, n):
    pf, child, cf = WAREHOUSE_SCOPED[doctype]
    c, c2 = f"w{n}a", f"w{n}b"
    head = " and ".join(f"ifnull({t}.`{f}`, '') in ('', {branches})" for f in pf)
    bad = " or ".join(f"ifnull({c}.`{f}`, '') not in ('', {branches})" for f in cf)
    some = [f"{t}.`{f}` in ({branches})" for f in pf]
    some += [f"exists (select 1 from `tab{child}` {c2} where {c2}.`parent` = {t}.`name` and {c2}.`parenttype` = '{doctype}' and {c2}.`{f}` in ({branches}))"
             for f in cf]
    return (f"({head} and not exists (select 1 from `tab{child}` {c} where {c}.`parent` = {t}.`name` and {c}.`parenttype` = '{doctype}' and ({bad}))"
            f" and ({' or '.join(some)}))")


def _in_scope(doctype, branches, profiles, n):
    """`name in (...)` subquery of the documents of `doctype` the person may read, or None when he may read none."""
    a = f"s{n}"
    if doctype in ("Sales Invoice", "POS Invoice"):
        return f"select {a}.`name` from `tab{doctype}` {a} where {a}.pos_profile in ({profiles})" if profiles else None
    if doctype in WAREHOUSE_SCOPED:
        return f"select {a}.`name` from `tab{doctype}` {a} where {_wh_condition(doctype, a, branches, n)}" if branches else None
    if doctype == "Payment Entry":
        cond = _pe_condition(a, branches, profiles, n)
        return f"select {a}.`name` from `tabPayment Entry` {a} where {cond}" if cond else None
    return None


def _pe_condition(t, branches, profiles, n):
    ok = []
    for i, dt in enumerate(("Sales Invoice", "POS Invoice", "Purchase Invoice")):
        sub = _in_scope(dt, branches, profiles, f"{n}{i}")
        if sub:
            ok.append(f"(r{n}.`reference_doctype` = '{dt}' and r{n}.`reference_name` in ({sub}))")
    if not ok:
        return None
    return (f"(exists (select 1 from `tabPayment Entry Reference` q{n} where q{n}.`parent` = {t}.`name` and q{n}.`parenttype` = 'Payment Entry')"
            f" and not exists (select 1 from `tabPayment Entry Reference` r{n} where r{n}.`parent` = {t}.`name` and r{n}.`parenttype` = 'Payment Entry'"
            f" and not ({' or '.join(ok)})))")


def condition(doctype, table, branches, profiles):
    """The permission query condition of `doctype` for a LIMITED accountant. branches / profiles: SQL lists already escaped ('a', 'b'), or
    None when he has none. "" for a doctype this module does not scope (paris_erp.branch scopes the branch documents)."""
    if doctype not in ACCOUNTS_SCOPED_DOCTYPES:
        return ""
    if doctype in CHAIN_LEVEL_DOCTYPES or not (branches or profiles):
        return "1=0"
    if doctype in WAREHOUSE_SCOPED:
        return _wh_condition(doctype, table, branches, 0) if branches else "1=0"
    if doctype == "Payment Entry":
        return _pe_condition(table, branches, profiles, 0) or "1=0"
    parts = []
    for i, vt in enumerate(("Sales Invoice", "POS Invoice", "Payment Entry", "Purchase Invoice", "Purchase Receipt")):
        sub = _in_scope(vt, branches, profiles, f"v{i}")
        if sub:
            parts.append(f"({table}.`voucher_type` = '{vt}' and {table}.`voucher_no` in ({sub}))")
    return f"({' or '.join(parts)})" if parts else "1=0"
