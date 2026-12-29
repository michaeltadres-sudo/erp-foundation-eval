"""Group D, D-145 item 11 and trial remark T2 (26 Dec): the desk's own sidebar of the PARIS ERP module listed our doctypes by their English
names, the internal ones too (Audit Seal, Audit Log Access, Figures Grant, Sync Issue, Branch Authority, ...). For everyone, the owner
included: the internal ones leave the sidebar and the rest carry Arabic names. Only the view: every document keeps its own permission
(hiding is never the protection) and nothing new is shown."""
import importlib.util
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
AR = re.compile(r"[\u0600-\u06ff]")
LATIN = re.compile(r"[A-Za-z]")


def _logic():
    s = importlib.util.spec_from_file_location("sbl", APP / "sidebar_ar.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def _doctypes():
    out = []
    for f in (APP / "paris_erp/doctype").glob("*/*.json"):
        if f.stem != f.parent.name:
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        if d.get("doctype") == "DocType" and not d.get("istable"):
            out.append(d["name"])
    return out


def test_every_paris_doctype_is_named_in_arabic_or_kept_off_the_sidebar():
    L = _logic()
    every = set(_doctypes())
    assert len(every) > 60
    missing = sorted(every - set(L.LABELS) - set(L.INTERNAL))
    assert not missing, missing
    assert not set(L.LABELS) & set(L.INTERNAL)
    for d in ("PARIS Audit Seal", "PARIS Audit Log Access", "PARIS Figures Grant", "PARIS Sync Issue", "PARIS Branch Authority", "PARIS Owner Device",
              "PARIS Owner Recovery", "PARIS Approval PIN", "PARIS Update Request"):
        assert d in L.INTERNAL, d
    for k, v in L.LABELS.items():
        assert AR.search(v) and not LATIN.search(v), (k, v)


def test_the_sidebar_rows_are_renamed_and_the_internal_ones_dropped():
    L = _logic()
    items = [{"type": "Link", "link_type": "Workspace", "link_to": "PARIS ERP", "label": "Home"},
             {"type": "Link", "link_type": "DocType", "link_to": "PARIS Stocktake", "label": "PARIS Stocktake"},
             {"type": "Link", "link_type": "DocType", "link_to": "PARIS Audit Seal", "label": "PARIS Audit Seal"},
             {"type": "Section Break", "label": "Reports"},
             {"type": "Link", "link_type": "Report", "link_to": "Some Report", "label": "Some Report", "child": 1},
             {"type": "Link", "link_type": "DocType", "link_to": "Customer", "label": "Customer"}]
    out = L.arabic_sidebar(items)
    assert [i["label"] for i in out] == ["الرئيسية", "الجرد", "التقارير", "Some Report", "Customer"]
    assert all(i.get("link_to") != "PARIS Audit Seal" for i in out)
    assert items[1]["label"] == "PARIS Stocktake"                 # the input is not changed in place
    assert L.arabic_sidebar(None) is None and L.arabic_sidebar([]) == []


def test_the_boot_applies_it_to_the_paris_module_for_everyone():
    rs = (APP / "role_screens.py").read_text(encoding="utf-8")
    b = rs[rs.index("def boot_session("):rs.index("def extend_bootinfo(")]
    assert "_arabic_paris_sidebar(bootinfo)" in b
    assert b.index("_arabic_paris_sidebar(bootinfo)") < b.index("if not h and not figures:")     # the owner and a full desk too
    f = rs[rs.index("def _arabic_paris_sidebar("):]
    f = f[:f.index("\n\n\n")]
    assert '"PARIS ERP"' in f and "arabic_sidebar(" in f and "except Exception" in f
