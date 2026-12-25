"""MENU (Michael 24 Dec 2026: look 2 "شريط ثابت" and «رجوع» on every screen). The registry and its rules are in menu_logic (pure, tested by
tests/paris/test_menu.py); this module asks Frappe, for the person signed in, which entries exist and may be opened.

- my_menu(): the person's home, fixed bar, doors and entries (GET; read by public/js/paris_nav.js on every screen and by /paris-menu).
- /paris-menu: the doors and the reports list, one Arabic phone page like the owner home (no figure in it).
- usable(): EXACTLY what the target itself asks, nothing more and nothing less: role_screens._usable for desk pages, lists, reports and methods
  (the staff screens' own detection: exists + the screen's scope + page / report roles or DocPerm read + the feature's D-097 action), and the
  phone page's own refusal() for /ask, /paris-cashflow, /paris-obligations, /paris-advances, /stocktake (each writes nothing).
The menu gives no access and changes no permission: a hidden entry is still refused by its own server check if its address is typed, and a
shown entry is still checked by its target when it opens."""
import importlib
import os
import secrets

import frappe
from werkzeug.wrappers import Response

from paris_erp import menu_logic as L
from paris_erp import role_screens as RS

PATH = "paris-menu"
HTML = os.path.join(os.path.dirname(__file__), "public", "html", "menu.html")
# the bar's script: inlined (with the page's nonce) in every phone page at the marker, and served at /paris-nav.js for the desk
# (app_include_js): read from the app, so no `bench build` and no /assets copy is needed (as /paris-pos-sw.js, sw.py)
NAV_JS = os.path.join(os.path.dirname(__file__), "public", "js", "paris_nav.js")
NAV_PATH = "paris-nav.js"
NAV_MARK = "<!--PARIS_NAV-->"
# who has a menu: the staff screens' roles, the owner, a System Manager (the same people as role_screens.my_workspace)
MENU_ROLES = RS.SCREEN_ROLES


def _www_usable(user, e):
    try:
        mod = importlib.import_module(e["module"])
    except ImportError:          # a feature not merged on this site: no button
        return False
    refusal = getattr(mod, "refusal", None)
    if refusal is None:
        return False
    log = list(getattr(frappe.local, "message_log", None) or [])
    try:
        return not refusal(user)
    except Exception:  # noqa: BLE001  (a page that cannot answer: no button)
        return False
    finally:
        frappe.local.message_log = log


def usable(user, h, e):
    """True when the entry's target exists on this site and this person may already open it (the target's own checks, asked here)."""
    kind = e["kind"]
    if kind == "doctype" and frappe.db.get_value("DocType", e["target"], "read_only"):
        return False             # a read-only doctype has no list the desk can open by address ("User Cannot Search")
    if kind in ("page", "doctype", "report", "method"):
        return RS._usable(user, h, {"kind": kind, "target": e["target"], "action": e.get("action")})
    if kind == "www":
        return _www_usable(user, e)
    if kind == "desk":
        from paris_erp.owner import is_owner

        return not h and (is_owner(user) or "System Manager" in frappe.get_roles(user))
    return False


def screens_of(user):
    """The screens whose menu this person sees: the owner's, his simple screens, or () for the full desk (a System Manager)."""
    ws = RS.workspace(user)
    if ws == L.OWNER:
        return (L.OWNER,)
    return RS.held(user)


def menu_of(user):
    RS.clear_cache()
    h = RS.held(user)
    memo = {}

    def ok(e):
        if e["key"] not in memo:
            memo[e["key"]] = bool(usable(user, h, e))
        return memo[e["key"]]

    return L.menu_for(screens_of(user), ok)


@frappe.whitelist(methods=["GET"])
def my_menu():
    """The menu of the person signed in: home, bar, doors, entries. Only what he may already open; it grants nothing."""
    frappe.only_for(MENU_ROLES)
    return menu_of(frappe.session.user)


def home_actions(user=None):
    """The owner home's buttons (owner_home._actions), from the registry, checked the same way."""
    user = user or frappe.session.user
    RS.clear_cache()
    h = RS.held(user)
    return L.home_actions(lambda e: usable(user, h, e))


def nav_script():
    with open(NAV_JS, encoding="utf-8") as f:
        return f.read()


def with_nav(html):
    """A phone page with the bar: its marker becomes the script, with the page's own nonce (filled in by the page after this). A page without
    the marker is returned unchanged; if the script cannot be read the page still opens (without the bar)."""
    if NAV_MARK not in html:
        return html
    try:
        js = nav_script().replace("</", "<\\/")
    except OSError:
        return html.replace(NAV_MARK, "")
    return html.replace(NAV_MARK, _signout_token() + '<script nonce="{{NONCE}}">' + js + "</script>", 1)


def _signout_token():
    """Review M3 (24 Dec): «خروج» on a phone page posts Frappe's own /api/method/logout, which asks for this session's CSRF token (Frappe's
    own desk and web pages carry it the same way). Only for a person signed in; letters, digits, - and _ only. Every phone page is sent
    no-store (never cached), and a page without it still signs out when the session has no token yet.
    Re-review N4 of fb17d26: the token is READ from the session (frappe.local.session.data.csrf_token), never made: frappe.sessions' token getter creates
    and saves one for a session that had none (a write on every phone page). With none, Frappe's logout does not ask for one."""
    try:
        if not frappe.session.user or frappe.session.user == "Guest":
            return ""
        sess = getattr(frappe.local, "session", None)
        data = (sess.get("data") if isinstance(sess, dict) else getattr(sess, "data", None)) or {}
        raw = data.get("csrf_token") if isinstance(data, dict) else getattr(data, "csrf_token", None)
        token = "".join(c for c in str(raw or "") if c.isalnum() or c in "-_")
    except Exception:  # noqa: BLE001
        return ""
    return f'<span id="pn-csrf" hidden data-t="{token}"></span>' if token else ""


class NavScriptPage:
    """hooks.page_renderer: /paris-nav.js, the bar's script for the desk (public: it carries no data; what it draws comes from my_menu)."""

    def __init__(self, path=None, http_status_code=None):
        self.path = (path or "").strip("/ ")

    def can_render(self):
        return self.path == NAV_PATH

    def render(self):
        r = Response(nav_script(), status=200, mimetype="application/javascript")
        r.headers["Cache-Control"] = "no-cache, must-revalidate"         # a new version reaches the phone on its next visit
        r.headers["X-Content-Type-Options"] = "nosniff"
        return r


class MenuPage:
    """hooks.page_renderer: /paris-menu. Signed-in people only; the page holds no figure and lists only what my_menu answers."""

    def __init__(self, path=None, http_status_code=None):
        self.path = (path or "").strip("/ ")

    def can_render(self):
        return self.path == PATH

    @staticmethod
    def _headers(r, nonce=None):
        r.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "same-origin"
        if nonce:
            r.headers["Content-Security-Policy"] = (f"default-src 'self'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src 'self' data:; "
                                                    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        return r

    def render(self):
        user = frappe.session.user
        if not user or user == "Guest":
            r = Response("", status=302)
            r.headers["Location"] = "/login?redirect-to=/" + PATH
            return self._headers(r)
        nonce = secrets.token_urlsafe(16)
        with open(HTML, encoding="utf-8") as f:
            body = with_nav(f.read()).replace("{{NONCE}}", nonce)
        return self._headers(Response(body, status=200, mimetype="text/html"), nonce)
