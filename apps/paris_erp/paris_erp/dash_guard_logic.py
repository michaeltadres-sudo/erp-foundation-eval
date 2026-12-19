"""INS1: the pure rules of the dashboards guard (paris_erp.dash_guard) for the add-on Insights (frappe/insights). No Frappe, no add-on import.

Which routes belong to the add-on, who is refused whatever the owner's rule says, how the per-branch decisions of the owner's rule combine,
what counts as widening a chart or a dashboard, and when an Insights admin who is not the owner meets the owner's private content."""
import json
import re
from urllib.parse import unquote

ACTION = "DASH-VIEW"                      # D-097: the owner's per-person choice (Grant / Ask / Block); owner only by default
DEFAULT_ROLES = ()
INSIGHTS_ROLES = ("Insights User", "Insights Admin")
PRIVATE = "Private"
# a person who is not the owner never writes these (in a request): the add-on's settings, its teams (they grant content) and its data sources
OWNER_ONLY_WRITE = ("Insights Settings", "Insights Team", "Insights Data Source v3")
# the content an Insights admin could open past the add-on's own sharing (has_permission / list conditions of PARIS)
CONTENT_DOCTYPES = ("Insights Workbook", "Insights Query v3", "Insights Chart v3", "Insights Dashboard v3", "Insights Folder", "Insights Alert")
VISIBILITY_DOCTYPES = ("Insights Chart v3", "Insights Dashboard v3")
DOC_KEYS = ("doctype", "doc", "docs", "dt", "ref_doctype", "parent_doctype", "parent", "parenttype", "reference_doctype", "share_doctype")

_SPACES = re.compile(r"\s+")


def _norm(value):
    return _SPACES.sub(" ", value).strip().casefold() if isinstance(value, str) else ""


def is_insights_doctype(name):
    """Every doctype of the add-on is named "Insights ..." (Workbook, Query v3, Chart v3, Dashboard v3, Alert, Folder, Team, Settings, Data
    Source v3, Table v3, logs and child tables)."""
    return _norm(name).startswith("insights ")


def is_insights_method(method):
    return _norm(method).startswith("insights.")


def app_path(conf_value):
    """The add-on's page path, as its hooks.py reads it (site config insights_path, default "insights")."""
    return ((conf_value or "insights") if isinstance(conf_value, str) else "insights").strip("/") or "insights"


def is_insights_page(path, conf_value=None):
    """/insights (and the configured path), anything under it, and the add-on's www page /_insights."""
    if not isinstance(path, str) or not path:
        return False
    p = _norm(unquote(path))
    p = "/" + p.lstrip("/")
    for app in {app_path(conf_value), "insights", "_insights"}:
        base = "/" + app.casefold()
        if p == base or p.startswith(base + "/"):
            return True
    return False


def _from_value(v, out):
    if isinstance(v, str):
        s = v.strip()
        if s[:1] in ("{", "["):
            try:
                v = json.loads(s)
            except ValueError:
                out.add(s)
                return
        else:
            if s:
                out.add(s)
            return
    if isinstance(v, dict):
        if isinstance(v.get("doctype"), str):
            out.add(v["doctype"])
        else:
            out.update(k for k in v if isinstance(k, str))
    elif isinstance(v, (list, tuple)):
        for item in v:
            if isinstance(item, dict) and isinstance(item.get("doctype"), str):
                out.add(item["doctype"])


def doctypes_in(fd):
    """Every doctype a request names in any parameter Frappe or the add-on reads one from (run_doc_method's docs included)."""
    out = set()
    for key in DOC_KEYS:
        _from_value((fd or {}).get(key), out)
    return out


def is_insights_route(path, fd, methods, doctypes, conf_value=None):
    return (is_insights_page(path, conf_value) or any(is_insights_method(m) for m in (methods or ()))
            or any(is_insights_doctype(d) for d in set(doctypes or ()) | doctypes_in(fd)))


def fixed_out(guest, owner, owner_only_figures, administrator, blind, cashier):
    """The refusal no rule of the owner opens (None: the owner's rule decides). Same order as "اسأل باريس" (ask._fixed_out)."""
    if guest:
        return "NOT_ALLOWED"
    if owner:
        return None
    if owner_only_figures:
        return "COMPANY_FIGURES"          # D-036: Administrator and a System Manager who is no accountant, once an owner is designated
    if administrator:
        return "NOT_ALLOWED"
    if blind:
        return "BLIND_COUNT"              # D-034 / D-032 (3): a cashier, a manager selling in his own open shift
    if cashier:
        return "NOT_ALLOWED"
    return None


def overall(decisions):
    """A branch-restricted person's decisions per branch: Grant if one branch is granted, else Ask if one asks, else Block."""
    ds = list(decisions or ())
    if "Grant" in ds:
        return "Grant"
    if "Ask" in ds:
        return "Ask"
    return "Block"


def code_of(decision):
    return None if decision == "Grant" else ("ASK_OWNER" if decision == "Ask" else "NOT_ALLOWED")


def _truthy(v):
    if isinstance(v, str):
        return v.strip() not in ("", "0", "false", "False")
    return bool(v)


def widened(doc):
    """What makes a chart or a dashboard reach more than its maker: a visibility other than Private, and "run as owner"."""
    out = []
    vis = (doc or {}).get("visibility")
    if vis not in (None, "", PRIVATE):
        out.append(f"visibility {vis}")
    if _truthy((doc or {}).get("run_as_owner")):
        out.append("run as owner")
    return out


def alert_enabled(doc):
    return not _truthy((doc or {}).get("disabled"))


def new_insights_roles(before_roles, after_roles):
    return (set(after_roles or ()) - set(before_roles or ())) & set(INSIGHTS_ROLES)


def private_closed(kind, ptype, owners_workbook, shared=False, open_visibility=False, in_open_dashboard=False, used_by_open_chart=False):
    """True when a person who is not the owner is refused an Insights document of the owner's workbook. The owner opens it to a person by
    sharing the workbook with him (the add-on's share dialog; only the owner may share, guard_share), or, for reading only, by widening a
    chart or a dashboard (only the owner may widen, guard_visibility): a chart then also opens through a widened dashboard showing it, and a
    query through a chart that is open."""
    if not owners_workbook or shared:
        return False
    if ptype != "read":
        return True
    if kind in VISIBILITY_DOCTYPES and open_visibility:
        return False
    if kind == "Insights Chart v3" and in_open_dashboard:
        return False
    if kind == "Insights Query v3" and used_by_open_chart:
        return False
    return True


# the parameters by which the add-on's own API names one document (insights.api.*: chart, dashboard, query, workbook and their *_name forms)
REF_KEYS = {"chart": "Insights Chart v3", "chart_name": "Insights Chart v3", "dashboard": "Insights Dashboard v3",
            "dashboard_name": "Insights Dashboard v3", "query": "Insights Query v3", "query_name": "Insights Query v3",
            "workbook": "Insights Workbook", "workbook_name": "Insights Workbook"}
RESOURCE_PREFIXES = ("/api/resource/", "/api/v1/resource/", "/api/v2/document/")


def _content_doctype(name):
    for dt in CONTENT_DOCTYPES:
        if _norm(name) == dt.casefold():
            return dt
    return None


def content_refs(path, fd):
    """(doctype, reference) of every piece of the add-on's content a request names: by the add-on's own parameters on an insights.* method,
    by run_doc_method's docs, by doctype + name / dt + dn, and by a REST path naming one document. The reference is resolved by the guard."""
    fd = fd or {}
    out = set()
    p = unquote(path) if isinstance(path, str) else ""
    if is_insights_method(p.rsplit("/", 1)[-1]) or any(is_insights_method(x) for x in (fd.get("cmd"),)) or "/insights." in p:
        for key, dt in REF_KEYS.items():
            v = fd.get(key)
            if isinstance(v, str) and v.strip():
                out.add((dt, v.strip()))
    for key in ("docs", "doc"):
        v = fd.get(key)
        if isinstance(v, str) and v.strip()[:1] == "{":
            try:
                v = json.loads(v)
            except ValueError:
                v = None
        if isinstance(v, dict) and _content_doctype(v.get("doctype")) and isinstance(v.get("name"), str) and v["name"].strip():
            out.add((_content_doctype(v["doctype"]), v["name"].strip()))
    for dk, nk in (("doctype", "name"), ("dt", "dn"), ("doctype", "docname")):
        dt, nm = _content_doctype(fd.get(dk)), fd.get(nk)
        if dt and isinstance(nm, str) and nm.strip():
            out.add((dt, nm.strip()))
    for prefix in RESOURCE_PREFIXES:
        if p.startswith(prefix):
            parts = p[len(prefix):].split("/")
            dt = _content_doctype(parts[0])
            if dt and len(parts) > 1 and parts[1].strip():
                out.add((dt, parts[1].strip()))
    return sorted(out)
