"""INS1 (Michael, 19 Dec 2026: "every permission is optional for any person; we add or remove it by permissions"): the dashboards add-on
Insights (frappe/insights, AGPL) follows the owner's permission screen. It never imports the add-on: with the add-on absent nothing changes.

Who (D-097 action DASH-VIEW, owner only by default): the owner always; another person only by the owner's PARIS Permission Rule (Grant;
Ask refuses with [ASK_OWNER] and alerts the owner; Block refuses), per branch for a branch-restricted person (one granted branch opens it).
Fixed out whatever the rule (the same order as "اسأل باريس", ask._fixed_out): Guest; Administrator and a System Manager who is no accountant
once an owner is designated (D-036, [COMPANY_FIGURES]); a blind user (a cashier, a manager selling in his own open shift: [BLIND_COUNT],
D-034); a cashier; Administrator.

Where: every route of the add-on, per request (before_request, and auth_hooks for an API key / token request): its pages (/insights, the
configured insights_path, /_insights), every method named "insights." (its guest methods too: a Guest gets nothing), and every route that
names a doctype "Insights ..." in any parameter (REST, frappe.client, reportview, getdoc, run_doc_method, cmd, parent, export, print).

No widening by anybody but the owner (document events, every route): a chart or a dashboard stays Private and never runs as its owner; no
DocShare of an "Insights ..." document; the add-on's settings, teams and data sources are the owner's; the Insights roles go only to the owner
or to a person the guard lets in; Insights alerts stay off (they send figures out by e-mail, Telegram or webhook).

The owner's private content: the add-on treats every System Manager as its admin, who opens every workbook. PARIS's has_permission and list
conditions keep the owner's workbooks, and what is in them, from a person who is not the owner unless the owner shared the workbook with
him, or widened the chart or dashboard himself (read only). See docs/features/INS1.md."""
import frappe
from frappe import _
from frappe.utils import cstr

from paris_erp import dash_guard_logic as L
from paris_erp import permission_rules as PR

WHAT = "Dashboards (Insights)"
CASHIER_ROLE = "PARIS Cashier"


def _skip():
    f = frappe.flags
    return bool(f.in_install or f.in_migrate or f.in_patch or f.in_uninstall)


def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(user and user != "Guest" and is_owner(user))


def _owner_account():
    from paris_erp.owner import owner_account

    return owner_account() or "Administrator"


# ---------------------------------------------------------------- who may open the dashboards
def gate(user=None):
    """{"code": None when the person may use the add-on, else the refusal code; "decision"; "branch" (the branch the decision came from, for
    the owner's alert); "fixed": a refusal no rule opens}. Writes nothing."""
    from paris_erp import blind
    from paris_erp import branch as B

    user = user or frappe.session.user
    if not user or user == "Guest":
        return {"code": "NOT_ALLOWED", "decision": "Block", "branch": None, "fixed": True}
    if _is_owner(user):
        return {"code": None, "decision": "Grant", "branch": None, "fixed": False}
    roles = set(frappe.get_roles(user))
    fixed = L.fixed_out(guest=False, owner=False, owner_only_figures=blind.owner_only_figures(user), administrator=user == "Administrator",
                        blind=blind.is_blind(user), cashier=CASHIER_ROLE in roles and B.MANAGER_ROLE not in roles)
    if fixed:
        return {"code": fixed, "decision": "Block", "branch": None, "fixed": True}
    branches = sorted(set(B.user_branches(user))) if B.is_restricted(user) else []
    per = {b: PR.decide(user, L.ACTION, L.DEFAULT_ROLES, branch=b) for b in branches} or {None: PR.decide(user, L.ACTION, L.DEFAULT_ROLES)}
    d = L.overall(per.values())
    return {"code": L.code_of(d), "decision": d, "branch": next((b for b, x in per.items() if x == d), None), "fixed": False}


def _refuse_fixed(user, code, attempt):
    """Recorded (its own commit: the record of a refused attempt must survive) and refused with a 403 that carries no figure."""
    from paris_erp import audit_log

    if user and user != "Guest":
        try:
            audit_log.log("access_refused", "(dashboards)", cstr(attempt)[:140], reason=f"{L.ACTION}: {WHAT} refused ({code})",
                          details={"control": "dashboards", "rule": L.ACTION, "code": code, "attempt": cstr(attempt)[:140], "user": user,
                                   "request": audit_log.route(), "before": {"dashboards": "the owner, or a person he granted DASH-VIEW"},
                                   "after": {"attempted": cstr(attempt)[:140]}},
                          sensitivity="sensitive", rule=L.ACTION, route=audit_log.route(), outcome="refused")
            frappe.db.commit()  # nosemgrep: the record of a refused attempt must survive
        except Exception:  # noqa: BLE001
            frappe.db.rollback()
    frappe.local.message_log = []
    frappe.throw(_("[{0}] {1}: not allowed.").format(code, WHAT), frappe.PermissionError, title=_("PARIS"))


def refuse_request(user, path, fd):
    """Refuses (PermissionError) a request on a route of the add-on unless gate() lets the person in. Any other route: nothing."""
    from paris_erp import blind

    fd = fd or {}
    path = cstr(path)
    methods = {blind.method_of(path, fd), blind.raw_method_of(path, fd)}
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    if not L.is_insights_route(path, fd, methods, named, frappe.conf.get("insights_path")):
        return
    g = gate(user)
    if g["code"] is None:
        _refuse_private(user, path, fd)
        return
    if g["fixed"]:
        _refuse_fixed(user, g["code"], path)
    # Ask: [ASK_OWNER], logged, the owner alerted; Block: [NOT_ALLOWED], logged (permission_rules.require)
    PR.require(L.ACTION, L.DEFAULT_ROLES, WHAT, branch=g["branch"], user=user, code="NOT_ALLOWED")
    frappe.throw(_("[NOT_ALLOWED] {0}: not allowed.").format(WHAT), frappe.PermissionError)


def _resolve(doctype, reference):
    """The document a reference names, as the add-on resolves it (name, then route, then old name); None when there is none."""
    try:
        if frappe.db.exists(doctype, reference):
            return reference
        meta = frappe.get_meta(doctype)
        for field in ("route", "old_name"):
            if meta.has_field(field):
                name = frappe.db.get_value(doctype, {field: reference}, "name")
                if name:
                    return name
    except frappe.DoesNotExistError:
        return None
    except Exception as exc:  # noqa: BLE001
        if frappe.db.is_table_missing(exc):
            return None
        raise
    return None


def _refuse_private(user, path, fd):
    """The owner's private content on every route, the add-on's own API included (its view methods check only the add-on's rules, under
    which every System Manager is an admin): a person who is not the owner is refused a document has_permission closes to him."""
    if _is_owner(user):
        return
    for doctype, reference in L.content_refs(path, fd):
        name = _resolve(doctype, reference)
        if name and not has_permission(frappe._dict(doctype=doctype, name=name), "read", user):
            _refuse_fixed(user, "NOT_ALLOWED", f"the owner's private {doctype}")


def before_request():
    request = getattr(frappe.local, "request", None)
    if request is None:
        return
    try:
        user = frappe.session.user
    except AttributeError:
        return
    if user in ("", "Guest") and frappe.get_request_header("Authorization"):
        return          # an API key / token request is still Guest here: after_auth checks it once authenticated
    refuse_request(user, getattr(request, "path", "") or "", frappe.local.form_dict or {})


def after_auth():
    request = getattr(frappe.local, "request", None)
    if request is None or not frappe.get_request_header("Authorization"):
        return
    refuse_request(frappe.session.user, getattr(request, "path", "") or "", frappe.local.form_dict or {})


# ---------------------------------------------------------------- no widening (document events)
def _refuse_change(doc, what, code="OWNER_ONLY"):
    from paris_erp import audit_log

    audit_log.defer("control_change_refused", doc.get("doctype"), doc.get("name"), reason=what,
                    details={"control": "dashboards", "rule": L.ACTION, "attempt": what, "user": frappe.session.user})
    frappe.throw(_("[{0}] {1}: {2}.").format(code, WHAT, what), frappe.PermissionError)


def guard_visibility(doc, method=None):
    """validate of Insights Chart v3 / Insights Dashboard v3: Private and never "run as owner", unless the owner saves it."""
    if _skip():
        return
    reasons = L.widened(doc)
    if reasons and not _is_owner(frappe.session.user):
        _refuse_change(doc, "only the owner widens a chart or a dashboard (" + ", ".join(reasons) + ")")


def guard_alert(doc, method=None):
    """validate of Insights Alert: alerts stay off for everybody (they send figures out by e-mail, Telegram or webhook)."""
    if _skip():
        return
    if L.alert_enabled(doc):
        _refuse_change(doc, "Insights alerts stay off (set Disabled)", code="NOT_ALLOWED")


def guard_share(doc, method=None):
    """validate of DocShare: no share of an Insights document, unless the owner shares it."""
    if _skip() or not L.is_insights_doctype(doc.get("share_doctype")):
        return
    if not _is_owner(frappe.session.user):
        _refuse_change(doc, f"only the owner shares {doc.get('share_doctype')}")


def guard_owner_only(doc, method=None):
    """validate / on_trash of Insights Settings, Insights Team, Insights Data Source v3, in a request: the owner's alone."""
    if _skip() or not getattr(frappe.local, "request", None):
        return
    if not _is_owner(frappe.session.user):
        _refuse_change(doc, f"only the owner changes {doc.get('doctype')}")


def _roles_gate(target, new_roles):
    if not new_roles or _is_owner(target):
        return
    g = gate(target)
    if g["code"] is not None:
        frappe.throw(_("[NOT_ALLOWED] {0} for {1}: the owner first gives the dashboards to this person from his permission screen ({2}); "
                       "refused ({3}).").format(", ".join(sorted(new_roles)), target, L.ACTION, g["code"]), frappe.PermissionError)


def guard_user_roles(doc, method=None):
    """validate of User: an Insights role is added only to the owner or to a person the dashboards guard lets in (his DASH-VIEW grant)."""
    if _skip():
        return
    before = doc.get_doc_before_save() if not doc.is_new() else None
    before_roles = {r.role for r in (before.get("roles") or [])} if before else set()
    _roles_gate(doc.name, L.new_insights_roles(before_roles, {r.role for r in (doc.get("roles") or [])}))


def guard_has_role(doc, method=None):
    """validate of Has Role saved on its own (second layer behind child_guard): the same rule as guard_user_roles."""
    if _skip() or doc.get("parenttype") != "User" or doc.get("role") not in L.INSIGHTS_ROLES:
        return
    if doc.get("name") and frappe.db.exists("Has Role", {"name": doc.get("name"), "role": doc.get("role")}):
        return
    _roles_gate(doc.get("parent"), {doc.get("role")})


# ---------------------------------------------------------------- the owner's private content
def _open_vis(v):
    return v not in (None, "", L.PRIVATE)


def _workbook_of(doctype, doc):
    if doctype == "Insights Workbook":
        return doc.get("name")
    name = doc.get("name")
    saved = frappe.db.get_value(doctype, name, "query" if doctype == "Insights Alert" else "workbook") if name else None
    if doctype == "Insights Alert":
        q = saved or doc.get("query")
        return frappe.db.get_value("Insights Query v3", q, "workbook") if q else None
    return saved or doc.get("workbook")


def _in_open_dashboard(chart):
    return bool(frappe.db.sql("select 1 from `tabInsights Dashboard Chart v3` dc join `tabInsights Dashboard v3` d on d.name = dc.parent "
                              "where dc.chart = %s and ifnull(d.visibility, 'Private') not in ('', 'Private') limit 1", (chart,)))


def _used_by_open_chart(query):
    for c in frappe.get_all("Insights Chart v3", filters={"query": query}, fields=["name", "visibility"], ignore_permissions=True):
        if _open_vis(c.visibility) or _in_open_dashboard(c.name):
            return True
    return False


def has_permission(doc, ptype=None, user=None, debug=False):
    """has_permission of the add-on's content doctypes: no objection (True) except the owner's private content to a person who is not the owner
    (the add-on's own rules decide the rest; Frappe refuses when any hook answers False)."""
    from paris_erp.owner import same_user

    user = user or frappe.session.user
    if _is_owner(user):
        return True
    if isinstance(doc, str) or not hasattr(doc, "get"):
        return True
    doctype = doc.get("doctype")
    wb = _workbook_of(doctype, doc)
    if not wb:
        return True
    wb_owner = frappe.db.get_value("Insights Workbook", wb, "owner")
    if not wb_owner or not same_user(wb_owner, _owner_account()):
        return True
    shared = bool(frappe.db.sql("select 1 from `tabDocShare` where share_doctype = 'Insights Workbook' and share_name = %s and `read` = 1 "
                                "and (user = %s or everyone = 1) limit 1", (wb, user)))
    name = doc.get("name")
    vis = frappe.db.get_value(doctype, name, "visibility") if (name and doctype in L.VISIBILITY_DOCTYPES) else None
    closed = L.private_closed(doctype, "read" if (ptype or "read") == "read" else ptype, True, shared=shared, open_visibility=_open_vis(vis),
                              in_open_dashboard=bool(name) and doctype == "Insights Chart v3" and _in_open_dashboard(name),
                              used_by_open_chart=bool(name) and doctype == "Insights Query v3" and _used_by_open_chart(name))
    return not closed


def query_conditions(user=None, doctype=None):
    """The list form of has_permission (lists, report view, link search, counts)."""
    user = user or frappe.session.user
    if _is_owner(user) or doctype not in L.CONTENT_DOCTYPES:
        return ""
    o, u = frappe.db.escape(_owner_account()), frappe.db.escape(user or "")
    cw = (f"(select w.name from `tabInsights Workbook` w where w.owner = {o} and not exists (select 1 from `tabDocShare` s "
          f"where s.share_doctype = 'Insights Workbook' and s.share_name = w.name and s.`read` = 1 and (s.user = {u} or s.everyone = 1)))")
    t = f"`tab{doctype}`"
    open_dash = ("exists (select 1 from `tabInsights Dashboard Chart v3` dc join `tabInsights Dashboard v3` d on d.name = dc.parent "
                 "where dc.chart = {c} and ifnull(d.visibility, 'Private') not in ('', 'Private'))")
    if doctype == "Insights Workbook":
        return f"{t}.name not in {cw}"
    if doctype == "Insights Folder":
        return f"ifnull({t}.workbook, '') not in {cw}"
    if doctype == "Insights Alert":
        return f"ifnull((select q.workbook from `tabInsights Query v3` q where q.name = {t}.query), '') not in {cw}"
    if doctype == "Insights Dashboard v3":
        return f"(ifnull({t}.workbook, '') not in {cw} or ifnull({t}.visibility, 'Private') not in ('', 'Private'))"
    if doctype == "Insights Chart v3":
        return (f"(ifnull({t}.workbook, '') not in {cw} or ifnull({t}.visibility, 'Private') not in ('', 'Private') or "
                + open_dash.format(c=f"{t}.name") + ")")
    # Insights Query v3: its workbook is not the owner's closed one, or a chart that is open uses it
    return (f"(ifnull({t}.workbook, '') not in {cw} or exists (select 1 from `tabInsights Chart v3` c where c.query = {t}.name and "
            f"(ifnull(c.visibility, 'Private') not in ('', 'Private') or " + open_dash.format(c="c.name") + ")))")
