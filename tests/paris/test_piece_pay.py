"""PIECE-1 (MFG-1 study, 30 Dec 2026; the owner's Dec 26 ask to keep building what was held, lab and fake data only): PIECE PAY for factory
workers on the PARIS pay sheet. Each worker is paid EITHER by the piece OR by a monthly salary (the owner's rule, by the coordinator from his
earlier words): PARIS Pay Rate carries the pay mode from a month on; a piece worker's salary is 0. The owner sets a rate per piece for each
stage (ERPNext Operation), optionally for one model (Item), from a month on (PARIS Piece Rate: a reason, logged, never deleted; pay, so read
like a salary). A supervisor records each day's pieces per worker and stage (PARIS Production Log: good and defective pieces; never about
himself; only for a worker paid by the piece that month); someone else approves it (the owner, or PROD-APPROVE; never the one who recorded it,
never the worker; decided once, never changed). A defective piece is paid in full, half or not at all: an owner setting (piece_defect_pay,
"None" until he chooses). The monthly sheet adds the piece pay of the approved days at the rate of that month; a stage with no rate pays 0
and is flagged. Nothing is paid or posted. Runtime: tests/paris/payroll_runtime_attacks.py."""
import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
PY = (APP / "payroll.py").read_text(encoding="utf-8")
DTS = APP / "paris_erp/doctype"


def _logic():
    s = importlib.util.spec_from_file_location("pyl", APP / "payroll_logic.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def _fn(name):
    s = PY[PY.index(f"def {name}("):]
    return s[:s.index("\n\n\n")] if "\n\n\n" in s else s


def test_the_defect_setting():
    L = _logic()
    assert L.defect_factor("None") == 0 and L.defect_factor("Half") == 0.5 and L.defect_factor("Full") == 1
    assert L.defect_factor(None) == 0 and L.defect_factor("weird") == 0              # unknown: the careful choice, nothing for a defect
    assert L.DEFECT_PAY == ("None", "Half", "Full")


def test_the_rate_of_a_stage():
    L = _logic()
    rates = [{"operation": "Sewing", "item": None, "rate": 2, "from_month": "2026-10"}, {"operation": "Sewing", "item": None, "rate": 2.5, "from_month": "2026-12"},
             {"operation": "Sewing", "item": "M1", "rate": 3, "from_month": "2026-11"}, {"operation": "Cutting", "item": None, "rate": 1, "from_month": "2027-01"}]
    assert L.piece_rate_for(rates, "Sewing", None, "2026-12") == 2.5
    assert L.piece_rate_for(rates, "Sewing", "M1", "2026-12") == 3                  # the model's own rate first
    assert L.piece_rate_for(rates, "Sewing", "M2", "2026-11") == 2                  # else the stage's
    assert L.piece_rate_for(rates, "Cutting", None, "2026-12") is None              # none yet: flagged, pays 0
    assert L.piece_rate_for(rates, "Sewing", "M1", "2026-10") == 2


def test_the_piece_pay_of_a_month():
    L = _logic()
    rates = [{"operation": "Sewing", "item": None, "rate": 2, "from_month": "2026-12"}]
    logs = [{"employee": "E1", "operation": "Sewing", "item": None, "good_qty": 100, "defective_qty": 10},
            {"employee": "E1", "operation": "Sewing", "item": "M1", "good_qty": 50, "defective_qty": 0},
            {"employee": "E1", "operation": "Ironing", "item": None, "good_qty": 30, "defective_qty": 0},
            {"employee": "E2", "operation": "Sewing", "item": None, "good_qty": 1, "defective_qty": 3}]
    got = L.piece_pay(logs, rates, "2026-12", "Half")
    assert got["E1"]["amount"] == 2 * (100 + 5) + 2 * 50 and got["E1"]["good"] == 180 and got["E1"]["defective"] == 10
    assert got["E1"]["no_rate"] == ["Ironing"]                                          # 30 ironed pieces pay 0 and are flagged
    assert got["E2"]["amount"] == 2 * (1 + 1.5)
    assert L.piece_pay(logs, rates, "2026-12", "None")["E2"]["amount"] == 2 and L.piece_pay(logs, rates, "2026-12", "Full")["E2"]["amount"] == 8


def test_a_log_is_checked():
    L = _logic()
    assert L.log_problem(10, 0) is None and L.log_problem(0, 2) is None
    for good, bad in ((0, 0), (-1, 0), (1, -1), ("x", 0), (1.5, 0), (100001, 0)):
        assert L.log_problem(good, bad) == "BAD_PAYLOAD", (good, bad)


def test_the_net_with_piece_pay():
    L = _logic()
    assert L.net_row(0, 0, 50, 10, 100, piece=1200) == 1140
    assert L.net_row(4000, 100, 0, 0, 0) == 4100                                       # the old call stays the same


def test_the_doctypes():
    rate = json.loads((DTS / "paris_piece_rate/paris_piece_rate.json").read_text(encoding="utf-8"))
    f = {x["fieldname"]: x for x in rate["fields"]}
    assert f["operation"]["options"] == "Operation" and f["operation"].get("reqd") and f["item"]["options"] == "Item" and not f["item"].get("reqd")
    assert {"rate", "from_month", "reason", "set_by", "rate_key"} <= set(f) and f["rate_key"].get("unique")
    log = json.loads((DTS / "paris_production_log/paris_production_log.json").read_text(encoding="utf-8"))
    g = {x["fieldname"]: x for x in log["fields"]}
    assert {"work_date", "employee", "operation", "item", "good_qty", "defective_qty", "status", "recorded_by", "approved_by", "decided_on"} <= set(g)
    assert g["status"]["options"].split("\n") == ["Pending", "Approved", "Rejected"]
    assert not any(x["fieldtype"] in ("Currency",) for x in log["fields"])           # a production day carries no money
    pr = json.loads((DTS / "paris_pay_rate/paris_pay_rate.json").read_text(encoding="utf-8"))
    h = {x["fieldname"]: x for x in pr["fields"]}
    assert h["pay_mode"]["options"].split("\n") == ["Monthly", "Piece"] and h["pay_mode"].get("default") == "Monthly"
    st = json.loads((DTS / "paris_settings/paris_settings.json").read_text(encoding="utf-8"))
    s = {x["fieldname"]: x for x in st["fields"]}
    assert s["piece_defect_pay"]["options"].split("\n") == ["None", "Half", "Full"] and s["piece_defect_pay"].get("default") == "None"
    assert s["piece_defect_pay"].get("permlevel") == 1
    lim = (APP / "limits.py").read_text(encoding="utf-8")
    assert '"piece_defect_pay"' in lim[lim.index("OWNER_SETTINGS_FIELDS += "):]


def test_the_rules_on_the_server():
    vr = _fn("validate_rate")
    assert "pay_mode" in vr and '"Piece"' in vr and "PIECE_HAS_SALARY" in vr               # a piece worker has no monthly salary
    vp = _fn("validate_piece_rate")
    assert "_is_owner(" in vp and "_owner_session(" in vp and "step_up=True" in vp and "RQ.check(" in vp and "rate_key" in vp
    assert "on_trash_locked" in (DTS / "paris_piece_rate/paris_piece_rate.py").read_text(encoding="utf-8")
    assert "on_trash_locked" in (DTS / "paris_production_log/paris_production_log.py").read_text(encoding="utf-8")
    rec = _fn("record_production")
    assert '"PROD-RECORD"' in rec and "SELF" in rec and "NOT_PIECE" in rec and "L.log_problem(" in rec and "FUTURE" in rec
    assert "paris_pay_writing" in rec and "audit_log.log(" in rec
    dec = _fn("decide_production")
    assert '"PROD-APPROVE"' in dec and "for update" in dec and '!= "Pending"' in dec and "SELF" in dec
    assert "recorded_by" in dec and "_emp_users(" in dec                                   # not the one who recorded it, not the worker
    assert "validate_production" in PY and 'doc.flags.get("paris_pay_writing")' in _fn("validate_production")
    assert '"PROD-RECORD": ("Manufacturing Manager", "Manufacturing User")' in PY and '"PROD-APPROVE": ("Manufacturing Manager",)' in PY


def test_the_sheet_adds_the_piece_pay():
    s = _fn("monthly_sheet")
    assert "L.piece_pay(" in s and '"Approved"' in s and "piece_defect_pay" in s and '"piece_pay"' in s and '"piece_no_rate"' in s
    assert "piece=" in s
    L = _logic()
    assert "piece_pay" in L.COLUMNS and L.AR["piece_pay"]


def test_who_reads_piece_rates_and_production_days():
    hooks = (APP / "hooks.py").read_text(encoding="utf-8")
    assert '"PARIS Pay Rate", "PARIS Pay Adjustment", "PARIS Piece Rate"' in hooks                 # a piece rate is pay: read like a salary
    assert 'has_permission["PARIS Production Log"] = "paris_erp.payroll.production_permission"' in hooks
    assert 'permission_query_conditions["PARIS Production Log"] = "paris_erp.payroll.production_query"' in hooks
    pp = _fn("production_permission")
    assert '"PROD-RECORD"' in pp and '"PROD-APPROVE"' in pp and "_can_view(user)" in pp and 'ptype in ("read", "report", "print", "export")' in pp
    rr = _fn("refuse_request")
    assert "PIECE" in rr and "PROD" in rr                                                           # D-036 at the route for both
