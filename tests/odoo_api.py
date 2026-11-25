"""Odoo external API helper (JSON-RPC) for the throwaway CI instance."""
import json
import urllib.request

URL, DB, USER, PWD = "http://localhost:8069", "evaldb", "admin", "admin"  # CI-only instance, not reachable from outside


def rpc(service, method, *args):
    body = json.dumps({"jsonrpc": "2.0", "method": "call", "id": 1,
                       "params": {"service": service, "method": method, "args": list(args)}}).encode()
    req = urllib.request.Request(URL + "/jsonrpc", body, {"Content-Type": "application/json"})
    res = json.loads(urllib.request.urlopen(req, timeout=900).read())
    if res.get("error"):
        d = res["error"].get("data", res["error"])
        raise RuntimeError((str(d.get("name", "")) + ": " + str(d.get("message", "")) + " | " + str(d.get("debug", ""))[-900:])[:1600])
    return res.get("result")


uid = rpc("common", "authenticate", DB, USER, PWD, {})
assert uid, "login failed"


def x(model, method, *args, **kw):
    return rpc("object", "execute_kw", DB, uid, PWD, model, method, list(args), kw)


def pid(sku):
    return x("product.product", "search", [["default_code", "=", sku]])[0]


def warehouse(name):
    return x("stock.warehouse", "search_read", [["name", "=", name]], fields=["lot_stock_id", "in_type_id", "pos_type_id"])[0]


def onhand(sku, wh_name):
    loc = warehouse(wh_name)["lot_stock_id"][0]
    q = x("stock.quant", "search_read", [["location_id", "=", loc], ["product_id", "=", pid(sku)]], fields=["quantity"])
    return int(sum(r["quantity"] for r in q))
