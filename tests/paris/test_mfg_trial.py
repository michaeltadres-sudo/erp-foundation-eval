"""MFG-TRIAL (MFG-1 study step 2, the owner's Dec 26 ask to keep building what was held; lab and fake data only): ONE BELLA model made in
ERPNext's own manufacturing (BOM, Work Order, the stock entries), with the stage labour in the cost of a piece taken from the owner's piece
rates (PIECE-1). paris_erp.manufacturing.draft_bom: owner only (the rates are pay, read like a salary), never a D-036 account; it writes a
DRAFT BOM (the owner looks and submits it in ERPNext): the materials he lists, and as its labour per piece the sum of the month's rates of
the stages he lists (the model's own, else the stage's; ERPNext's "operating cost per piece", so no workstations and no job cards); a stage
with no rate is refused, not costed at 0. Runtime (bench console):
tests/paris/mfg_trial_runtime_attacks.py runs the whole flow and checks the finished piece's cost = materials + labour, through our stock guards."""
import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"


def _logic():
    s = importlib.util.spec_from_file_location("mfl", APP / "manufacturing_logic.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


RATES = [{"operation": "CUT", "item": None, "rate": 1.5, "from_month": "2027-01"},
         {"operation": "SEW", "item": None, "rate": 4, "from_month": "2027-01"},
         {"operation": "SEW", "item": "M1", "rate": 6, "from_month": "2027-01"},
         {"operation": "IRON", "item": None, "rate": 1, "from_month": "2027-03"}]


def test_one_operation_per_stage_at_the_rate_of_the_month():
    L = _logic()
    rows, missing = L.piece_operations(RATES, ["CUT", "SEW", "IRON"], "M1", "2027-02")
    assert missing == ["IRON"]                                      # no rate yet in February
    assert rows == [{"operation": "CUT", "cost_per_unit": 1.5}, {"operation": "SEW", "cost_per_unit": 6.0}]      # the model's own rate first
    rows, missing = L.piece_operations(RATES, ["SEW", "SEW"], "M2", "2027-03")
    assert missing == [] and [r["cost_per_unit"] for r in rows] == [4.0]        # a stage once


def test_the_cost_of_a_piece():
    L = _logic()
    assert L.cost_per_piece([{"qty": 2.5, "rate": 40}, {"qty": 1, "rate": 3}], [{"cost_per_unit": 1.5}, {"cost_per_unit": 6}]) == {
        "materials": 103.0, "labour": 7.5, "total": 110.5}


def test_a_material_list_is_checked():
    L = _logic()
    assert L.materials_problem([{"item_code": "F", "qty": 2.5}]) is None
    for bad in ([], [{"item_code": "F", "qty": 0}], [{"item_code": "", "qty": 1}], [{"item_code": "F", "qty": "x"}], "nope", [{"item_code": "F", "qty": -1}],
                [{"item_code": "F", "qty": 1}] * 101):
        assert L.materials_problem(bad) == "BAD_PAYLOAD", bad


def test_the_server_rules():
    s = (APP / "manufacturing.py").read_text(encoding="utf-8")
    d = s[s.index("def draft_bom("):]
    assert '@frappe.whitelist(methods=["POST"])\ndef draft_bom(' in s
    assert "_is_owner(user)" in d and "OWNER_ONLY" in d and "_d036(" in d
    assert "NO_RATE" in d and "L.piece_operations(" in d and "L.materials_problem(" in d
    assert '"with_operations": 0' in d and '"fg_based_operating_cost": 1' in d and '"operating_cost_per_bom_quantity": cost["labour"]' in d and "docstatus" not in d.split("insert(")[1][:200] and ".submit()" not in d      # a draft only
    assert "audit_log.log(" in d and "rate" not in d[d.index("audit_log.log("):d.index("audit_log.log(") + 200]   # no amount in the log
    py = (APP / "payroll.py").read_text(encoding="utf-8")
    rr = py[py.index("def refuse_request("):]
    assert "paris_erp.manufacturing" in rr[:1500]                         # D-036 at the route too


def test_review1_the_draft_is_checked_like_erpnext_would_at_submit():
    """review 1 #1: a fraction of a material counted in whole pieces is refused at the draft (ERPNext refuses it only at submit); #5 #6: no
    infinite or huge quantity, a quantity of 0 refused (never read as 1), a capped list of stages, the company's own currency."""
    L = _logic()
    assert L.materials_problem([{"item_code": "F", "qty": float("inf")}]) == "BAD_PAYLOAD"
    assert L.materials_problem([{"item_code": "F", "qty": 1e7}]) == "BAD_PAYLOAD"
    s = (APP / "manufacturing.py").read_text(encoding="utf-8")
    d = s[s.index("def draft_bom("):]
    assert "must_be_whole_number" in d and "flt(quantity) or 1" not in d and "L.MAX_LINES" in d and "default_currency" in d and "isfinite" in d


def test_ci_has_the_fiscal_years_around_today():
    """From 1 Jan 2027 a posting of today needs the year's fiscal year: the test company's setup makes last, this and next year besides 2026."""
    sh = (ROOT / "scripts/erpnext_setup.sh").read_text(encoding="utf-8")
    assert "TZ=Africa/Cairo date +%Y" in sh and "'doctype': 'Fiscal Year'" in sh and '$((Y - 1)) "$Y" $((Y + 1))' in sh
