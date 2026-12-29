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
    # the receipt is built line by line from the order on the server (ERPNext's make_purchase_receipt asks the caller for read / create rights
    # on buying documents, which branch staff never get): each line points at its order line
    assert '"purchase_order_item": it.name' in GR and ".submit(" not in GR and "def sanctioned(" in GR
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
