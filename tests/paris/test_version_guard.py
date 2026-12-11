"""DVG (D-098) pure tests of paris_erp/version_guard.py, without Frappe: a minimal stand-in for frappe, paris_erp.owner and paris_erp.blind is put in
sys.modules for the length of each test only. They measure the route guard's reading of a request (path, parameters, names of Version rows), the
query condition and the has_permission hook. The runtime proof on a real site is tests/paris/dvg_runtime_attacks.py."""
import importlib
import pathlib
import sys
import types
from urllib.parse import unquote

import pytest

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
OWNER = "owner@example.com"
VERSIONS = {"v-settings": "PARIS Settings", "v-customer": "Customer"}


class Refused(Exception):
    pass


@pytest.fixture()
def vg(monkeypatch):
    fr = types.ModuleType("frappe")
    fr.PermissionError = Refused
    fr._ = lambda s: s
    fr._dict = dict

    def throw(msg, exc=Exception, title=None):
        raise exc(msg)
    fr.throw = throw
    fr.whitelist = lambda **kw: (lambda f: f)
    fr.session = types.SimpleNamespace(user="Administrator")
    fr.local = types.SimpleNamespace(message_log=[], form_dict={}, response={})
    fr.db = types.SimpleNamespace(escape=lambda x: "'" + x.replace("'", "''") + "'",
                                  get_value=lambda dt, name, field: VERSIONS.get(name) if dt == "Version" else None)
    fr.get_all = lambda dt, filters=None, pluck=None, **kw: [n for n, ref in VERSIONS.items() if dt == "Version" and ref == (filters or {}).get("ref_doctype")]
    utils = types.ModuleType("frappe.utils")
    utils.cstr = lambda v: "" if v is None else str(v)
    fr.utils = utils
    state = {"designated": OWNER}
    owner = types.ModuleType("paris_erp.owner")
    owner.owner_account = lambda: state["designated"]
    owner.is_owner = lambda user: user == (state["designated"] or "Administrator")
    blind = types.ModuleType("paris_erp.blind")

    def _doctypes_named(fd):
        return {v for k, v in fd.items() if k in ("doctype", "ref_doctype", "dt", "doc", "parent_doctype") and isinstance(v, str)}

    def _doctype_of(path, fd):
        dt = fd.get("doctype") or fd.get("ref_doctype")
        for prefix in ("/api/resource/", "/api/v1/resource/", "/api/v2/document/", "/api/v2/doctype/"):
            if path.startswith(prefix):
                dt = unquote(path[len(prefix):].split("/")[0])
        return dt if isinstance(dt, str) else None
    blind._doctypes_named, blind._doctype_of = _doctypes_named, _doctype_of
    for name, mod in (("frappe", fr), ("frappe.utils", utils), ("paris_erp.owner", owner), ("paris_erp.blind", blind)):
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.syspath_prepend(str(APP))
    import paris_erp
    monkeypatch.setattr(paris_erp, "owner", owner, raising=False)
    monkeypatch.setattr(paris_erp, "blind", blind, raising=False)
    sys.modules.pop("paris_erp.version_guard", None)
    mod = importlib.import_module("paris_erp.version_guard")
    mod._state = state
    yield mod
    sys.modules.pop("paris_erp.version_guard", None)


@pytest.mark.parametrize("user", ["sm@example.com", "Administrator", "acc@example.com"])
@pytest.mark.parametrize("path,fd", [
    ("/api/resource/Version/v-settings", {}),
    ("/api/v2/document/Version/v-settings", {}),
    ("/api/method/frappe.client.get", {"doctype": "Version", "name": "v-settings"}),
    ("/api/method/frappe.desk.form.load.getdoc", {"doctype": "Version", "name": "v-settings"}),
    ("/printview", {"doctype": "Version", "name": "v-settings"}),
    ("/api/resource/Version", {"filters": '[["ref_doctype", "=", "PARIS Settings"]]'}),
    ("/api/resource/Version", {"filters": '[["ref_doctype", "=", "PARIS%20Settings"]]'.replace("%20", " ")}),
    ("/api/method/frappe.desk.reportview.get", {"doctype": "Version", "filters": '{"docname": "paris settings"}'}),
    ("/", {"cmd": "frappe.client.get_list", "doctype": "Version", "filters": {"ref_doctype": "PARIS Settings"}}),
    ("/api/v2/doctype/Version/count", {"filters": '{"ref_doctype": "PARIS Settings"}'}),
])
def test_route_guard_refuses_settings_history_to_a_non_owner(vg, user, path, fd):
    with pytest.raises(Refused, match="VERSION_HISTORY"):
        vg.refuse_request(user, path, fd)


@pytest.mark.parametrize("path,fd", [
    ("/api/resource/Version/v-settings", {}),
    ("/api/resource/Version", {"filters": '[["ref_doctype", "=", "PARIS Settings"]]'}),
])
def test_route_guard_lets_the_owner_through(vg, path, fd):
    assert vg.refuse_request(OWNER, path, fd) is None


@pytest.mark.parametrize("path,fd", [
    ("/api/resource/Version/v-customer", {}),
    ("/api/resource/Version", {"filters": '[["ref_doctype", "=", "Customer"]]'}),
    ("/api/method/frappe.client.get", {"doctype": "PARIS Settings", "name": "PARIS Settings"}),      # the document itself: not this guard's
    ("/api/resource/Customer", {"filters": '{"customer_name": "PARIS Settings"}'}),                  # not a request about Version
])
def test_route_guard_leaves_other_requests_alone(vg, path, fd):
    assert vg.refuse_request("sm@example.com", path, fd) is None


def test_before_designation_administrator_is_the_owner(vg):
    vg._state["designated"] = None
    assert vg.refuse_request("Administrator", "/api/resource/Version/v-settings", {}) is None
    with pytest.raises(Refused):
        vg.refuse_request("sm@example.com", "/api/resource/Version/v-settings", {})


def test_query_condition(vg):
    assert vg.q_version(OWNER) == ""
    for user in ("sm@example.com", "Administrator"):
        assert vg.q_version(user) == "ifnull(`tabVersion`.`ref_doctype`, '') not in ('PARIS Settings')"


def test_has_permission_hook_only_refuses(vg):
    assert vg.version_permission({"ref_doctype": "PARIS Settings"}, "read", user="sm@example.com") is False
    assert vg.version_permission({"ref_doctype": "PARIS Settings"}, "read", user=OWNER) is True
    assert vg.version_permission({"ref_doctype": "Customer"}, "read", user="sm@example.com") is True
    assert vg.version_permission(None, "read", user="sm@example.com") is True


def test_docinfo_strip(vg):
    import frappe
    frappe.local.response = {"docinfo": {"versions": [{"name": "v-settings"}], "comments": [1]}}
    vg.strip_docinfo("PARIS Settings", user="acc@example.com")
    assert frappe.local.response["docinfo"] == {"versions": [], "comments": [1]}
    frappe.local.response = {"docinfo": {"versions": [{"name": "v-settings"}]}}
    vg.strip_docinfo("PARIS Settings", user=OWNER)
    vg.strip_docinfo("Customer", user="acc@example.com")
    assert frappe.local.response["docinfo"]["versions"] == [{"name": "v-settings"}]
    assert vg._doctype_arg({"doc": '{"doctype": "PARIS Settings", "name": "PARIS Settings"}'}) == "PARIS Settings"


def test_drop_versions_keeps_everything_else(vg):
    answer = {"activities": [{"type": "version", "data": "x"}, {"type": "comment", "content": "kept"}, {"name": "a", "ref": "v-settings"},
                             {"activity_type": "Versions"}], "versions": [1], "count": 3}
    out = vg._drop_versions(answer, {"v-settings"})
    assert out == {"activities": [{"type": "comment", "content": "kept"}], "versions": [], "count": 3}
    assert vg._drop_versions([{"type": "comment"}], set()) == [{"type": "comment"}]
