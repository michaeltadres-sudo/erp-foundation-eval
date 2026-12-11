"""F31 DAMAGED / DEFECTIVE GOODS (D-086). Pure-Python tests (no Frappe, standard library only, as the paris-features unit job):
  python3 -m pytest -v tests/paris/test_damaged_logic.py
- paris_erp/damaged_logic.py: quantities, prices and reasons; the photo (read from its own bytes, stored under a random token name); file paths
  however they are written; the owner's damaged-warehouse setting (never a sellable POS warehouse); the ledger figures (read from the stock
  ledger, never typed); closed periods; the one-time decision and its seal (a change in the database is seen); the open supplier claims that
  F13 / F14 will read; the monthly report (values only when asked); the supplier notice text (no value).
Plus static checks of the wiring (doctypes, permissions, settings, hooks, D-097 actions). Written first; they fail until the code exists.
The runtime proof on a real site is tests/paris/f31_runtime_attacks.py."""
import ast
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
from paris_erp import damaged_logic as L  # noqa: E402

KEY = "k" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 200
HEIC = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 200


# ---------------------------------------------------------------- typed values
@pytest.mark.parametrize("v,want", [(1, 1), (3.0, 3), ("7", 7), (" 12 ", 12), (L.MAX_QTY, L.MAX_QTY)])
def test_qty_whole_positive(v, want):
    assert L.check_qty(v) == want


@pytest.mark.parametrize("v", [0, -1, 1.5, "1.5", "x", None, True, False, L.MAX_QTY + 1, float("nan"), float("inf"), "", [], {}])
def test_qty_refused(v):
    with pytest.raises(ValueError):
        L.check_qty(v)


@pytest.mark.parametrize("v,want", [(10, 10.0), ("99.999", 100.0), (0.01, 0.01), (L.MAX_PRICE, L.MAX_PRICE)])
def test_price_positive(v, want):
    assert L.check_price(v) == want


@pytest.mark.parametrize("v", [0, -5, "abc", None, True, float("nan"), L.MAX_PRICE + 1, ""])
def test_price_refused(v):
    with pytest.raises(ValueError):
        L.check_price(v)


def test_reasons_fixed_list_and_arabic():
    assert set(L.REASONS) == {"Factory defect", "Store damage", "Customer return defect", "Theft found"}
    assert all(L.REASON_AR[r] for r in L.REASONS)
    for r in L.REASONS:
        assert L.check_reason(r) == r
    for bad in ("factory defect", "", None, "Other", "Store damage "):
        with pytest.raises(ValueError):
            L.check_reason(bad)


def test_text_minimum():
    assert L.check_text("  written off: torn  ") == "written off: torn"
    for bad in (None, "", "short", 12345, "         x"):
        with pytest.raises(ValueError):
            L.check_text(bad)
    assert len(L.check_text("y" * 5000)) == 1000


def test_decisions_and_statuses():
    assert L.DECISIONS == ("Claim from supplier", "Sell as defective", "Write off")
    assert set(L.STATUS_OF.values()) | {L.OPEN} == set(L.STATUSES)
    assert all(L.STATUS_AR[s] for s in L.STATUSES)
    with pytest.raises(ValueError):
        L.check_decision("Delete")


def test_month_range():
    assert L.month_range("2026-12") == (dt.date(2026, 12, 1), dt.date(2026, 12, 31))
    assert L.month_range("2028-02") == (dt.date(2028, 2, 1), dt.date(2028, 2, 29))
    assert L.month_range("2026-11") == (dt.date(2026, 11, 1), dt.date(2026, 11, 30))
    for bad in ("2026-13", "2026-1", "26-12", "", None, "2026-12-01", "1999-01"):
        with pytest.raises(ValueError):
            L.month_range(bad)


# ---------------------------------------------------------------- the photo
@pytest.mark.parametrize("content,kind", [(JPG, "jpg"), (PNG, "png"), (WEBP, "webp"), (HEIC, "heic")])
def test_image_kind_from_bytes(content, kind):
    assert L.image_kind(content) == kind


@pytest.mark.parametrize("content", [b"", None, "text", b"\xff\xd8\xff", b"%PDF-1.7" + b"\x00" * 200, b"<html>" + b"x" * 200,
                                     b"PK\x03\x04" + b"\x00" * 200, b"GIF89a" + b"\x00" * 200])
def test_image_kind_refuses_non_images(content):
    with pytest.raises(ValueError):
        L.image_kind(content)


def test_image_too_large():
    with pytest.raises(ValueError):
        L.image_kind(JPG + b"\x00" * L.MAX_PHOTO)


def test_photo_name_token_only():
    t = "a" * 32
    assert L.stored_photo_name("jpg", t) == f"dmg-{t}.jpg"
    assert L.is_photo_name(f"dmg-{t}.jpg")
    for kind, tok in (("exe", t), ("jpg", "A" * 32), ("jpg", "a" * 31), ("jpg", "../" + "a" * 29), ("jpg", None)):
        with pytest.raises(ValueError):
            L.stored_photo_name(kind, tok)
    for bad in (f"dmg-{t}.jpg.php", f"x/dmg-{t}.jpg", "photo.jpg", None, f"dmg-{t}.JPG"):
        assert not L.is_photo_name(bad)


@pytest.mark.parametrize("raw,want", [
    ("/private/files/dmg-a.jpg", "/private/files/dmg-a.jpg"),
    ("/private//files/./dmg-a.jpg", "/private/files/dmg-a.jpg"),
    ("/private/files/x/../dmg-a.jpg?x=1#y", "/private/files/dmg-a.jpg"),
    ("%2Fprivate%2Ffiles%2Fdmg-a.jpg", "/private/files/dmg-a.jpg"),
    ("%252Fprivate%252Ffiles%252Fdmg-a.jpg", "/private/files/dmg-a.jpg"),
    ("https://site.example/private/files/dmg-a.jpg", "/private/files/dmg-a.jpg"),
    ("\\private\\files\\dmg-a.jpg", "/private/files/dmg-a.jpg"),
    ("", ""), (None, ""), ("/", "")])
def test_norm_file_url(raw, want):
    assert L.norm_file_url(raw) == want


def test_is_file_path():
    assert L.is_file_path("/private/files/a.jpg") and L.is_file_path("/files/a.jpg")
    assert not L.is_file_path("/api/resource/File") and not L.is_file_path(None)


# ---------------------------------------------------------------- the owner's damaged warehouse setting
WH = {"BR-A": {"company": "C", "is_group": 0, "disabled": 0}, "DMG-A": {"company": "C", "is_group": 0, "disabled": 0},
      "BR-B": {"company": "C", "is_group": 0, "disabled": 0}, "DMG-X": {"company": "D", "is_group": 0, "disabled": 0},
      "GRP": {"company": "C", "is_group": 1, "disabled": 0}, "OFF": {"company": "C", "is_group": 0, "disabled": 1}}
POS = {"BR-A", "BR-B"}


def test_mapping_ok():
    assert L.mapping_problem("BR-A", "DMG-A", POS, {}, WH) is None
    assert L.mapping_problem("BR-A", "DMG-A", POS, {"DMG-B": "BR-B"}, WH) is None


@pytest.mark.parametrize("branch,damaged,others", [
    ("BR-A", "BR-B", {}),            # a sellable POS warehouse
    ("BR-A", "BR-A", {}),            # the branch itself
    ("DMG-A", "BR-A", {}),           # the "branch" is no POS warehouse
    ("BR-A", "DMG-X", {}),           # another company
    ("BR-A", "GRP", {}),             # a group
    ("BR-A", "OFF", {}),             # disabled
    ("BR-A", "DMG-A", {"DMG-A": "BR-B"}),   # already another branch's damaged warehouse
    ("BR-A", "", {}), ("", "DMG-A", {}),
    ("BR-A", "NOPE", {}),
])
def test_mapping_refused(branch, damaged, others):
    wh = dict(WH)
    wh["NOPE"] = None
    assert L.mapping_problem(branch, damaged, POS, others, {k: v for k, v in wh.items() if v}) is not None


# ---------------------------------------------------------------- ledger figures
def test_moved_value_in_and_out():
    sle = [{"warehouse": "BR-A", "actual_qty": -3, "stock_value_difference": -150},
           {"warehouse": "DMG-A", "actual_qty": 3, "stock_value_difference": 150}]
    assert L.moved_value(sle, "DMG-A", +1) == (3, 150.0)
    assert L.moved_value(sle, "BR-A", -1) == (3, 150.0)
    assert L.rate_of(3, 150) == 50.0 and L.rate_of(0, 10) == 0.0


def test_moved_value_control_fails_when_ledger_is_wrong():
    sle = [{"warehouse": "DMG-A", "actual_qty": 3, "stock_value_difference": 150}]
    with pytest.raises(ValueError):
        L.moved_value(sle, "DMG-A", -1)                 # wrong direction
    with pytest.raises(ValueError):
        L.moved_value(sle, "BR-B", +1)                  # no row of that warehouse
    with pytest.raises(ValueError):
        L.moved_value([dict(sle[0], is_cancelled=1)], "DMG-A", +1)      # a cancelled row is not a movement
    with pytest.raises(ValueError):
        L.moved_value([], "DMG-A", +1)


def test_period_closed():
    d = dt.date(2026, 12, 11)
    p = {"start_date": dt.date(2026, 12, 1), "end_date": dt.date(2026, 12, 31), "disabled": 0, "closed": {"Stock Entry", "Journal Entry"}}
    assert L.period_closed([p], d)
    assert not L.period_closed([dict(p, disabled=1)], d)
    assert not L.period_closed([dict(p, closed={"Journal Entry"})], d)
    assert not L.period_closed([p], dt.date(2027, 1, 1))
    assert not L.period_closed([], d)


# ---------------------------------------------------------------- decision and seal
def lot(**kw):
    x = {"name": "DMG-00001", "status": "Recorded", "company": "C", "item_code": "I1", "qty": 3, "branch": "BR-A", "damaged_warehouse": "DMG-A",
         "supplier": "S1", "reason": "Factory defect", "photo": "/private/files/dmg-" + "a" * 32 + ".jpg", "transfer_entry": "SE-1",
         "valuation_rate": 50, "value": 150, "recorded_by": "u@x", "decision": None, "sell_price": None, "claim_qty": None, "claim_value": None,
         "writeoff_entry": None, "writeoff_value": None, "decided_by": None}
    x.update(kw)
    x["seal"] = L.compute_seal(KEY, x)
    return x


def test_seal_detects_every_sealed_field():
    x = lot()
    assert L.seal_ok(KEY, x)
    for f in L.SEAL_FIELDS:
        y = dict(x)
        y[f] = 99999 if f in L.NUMERIC else "changed"
        assert not L.seal_ok(KEY, y), f
    assert not L.seal_ok("other-key", x)
    assert not L.seal_ok("", x)
    assert not L.seal_ok(KEY, dict(x, seal=""))
    with pytest.raises(ValueError):
        L.compute_seal("", x)


def test_seal_numeric_forms_equal():
    x = lot()
    assert L.seal_ok(KEY, dict(x, qty=3.0, value="150.00"))


def test_decision_once():
    x = lot()
    assert L.decision_problem(x, True, False) is None
    assert L.decision_problem(x, False, False) == "DMG_TAMPERED"
    assert L.decision_problem(x, True, True) == "DMG_DECIDED"
    assert L.decision_problem(lot(status="Written off"), True, False) == "DMG_DECIDED"
    assert L.decision_problem(lot(decision="Write off"), True, False) == "DMG_DECIDED"
    assert L.decision_problem(lot(writeoff_entry="SE-9"), True, False) == "DMG_DECIDED"
    # a decided lot reset to Recorded in the database, its old Recorded seal put back: the audit log still says decided
    assert L.decision_problem(lot(), True, True) == "DMG_DECIDED"


def test_decision_fields():
    x = lot()
    c = L.decision_fields("Claim from supplier", x)
    assert c == {"decision": "Claim from supplier", "status": "Claimed from supplier", "sell_price": None, "claim_qty": 3, "claim_value": 150.0}
    s = L.decision_fields("Sell as defective", x, "75.5")
    assert s["status"] == "To sell as defective" and s["sell_price"] == 75.5 and s["claim_value"] is None
    w = L.decision_fields("Write off", x)
    assert w["status"] == "Written off" and w["sell_price"] is None
    with pytest.raises(ValueError):
        L.decision_fields("Sell as defective", x, 0)
    with pytest.raises(ValueError):
        L.decision_fields("Sell as defective", x)
    with pytest.raises(ValueError):
        L.decision_fields("Write off", x, 10)          # no price on a write-off: the loss is the ledger's figure
    with pytest.raises(ValueError):
        L.decision_fields("Discount", x)


def test_claim_value_is_the_lot_value_not_a_typed_one():
    x = lot(value=123.45)
    assert L.decision_fields("Claim from supplier", x, None)["claim_value"] == 123.45


# ---------------------------------------------------------------- claims for F13 / F14
def test_claim_rows_and_totals():
    lots = [lot(name="D1", status="Claimed from supplier", claim_qty=3, claim_value=150, decided_on="2026-12-02"),
            lot(name="D2", status="Claimed from supplier", supplier="S2", claim_qty=1, claim_value=40, decided_on="2026-12-01"),
            lot(name="D3", status="Written off"), lot(name="D4"),
            lot(name="D5", status="Claimed from supplier", claim_qty=2, claim_value=80.5, decided_on="2026-12-03")]
    rows = L.claim_rows(lots)
    assert [r["lot"] for r in rows] == ["D1", "D5", "D2"]
    assert [r["lot"] for r in L.claim_rows(lots, "S2")] == ["D2"]
    tot = L.claim_totals(rows)
    assert tot == {"S1": {"qty": 5, "value": 230.5, "lots": 2}, "S2": {"qty": 1, "value": 40.0, "lots": 1}}
    assert L.claim_rows([]) == [] and L.claim_totals([]) == {}


# ---------------------------------------------------------------- the report
def test_report_values_only_when_asked():
    lots = [lot(name="D1", qty=2, value=100), lot(name="D2", qty=1, value=30, reason="Store damage"),
            lot(name="D3", qty=4, value=200, branch="BR-B", supplier="S2", status="Written off")]
    q = L.report(lots, False)
    assert q["total"] == {"qty": 7, "lots": 3} and not q["values_shown"]
    assert all("value" not in r for r in q["rows"])
    assert all("value" not in v for part in ("by_branch", "by_reason", "by_supplier", "by_status") for v in q[part].values())
    v = L.report(lots, True)
    assert v["total"] == {"qty": 7, "lots": 3, "value": 330.0} and v["values_shown"]
    assert v["by_branch"]["BR-A"] == {"qty": 3, "lots": 2, "value": 130.0}
    assert v["by_reason"]["Store damage"]["qty"] == 1
    assert v["by_supplier"]["S2"]["value"] == 200.0
    assert v["by_status"]["Written off"]["lots"] == 1
    assert {(r["branch"], r["reason"], r["supplier"]) for r in v["rows"]} == {("BR-A", "Factory defect", "S1"), ("BR-A", "Store damage", "S1"),
                                                                               ("BR-B", "Factory defect", "S2")}
    assert all(r["reason_ar"] for r in v["rows"])
    assert L.report([], True)["total"] == {"qty": 0, "lots": 0, "value": 0.0}


def test_notice_text_has_no_value():
    t = L.notice_text(lot(value=999.99, valuation_rate=333.33), "TEST Supplier")
    assert "999" not in t and "333" not in t and "I1" in t and "DMG-00001" in t and "عيب صناعة" in t
    assert len(L.notice_text(lot(item_code="x" * 3000), "s")) <= 1000


# ---------------------------------------------------------------- static wiring
def _json(name):
    return json.loads((DOCTYPES / name / f"{name}.json").read_text())


def test_lot_doctype():
    d = _json("paris_damaged_lot")
    assert d["name"] == "PARIS Damaged Lot" and d["module"] == "PARIS ERP"
    assert d.get("track_changes", 0) == 0          # Version rows would hold the whole lot, readable by a System Manager
    f = {x["fieldname"]: x for x in d["fields"]}
    for k in ("item_code", "qty", "branch", "damaged_warehouse", "supplier", "reason", "photo", "status", "transfer_entry", "valuation_rate", "value",
              "decision", "sell_price", "claim_qty", "claim_value", "writeoff_entry", "writeoff_value", "decided_by", "decided_on", "seal"):
        assert k in f, k
    assert f["reason"]["options"].split("\n") == list(L.REASONS)
    assert f["status"]["options"].split("\n") == list(L.STATUSES)
    for k in ("valuation_rate", "value", "claim_value", "writeoff_value"):
        assert f[k].get("permlevel") == 1, k             # values: cost readers only
    level1 = {p["role"] for p in d["permissions"] if p.get("permlevel") == 1 and p.get("read")}
    assert "PARIS Branch Manager" not in level1 and "PARIS Cashier" not in level1
    assert not any(p.get(x) for p in d["permissions"] for x in ("write", "create", "delete", "share", "import", "submit", "cancel", "amend"))
    assert f["seal"].get("hidden") and f["seal"].get("permlevel") == 1


def test_setting_doctype():
    d = _json("paris_damaged_warehouse")
    assert d["name"] == "PARIS Damaged Warehouse" and d.get("track_changes", 0) == 0
    f = {x["fieldname"]: x for x in d["fields"]}
    assert {"branch", "damaged_warehouse", "reason"} <= set(f)
    assert f["branch"]["options"] == "Warehouse" and f["damaged_warehouse"]["options"] == "Warehouse"


def test_settings_fields_owner_level():
    d = _json("paris_settings")
    f = {x["fieldname"]: x for x in d["fields"]}
    for k in ("damaged_loss_account", "damaged_supplier_notice"):
        assert f[k].get("permlevel") == 1, k
    assert str(f["damaged_supplier_notice"].get("default", "0")) == "0"       # supplier notices off by default


def _hooks():
    return (PKG / "hooks.py").read_text()


def test_hooks_wired():
    h = _hooks()
    for s in ('permission_query_conditions["PARIS Damaged Lot"]', 'has_permission["PARIS Damaged Lot"]', "paris_erp.damaged.guard_file",
              "paris_erp.damaged.guard_share", "paris_erp.damaged.before_request", "paris_erp.damaged.after_auth", "paris_erp.damaged.q_version",
              "paris_erp.damaged.guard_ledger", "paris_erp.damaged.guard_pos_profile", "paris_erp.damaged.guard_sale",
              "paris_erp.permission_rules.flush_asks", "paris_erp.damaged.q_file", "paris_erp.damaged.file_permission"):
        assert s in h, s
    b = (PKG / "branch.py").read_text()
    assert "damaged.sanctioned(doc, method)" in b         # the one sanctioned path through the branch stock guard


def _module():
    return ast.parse((PKG / "damaged.py").read_text())


def test_actions_defaults():
    src = (PKG / "damaged.py").read_text()
    tree = _module()
    acts = None
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "ACTIONS" for t in n.targets):
            acts = n.value
    assert acts is not None
    keys = [k.value for k in acts.keys]
    assert set(keys) >= {"DMG-RECORD", "DMG-VIEW", "DMG-DECIDE", "DMG-WRITEOFF", "DMG-SETTINGS", "DMG-REPORT", "DMG-NOTIFY"}
    owner_only = {k.value for k, v in zip(acts.keys, acts.values) if isinstance(v, ast.Tuple) and not v.elts}
    assert {"DMG-DECIDE", "DMG-WRITEOFF", "DMG-SETTINGS", "DMG-NOTIFY"} <= owner_only
    assert "PR.require" in src and "_owner_gate" in src


def test_whitelisted_methods_gated():
    tree = _module()
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and any("whitelist" in ast.unparse(d) for d in n.decorator_list):
            body = ast.unparse(n)
            assert "has_permission(" in body or "_gate(" in body, n.name      # has_permission: the D-097 gate (PR.require)
            assert "allow_guest" not in ast.unparse(n.decorator_list[0])


def test_no_item_price_written():
    src = (PKG / "damaged.py").read_text()
    assert '"Item Price"' not in src and "'Item Price'" not in src       # nothing changes prices automatically
    assert "frappe.sendmail" not in src and "requests." not in src          # nothing is sent


# ---------------------------------------------------------------- review fixes (independent review of 11 Dec): stock never leaves the damaged
# warehouse without a lot, values never at level 1 for a Stock Manager, hooks appended (not assigned), one loss account per company
def test_stock_sides_stock_entry():
    doc = {"from_warehouse": "DA", "to_warehouse": None, "items": [{"s_warehouse": None, "t_warehouse": "WA"}, {"s_warehouse": "DB", "t_warehouse": None}]}
    src, tgt = L.stock_sides("Stock Entry", doc)
    assert src == {"DA", "DB"} and tgt == {"WA"}


def test_stock_sides_reconciliation_is_both():
    src, tgt = L.stock_sides("Stock Reconciliation", {"items": [{"warehouse": "DA"}, {"warehouse": ""}]})
    assert src == tgt == {"DA"}


@pytest.mark.parametrize("dt", ["Delivery Note", "Sales Invoice", "POS Invoice"])
def test_stock_sides_sale_and_return(dt):
    base = {"update_stock": 1, "set_warehouse": "S", "items": [{"warehouse": "DA", "target_warehouse": "T"}]}
    src, tgt = L.stock_sides(dt, dict(base))
    assert src == {"S", "DA"} and tgt == {"T"}
    src, tgt = L.stock_sides(dt, dict(base, is_return=1))
    assert src == {"T"} and tgt == {"S", "DA"}


def test_stock_sides_invoice_without_stock_moves_nothing():
    assert L.stock_sides("Sales Invoice", {"update_stock": 0, "items": [{"warehouse": "DA"}]}) == (set(), set())
    assert L.stock_sides("Purchase Invoice", {"update_stock": 0, "items": [{"warehouse": "DA"}]}) == (set(), set())


@pytest.mark.parametrize("dt", ["Purchase Receipt", "Purchase Invoice"])
def test_stock_sides_purchase_return_is_a_source(dt):
    doc = {"update_stock": 1, "is_return": 1, "items": [{"warehouse": "DA", "rejected_warehouse": "R"}]}
    src, tgt = L.stock_sides(dt, doc)
    assert src == {"DA", "R"} and not tgt
    src, tgt = L.stock_sides(dt, dict(doc, is_return=0))
    assert tgt == {"DA", "R"} and not src


def test_stock_sides_unknown_doctype():
    assert L.stock_sides("Material Request", {"items": [{"warehouse": "DA"}]}) == (set(), set())


ACC = {"company": "C", "is_group": 0, "root_type": "Expense", "disabled": 0, "account_type": ""}


@pytest.mark.parametrize("acc", [ACC, dict(ACC, account_type="Expense Account"), dict(ACC, account_type="Indirect Expense"),
                                 dict(ACC, account_type="Stock Adjustment")])
def test_loss_account_accepted(acc):
    assert L.loss_account_problem(acc, "C") is None
    assert L.loss_account_problem(acc) is None


@pytest.mark.parametrize("acc", [None, dict(ACC, company="Other"), dict(ACC, is_group=1), dict(ACC, disabled=1), dict(ACC, root_type="Asset"),
                                 dict(ACC, account_type="Bank"), dict(ACC, account_type="Cash"), dict(ACC, account_type="Payable"),
                                 dict(ACC, account_type="Receivable"), dict(ACC, account_type="Stock"), dict(ACC, account_type="Tax")])
def test_loss_account_refused(acc):
    assert L.loss_account_problem(acc, "C")


def test_loss_account_without_company_still_checks_the_rest():
    assert L.loss_account_problem(dict(ACC, account_type="Bank"))
    assert L.loss_account_problem(dict(ACC, company="Other")) is None


SELL = {"name": "DMG-1", "status": "To sell as defective", "item_code": "I", "damaged_warehouse": "DA", "company": "C", "qty": 3}


def test_lot_sale_within_the_lot():
    assert L.lot_sale_problem(SELL, 3, 0, {"I"}, {"DA"}, "C", True) is None
    assert L.lot_sale_problem(SELL, 1, 2, {"I"}, {"DA"}, "C", True) is None


@pytest.mark.parametrize("lot,want,sold,items,whs,company,sealed", [
    (None, 1, 0, {"I"}, {"DA"}, "C", True),                                 # no such lot
    (dict(SELL, status="Recorded"), 1, 0, {"I"}, {"DA"}, "C", True),        # not decided "sell as defective"
    (dict(SELL, status="Claimed from supplier"), 1, 0, {"I"}, {"DA"}, "C", True),
    (dict(SELL, status="Written off"), 1, 0, {"I"}, {"DA"}, "C", True),
    (SELL, 4, 0, {"I"}, {"DA"}, "C", True),                                  # more than the lot
    (SELL, 2, 2, {"I"}, {"DA"}, "C", True),                                  # more than what is left
    (SELL, 1, 3, {"I"}, {"DA"}, "C", True),                                  # nothing left
    (SELL, 0, 0, {"I"}, {"DA"}, "C", True),                                  # nothing to sell
    (SELL, 1, 0, {"J"}, {"DA"}, "C", True),                                  # another item
    (SELL, 1, 0, {"I", "J"}, {"DA"}, "C", True),
    (SELL, 1, 0, {"I"}, {"WA"}, "C", True),                                  # not from the lot's damaged warehouse
    (SELL, 1, 0, {"I"}, {"DA", "DB"}, "C", True),
    (SELL, 1, 0, {"I"}, {"DA"}, "Other", True),                              # another company
    (SELL, 1, 0, {"I"}, {"DA"}, "C", False),                                 # seal broken
])
def test_lot_sale_refused(lot, want, sold, items, whs, company, sealed):
    assert L.lot_sale_problem(lot, want, sold, items, whs, company, sealed)


def test_stock_manager_reads_no_value_level():
    d = _json("paris_damaged_lot")
    level1 = {p["role"] for p in d["permissions"] if p.get("permlevel") == 1 and p.get("read")}
    assert "Stock Manager" not in level1          # every Stock Manager is branch-restricted (branch.is_restricted): no values
    assert {"Accounts Manager", "Accounts User"} <= level1


def test_hooks_append_shared_guards():
    import re

    h = _hooks()
    # a plain assignment of a shared key would silently drop another feature's guard at merge (F9 / F11 / DVG touch the same keys)
    for key in ('has_permission["File"]', 'has_permission["Version"]', 'permission_query_conditions["File"]', 'permission_query_conditions["Version"]'):
        assert not re.search(re.escape(key) + r'\s*=\s*"', h), key
    assert not re.search(r'doc_events\.setdefault\("PARIS Settings", \{\}\)\["validate"\]\s*=\s*"', h)
    for s in ("paris_erp.damaged.guard_stock_source", "paris_erp.damaged.loss_permission", "paris_erp.damaged.q_loss"):
        assert s in h, s


def test_hooks_runtime_shape():
    """hooks.py executed as Frappe imports it (frappe stubbed): the shared keys hold lists that keep every earlier guard."""
    import types

    fake = types.ModuleType("frappe")
    fake._ = lambda s: s
    saved = sys.modules.get("frappe")
    sys.modules["frappe"] = fake
    try:
        ns = {"__name__": "paris_erp.hooks", "__file__": str(PKG / "hooks.py")}
        try:
            exec(compile((PKG / "hooks.py").read_text(), str(PKG / "hooks.py"), "exec"), ns)
        except ImportError as e:
            pytest.skip(f"hooks.py imports {e}")
    finally:
        if saved is not None:
            sys.modules["frappe"] = saved
        else:
            sys.modules.pop("frappe", None)
    pqc, hp, de = ns["permission_query_conditions"], ns["has_permission"], ns["doc_events"]
    assert isinstance(pqc["File"], list) and "paris_erp.branch.q_file" in pqc["File"] and "paris_erp.damaged.q_file" in pqc["File"]
    assert isinstance(hp["File"], list) and "paris_erp.damaged.file_permission" in hp["File"]
    assert isinstance(pqc["Version"], list) and "paris_erp.damaged.q_version" in pqc["Version"]
    assert isinstance(hp["Version"], list) and "paris_erp.damaged.version_permission" in hp["Version"]
    assert isinstance(de["PARIS Settings"]["validate"], list) and "paris_erp.damaged.validate_settings" in de["PARIS Settings"]["validate"]
    for doctype in ("Sales Invoice", "POS Invoice"):
        for ev in ("before_validate", "validate", "before_submit"):
            assert de[doctype][ev][0] == "paris_erp.damaged.guard_sale", (doctype, ev)
    for doctype in ("Stock Entry", "Stock Reconciliation", "Delivery Note", "Purchase Receipt", "Purchase Invoice"):
        for ev in ("before_validate", "validate", "before_submit", "before_cancel"):
            assert "paris_erp.damaged.guard_stock_source" in de[doctype][ev], (doctype, ev)
    # the ledger guard answers a cancel of a lot's own entry first (its code DMG_LEDGER is what the older checks expect)
    ce = de["Stock Entry"]["before_cancel"]
    assert ce.index("paris_erp.damaged.guard_ledger") < ce.index("paris_erp.damaged.guard_stock_source")
    assert "paris_erp.damaged.guard_sale" in de["Sales Invoice"]["before_cancel"]


def test_sale_row_names_its_lot():
    rows = json.loads((PKG / "fixtures" / "custom_field.json").read_text())
    f = [r for r in rows if r.get("dt") == "Sales Invoice Item" and r.get("fieldname") == "paris_damaged_lot"]
    assert len(f) == 1 and f[0]["fieldtype"] == "Link" and f[0]["options"] == "PARIS Damaged Lot" and f[0].get("no_copy") == 1


def test_loss_account_doctype():
    d = _json("paris_damaged_loss_account")
    assert d["name"] == "PARIS Damaged Loss Account" and d.get("track_changes", 0) == 0 and d["autoname"] == "field:company"
    f = {x["fieldname"]: x for x in d["fields"]}
    assert f["company"]["options"] == "Company" and f["company"].get("unique") and f["loss_account"]["options"] == "Account"
    assert "reason" in f
    src = (PKG / "damaged.py").read_text()
    assert "LOSS_DT" in src and "def set_loss_account" in src
