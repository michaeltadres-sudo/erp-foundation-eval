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
import frappe
from frappe import _

from paris_erp import role_screens_logic as L

SEARCH = "frappe.utils.global_search.search"
SIDEBAR = "frappe.desk.desktop.get_workspace_sidebar_items"
PAGE_METHODS = {"frappe.desk.desk_page.getpage": "name", "frappe.desk.desk_page.get": "name"}
WORKSPACE_METHODS = {"frappe.desk.desktop.get_desktop_page", "frappe.desk.desktop.save_new_widget", "frappe.desk.desktop.get_workspace_content"}
REPORT_KEYS = ("report_name", "report")
SCREEN_ROLES = tuple(L.ROLE_OF) + ("System Manager", "PARIS Owner")
NEW_ROLES = ("PARIS Stock Keeper", "PARIS Salesperson")       # D-075 stock keeper (same name as F18), F5 salesperson login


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


def boot_session(bootinfo):
    """The desk boot: the screen, and (simple screen) only the doctypes of the scope in the lists the awesome bar and menus read."""
    try:
        user = frappe.session.user
    except AttributeError:
        return
    clear_cache()
    h = held(user)
    ws = workspace(user)
    pages = sorted(L.ALWAYS_PAGES | set().union(*(L.SCOPE[w]["pages"] for w in h))) if h else []
    bootinfo["paris_workspace"] = {"screen": ws, "simple": bool(h), "home": L.HOME_PAGE, "pages": pages}
    if not h:
        return
    u = bootinfo.get("user")
    if not isinstance(u, dict):
        return
    keys = [k for k, v in u.items() if k.startswith("can_") and isinstance(v, list)]
    _prime({d for k in keys for d in u[k] if isinstance(d, str)})
    for k in keys:
        u[k] = [d for d in u[k] if not isinstance(d, str) or doctype_ok(user, d)]


# ---------------------------------------------------------------------------------------------------------------------------------------------
# the screen
def _usable(user, h, b):
    kind, target = b["kind"], b["target"]
    try:
        if kind == "page":
            if not frappe.db.exists("Page", target) or not L.page_allowed(h, target) or not frappe.get_doc("Page", target).is_permitted():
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
