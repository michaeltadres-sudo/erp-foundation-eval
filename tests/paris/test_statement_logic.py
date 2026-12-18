"""F11 MONTHLY STATEMENT FOR WHOLESALE CUSTOMERS (D-083, D-094, D-097). Pure-Python tests on paris_erp/statement_logic.py (no Frappe):
  python3 -m pytest -v tests/paris/test_statement_logic.py
plus static checks of the wiring (doctype permissions, hooks, settings, fixtures) read from the files.
Written first; they fail until statement_logic.py and the wiring exist. The runtime proof is tests/paris/f11_runtime_attacks.py.
Design: on the owner's day a Draft batch is generated (one PARIS Customer Statement per customer: figures computed from the ledger, an Arabic
PDF, private); the owner previews and approves it; only then is a PARIS WhatsApp Message queued per customer (status Pending, nothing sent),
carrying that customer's own phone and a copy of that customer's own PDF. Nothing in a batch, a statement, its file or its message changes
after it is written; a regeneration makes a new batch."""
import datetime as dt
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp"
PKG = APP / "paris_erp"
DOCTYPES = PKG / "paris_erp" / "doctype"
sys.path.insert(0, str(APP))
from paris_erp import statement_logic as L  # noqa: E402

D = dt.date
P_FROM, P_TO = D(2026, 11, 1), D(2026, 11, 30)


def row(vt, vno, day, debit=0, credit=0, is_return=0):
    return {"voucher_type": vt, "voucher_no": vno, "posting_date": day, "debit": debit, "credit": credit, "is_return": is_return}


ROWS = [
    row("Sales Invoice", "INV0", D(2026, 10, 5), debit=200),                 # before the period: opening
    row("Payment Entry", "PAY0", D(2026, 10, 20), credit=50),                # before the period: opening
    row("Sales Invoice", "INV1", D(2026, 11, 3), debit=300),
    row("Sales Invoice", "INV1", D(2026, 11, 3), credit=100),                # paid at the invoice (POS payment)
    row("Sales Invoice", "RET1", D(2026, 11, 10), credit=80, is_return=1),   # credit note
    row("Sales Invoice", "RET1", D(2026, 11, 10), debit=20, is_return=1),    # cash paid back on the return
    row("Payment Entry", "PAY1", D(2026, 11, 15), credit=150),
    row("Payment Entry", "REF1", D(2026, 11, 16), debit=10),                 # money paid back to the customer
    row("Journal Entry", "JV1", D(2026, 11, 20), debit=40),                  # e.g. a bounced cheque reversed
    row("Journal Entry", "JV2", D(2026, 11, 21), credit=5),                  # e.g. a write-off
    row("Sales Invoice", "INV9", D(2026, 12, 2), debit=999),                 # after the period: ignored
]


# ---- the figures
def test_figures_from_ledger_rows():
    f = L.figures(ROWS, P_FROM, P_TO)
    assert f == {"opening": 150.0, "invoices": 300.0, "returns": 80.0, "payments": 220.0, "adjustments": 35.0, "closing": 185.0}


def test_closing_equals_ledger_balance_at_period_end():
    f = L.figures(ROWS, P_FROM, P_TO)
    bal = sum(r["debit"] - r["credit"] for r in ROWS if r["posting_date"] <= P_TO)
    assert f["closing"] == round(bal, 2)
    assert f["closing"] == round(f["opening"] + f["invoices"] - f["returns"] - f["payments"] + f["adjustments"], 2)


def test_figures_accept_string_dates_and_text_amounts():
    rows = [dict(r, posting_date=str(r["posting_date"]), debit=str(r["debit"]), credit=str(r["credit"])) for r in ROWS]
    assert L.figures(rows, str(P_FROM), str(P_TO))["closing"] == 185.0


def test_figures_empty_ledger():
    assert L.figures([], P_FROM, P_TO) == {"opening": 0.0, "invoices": 0.0, "returns": 0.0, "payments": 0.0, "adjustments": 0.0, "closing": 0.0}


def test_figures_rounding():
    rows = [row("Sales Invoice", "A", D(2026, 11, 2), debit=0.1), row("Sales Invoice", "B", D(2026, 11, 2), debit=0.2)]
    assert L.figures(rows, P_FROM, P_TO)["closing"] == 0.3


def test_figures_bad_period_refused():
    with pytest.raises(ValueError):
        L.figures(ROWS, P_TO, P_FROM)


def test_worth_a_statement():
    assert L.worth_statement(L.figures(ROWS, P_FROM, P_TO))
    assert not L.worth_statement(L.figures([], P_FROM, P_TO))
    # a customer whose only activity nets to zero inside the period still gets one (he had movements)
    assert L.worth_statement(L.figures([row("Sales Invoice", "A", D(2026, 11, 2), debit=10), row("Payment Entry", "P", D(2026, 11, 3), credit=10)], P_FROM, P_TO))


# ---- the lines of the statement
def test_lines_one_per_voucher_with_running_balance():
    ln = L.lines(ROWS, P_FROM, P_TO, opening=150)
    assert [x["voucher_no"] for x in ln] == ["INV1", "RET1", "PAY1", "REF1", "JV1", "JV2"]
    inv1 = ln[0]
    assert (inv1["debit"], inv1["credit"], inv1["balance"], inv1["kind"]) == (300.0, 100.0, 350.0, "invoice")
    assert ln[1]["kind"] == "return" and ln[2]["kind"] == "payment" and ln[4]["kind"] == "adjustment"
    assert ln[-1]["balance"] == 185.0


# ---- the overdue part
def item(vno, due, out):
    return {"voucher_no": vno, "due_date": due, "outstanding": out}


def test_overdue_invoices_past_due():
    items = [item("INV0", D(2026, 10, 5), 150), item("INV1", D(2026, 11, 3), 120), item("INV2", D(2026, 12, 10), 100)]
    assert L.overdue(items, P_TO, closing=370) == 270.0


def test_overdue_credit_on_account_pays_the_oldest_first():
    items = [item("INV0", D(2026, 10, 5), 150), item("INV1", D(2026, 11, 3), 120), item("INV2", D(2026, 12, 10), 100), item("PAY", None, -50)]
    assert L.overdue(items, P_TO, closing=320) == 220.0


def test_overdue_credit_larger_than_debts():
    items = [item("INV0", D(2026, 10, 5), 150), item("PAY", None, -400)]
    assert L.overdue(items, P_TO, closing=-250) == 0.0


def test_overdue_never_above_closing_nor_negative():
    items = [item("INV0", D(2026, 10, 5), 150), item("INV1", D(2026, 11, 3), 120)]
    assert L.overdue(items, P_TO, closing=100) == 100.0
    assert L.overdue(items, P_TO, closing=-5) == 0.0


def test_overdue_due_on_the_last_day_is_not_overdue():
    assert L.overdue([item("INV", P_TO, 100)], P_TO, closing=100) == 0.0
    assert L.overdue([item("INV", P_TO - dt.timedelta(days=1), 100)], P_TO, closing=100) == 100.0


def test_overdue_debit_without_due_date_counts_from_its_date():
    assert L.overdue([item("JV", D(2026, 11, 2), 40)], P_TO, closing=40) == 40.0


# ---- the period and the schedule
@pytest.mark.parametrize("run,kind,want", [
    (D(2026, 12, 1), "Previous month", (D(2026, 11, 1), D(2026, 11, 30))),
    (D(2026, 1, 1), "Previous month", (D(2025, 12, 1), D(2025, 12, 31))),
    (D(2026, 3, 15), "Previous month", (D(2026, 2, 1), D(2026, 2, 28))),
    (D(2026, 12, 5), "Previous 3 months", (D(2026, 9, 1), D(2026, 11, 30))),
    (D(2026, 2, 1), "Previous 3 months", (D(2025, 11, 1), D(2026, 1, 31))),
    (D(2026, 12, 1), "Last 30 days", (D(2026, 11, 1), D(2026, 11, 30))),
])
def test_period_for(run, kind, want):
    assert L.period_for(run, kind) == want


def test_period_unknown_refused():
    with pytest.raises(ValueError):
        L.period_for(D(2026, 12, 1), "Every day")


@pytest.mark.parametrize("today,day,on,want", [
    (D(2026, 12, 1), 1, True, True), (D(2026, 12, 2), 1, True, False), (D(2026, 12, 1), 1, False, False),
    (D(2026, 2, 28), 28, True, True), (D(2026, 12, 15), 15, 1, True), (D(2026, 12, 15), 15, 0, False),
])
def test_should_run(today, day, on, want):
    assert L.should_run(today, day, on) is want


@pytest.mark.parametrize("bad", [0, 29, 31, -1, "x", 2.5])
def test_day_of_month_range(bad):
    with pytest.raises(ValueError):
        L.day_of_month(bad)


def test_day_of_month_default_and_text():
    assert L.day_of_month(None) == 1 and L.day_of_month("") == 1 and L.day_of_month("5") == 5 and L.day_of_month(28) == 28


def test_period_kind_default():
    assert L.period_kind(None) == "Previous month" and L.period_kind("") == "Previous month"
    with pytest.raises(ValueError):
        L.period_kind("Previous year")


# ---- which customers, whose branch, which phone
def test_select_customers():
    customers = [
        {"name": "A", "customer_group": "G", "flag": "Default", "disabled": 0},
        {"name": "B", "customer_group": "Other", "flag": "Always", "disabled": 0},
        {"name": "C", "customer_group": "G", "flag": "Never", "disabled": 0},
        {"name": "D", "customer_group": "Other", "flag": None, "disabled": 0},
        {"name": "E", "customer_group": "G", "flag": "Default", "disabled": 1},
        {"name": "F", "customer_group": "G-sub", "flag": "", "disabled": 0},
    ]
    assert L.select_customers(customers, {"G", "G-sub"}) == ["A", "B", "F"]
    assert L.select_customers(customers, set()) == ["B"]          # no group chosen: the flagged customers only


@pytest.mark.parametrize("branches,want", [
    (["WH-A", "WH-A"], "WH-A"), (["WH-A", "WH-B"], None), (["WH-A", None], None), ([None], None), ([], None),
])
def test_branch_of_a_customer_is_unique_or_none(branches, want):
    # a statement shows the WHOLE account: it belongs to a branch only when every invoice of the customer was sold in that one branch
    assert L.branch_of(branches) == want


@pytest.mark.parametrize("raw,want", [
    (" +20 100-123 4567 ", "+201001234567"), ("01001234567", "01001234567"), ("abc", None), ("", None), (None, None),
    ("(no phone on file)", None), ("1234", None), ("+20 100 123 4567 ext", None),
])
def test_clean_phone(raw, want):
    assert L.clean_phone(raw) == want


# ---- the message and the PDF
def test_message_text_arabic_without_figures():
    t = L.message_text("شركة النور", P_FROM, P_TO)
    assert "كشف حساب" in t and "شركة النور" in t and "2026-11-01" in t and "2026-11-30" in t
    assert len(t) <= 1000


def test_render_html_arabic_rtl_and_escaped():
    f = L.figures(ROWS, P_FROM, P_TO)
    html = L.render_html({"customer": "CUST-1", "customer_name": "<script>alert(1)</script> النور", "company": "TEST PARIS GROUP",
                          "period_from": P_FROM, "period_to": P_TO, "figures": f, "overdue": 120.5, "currency": "EGP",
                          "lines": L.lines(ROWS, P_FROM, P_TO, f["opening"]), "generated_on": "2026-12-01 06:00"})
    assert 'dir="rtl"' in html and 'lang="ar"' in html
    for label in ("كشف حساب", "الرصيد الافتتاحي", "الفواتير", "المرتجعات", "المدفوعات", "الرصيد الختامي", "المتأخر"):
        assert label in html, label
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "185.00" in html and "120.50" in html and "INV1" in html


def test_figures_hash_binds_customer_period_figures_and_pdf():
    f = L.figures(ROWS, P_FROM, P_TO)
    h = L.figures_hash("C1", P_FROM, P_TO, f, 120.0, "abc")
    assert h == L.figures_hash("C1", str(P_FROM), str(P_TO), dict(f), 120.0, "abc") and len(h) == 64
    assert h != L.figures_hash("C2", P_FROM, P_TO, f, 120.0, "abc")
    assert h != L.figures_hash("C1", P_FROM, P_TO, dict(f, closing=186.0), 120.0, "abc")
    assert h != L.figures_hash("C1", P_FROM, P_TO, f, 121.0, "abc")
    assert h != L.figures_hash("C1", P_FROM, P_TO, f, 120.0, "abd")
    assert h != L.figures_hash("C1", P_FROM, D(2026, 11, 29), f, 120.0, "abc")


# ---- the approval
def st(name, **kw):
    base = {"name": name, "pdf_sha_stored": "x", "pdf_sha_now": "x", "hash_stored": "h", "hash_now": "h"}
    base.update(kw)
    return base


def test_approval_problems():
    assert L.approval_problems("Draft", [st("S1"), st("S2")]) == []
    assert L.approval_problems("Approved", [st("S1")]) == ["NOT_DRAFT"]
    assert L.approval_problems("Superseded", [st("S1")]) == ["NOT_DRAFT"]
    assert L.approval_problems("Draft", []) == ["EMPTY"]
    assert L.approval_problems("Draft", [st("S1", pdf_sha_now=None)]) == ["NO_PDF:S1"]
    assert L.approval_problems("Draft", [st("S1", pdf_sha_now="y")]) == ["PDF_CHANGED:S1"]
    assert L.approval_problems("Draft", [st("S1", hash_now="g"), st("S2")]) == ["STALE:S1"]


# ---- the owner's settings
def test_settings_changes_with_defaults():
    # D-072: review (Fable) F11 asked that a fresh install starts with the statements OFF and a blank value reads as off; this test's expected
    # default for statements_enabled moved from 1 to 0 for that reason (the comparison itself is unchanged).
    before = {"statements_enabled": None, "statement_day": None, "statement_period": None, "statement_customer_group": None}
    assert L.settings_changes(before, {"statements_enabled": 0, "statement_day": 1, "statement_period": "Previous month",
                                       "statement_customer_group": ""}) == {}
    ch = L.settings_changes(before, {"statements_enabled": "1", "statement_day": "5", "statement_period": "Last 30 days",
                                     "statement_customer_group": " Wholesale "})
    assert ch == {"statements_enabled": [0, 1], "statement_day": [1, 5], "statement_period": ["Previous month", "Last 30 days"],
                  "statement_customer_group": [None, "Wholesale"]}


# ---- D-097 actions and their defaults
def test_actions_and_defaults():
    assert set(L.ACTIONS) == {"STM-VIEW", "STM-GENERATE", "STM-APPROVE"}
    assert set(L.ACTIONS["STM-VIEW"]) == {"Accounts Manager", "Accounts User", "PARIS Branch Manager"}
    assert set(L.ACTIONS["STM-GENERATE"]) == {"Accounts Manager", "Accounts User"}
    assert L.ACTIONS["STM-APPROVE"] == ()            # the owner only, unless he grants it to a person
    assert "PARIS Cashier" not in sum(L.ACTIONS.values(), ())


# ---------------------------------------------------------------- static wiring
def _doctype(folder):
    return json.loads((DOCTYPES / folder / f"{folder}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("folder", ["paris_statement_batch", "paris_customer_statement"])
def test_doctypes_are_server_written_only(folder):
    d = _doctype(folder)
    for p in d["permissions"]:
        for right in ("write", "create", "delete", "submit", "cancel", "amend", "import", "share", "set_user_permissions"):
            assert not p.get(right), (p["role"], right)
    roles = {p["role"] for p in d["permissions"] if p.get("read")}
    assert "PARIS Cashier" not in roles and "Accounts Manager" in roles
    assert (DOCTYPES / folder / f"{folder}.py").exists()


def test_statement_fields():
    names = {f["fieldname"]: f for f in _doctype("paris_customer_statement")["fields"]}
    for f in ("batch", "customer", "customer_name", "branch", "company", "period_from", "period_to", "opening_balance", "invoices", "returns",
              "payments", "adjustments", "closing_balance", "overdue_amount", "phone", "pdf", "pdf_file", "pdf_sha256", "figures_hash",
              "whatsapp_message", "message_text", "status"):
        assert f in names, f
    assert names["batch"]["options"] == "PARIS Statement Batch" and names["whatsapp_message"]["options"] == "PARIS WhatsApp Message"
    assert names["pdf_file"]["options"] == "File"


def test_whatsapp_message_carries_the_statement():
    names = {f["fieldname"]: f for f in _doctype("paris_whatsapp_message")["fields"]}
    for f in ("paris_statement", "paris_customer", "paris_attachment"):
        assert f in names and names[f].get("read_only") == 1, f
    assert names["paris_statement"]["options"] == "PARIS Customer Statement"
    assert names["status"]["options"].split("\n")[0] == "Pending"


def test_settings_fields_owner_level():
    names = {f["fieldname"]: f for f in _doctype("paris_settings")["fields"]}
    for f in ("statements_enabled", "statement_day", "statement_period", "statement_customer_group"):
        assert f in names and names[f].get("permlevel") == 1, f
    assert names["statement_period"]["options"].split("\n") == list(L.PERIODS)
    assert names["statement_customer_group"]["options"] == "Customer Group"


def test_customer_flag_fixture():
    rows = json.loads((PKG / "fixtures" / "custom_field.json").read_text(encoding="utf-8"))
    f = [r for r in rows if r["dt"] == "Customer" and r["fieldname"] == "paris_monthly_statement"]
    assert f and f[0]["fieldtype"] == "Select" and f[0]["options"].split("\n") == ["Default", "Always", "Never"]


def test_hooks_wiring():
    h = (PKG / "hooks.py").read_text(encoding="utf-8")
    for s in ("paris_erp.statements.scheduled", "paris_erp.statements.q_statement", "paris_erp.statements.statement_permission",
              "paris_erp.statements.q_batch", "paris_erp.statements.guard_file", "paris_erp.statements.guard_whatsapp",
              "paris_erp.statements.refuse_request", "paris_erp.statements.validate_settings", "paris_erp.statements.validate_customer",
              "paris_erp.permission_rules.flush_asks", "paris_erp.statements.q_whatsapp", "paris_erp.statements.q_file"):
        assert s in h, s


def test_install_defaults_and_permission_rules():
    assert "statement_logic" in (PKG / "install.py").read_text(encoding="utf-8")
    # D-072: the default of statements_enabled moved from 1 to 0 (review Fable F11: OFF on a fresh install, the owner switches it on)
    assert L.DEFAULTS == {"statements_enabled": 0, "statement_day": 1, "statement_period": "Previous month"}
    pr = (PKG / "permission_rules.py").read_text(encoding="utf-8")
    assert "def decide(" in pr and "def require(" in pr
    assert (DOCTYPES / "paris_permission_rule" / "paris_permission_rule.json").exists()


# ---------------------------------------------------------------- review (Fable) of F11: fixes, tests first
def test_fresh_install_off_and_blank_reads_off():
    assert L._setting("statements_enabled", None) == 0 and L._setting("statements_enabled", "") == 0
    assert L._setting("statements_enabled", "junk") == 0 and L._setting("statements_enabled", "1") == 1
    inst = (PKG / "install.py").read_text(encoding="utf-8")
    assert 'set_single_value(SETTINGS, "statement_customer_group"' not in inst      # no wholesale group chosen for the owner
    assert '"wholesale" in' not in inst


@pytest.mark.parametrize("today,day,on,want", [
    (D(2026, 12, 1), 1, 1, D(2026, 12, 1)), (D(2026, 12, 9), 5, 1, D(2026, 12, 5)),        # a missed day is caught up later in the month
    (D(2026, 12, 4), 5, 1, None), (D(2026, 12, 9), 5, 0, None), (D(2026, 12, 9), 5, None, None), (D(2026, 12, 9), 5, "", None),
    (D(2027, 1, 31), 28, 1, D(2027, 1, 28)),
])
def test_schedule_date_catches_up_a_missed_day(today, day, on, want):
    assert L.schedule_date(today, day, on) == want


def test_schedule_period_fixed_by_the_scheduled_day():
    # a catch-up run on the 9th makes the batch of the day (the 5th), so "Last 30 days" is the same period whichever day it runs
    assert L.period_for(L.schedule_date(D(2026, 12, 9), 5, 1), "Last 30 days") == L.period_for(D(2026, 12, 5), "Last 30 days")


CANCELLED = [row("Sales Invoice", "INVC", D(2026, 11, 4), debit=500), row("Sales Invoice", "INVC", D(2026, 11, 6), credit=500)]
for _r in CANCELLED:
    _r["is_cancelled"] = 1


def test_cancelled_invoice_is_not_in_the_figures_nor_the_lines():
    assert L.figures(ROWS + CANCELLED, P_FROM, P_TO) == L.figures(ROWS, P_FROM, P_TO)
    assert "INVC" not in {ln["voucher_no"] for ln in L.lines(ROWS + CANCELLED, P_FROM, P_TO, 150)}


def test_unallocated_advance_counts_as_payment_and_pays_the_oldest_debt():
    rows = [row("Sales Invoice", "INVA", D(2026, 10, 1), debit=100), row("Payment Entry", "ADV1", D(2026, 11, 5), credit=60),
            row("Sales Invoice", "INVB", D(2026, 11, 10), debit=80)]
    f = L.figures(rows, P_FROM, P_TO)
    assert f == {"opening": 100.0, "invoices": 80.0, "returns": 0.0, "payments": 60.0, "adjustments": 0.0, "closing": 120.0}
    items = [{"voucher_no": "INVA", "due_date": D(2026, 10, 15), "outstanding": 100}, {"voucher_no": "INVB", "due_date": D(2026, 12, 10), "outstanding": 80},
             {"voucher_no": "ADV1", "due_date": D(2026, 11, 5), "outstanding": -60}]          # the advance against nothing: credit he holds
    assert L.overdue(items, P_TO, f["closing"]) == 40.0


def test_customer_problems_at_approval():
    ok = {"name": "S1", "disabled": 0, "flag": "Default", "phone_then": "0100", "phone_now": "0100"}
    assert L.customer_problems([ok]) == []
    assert L.customer_problems([dict(ok, disabled=1)]) == ["DISABLED:S1"]
    assert L.customer_problems([dict(ok, flag="Never")]) == ["NEVER:S1"]
    assert L.customer_problems([dict(ok, phone_now="0199")]) == ["PHONE_CHANGED:S1"]
    assert L.customer_problems([dict(ok, phone_then=None, phone_now="0199")]) == ["PHONE_CHANGED:S1"]
    assert L.customer_problems([dict(ok, flag="Always")]) == []


def test_approval_code_names_the_cause():
    assert L.approval_code(["NOT_DRAFT"]) == "NOT_DRAFT"
    assert L.approval_code(["DUPLICATE:STB-1", "STALE:S1"]) == "DUPLICATE"
    assert L.approval_code(["PHONE_CHANGED:S1", "STALE:S2"]) == "STALE"
    assert L.approval_code(["PDF_CHANGED:S1"]) == "STATEMENT_CHANGED" and L.approval_code(["NO_PDF:S1"]) == "STATEMENT_CHANGED"
    assert L.approval_code(["DISABLED:S1"]) == L.approval_code(["NEVER:S1"]) == L.approval_code(["PHONE_CHANGED:S1"]) == "CUSTOMER_CHANGED"
    assert L.approval_code(["PDF_ARABIC:S1"]) == "PDF_ARABIC"


def test_plain_fallback_pdf_cannot_carry_arabic():
    fb = L.FALLBACK_SOURCE + " (HTML renderer unavailable: OSError)"
    assert L.pdf_unreadable(fb, ["عميل الجملة", "TEST PARIS GROUP"])
    assert not L.pdf_unreadable(fb, ["Customer X", "TEST PARIS GROUP"])
    assert not L.pdf_unreadable("PARIS summary only; ERPNext pages unavailable", ["عميل الجملة"])


@pytest.mark.parametrize("url", [
    "/private/files/statement-STM-00001-0a1b2c3d4e5f6a7b.pdf", "/private/files//statement-STM-00001-0a1b2c3d4e5f6a7b.pdf",
    "/private/files/./statement-STM-00001-0a1b2c3d4e5f6a7b.pdf", "/PRIVATE/FILES/Statement-STM-00001-0A1B2C3D4E5F6A7B.PDF",
    "/private/files/x/../statement-STM-00001-0a1b2c3d4e5f6a7b.pdf", "/private//files///statement-STM-00001-0a1b2c3d4e5f6a7b.pdf?fid=1",
    "/private/files/statement%2DSTM-00001-0a1b2c3d4e5f6a7b.pdf", "statement-STM-00001-0a1b2c3d4e5f6a7b.pdf",
])
def test_file_url_variants_normalise_to_one_name(url):
    assert L.file_basename(url) == "statement-stm-00001-0a1b2c3d4e5f6a7b.pdf"
    assert L.looks_like_statement_pdf(url)


def test_ordinary_files_are_not_statement_pdfs():
    for u in ("/private/files/invoice-1.pdf", "/files/statement.pdf", "/private/files/statements-of-stm.pdf", "", None):
        assert not L.looks_like_statement_pdf(u), u


def test_statement_pdf_name_carries_a_random_token():
    a, b = L.pdf_file_name("STM-00001"), L.pdf_file_name("STM-00001")
    assert a != b and a.startswith("statement-STM-00001-") and a.endswith(".pdf") and L.looks_like_statement_pdf(a)
    assert len(a) - len("statement-STM-00001-.pdf") >= 16


def test_company_allowed():
    assert L.company_allowed("PARIS", "PARIS", [], False)
    assert L.company_allowed("paris ", "PARIS", [], False)
    assert not L.company_allowed("OTHER", "PARIS", [], False)
    assert L.company_allowed("OTHER", "PARIS", ["OTHER"], False)
    assert L.company_allowed("OTHER", "PARIS", [], True)          # the owner acts for every company
    assert not L.company_allowed("", "PARIS", [], False)


def test_hook_functions_answer_true_or_false_never_none():
    """Frappe 16.60 (frappe.permissions.has_controller_permissions) AND-s the has_permission hooks: `if not controller_permission: return False`.
    A hook answering None REFUSES, it is not "no opinion". So every F11 hook answers an explicit True (no objection) or False (refused)."""
    import ast
    tree = ast.parse((PKG / "statements.py").read_text(encoding="utf-8"))
    hooks = {"statement_permission", "batch_permission", "whatsapp_permission", "file_permission"}
    seen = set()
    for fn in tree.body:
        if isinstance(fn, ast.FunctionDef) and fn.name in hooks:
            seen.add(fn.name)
            for n in ast.walk(fn):
                if isinstance(n, ast.Return):
                    assert n.value is not None and not (isinstance(n.value, ast.Constant) and n.value.value is None), fn.name
    assert seen == hooks


def test_whatsapp_has_one_hook_branch_rule_first():
    # paris-lab merge (D-072 reason): several features guard the shared doctypes File / Version / PARIS WhatsApp Message, so hooks.py now sets
    # them once as full lists (Frappe runs every hook of a list). The test checks the EVALUATED hooks, which is what Frappe uses.
    import sys
    sys.path.insert(0, str(PKG.parent))
    g = {}
    exec(compile((PKG / "hooks.py").read_text(encoding="utf-8"), "hooks.py", "exec"), g)

    def lst(v):
        return [v] if isinstance(v, str) else list(v or [])

    hp = lst(g["has_permission"]["PARIS WhatsApp Message"])
    assert hp[0] == "paris_erp.branch.has_permission" and "paris_erp.statements.whatsapp_permission" in hp     # the branch rule first
    src = (PKG / "statements.py").read_text(encoding="utf-8")
    body = src.split("def whatsapp_permission(", 1)[1].split("\ndef ", 1)[0]
    assert "B.has_permission(" in body and body.index("B.has_permission(") < body.index("paris_statement")


def test_review_fixes_wiring():
    src = (PKG / "statements.py").read_text(encoding="utf-8")
    for s in ("def approval_preview(", "DUPLICATE", "NOT_YOUR_COMPANY", "paris_statement_flag_reason", "L.pdf_file_name(",
              "L.schedule_date(", "def guard_share("):
        assert s in src, s
    h = (PKG / "hooks.py").read_text(encoding="utf-8")
    assert "paris_erp.statements.guard_share" in h
    rows = json.loads((PKG / "fixtures" / "custom_field.json").read_text(encoding="utf-8"))
    assert [r for r in rows if r["dt"] == "Customer" and r["fieldname"] == "paris_statement_flag_reason"]
