"""F12 (D-083) branch expenses with a receipt photo: the pure rules (paris_erp/expense_logic.py) and the wiring of the feature (hooks, doctypes).
Pure Python, no Frappe:  python3 -m pytest -q tests/paris/test_expense_logic.py"""
import datetime as dt
import json
import pathlib
import sys

import pytest

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import expense_logic as L  # noqa: E402

PKG = APP / "paris_erp"
DOCTYPES = PKG / "paris_erp" / "doctype"
TODAY = dt.date(2026, 12, 12)


# ---------------------------------------------------------------- amounts and limits
@pytest.mark.parametrize("v,want", [(100, 100.0), ("250.5", 250.5), (0.004 + 10, 10.0), ("1,000", None), (None, None), ("abc", None),
                                    (float("nan"), None), (float("inf"), None), (True, None)])
def test_money(v, want):
    if want is None:
        with pytest.raises(ValueError):
            L.money(v)
    else:
        assert L.money(v) == want


@pytest.mark.parametrize("v,ok", [(1, True), (0, False), (-5, False), (L.MAX_AMOUNT, True), (L.MAX_AMOUNT + 1, False), ("x", False)])
def test_amount(v, ok):
    assert (L.amount_error(v) is None) is ok


@pytest.mark.parametrize("v,ok", [(0, True), (500, True), (-1, False), (L.MAX_AMOUNT + 1, False), ("x", False), (None, True), ("", True)])
def test_limit(v, ok):
    assert (L.limit_error(v) is None) is ok


def test_limit_none_is_zero():
    assert L.limit_value(None) == 0 and L.limit_value("") == 0 and L.limit_value("300") == 300


# ---------------------------------------------------------------- dates
@pytest.mark.parametrize("d,ok", [(TODAY, True), (TODAY - dt.timedelta(days=L.MAX_AGE_DAYS), True), (TODAY - dt.timedelta(days=L.MAX_AGE_DAYS + 1), False),
                                  (TODAY + dt.timedelta(days=1), False), (None, False), ("2026-12-01", True), ("bad", False)])
def test_date(d, ok):
    assert (L.date_error(d, TODAY) is None) is ok


# ---------------------------------------------------------------- auto approval below the owner's limit
@pytest.mark.parametrize("amount,limit,cap,month,want", [
    (200, 500, 0, 0, True),          # below the limit
    (500, 500, 0, 0, True),          # at the limit
    (500.01, 500, 0, 0, False),      # above it: the owner
    (10, 0, 0, 0, False),            # no limit set: everything goes to the owner
    (250, 300, 400, 0, True),        # below the monthly cap
    (200, 300, 400, 250, False),     # the cap of the month would be passed (no splitting into small expenses)
    (150, 300, 400, 250, True),      # exactly at the cap
    (100, 300, -1, 0, True),         # a negative cap counts as none (never stored: refused by limit_error)
])
def test_auto(amount, limit, cap, month, want):
    assert L.auto_approved(amount, limit, cap, month) is want


# ---------------------------------------------------------------- the life of an expense
def test_moves():
    assert L.can_move("Pending Approval", "Posted")
    assert L.can_move("Pending Approval", "Rejected")
    assert L.can_move("Pending Approval", "Withdrawn")
    assert L.can_move("Posted", "Cancelled")
    for old in ("Posted", "Rejected", "Withdrawn", "Cancelled"):
        assert not L.can_move(old, "Posted")
        assert not L.can_move(old, "Pending Approval")
    for old in ("Rejected", "Withdrawn", "Cancelled"):
        assert not L.can_move(old, "Cancelled")
    assert not L.can_move("Pending Approval", "Cancelled")     # a pending one is rejected or withdrawn, not reversed
    assert not L.can_move("Posted", "Rejected")                # an approved expense is reversed by a cancel only
    assert not L.can_move("Nonsense", "Posted")


def test_reasons():
    assert all(L.needs_reason(s) for s in ("Rejected", "Withdrawn", "Cancelled"))
    assert not L.needs_reason("Posted")
    assert L.reason_ok("the shop owner gave a wrong total") and not L.reason_ok("short") and not L.reason_ok(None)


def test_statuses_known():
    assert set(L.STATUSES) == {"Pending Approval", "Posted", "Rejected", "Withdrawn", "Cancelled"}


# ---------------------------------------------------------------- the ledger lines
def test_journal_lines_post_and_reverse():
    post = L.journal_lines(150, "Electricity - T", "Cash A - T")
    assert post == [{"account": "Electricity - T", "debit": 150.0, "credit": 0.0}, {"account": "Cash A - T", "debit": 0.0, "credit": 150.0}]
    rev = L.journal_lines(150, "Electricity - T", "Cash A - T", reverse=True)
    assert rev == [{"account": "Electricity - T", "debit": 0.0, "credit": 150.0}, {"account": "Cash A - T", "debit": 150.0, "credit": 0.0}]
    assert sum(x["debit"] for x in post) == sum(x["credit"] for x in post)


def test_journal_lines_refuse_same_account_and_bad_amount():
    with pytest.raises(ValueError):
        L.journal_lines(10, "Cash A - T", "Cash A - T")
    with pytest.raises(ValueError):
        L.journal_lines(0, "Electricity - T", "Cash A - T")


# ---------------------------------------------------------------- months
def test_months():
    assert L.parse_month("2026-12") == (2026, 12)
    assert L.month_bounds(2026, 12) == (dt.date(2026, 12, 1), dt.date(2026, 12, 31))
    assert L.month_bounds(2026, 2) == (dt.date(2026, 2, 1), dt.date(2026, 2, 28))
    assert L.previous_month(2026, 1) == (2025, 12)
    assert L.previous_month(2026, 12) == (2026, 11)
    assert L.month_of(dt.date(2026, 3, 9)) == (2026, 3)
    for bad in ("2026-13", "26-1", "2026/12", "", None, "2026-00", "2026-1x"):
        with pytest.raises(ValueError):
            L.parse_month(bad)


# ---------------------------------------------------------------- the monthly report
def test_report_compares_with_previous_month():
    this = [{"branch": "A", "category": "Electricity", "total": 300, "count": 2}, {"branch": "A", "category": "Cleaning", "total": 50, "count": 1},
            {"branch": "B", "category": "Electricity", "total": 100, "count": 1}]
    prev = [{"branch": "A", "category": "Electricity", "total": 200, "count": 1}, {"branch": "B", "category": "Transport", "total": 80, "count": 2}]
    r = L.report(this, prev)
    rows = {(x["branch"], x["category"]): x for x in r["rows"]}
    assert rows[("A", "Electricity")] == {"branch": "A", "category": "Electricity", "this_month": 300.0, "previous_month": 200.0, "difference": 100.0,
                                          "change_percent": 50.0, "count": 2}
    assert rows[("A", "Cleaning")]["previous_month"] == 0.0 and rows[("A", "Cleaning")]["change_percent"] is None
    assert rows[("B", "Transport")]["this_month"] == 0.0 and rows[("B", "Transport")]["difference"] == -80.0
    assert rows[("B", "Transport")]["change_percent"] == -100.0
    assert [(x["branch"], x["category"]) for x in r["rows"]] == sorted(rows)            # stable order: branch, then category
    assert r["branches"] == {"A": {"this_month": 350.0, "previous_month": 200.0, "difference": 150.0},
                             "B": {"this_month": 100.0, "previous_month": 80.0, "difference": 20.0}}
    assert r["total"] == {"this_month": 450.0, "previous_month": 280.0, "difference": 170.0}


def test_report_empty():
    assert L.report([], []) == {"rows": [], "branches": {}, "total": {"this_month": 0.0, "previous_month": 0.0, "difference": 0.0}}


# ---------------------------------------------------------------- the receipt file address
@pytest.mark.parametrize("url,base", [
    ("/private/files/r-1.png", "r-1.png"), ("/private/files//R-1.PNG", "r-1.png"), ("/private/files/./r-1.png?x=1", "r-1.png"),
    ("/private/files/a/../r-1.png", "r-1.png"), ("/private/files/r%2D1.png", "r-1.png"), ("\\private\\files\\r-1.png", "r-1.png"),
    ("https://example.com/private/files/r-1.png#f", "r-1.png"), ("/private/files/r%252D1.png", "r-1.png"), ("", ""), (None, "")])
def test_basename(url, base):
    assert L.file_basename(url) == base


@pytest.mark.parametrize("url,private", [("/private/files/r.png", True), ("/files/r.png", False), ("/private/../files/r.png", False), ("/private/files/../files/r.png", True),
                                         ("/PRIVATE/files/r.png", True), ("https://evil.example/private/files/r.png", False), ("", False)])
def test_private(url, private):
    assert L.is_private_url(url) is private


@pytest.mark.parametrize("url,ok", [("/private/files/r.jpg", True), ("/private/files/r.JPEG", True), ("/private/files/r.png", True),
                                    ("/private/files/r.webp", True), ("/private/files/r.heic", True), ("/private/files/r.pdf", False),
                                    ("/private/files/r.html", False), ("/private/files/r.png.html", False), ("/private/files/r", False)])
def test_receipt_type(url, ok):
    assert L.receipt_type_ok(url) is ok


def test_is_file_path():
    assert L.is_file_path("/private/files/x.png") and L.is_file_path("/files/x.png") and L.is_file_path("//private//files/x.png")
    assert not L.is_file_path("/api/resource/File") and not L.is_file_path("")


# ---------------------------------------------------------------- the owner's message (queued only)
def test_owner_message():
    m = L.owner_message("PX-0001", "Branch A", "Electricity", 900, "mgr@example.com")
    assert "PX-0001" in m and "Branch A" in m and "Electricity" in m and "900.00" in m and len(m) <= 1000


# ---------------------------------------------------------------- wiring
def _json(name):
    return json.loads((DOCTYPES / name / f"{name}.json").read_text(encoding="utf-8"))


def test_expense_doctype():
    d = _json("paris_branch_expense")
    assert d["name"] == "PARIS Branch Expense" and d["module"] == "PARIS ERP" and not d.get("is_submittable")
    assert d.get("track_changes") in (0, None)                   # Version rows would hold amounts readable by a System Manager
    f = {x["fieldname"]: x for x in d["fields"]}
    for k in ("branch", "category", "amount", "expense_date", "cash_account", "receipt", "note", "status", "journal_entry", "reverse_journal",
              "recorded_by", "approved_by", "approval_kind", "company"):
        assert k in f, k
    # D-072 (29 Dec, D-145 item 6): the photo is required by the server (_check_receipt: RECEIPT_REQUIRED, runtime receipt_required in F12, unchanged),
    # not by the form's mandatory flag, so that the owner's amount can let a small expense through without one (test_group_c_expense.py)
    assert f["receipt"]["fieldtype"] == "Attach Image" and not f["receipt"].get("reqd")
    assert "RECEIPT_REQUIRED" in (APP / "paris_erp" / "expenses.py").read_text(encoding="utf-8")
    assert not d.get("make_attachments_public")
    for p in d["permissions"]:
        assert not p.get("delete") and not p.get("write") and not p.get("share") and not p.get("export") and not p.get("import"), p
    assert {p["role"] for p in d["permissions"]} >= {"PARIS Branch Manager", "Accounts Manager", "Accounts User"}
    for k in ("status", "journal_entry", "reverse_journal", "recorded_by", "approved_by", "approval_kind", "company"):
        assert f[k].get("read_only"), k


def test_category_doctype():
    d = _json("paris_expense_category")
    assert d["name"] == "PARIS Expense Category" and d.get("track_changes") in (0, None)
    f = {x["fieldname"]: x for x in d["fields"]}
    for k in ("auto_approve_limit", "monthly_auto_cap", "expense_account"):
        assert f[k].get("permlevel") == 1, k                  # the owner's limits: a branch manager does not read them (no splitting to fit)
    for p in d["permissions"]:
        assert not p.get("delete"), p
        if p["role"] == "PARIS Branch Manager":
            assert p.get("permlevel", 0) == 0 and not p.get("write") and not p.get("create")
    assert not any(p["role"] == "PARIS Branch Manager" and p.get("permlevel") == 1 for p in d["permissions"])


def test_permission_rules_present():
    assert (PKG / "permission_rules.py").exists() and (DOCTYPES / "paris_permission_rule" / "paris_permission_rule.json").exists()


def test_hooks():
    h = (PKG / "hooks.py").read_text(encoding="utf-8")
    for needle in ('permission_query_conditions["PARIS Branch Expense"]', 'has_permission["PARIS Branch Expense"]', "paris_erp.expenses.guard_file",
                   "paris_erp.expenses.guard_share", "paris_erp.expenses.guard_ledger", "paris_erp.expenses.before_request",
                   "paris_erp.expenses.after_auth", "paris_erp.expenses.q_version", "paris_erp.expenses.file_permission",
                   "paris_erp.expenses.q_file", "paris_erp.permission_rules.flush_asks"):
        assert needle in h, needle
    b = (PKG / "blind.py").read_text(encoding="utf-8")
    assert '"PARIS Branch Expense"' in b                         # money: totals and counts closed as for the other money doctypes


def test_actions_named():
    src = (PKG / "expenses.py").read_text(encoding="utf-8")
    for a in ("EXP-VIEW", "EXP-RECORD", "EXP-APPROVE", "EXP-CANCEL", "EXP-REPORT"):
        assert f'"{a}"' in src, a


# ---------------------------------------------------------------- V12 (Gemini's second opinion, claim 5): double-encoded traversal and the limit
@pytest.mark.parametrize("url,path", [
    ("/files/%252e%252e/private/files/r-1.png", "/private/files/r-1.png"),            # double-encoded dot segments, from the public folder
    ("/files/%2e%2e/private/files/r-1.png", "/private/files/r-1.png"),
    ("/files/%25252e%25252e/private/files/r-1.png", "/private/files/r-1.png"),        # three times
    ("/private/files/x/%252E%252E/R-1.png", "/private/files/r-1.png"),
    ("/files/%252e%252e%252fprivate%252ffiles%252fr-1.png", "/private/files/r-1.png"),  # double-encoded slashes too
    ("/private/files/%252e%252e/%252e%252e/private/files/r-1.png", "/private/files/r-1.png"),
    ("/private/files/%252e%252e/%252e%252e/%252e%252e/etc/passwd", "/etc/passwd"),     # out of the files folders: not a file path at all
])
def test_double_encoded_traversal_is_resolved(url, path):
    assert L.norm_file_path(url) == path
    assert L.file_basename(url) == path.rsplit("/", 1)[-1]
    assert L.is_file_path(L.norm_file_path(url)) is (path != "/etc/passwd")


@pytest.mark.parametrize("amount,want", [("500.00", True), ("500.004", True), ("500.01", False), ("500.006", False), ("499.99", True)])
def test_exactly_the_auto_approve_limit(amount, want):
    assert L.auto_approved(L.money(amount), 500, 0, 0) is want


# ---------------------------------------------------------------- D-119 (Michael, 15 Dec): the desk screen and the desk report have their own actions
def _actions():
    """ACTIONS of paris_erp/expenses.py, read from the source (no Frappe here): {action: (role names, as written)}."""
    import ast

    tree = ast.parse((PKG / "expenses.py").read_text(encoding="utf-8"))
    names = {"ACCOUNTANTS": ("Accounts Manager", "Accounts User"), "B.MANAGER_ROLE": ("PARIS Branch Manager",), "DESK_ROLES": None}

    def val(node):
        if isinstance(node, ast.Tuple):
            out = ()
            for e in node.elts:
                out += val(e)
            return out
        if isinstance(node, ast.Constant):
            return (node.value,)
        if isinstance(node, ast.BinOp):
            return val(node.left) + val(node.right)
        key = ast.unparse(node)
        assert names.get(key) is not None, key
        return names[key]

    out = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            if n.targets[0].id == "DESK_ROLES":
                names["DESK_ROLES"] = val(n.value)
            if n.targets[0].id == "ACTIONS":
                out = {k.value: val(v) for k, v in zip(n.value.keys, n.value.values)}
    return out


def test_d119_desk_actions_named_apart_from_the_branch_actions():
    a = _actions()
    assert "EXP-DESK" in a and "EXP-DESK-REPORT" in a                          # the desk screen / the desk script report: actions of their own
    for k in ("EXP-DESK", "EXP-DESK-REPORT"):
        assert "PARIS Cashier" not in a[k], k                                   # a cashier never has them by default (only by the owner's Grant)
        assert "System Manager" not in a[k], k                                  # D-036 stays fixed
    # the branch-expense actions are unchanged by D-119
    assert set(a["EXP-VIEW"]) == set(a["EXP-RECORD"]) == set(a["EXP-REPORT"]) == {"PARIS Branch Manager", "Accounts Manager", "Accounts User"}
    assert a["EXP-APPROVE"] == () and a["EXP-CANCEL"] == ()


def test_d119_desk_gate_wired():
    src = (PKG / "expenses.py").read_text(encoding="utf-8")
    assert "def desk_report(" in src                                            # the desk report's own gate
    assert src.count('"EXP-DESK"') >= 3                                         # the action, the document hook / list condition, the route guard
    assert src.count('"EXP-DESK-REPORT"') >= 3
    rep = (PKG / "paris_erp" / "report" / "paris_monthly_branch_expenses" / "paris_monthly_branch_expenses.py").read_text(encoding="utf-8")
    assert "expenses.desk_report(" in rep and "expenses.monthly_report(" not in rep


def test_d119_role_table_leaves_the_decision_to_the_paris_rule():
    # a person the owner grants the desk (a cashier: no expense role) must pass Frappe's role table; the PARIS rule then decides alone.
    # Desk User = every desk (system) user, never a website user; read / create / print / report only, never write / delete / share / export.
    d = _json("paris_branch_expense")
    rows = [p for p in d["permissions"] if p["role"] == "Desk User"]
    assert len(rows) == 1 and rows[0].get("read") and rows[0].get("create"), rows
    assert not any(p["role"] in ("All", "Guest") for p in d["permissions"])
    r = json.loads((PKG / "paris_erp" / "report" / "paris_monthly_branch_expenses" / "paris_monthly_branch_expenses.json").read_text(encoding="utf-8"))
    assert {"Desk User"} <= {x["role"] for x in r["roles"]} and not {"All", "Guest"} & {x["role"] for x in r["roles"]}
