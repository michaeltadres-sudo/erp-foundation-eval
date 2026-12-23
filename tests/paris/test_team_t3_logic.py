"""TEAM-1 T3 (D-139, design 2.4): the pure grouping rules of the finance and purchasing managers' first checks (paris_erp.team_logic, no Frappe).
FI3 cheques due inside the owner's window, by direction and branch (High when we pay); FI4 overdue customers by branch; FI6 an obligation due
inside its reminder days (High once late). The cards carry counts and amounts only: no customer, supplier or cheque party in a headline."""
import datetime as dt
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import team_logic as L  # noqa: E402

TODAY = dt.date(2026, 12, 22)


def chq(name, direction, branch, amount, date, status="In Hand"):
    return {"name": name, "direction": direction, "branch": branch, "amount": amount, "cheque_date": date, "status": status, "party_name": "Secret Co"}


def test_fi3_cheques_grouped_by_direction_and_branch():
    rows = [chq("C1", "Received", "WA", 1000, dt.date(2026, 12, 20)), chq("C2", "Received", "WA", 500, dt.date(2026, 12, 25)),
            chq("C3", "Issued", "WA", 2000, dt.date(2026, 12, 23)), chq("C4", "Received", "WB", 300, dt.date(2026, 12, 24))]
    g = {(x["direction"], x["branch"]): x for x in L.cheque_groups(rows, TODAY)}
    assert set(g) == {("Received", "WA"), ("Issued", "WA"), ("Received", "WB")}
    a = g[("Received", "WA")]
    assert a["count"] == 2 and a["amount"] == 1500 and a["late"] == 1 and a["names"] == ["C1", "C2"] and a["first"] == dt.date(2026, 12, 20)
    assert a["severity"] == "Medium" and g[("Issued", "WA")]["severity"] == "High"
    assert a["identity"] == "Received|WA"
    assert "Secret" not in L.cheque_headline(a)


def test_fi3_a_cheque_without_branch_has_its_own_group():
    g = L.cheque_groups([chq("C1", "Issued", None, 10, TODAY)], TODAY)
    assert g[0]["identity"] == "Issued|-" and g[0]["branch"] is None


def test_fi4_overdue_customers_by_branch():
    rows = [{"customer": "A", "branch": "WA", "overdue_amount": 1000, "max_days_overdue": 10, "invoices": ["S1", "S2"]},
            {"customer": "B", "branch": "WA", "overdue_amount": 500, "max_days_overdue": 40, "invoices": ["S3"]},
            {"customer": "C", "branch": None, "overdue_amount": 50, "max_days_overdue": 2, "invoices": ["S4"]}]
    g = {x["branch"]: x for x in L.overdue_groups(rows)}
    assert g["WA"]["customers"] == 2 and g["WA"]["amount"] == 1500 and g["WA"]["max_days"] == 40 and g["WA"]["invoices"] == ["S1", "S2", "S3"]
    assert g[None]["identity"] == "-" and g["WA"]["identity"] == "WA"
    assert "A" not in L.overdue_headline(g["WA"]).split()


def test_fi6_obligation_due_inside_its_days_and_late_is_high():
    base = {"name": "OB1", "kind": "Rent", "title": "إيجار الفرع", "branch": "WA", "company": "Co", "amount": 5000, "reminder_days": 0}
    assert L.obligation_due(dict(base, due_date=dt.date(2026, 12, 30)), TODAY, 7) is None            # 8 days ahead, 7 days window
    got = L.obligation_due(dict(base, due_date=dt.date(2026, 12, 29)), TODAY, 7)
    assert got["severity"] == "Medium" and got["days_left"] == 7 and got["identity"] == "OB1|2026-12-29"
    late = L.obligation_due(dict(base, due_date=dt.date(2026, 12, 20)), TODAY, 7)
    assert late["severity"] == "High" and late["days_left"] == -2
    own = L.obligation_due(dict(base, due_date=dt.date(2027, 1, 5), reminder_days=30), TODAY, 7)    # its own days win
    assert own is not None and own["severity"] == "Medium"
    assert L.obligation_due(dict(base, due_date=None), TODAY, 7) is None


def test_fi6_headline_names_the_kind_in_arabic_and_the_date():
    got = L.obligation_due({"name": "OB2", "kind": "Electricity", "title": "كهربا <b>x</b>", "due_date": dt.date(2026, 12, 21), "amount": 0,
                            "reminder_days": 0}, TODAY, 7)
    h = L.obligation_headline(got)
    assert "كهربا" in h and "2026-12-21" in h and "<" not in h


def test_t3_routes_are_fixed_paths():
    for k in ("cheques", "overdue", "obligations"):
        assert L.route(k) and L.route(k).startswith("/") and not L.route(k).startswith("//"), k
