"""F36 (D-089) simple screens per role (docs/features/F36.md).

Cashier, branch manager, stock keeper, accountant and salesperson each open /desk/paris-home: a small Arabic, phone-first screen with only
their daily tasks (their branch preselected). The owner keeps the full desk (his own home is F35); System Manager and Administrator keep it
too (D-036 already keeps the company figures from them). The pure rules are in role_screens_logic.

Hiding a menu is NOT a permission. Everything outside a role's scope is refused on the server, by every route:
- has_permission["*"]: a document outside the scope (form, frappe.client.get, REST GET by name, print, share checks);
- permission_query_conditions["*"]: lists, report view, link search, counts return nothing of a doctype outside the scope;
- before_request (and auth_hooks, for API key / token requests): desk URLs (/desk/<doctype|page|workspace|report>, /app/...), REST
  (/api/resource, /api/v1, /api/v2/document|doctype|method), /api/method and the legacy cmd= route with any doctype / parent_doctype / ref_doctype
  parameter, reports (query_report.*, report_name / report), desk pages (getpage) and workspaces (get_desktop_page): [ROLE_SCOPE] (HTTP 403);
- global search answers nothing to a simple screen; the workspace sidebar lists no ERPNext workspace to it; its boot lists only its doctypes.
D-097: the screen is the default; the owner may give one person the full desk (action WS-FULL-DESK, Grant); every other rule (DocPerm, branch
isolation, blind count, cost guard, D-036) still applies to him."""
import os

import frappe
from frappe import _
from werkzeug.wrappers import Response

from paris_erp import role_screens_logic as L

SEARCH = "frappe.utils.global_search.search"
SIDEBAR = "frappe.desk.desktop.get_workspace_sidebar_items"
PAGE_METHODS = {"frappe.desk.desk_page.getpage": "name", "frappe.desk.desk_page.get": "name"}
WORKSPACE_METHODS = {"frappe.desk.desktop.get_desktop_page", "frappe.desk.desktop.save_new_widget", "frappe.desk.desktop.get_workspace_content"}
REPORT_KEYS = ("report_name", "report")
SCREEN_ROLES = tuple(L.ROLE_OF) + ("System Manager", "PARIS Owner")
DESKTOP_PAGE = "frappe.desk.desktop.get_desktop_page"
# STAFF SCREENS (24 Dec): a page whose own server call has rules of its own beyond the screen's scope: the desk's links, the menu and the staff
# buttons ask that gate too (without a refusal), so no link is drawn to a page that would refuse the person.
PAGE_GATES = {"paris-approvals": "paris_erp.approvals.may_open"}       # the owner's inbox: a till account never reaches it (approvals.py)
NEW_ROLES = ("PARIS Stock Keeper", "PARIS Salesperson")       # D-075 stock keeper (same name as F18), F5 salesperson login
# STAFF SCREENS (24 Dec): the desk's script of the screens (public/js/paris_role_screens.js), served by the app itself at /paris-role-screens.js
# (as /paris-nav.js): the lab and the trial copy add the app without a `bench build`, so /assets/paris_erp/... is not there.
SCRIPT_PATH = "paris-role-screens.js"
SCRIPT_JS = os.path.join(os.path.dirname(__file__), "public", "js", "paris_role_screens.js")


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _cache():
    c = getattr(frappe.local, "paris_role_screens", None)
    if c is None:
        c = frappe.local.paris_role_screens = {}
    return c


def clear_cache():
    frappe.local.paris_role_screens = {}


def _full_desk_granted(user):
    from paris_erp import permission_rules as PR

    return PR.decide(user, L.FULL_DESK_ACTION, L.FULL_DESK_DEFAULT_ROLES) == "Grant"


def held(user=None):
    """The simple screens of a person (their scope is the union), () for the full desk."""
    user = user or frappe.session.user
    if not user or user in ("Guest", "Administrator"):
        return ()
    c = _cache()
    key = ("held", user)
    if key not in c:
        from paris_erp.owner import is_owner

        roles = frappe.get_roles(user)
        if not set(roles) & set(L.ROLE_OF) or is_owner(user):
            c[key] = ()
        else:
            c[key] = L.held(roles, False, _full_desk_granted(user))
    return c[key]


def workspace(user=None):
    user = user or frappe.session.user
    from paris_erp.owner import is_owner

    if user and user not in ("Guest", "Administrator") and is_owner(user):
        return L.OWNER
    h = held(user)
    return h[0] if h else None


def _meta(doctype):
    """(module, istable) of a doctype, or (None, False) when it is not one (Frappe answers an unknown doctype itself)."""
    if not isinstance(doctype, str) or not doctype:
        return (None, False)
    c = _cache()
    key = ("meta", doctype)
    if key not in c:
        r = frappe.db.get_value("DocType", doctype, ["name", "module", "istable"], as_dict=True)
        c[key] = (r.module, bool(r.istable)) if r else (None, False)
    return c[key]


def _prime(names):
    names = [n for n in names if isinstance(n, str) and ("meta", n) not in _cache()]
    if names:
        for r in frappe.get_all("DocType", filters={"name": ["in", names]}, fields=["name", "module", "istable"]):
            _cache()[("meta", r.name)] = (r.module, bool(r.istable))


def doctype_ok(user, doctype):
    h = held(user)
    if not h:
        return True
    module, istable = _meta(doctype)
    return L.doctype_allowed(h, doctype, module, istable)


def _refuse(what):
    frappe.local.message_log = []
    frappe.throw(_("[ROLE_SCOPE] {0} is outside your screen: what your screen does not show is also closed to you (PARIS simple screens, "
                   "D-089).").format(what), frappe.PermissionError, title=_("PARIS screen"))


# ---------------------------------------------------------------------------------------------------------------------------------------------
# hooks: documents and lists
def has_permission(doc=None, ptype=None, user=None, debug=False):
    """has_permission["*"]: Frappe 16 hooks can only deny (True = no objection)."""
    if _skip() or doc is None:
        return True
    dt = doc.get("doctype") if isinstance(doc, dict) else getattr(doc, "doctype", None)
    return bool(doctype_ok(user or frappe.session.user, dt))


def query_conditions(user=None, doctype=None):
    """permission_query_conditions["*"]: nothing of a doctype outside the scope."""
    if _skip() or not doctype:
        return ""
    return "" if doctype_ok(user or frappe.session.user, doctype) else "1=0"


# ---------------------------------------------------------------------------------------------------------------------------------------------
# route guard
def _report_rule(h, name):
    r = frappe.db.get_value("Report", name, ["name", "module", "ref_doctype"], as_dict=True) if isinstance(name, str) and name else None
    if not r:
        return
    ref_module, ref_istable = _meta(r.ref_doctype)
    if not L.report_allowed(h, r.name, r.module, r.ref_doctype, ref_module, ref_istable):
        _refuse(_("The report {0}").format(r.name))


def _slug_rule(h, user, slug):
    for n in L.slug_names(slug):
        dt = frappe.db.get_value("DocType", n, "name")
        if dt:
            if not doctype_ok(user, dt):
                _refuse(dt)
            return
    if frappe.db.exists("Page", slug):
        if not L.page_allowed(h, slug):
            _refuse(_("The page {0}").format(slug))
        return
    for n in L.slug_names(slug):
        rep = frappe.db.get_value("Report", n, "name")
        if rep:
            _report_rule(h, rep)
            return
        ws = frappe.db.get_value("Workspace", n, "name")
        if ws:
            _refuse(_("The workspace {0}").format(ws))


def request_rule(user, path, fd, cmd=None):
    """Every route of a request, for a person on a simple screen (no-op for everybody else)."""
    h = held(user)
    if not h:
        return
    from paris_erp import blind

    fd = fd or {}
    path = path or ""
    api = path.startswith("/api/") or bool(fd.get("cmd"))
    if not api:
        kind, value = L.desk_target(path)
        if kind == "report":
            _report_rule(h, value)
        elif kind == "slug":
            _slug_rule(h, user, value)
        if kind:
            return
    if cmd is None:
        cmd = blind.method_of(path, fd) if api else ""
    raw = blind.raw_method_of(path, fd) if api else ""
    named = set(blind._doctypes_named(fd)) | {blind._doctype_of(path, fd), blind._doctype_of("", fd)}
    if path.startswith("/api/v2/method/"):
        first = path[len("/api/v2/method/"):].strip("/").split("/")
        if len(first) > 1:
            from urllib.parse import unquote

            named.add(unquote(first[0]))
    named = {n for n in named if isinstance(n, str) and n}
    _prime(named)
    for dt in sorted(named):
        if not doctype_ok(user, dt):
            _refuse(dt)
    for key in REPORT_KEYS:
        if isinstance(fd.get(key), str):
            _report_rule(h, fd.get(key))
    for m in {cmd, raw}:
        if m in PAGE_METHODS:
            page = fd.get(PAGE_METHODS[m])
            if isinstance(page, str) and not L.page_allowed(h, page):
                _refuse(_("The page {0}").format(page))
        if m in WORKSPACE_METHODS:
            _refuse(_("An ERPNext workspace"))


def before_request():
    request = getattr(frappe.local, "request", None)
    if request is None:
        return
    try:
        user = frappe.session.user
    except AttributeError:
        return
    if not user or user in ("Guest", "Administrator"):
        return
    path = getattr(request, "path", "") or ""
    fd = frappe.local.form_dict or {}
    if path.startswith(("/api/", "/desk", "/app")) or fd.get("cmd"):
        request_rule(user, path, fd)


def after_auth():
    """auth_hooks: an API key / token request is still Guest at before_request (same as blind.after_auth)."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    clear_cache()
    before_request()


# ---------------------------------------------------------------------------------------------------------------------------------------------
# overrides: global search and the workspace sidebar answer nothing outside the screen
@frappe.whitelist(methods=["GET", "POST"])
def global_search(**kwargs):
    if held(frappe.session.user):
        return []
    from paris_erp import overrides

    return overrides._guarded_original(SEARCH, kwargs)


@frappe.whitelist(methods=["GET", "POST"])
def workspace_sidebar(**kwargs):
    from paris_erp import overrides

    out = overrides._guarded_original(SIDEBAR, kwargs)
    if held(frappe.session.user) and isinstance(out, dict):
        out = dict(out)
        for k in ("pages", "workspaces", "sidebar_items"):
            if isinstance(out.get(k), list):
                out[k] = []
    return out


@frappe.whitelist(methods=["GET", "POST"])
def desktop_page(**kwargs):
    """STAFF SCREENS (24 Dec): an ERPNext workspace (Stock, ...) without its number cards and charts for a person to whom number_card.get_result
    and dashboard_chart.get are refused (the blind count, D-036): the desk draws no widget that would answer [BLIND_COUNT] / [COMPANY_FIGURES].
    Everything else is Frappe's own answer; a simple screen is still refused every workspace (request_rule), and the refused methods stay
    refused when called by hand."""
    from paris_erp import overrides

    if held(frappe.session.user):          # this wrapper's own name opens no workspace to a simple screen either (request_rule refuses the original)
        _refuse(_("An ERPNext workspace"))
    out = overrides._guarded_original(DESKTOP_PAGE, kwargs)
    if isinstance(out, dict) and _figures_closed(frappe.session.user):
        out = L.strip_figures(out)
    return out


def boot_session(bootinfo):
    """The desk boot: the screen, and (simple screen) only the doctypes of the scope in the lists the awesome bar and menus read.
    STAFF SCREENS (24 Dec): also no desk link to what the person is refused: the sidebar's rows (module_sidebars) and, for the desk's script,
    the rules of the links outside it (paris_workspace.hide); a simple screen's /desk is his home and the desk offers no search or notifications
    page (both outside his screen); has_screen tells /desk/paris-home that a person with no PARIS screen gets a clear line, not a refused call.
    Only the view: every target keeps refusing on the server as before."""
    try:
        user = frappe.session.user
    except AttributeError:
        return
    clear_cache()
    h = held(user)
    ws = workspace(user)
    pages = sorted(L.ALWAYS_PAGES | set().union(*(L.SCOPE[w]["pages"] for w in h))) if h else []
    bootinfo["paris_workspace"] = {"screen": ws, "simple": bool(h), "home": L.HOME_PAGE, "pages": pages, "has_screen": _has_screen(user)}
    u = bootinfo.get("user")
    if h and isinstance(u, dict):
        keys = [k for k, v in u.items() if k.startswith("can_") and isinstance(v, list)]
        _prime({d for k in keys for d in u[k] if isinstance(d, str)})
        for k in keys:
            u[k] = [d for d in u[k] if not isinstance(d, str) or doctype_ok(user, d)]
    _arabic_paris_sidebar(bootinfo)          # D-145 item 11 (trial remark T2): for everyone, the owner too
    figures = _figures_closed(user)
    if not h and not figures:
        return
    try:
        b = L.boot_screen(bool(h))
        if b:
            bootinfo["home_page"] = b["home_page"]          # the desk's search / notifications settings: extend_bootinfo (set after this hook)
        heads = _filter_sidebars(bootinfo, user, h, figures)
        rules = _hide_rules(bootinfo, user, h, figures)
        if rules is not None and h:
            rules["heads"] = heads
        bootinfo["paris_workspace"]["hide"] = rules
    except Exception:  # noqa: BLE001  (the desk still opens; every hidden target is refused by the server all the same)
        frappe.log_error(title="paris_erp role_screens boot links", message=frappe.get_traceback())


def _arabic_paris_sidebar(bootinfo):
    """The desk's own sidebar of the PARIS ERP module: internal doctypes off it, the rest in Arabic (sidebar_ar). Only the view."""
    try:
        from paris_erp import sidebar_ar

        for entry in (bootinfo.get("module_sidebars") or {}).values():
            if isinstance(entry, dict) and entry.get("module") == "PARIS ERP" and isinstance(entry.get("items"), list):
                entry["items"] = sidebar_ar.arabic_sidebar(entry["items"])
                entry["label"] = "باريس"
    except Exception:  # noqa: BLE001  (the desk still opens, in English names)
        frappe.log_error(title="paris_erp arabic sidebar", message=frappe.get_traceback())


def extend_bootinfo(bootinfo=None, **kwargs):
    """STAFF SCREENS (24 Dec): Frappe 16.60 sets bootinfo.desk_settings AFTER the boot_session hooks (frappe/boot.py), so the desk's own search
    and notifications (pages outside every simple screen: the phone tab bar's Search and Notifications) are turned off here, on every boot
    (cached or not). Only the view: both pages stay refused on the server as before."""
    if not isinstance(bootinfo, dict):
        return
    try:
        user = frappe.session.user
    except AttributeError:
        return
    b = L.boot_screen(bool(held(user)))
    if b and isinstance(bootinfo.get("desk_settings"), dict):
        bootinfo["desk_settings"].update(b["desk_settings"])


def _slug_closed(h, user, slug):
    """Would the route guard refuse a desk address whose first segment is this slug (_slug_rule, the same function)? Asked without a refusal
    reaching the person: the refusal's message is taken off again. Used for the desk's shells (/desk/<shell>/...): a shell whose own name is a
    workspace (Frappe's "Build") is refused to a simple screen, with every address under it."""
    saved = list(getattr(frappe.local, "message_log", None) or [])
    try:
        _slug_rule(h, user, slug)
        return False
    except frappe.PermissionError:
        return True
    finally:
        frappe.local.message_log = saved


def _has_screen(user):
    """Would my_workspace answer this person (its own frappe.only_for)?"""
    return user == "Administrator" or bool(set(frappe.get_roles(user)) & set(SCREEN_ROLES))


def _figures_closed(user):
    """True for a person to whom number cards and dashboard charts are refused by a PARIS rule: the blind count (a cashier, a branch user
    with no accounting role, blind.is_blind) or D-036 (blind.owner_only_figures)."""
    from paris_erp import blind

    try:
        return bool(user) and user != "Guest" and bool(blind.is_blind(user) or blind.owner_only_figures(user))
    except Exception:  # noqa: BLE001
        return False


def _page_gate_ok(user, page):
    gate = PAGE_GATES.get(page)
    if not gate:
        return True
    try:
        return bool(frappe.get_attr(gate)(user))
    except Exception:  # noqa: BLE001  (a gate that cannot answer: no link)
        return False


def _action_ok(user, kind, target):
    a = L.registry_action(kind, target)
    if not a:
        return True
    from paris_erp import permission_rules as PR

    return PR.decide(user, a[0], a[1]) != "Block"


def _report_scope_ok(h, name):
    r = frappe.db.get_value("Report", name, ["name", "module", "ref_doctype"], as_dict=True, cache=True)
    if not r:
        return False
    ref_module, ref_istable = _meta(r.ref_doctype)
    return L.report_allowed(h, r.name, r.module, r.ref_doctype, ref_module, ref_istable)


def _filter_sidebars(bootinfo, user, h, figures):
    """bootinfo.module_sidebars (Frappe 16.60: every sidebar the desk draws), each one's rows filtered (role_screens_logic.filter_sidebar).
    Returns the shells (their route's first segment) whose every address is refused to this simple screen: their rows are all taken off."""
    sidebars = bootinfo.get("module_sidebars")
    if not isinstance(sidebars, dict):
        return []
    memo = {}

    def allowed(item):
        kind, target = L.link_of(item)
        key = (kind, target)
        if key not in memo:
            memo[key] = L.sidebar_link_allowed(
                h, kind, target, figures_closed=figures,
                doctype_ok=lambda d: doctype_ok(user, d) and _action_ok(user, "doctype", d),
                page_ok=lambda p: _page_gate_ok(user, p) and _action_ok(user, "page", p),
                report_ok=lambda r: _report_scope_ok(h, r))
        return memo[key]

    heads = []
    for shell, entry in sidebars.items():
        if not (isinstance(entry, dict) and isinstance(entry.get("items"), list)):
            continue
        head = L.slug(shell) if isinstance(shell, str) else ""
        if h and head and _slug_closed(h, user, head):        # every address under this shell is refused to him: no link of it at all
            entry["items"] = []
            heads.append(head)
            continue
        entry["items"] = L.filter_sidebar(entry["items"], allowed)
    return sorted(set(heads))


def _hide_rules(bootinfo, user, h, figures):
    u = bootinfo.get("user") if isinstance(bootinfo.get("user"), dict) else {}
    readable = {L.slug(d) for d in (u.get("can_read") or []) if isinstance(d, str)}
    closed, spaces = [], []
    if h:
        closed = [p for p in frappe.get_all("Page", pluck="name")
                  if not (L.page_allowed(h, p) and _page_gate_ok(user, p) and _action_ok(user, "page", p))]
        # review M1: only the workspaces this person could ever be shown (the public ones and his own). Frappe names a private workspace
        # "{title}-{for_user}": another person's would put that person's login in this browser (get_all reads without permissions)
        spaces = frappe.get_all("Workspace", or_filters=[["public", "=", 1], ["for_user", "=", user]], pluck="name")
    return L.hide_rules(h, closed, spaces, readable, figures)


# ---------------------------------------------------------------------------------------------------------------------------------------------
# the screen
def _usable(user, h, b):
    kind, target = b["kind"], b["target"]
    try:
        if kind == "page":
            if not frappe.db.exists("Page", target) or not L.page_allowed(h, target) or not frappe.get_doc("Page", target).is_permitted():
                return False
            if target in PAGE_GATES and not _page_gate_ok(user, target):        # STAFF SCREENS: the page's own server gate (no refusal)
                return False
        elif kind == "doctype":
            if not frappe.db.exists("DocType", target) or not doctype_ok(user, target) or not frappe.has_permission(target, "read", user=user):
                return False
        elif kind == "report":
            r = frappe.db.get_value("Report", target, ["name", "module", "ref_doctype"], as_dict=True)
            if not r:
                return False
            ref_module, ref_istable = _meta(r.ref_doctype)
            if not L.report_allowed(h, r.name, r.module, r.ref_doctype, ref_module, ref_istable) or not frappe.get_doc("Report", r.name).is_permitted():
                return False
        elif kind == "method":
            fn = frappe.get_attr(target)
            if fn not in frappe.whitelisted:
                return False
        else:
            return False
    except Exception:  # noqa: BLE001  (a feature not merged on this site: no button)
        return False
    if b.get("action"):
        from paris_erp import permission_rules as PR

        action, defaults = b["action"]
        if PR.decide(user, action, defaults) == "Block":
            return False
    return True


@frappe.whitelist(methods=["GET", "POST"])
def my_workspace():
    """What /desk/paris-home shows to the person signed in: his screen, his branch(es), the buttons whose target exists and that he may open,
    and the first-day guide of his role(s). Nothing here grants anything: every target checks its own rules."""
    frappe.only_for(SCREEN_ROLES)
    user = frappe.session.user
    clear_cache()
    h = held(user)
    ws = workspace(user)
    branches = []
    if h:
        from paris_erp import branch as B

        branches = list(B.user_branches(user))
    guide = []
    for w in h:
        guide += L.GUIDE.get(w, [])
    return {"screen": ws, "title": L.TITLE.get(ws, ""), "simple": bool(h), "full_desk": not h, "branches": branches,
            "branch": branches[0] if branches else None, "buttons": L.buttons_for(h, lambda b: _usable(user, h, b)), "guide": guide,
            "user_name": frappe.utils.get_fullname(user)}


def ensure_roles():
    for role in NEW_ROLES:
        if not frappe.db.exists("Role", role):
            frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)


class ScriptPage:
    """hooks.page_renderer: /paris-role-screens.js, the screens' desk script (public: the same bytes for everybody, no data in it; the rules it
    applies come from the person's own boot, paris_workspace.hide). Hiding is still not a permission: every target refuses on the server."""

    def __init__(self, path=None, http_status_code=None):
        self.path = (path or "").strip("/ ")

    def can_render(self):
        return self.path == SCRIPT_PATH

    def render(self):
        with open(SCRIPT_JS, encoding="utf-8") as f:
            r = Response(f.read(), status=200, mimetype="application/javascript")
        r.headers["Cache-Control"] = "no-cache, must-revalidate"         # a new version reaches the phone on its next visit
        r.headers["X-Content-Type-Options"] = "nosniff"
        return r
