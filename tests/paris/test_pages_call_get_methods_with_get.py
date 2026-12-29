"""A desk page calls a GET-only server method with GET (review of group C, 29 Dec: frappe.xcall sends POST unless told, and Frappe refuses a
POST to a method whitelisted for GET only, so the page would only ever show its refusal line). Checks every page of the app."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"


def _get_only():
    out = set()
    for f in APP.rglob("*.py"):
        rel = f.relative_to(APP.parent).with_suffix("")
        mod = ".".join(rel.parts)
        s = f.read_text(encoding="utf-8")
        for m in re.finditer(r'@frappe\.whitelist\(methods=\["GET"\]\)\ndef (\w+)\(', s):
            out.add(f"{mod}.{m.group(1)}")
    return out


def test_xcall_of_a_get_only_method_passes_get():
    get_only = _get_only()
    assert "paris_erp.branch_desk.overview" in get_only and "paris_erp.goods_receiving.pending" in get_only
    bad = []
    for js in (APP / "paris_erp/page").rglob("*.js"):
        s = js.read_text(encoding="utf-8")
        for m in re.finditer(r'frappe\.xcall\(\s*"([\w.]+)"([^;]*?)\)', s):
            if m.group(1) in get_only and '"GET"' not in m.group(2):
                bad.append(f"{js.name}: {m.group(1)}")
        for m in re.finditer(r'frappe\.call\(\{\s*method:\s*"([\w.]+)"([^}]*)\}', s):
            if m.group(1) in get_only and 'type: "GET"' not in m.group(2):
                bad.append(f"{js.name}: {m.group(1)}")
    assert not bad, bad
