"""Prepare Odoo Community for the hands-on cashier trial: one shop on branch 1 and one limited cashier account.
Creates no sales and opens no session. Passwords come from CASHIER_PW and ADMIN_PW."""
import json
import os
import urllib.request

from odoo_api import DB, URL, onhand, uid, warehouse, x

PW, ADMIN_PW = os.environ["CASHIER_PW"], os.environ["ADMIN_PW"]


def check(name, actual, want):
    print(f"CHECK trial {name}={'PASS' if actual == want else 'FAIL'} expected={want} actual={actual}", flush=True)


wh = warehouse("TEST-WH-BR1")
cash_j = x("account.journal", "create", {"name": "TEST Cash BR1", "type": "cash", "code": "TCB1"})
bank_j = x("account.journal", "create", {"name": "TEST Card BR1", "type": "bank", "code": "TKB1"})
pm_cash = x("pos.payment.method", "create", {"name": "TEST Cash BR1", "journal_id": cash_j})
pm_card = x("pos.payment.method", "create", {"name": "TEST Card BR1", "journal_id": bank_j})
cfg = x("pos.config", "create", {"name": "TEST POS BR1", "picking_type_id": wh["pos_type_id"][0], "payment_method_ids": [(6, 0, [pm_cash, pm_card])]})
gid = lambda mod, name: x("ir.model.data", "search_read", [["module", "=", mod], ["name", "=", name]], fields=["res_id"])[0]["res_id"]
groups = [gid("base", "group_user"), gid("point_of_sale", "group_pos_user")]
vals = {"name": "TEST Cashier", "login": "cashier", "password": PW}
try:
    cashier = x("res.users", "create", dict(vals, group_ids=[(6, 0, groups)]))
except Exception:  # field name differs between Odoo versions
    cashier = x("res.users", "create", dict(vals, groups_id=[(6, 0, groups)]))


def login(user, pw):
    body = json.dumps({"jsonrpc": "2.0", "method": "call", "params": {"service": "common", "method": "authenticate", "args": [DB, user, pw, {}]}}).encode()
    return json.loads(urllib.request.urlopen(urllib.request.Request(URL + "/jsonrpc", body, {"Content-Type": "application/json"}), timeout=120).read()).get("result")


check("cashier_can_log_in", login("cashier", PW), cashier)
mgr = gid("point_of_sale", "group_pos_manager")
sysg = gid("base", "group_system")
flags = [x("res.users", "has_group", [cashier], g) for g in ("point_of_sale.group_pos_manager", "base.group_system")]
check("cashier_is_not_manager_or_administrator", flags, [False, False])
check("shop_has_two_payment_methods", len(x("pos.config", "read", [cfg], fields=["payment_method_ids"])[0]["payment_method_ids"]), 2)
check("branch_1_stock_untouched", sum(int(q["quantity"]) for q in x("stock.quant", "search_read", [["location_id", "child_of", wh["lot_stock_id"][0]]], fields=["quantity"])), 1060)
x("res.users", "write", [uid], {"password": ADMIN_PW})
check("default_admin_password_refused", bool(login("admin", "admin")), False)
