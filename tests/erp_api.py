"""ERPNext REST API helper for the throwaway CI instance."""
import json
import os

import requests

URL, ABBR, COMPANY = "http://localhost:8080", "TPG", "TEST PARIS GROUP"
S = requests.Session()
ADMIN_PW = os.environ.get("ERP_ADMIN_PW", "admin")   # "admin" on the CI-only instance; the trial passes its own
_login = S.post(URL + "/api/method/login", data={"usr": "Administrator", "pwd": ADMIN_PW}, timeout=60)
if _login.status_code >= 400:
    print(f"INFO erp_api Administrator login refused: HTTP {_login.status_code} {' '.join(_login.text.split())[:400]}", flush=True)
_login.raise_for_status()


def _err(what, r):
    txt = r.text
    try:
        j = r.json()
        txt = str(j.get("exception") or "") + " | " + str(j.get("_server_messages") or "")[:700] + " | " + str(j.get("exc") or "")[-500:]
    except Exception:
        pass
    return RuntimeError(f"{what} -> {r.status_code}: {txt[:1500]}")


def call(method, **data):
    r = S.post(f"{URL}/api/method/{method}", data=data, timeout=900)
    if r.status_code >= 400:
        raise _err(method, r)
    return r.json().get("message")


def _fixture_session(doctype):
    """D-051 RA-11: a POS Profile fixture (it lists cashiers) is the designated owner's act; every other fixture is Administrator's, as before."""
    if doctype == "POS Profile":
        try:
            from owner_fixture import fixture_session
            return fixture_session()
        except ImportError:
            pass
    return S


def insert(doc):
    r = _fixture_session(doc["doctype"]).post(f"{URL}/api/resource/{doc['doctype']}", json=doc, timeout=900)
    if r.status_code >= 400:
        raise _err("insert " + doc["doctype"], r)
    return r.json()["data"]


def get_doc(doctype, name):
    r = S.get(f"{URL}/api/resource/{doctype}/{name}", timeout=120)
    if r.status_code >= 400:
        raise _err(f"get {doctype} {name}", r)
    return r.json()["data"]


def get_list(doctype, fields, filters=None, parent=None):
    args = {"doctype": doctype, "fields": json.dumps(fields), "limit_page_length": 0}
    if filters:
        args["filters"] = json.dumps(filters)
    if parent:
        args["parent"] = parent
    return call("frappe.client.get_list", **args)


def wh(name):
    return f"{name} - {ABBR}"


def onhand(sku, wh_name):
    b = get_list("Bin", ["actual_qty"], {"item_code": sku, "warehouse": wh(wh_name)})
    return int(b[0]["actual_qty"]) if b else 0
