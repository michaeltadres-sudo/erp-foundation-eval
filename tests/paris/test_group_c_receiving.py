"""Group C, D-145 item 3: GOODS RECEIVING AT THE BRANCH, QUANTITIES ONLY (desk page paris-goods-receiving, «استلام بضاعة»).
The branch's stock keeper or manager sees the submitted Purchase Orders coming to HIS branch and not fully received, and types what he
counted. Not one price reaches him: the answers carry codes, names, units and quantities only. The count makes a DRAFT Purchase Receipt from
the order (built on the server, line by line, so the prices come from the order) with the counted quantities, logs every
difference from what was still due, and never submits it: the owner or the accountant submits it on the desk. One draft per order at a
time. Runtime: tests/paris/goods_receiving_runtime_attacks.py."""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
GR = (APP / "goods_receiving.py").read_text(encoding="utf-8") if (APP / "goods_receiving.py").exists() else ""
PAGE = APP / "paris_erp/page/paris_goods_receiving"


def test_the_server():
    assert "@frappe.whitelist(methods=[\"GET\"])\ndef pending(" in GR and "@frappe.whitelist(methods=[\"POST\"])\ndef count(" in GR
    # D-072 (29 Dec, review of group C finding 2): the receipt is mapped from the order with ERPNext's own table map and set_missing_values
    # (taxes, discounts, address, linked request carried), run without asking the caller for read / create rights on buying documents
    # (ERPNext's make_purchase_receipt does, and branch staff never get them); never submitted
    assert "get_mapped_doc(" in GR and "ignore_permissions=True" in GR and "set_missing_values" in GR and '"name": "purchase_order_item"' in GR
    assert ".submit(" not in GR and "def sanctioned(" in GR
    for code in ("NOT_A_RECEIVER", "NOT_YOUR_BRANCH", "BUSY", "BAD_PAYLOAD"):
        assert code in GR, code
    assert "keeper_branch(" in GR and "manages_branch(" in GR
    assert "goods_counted" in GR                                  # every count is in the audit log, differences included
    safe = GR[GR.index("SAFE_LINE = "):GR.index("\n", GR.index("SAFE_LINE = "))]
    for bad in ("rate", "amount", "price", "valuation", "total"):
        assert bad not in safe, bad


def test_the_page():
    js = (PAGE / "paris_goods_receiving.js").read_text(encoding="utf-8")
    for m in ("paris_erp.goods_receiving.pending", "paris_erp.goods_receiving.count"):
        assert m in js, m
    assert "frappe.utils.escape_html" in js
    for bad in ("rate", "price", "amount"):
        assert bad not in js.lower().replace("paris_erp", ""), bad
    meta = json.loads((PAGE / "paris_goods_receiving.json").read_text(encoding="utf-8"))
    roles = {r["role"] for r in meta.get("roles", [])}
    assert {"PARIS Branch Manager", "PARIS Stock Keeper"} <= roles and "PARIS Cashier" not in roles


def test_the_screens_and_the_menu():
    import importlib.util
    spec = importlib.util.spec_from_file_location("rsl", APP / "role_screens_logic.py")
    L = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(L)
    assert "paris-goods-receiving" in L.SCOPE[L.MANAGER]["pages"] and "paris-goods-receiving" in L.SCOPE[L.KEEPER]["pages"]
    assert all("paris-goods-receiving" not in L.SCOPE[w]["pages"] for w in (L.CASHIER, L.ACCOUNTANT, L.SALES))
    menu = (APP / "menu_logic.py").read_text(encoding="utf-8")
    i = menu.index('"paris-goods-receiving"')
    line = menu[menu.rfind("\n", 0, i):menu.find("\n", i)]
    assert "(O, M, K)" in line


def test_review_fixes_the_count_rechecks_the_order_and_locks():
    """Review 29 Dec (group C, findings 1, 3): the draft check after the order's lock is a locking read (a plain read keeps the request's old
    snapshot, so two counts at once could both pass); count refuses an order pending() would not list and lines with nothing due; drop-ship
    lines are never offered."""
    busy = GR[GR.index("def _busy("):GR.index("\n\n\n", GR.index("def _busy("))]
    assert "for update" in busy and "lock=" in busy
    c = GR[GR.index("def count("):]
    assert c.index("for update") < c.index("_open_order(") < c.index("_busy(purchase_order, lock=True)")
    assert "NOT_OPEN" in c and 'if x["due"] > 0' in c
    o = GR[GR.index("def _open_order("):GR.index("\n\n\n", GR.index("def _open_order("))]
    for w in ("Closed", "Completed", "On Hold", "per_received"):
        assert w in o, w
    assert "delivered_by_supplier" in GR[GR.index("def _lines("):GR.index("def _busy(")]


def test_review_fixes_the_page_is_a_blind_count():
    """Review 29 Dec (group C, finding 8): the boxes start empty (pressing the button without counting records nothing), Arabic-Indic digits
    are read as numbers, and an empty or unreadable box is refused, never sent as 0."""
    js = (PAGE / "paris_goods_receiving.js").read_text(encoding="utf-8")
    assert 'value="${n(l.due)}"' not in js and 'value=""' in js
    assert "\\u0660-\\u0669" in js and "\\u06f0-\\u06f9" in js and "readCount(" in js and "q === null" in js
    assert "|| 0 }" not in js


def test_review_fixes_staff_hear_no_price_alert_and_no_raw_error():
    """Review 29 Dec (group C, finding 7): saving the draft runs the supplier price watch, whose toast says a line differs from the last
    purchase by more than X%; branch staff get no such toast, and an ERPNext error while making the draft reaches them as a neutral code
    (RECEIPT_NOT_MADE), its text kept in the error log for the owner."""
    c = GR[GR.index("def count("):]
    ins = c[c.index("doc.insert()") - 400:c.index("doc.insert()") + 900]
    assert "RECEIPT_NOT_MADE" in ins and "log_error" in ins and "message_log = []" in ins and "br is not None" in ins


def test_the_mapping_reads_the_supplier_without_the_callers_rights():
    # CI run 52569676256 (12 goods_receiving FAIL lines): ERPNext's set_missing_values reads the supplier with the caller's rights unless the
    # receipt carries ignore_permissions; a branch keeper never reads suppliers
    import pathlib
    s = (pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp/goods_receiving.py").read_text(encoding="utf-8")
    m = s[s.index("def _missing("):]
    m = m[:m.index("\n\n\n")] if "\n\n\n" in m else m
    assert m.index("target.flags.ignore_permissions = True") < m.index("set_missing_values(source, target)")
    assert "}, None, _missing, ignore_permissions=True)" in s
