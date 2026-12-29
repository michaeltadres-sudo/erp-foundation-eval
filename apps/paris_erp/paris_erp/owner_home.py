"""F35 (D-089) THE OWNER'S HOME SCREEN ON THE PHONE (الصفحة الرئيسية لصاحب الشركة). The arithmetic is in owner_home_logic.py.

- /paris-home: one Arabic, right-to-left page made for a 360px phone, installable on the home screen (/paris-home.webmanifest and two icons).
  The page itself holds no figure; it asks ONE server call, GET /api/method/paris_erp.owner_home.get_home, which answers a compact JSON
  (computed once per request) and the page writes it as text only. Nothing is kept on the phone (no local storage, fetch with no-store).
- Cards: today's sales per branch against the same day last week; the cash position (Cash and Bank accounts) and today's cash differences
  of the submitted closings, the open shifts and (F25, when present) the unconfirmed cash handovers; the approvals waiting (F29's inbox when
  present, else the pending PARIS cash moves and return approvals); the alerts (F7 overdue, F10 cheques due, F15 anomalies, F19 dead stock,
  F25 late handovers, the backup age, the standby protection of D-107 when present); quick actions to the screens that exist.
  A feature that is not installed on this branch is skipped cleanly (feature detection by module and function, see PROVIDERS): its card or
  line is simply absent, never an error. A feature that is present but fails shows its line as unavailable, the rest of the page still loads.
- It opens by itself when the owner signs in (on_login, after the access check): his login answer's home page is /paris-home.

Who may see it: THE OWNER ONLY (owner.is_owner), fixed and not configurable (D-097: the page is the company-wide figures of D-036, which stay
the owner's alone). Administrator and a non-owner System Manager once an owner is designated, an accountant, a branch manager, a cashier, a user
with a figures grant or any per-person rule, Guest and an impersonation session of the owner account are refused on the page and on the data
call, and every refusal is a PARIS Audit Log row (access_refused, rule OWNER-HOME). Before an owner is designated Administrator is the owner (D-033).
Hiding is not the control: the refusal is on the server, for the page, the data call and the login redirect."""
import importlib
import importlib.util
import json
import os
import secrets
import struct
import time
import zlib

import frappe
from frappe import _
from frappe.utils import add_days, cstr, now_datetime
from werkzeug.wrappers import Response

from paris_erp import owner_home_logic as L

PATH = "paris-home"
MANIFEST = "paris-home.webmanifest"
ICONS = {"paris-home-192.png": 192, "paris-home-512.png": 512}
HTML = os.path.join(os.path.dirname(__file__), "public", "html", "owner_home.html")
RULE = "OWNER-HOME"
DEAD_STOCK_TTL = 1800           # the dead stock list replays the lot ledger: its count is kept 30 minutes (server side only)

# Feature detection (merge points): (alert key, module, function). A provider is used only when its module is installed and has the function;
# it is called as the owner, so its own permission and branch rules apply (the owner sees everything). See docs/features/F35.md.
PROVIDERS = (
    ("overdue", "paris_erp.overdue", "overdue_list"),           # F7  -> {"rows", "total"}
    ("cheques", "paris_erp.cheques", "due_list"),               # F10 -> {"rows", "received_total", "issued_total"}
    ("anomalies", "paris_erp.anomaly", "anomaly_list"),         # F15 -> [rows]
    ("dead_stock", "paris_erp.dead_stock", "get_alerts"),       # F19 -> {"rows"}
    ("handover", "paris_erp.cash_handover", "pending_list"),    # F25 -> {"rows" (late flag)}
    ("legal", "paris_erp.legal_readiness", "missing_list"),     # before opening: the copy's empty legal settings -> {"rows"} (invoice review 3)
)
# The approvals inbox (F29) and the standby status (B4, D-107) are built on other branches: whichever module first answers owner_home_card()
# is used. Contract: owner_home_card() -> {"n": int, "top": [{"t": text, "a": amount, "b": branch, "at": when, "u": route}]} for approvals,
# {"ok": bool, "since": text} for the standby.
APPROVAL_CARDS = ("paris_erp.approvals_inbox", "paris_erp.approvals", "paris_erp.approval_inbox")
STANDBY_CARDS = ("paris_erp.standby", "paris_erp.standby_guard")
# TEAM-1 step 2: «فريقك» counts the cards waiting for him (owner_home_card() -> {"n", "urgent", "on"}; a count, no figure)
TEAM_CARDS = ("paris_erp.team",)
# Quick actions (MENU, Michael 24 Dec): from the one menu registry (menu_logic.OWNER_HOME: «شاشة البيع», «اسأل باريس», the approvals,
# the reports he opens most, the full desk), each shown only when its target exists and may be opened; every target keeps its own rules.


# ---------------------------------------------------------------- who may see it
def _refuse(what, user):
    from paris_erp import audit_log

    try:
        audit_log.log("access_refused", "(owner home)", what[:140], reason=f"{RULE}: {what} refused (owner only)", branch="(owner home)",
                      details={"control": "owner home", "rule": RULE, "attempt": what, "user": user, "request": audit_log.route(),
                               "before": {"owner_home": "owner account only"}, "after": {"attempted": what}},
                      sensitivity="sensitive", rule=RULE, route=audit_log.route(), outcome="refused")
        frappe.db.commit()  # nosemgrep: the record of a refused attempt must survive
    except Exception:  # noqa: BLE001
        frappe.db.rollback()


def has_permission(user=None, throw=False, what=None):
    """The owner only (fixed). False (or [OWNER_ONLY] with throw) for everybody else, logged."""
    from paris_erp import owner as OW

    user = user or frappe.session.user
    if user and user != "Guest" and OW.is_owner(user):
        return True
    if throw:
        what = what or _("The owner home screen")
        if user != "Guest":
            _refuse(cstr(what), user)
        frappe.local.message_log = []
        frappe.throw(_("[OWNER_ONLY] {0} is for the owner only.").format(what), frappe.PermissionError, title=_("PARIS owner"))
    return False


# ---------------------------------------------------------------- the data
def _branches():
    from paris_erp import branch as B

    profiles = frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="name")
    whs = sorted({B.branch_of_profile(p) for p in profiles} - {None})
    labels = {w.name: (w.warehouse_name or w.name) for w in frappe.get_all("Warehouse", filters={"name": ["in", whs]}, fields=["name", "warehouse_name"])} if whs else {}
    return [(w, labels.get(w, w)) for w in whs]


def _sales_rows(day):
    from frappe.query_builder.functions import Count, Sum

    from paris_erp import branch as B

    si = frappe.qb.DocType("Sales Invoice")
    rows = (frappe.qb.from_(si).select(si.pos_profile, si.is_return, Sum(si.grand_total).as_("total"), Count(si.name).as_("n"))
            .where((si.docstatus == 1) & (si.posting_date == day) & si.pos_profile.isnotnull() & (si.pos_profile != ""))
            .groupby(si.pos_profile, si.is_return).run(as_dict=True))
    return [{"branch": B.branch_of_profile(r.pos_profile), "is_return": int(r.is_return or 0), "total": r.total, "n": r.n} for r in rows]


def _balances(day):
    """The balance of every Cash and Bank ledger account up to today (an entry dated later, a post-dated cheque's, is not money yet)."""
    from frappe.query_builder.functions import Sum

    accounts = frappe.get_all("Account", filters={"account_type": ["in", ["Cash", "Bank"]], "is_group": 0}, fields=["name", "company", "account_type"])
    if not accounts:
        return []
    gl = frappe.qb.DocType("GL Entry")
    sums = {r.account: (r.dr or 0) - (r.cr or 0) for r in
            frappe.qb.from_(gl).select(gl.account, Sum(gl.debit).as_("dr"), Sum(gl.credit).as_("cr"))
            .where(gl.account.isin([a.name for a in accounts]) & (gl.is_cancelled == 0) & (gl.posting_date <= day)).groupby(gl.account).run(as_dict=True)}
    return [{"company": a.company, "type": a.account_type, "balance": sums.get(a.name, 0)} for a in accounts]


def _closing_rows(day):
    """The CASH lines of today's submitted (not failed) closings: expected and counted, per closing and branch (children read through their parents)."""
    from paris_erp import branch as B

    heads = [c for c in frappe.get_all("POS Closing Entry", filters={"docstatus": 1, "posting_date": day}, fields=["name", "pos_profile", "status"])
             if (c.status or "") != "Failed"]
    if not heads:
        return []
    cash_modes = set(frappe.get_all("Mode of Payment", filters={"type": "Cash"}, pluck="name"))
    by = {c.name: B.branch_of_profile(c.pos_profile) for c in heads}
    rows = frappe.get_all("POS Closing Entry Detail", filters={"parenttype": "POS Closing Entry",
                                                               "parent": ["in", list(by)]},
                          fields=["parent", "mode_of_payment", "expected_amount", "closing_amount"])
    out = [{"branch": by[r.parent], "closing": r.parent, "expected": r.expected_amount, "counted": r.closing_amount}
           for r in rows if r.mode_of_payment in cash_modes]
    seen = {r["closing"] for r in out}
    out += [{"branch": by[n], "closing": n, "expected": 0, "counted": 0} for n in by if n not in seen]      # a closing with no cash line counts as closed
    return out


def _open_shifts():
    from paris_erp import branch as B
    from paris_erp import shift_guard

    return [{"b": B.branch_of_profile(s.pos_profile), "user": s.user} for s in shift_guard.open_shifts()]


def _builtin_approvals(labels):
    from paris_erp import branch as B

    items = []
    for m in frappe.get_all("PARIS Cash Move", filters={"docstatus": 0, "approval_status": "Pending"},
                            fields=["name", "direction", "amount", "pos_profile", "creation"], order_by="creation asc", limit_page_length=200):
        b = B.branch_of_profile(m.pos_profile)
        items.append({"k": "cash_move", "d": m.direction, "a": L.money(m.amount), "b": labels.get(b, b), "at": str(m.creation)[:16], "r": m.name})
    for r in frappe.get_all("PARIS Return Approval", filters={"status": "Pending"},
                            fields=["name", "amount", "original_branch", "receiving_branch", "approver_role", "requested_on", "creation"],
                            order_by="creation asc", limit_page_length=200):
        b = r.receiving_branch or r.original_branch
        items.append({"k": "return", "a": L.money(r.amount), "b": labels.get(b, b), "at": str(r.requested_on or r.creation)[:16], "r": r.name,
                      "o": 1 if r.approver_role == "Owner" else 0})
    return items


def _module(name):
    try:
        if importlib.util.find_spec(name) is None:
            return None
    except (ImportError, ValueError):
        return None
    return importlib.import_module(name)


def _call(fn, *args, **kwargs):
    """A provider runs as the owner; whatever it fails with stays out of this answer (its messages too)."""
    log = list(getattr(frappe.local, "message_log", None) or [])
    try:
        return True, fn(*args, **kwargs)
    except Exception:  # noqa: BLE001
        return False, None
    finally:
        frappe.local.message_log = log


def _rows(res):
    if isinstance(res, dict):
        return list(res.get("rows") or [])
    return list(res or [])


def _summarise(key, res):
    rows = _rows(res)
    if key == "overdue":
        return L.alert(key, len(rows), (res or {}).get("total") if isinstance(res, dict) else None)
    if key == "cheques":
        return L.alert(key, len(rows), None, rec=L.money((res or {}).get("received_total")), iss=L.money((res or {}).get("issued_total")))
    if key == "handover":
        late = sum(1 for r in rows if r.get("late"))
        return L.alert(key, len(rows), sum(L.money(r.get("amount")) for r in rows), late=late)
    return L.alert(key, len(rows))


def _dead_stock(fn):
    key = "paris_owner_home_dead_stock"
    hit = frappe.cache.get_value(key)
    if hit is not None:
        return True, {"rows": [None] * int(hit)}
    ok, res = _call(fn)
    if ok:
        frappe.cache.set_value(key, len(_rows(res)), expires_in_sec=DEAD_STOCK_TTL)
    return ok, res


def _card(names):
    for name in names:
        mod = _module(name)
        fn = getattr(mod, "owner_home_card", None) if mod else None
        if fn:
            ok, res = _call(fn)
            return (res if ok and isinstance(res, dict) else {"error": 1})
    return None


def _backup():
    folder = frappe.get_site_path("private", "backups")
    newest = None
    try:
        for f in os.listdir(folder):
            if f.endswith(".sql.gz") or f.endswith(".sql"):
                m = os.path.getmtime(os.path.join(folder, f))
                newest = m if newest is None or m > newest else newest
    except OSError:
        newest = None
    return L.backup_state(newest, time.time())


def _actions():
    from paris_erp import menu

    ok, out = _call(menu.home_actions)
    out = [a for a in (out or []) if isinstance(a, dict) and isinstance(a.get("u"), str)] if ok else []
    if not any(a.get("k") == "desk" for a in out):
        out.append({"k": "desk", "l": "النظام الكامل", "u": "/desk"})
    return out


def build(day=None):
    from paris_erp import clock

    day = day or clock.today()
    week = add_days(day, -7)
    branches = _branches()
    labels = dict(branches)
    off, alerts = [], []
    sales = L.sales_card(branches, _sales_rows(day), _sales_rows(week))
    cash = L.cash_card(_balances(day))
    cash["diff"] = L.diff_card(_closing_rows(day), labels)
    shifts = _open_shifts()
    cash["open"] = len(shifts)
    for key, modname, fname in PROVIDERS:
        mod = _module(modname)
        fn = getattr(mod, fname, None) if mod else None
        if not fn:
            off.append(key)
            continue
        ok, res = _dead_stock(fn) if key == "dead_stock" else _call(fn)
        if not ok:
            alerts.append({"k": key, "err": 1, "lvl": "warn"})
            continue
        a = _summarise(key, res)
        alerts.append(a)
        if key == "handover":
            cash["ho"] = {"n": a["n"], "a": a.get("a", 0.0), "late": a.get("late", 0)}
    alerts.append(L.alert("backup", 0, **_backup()))
    standby = _card(STANDBY_CARDS)
    if standby is None:
        off.append("standby")
    elif standby.get("error"):
        alerts.append({"k": "standby", "err": 1, "lvl": "warn"})
    else:
        alerts.append(L.alert("standby", 0, ok=bool(standby.get("ok")), since=cstr(standby.get("since")) or None))
    inbox = _card(APPROVAL_CARDS)
    if inbox is None:
        off.append("approvals_inbox")
    appr = L.approvals_card(_builtin_approvals(labels), inbox if inbox and not inbox.get("error") else None)
    team = _card(TEAM_CARDS)
    if team is None:
        off.append("team")
    team = {k: int(team.get(k) or 0) for k in ("n", "urgent", "on", "error")} if team else None
    return L.assert_no_cost({"v": 1, "team": team, "at": str(now_datetime())[:16], "day": str(day), "wk": str(week), "sales": sales, "cash": cash, "appr": appr,
                             "alerts": L.sort_alerts(alerts), "actions": _actions(), "off": off})


def _memo_key():
    return (id(getattr(frappe.local, "request", None)), frappe.session.user)


def clear_cache():
    frappe.local.paris_owner_home = None


@frappe.whitelist(methods=["GET"])
def get_home():
    """The owner home screen's data, one compact JSON, computed once per request (the owner only)."""
    has_permission(throw=True, what=_("The owner home screen"))
    memo = getattr(frappe.local, "paris_owner_home", None)
    if memo and memo[0] == _memo_key():
        return memo[1]
    data = build()
    frappe.local.paris_owner_home = (_memo_key(), data)
    return data


# ---------------------------------------------------------------- opens on login (the owner only)
def on_login(login_manager=None):
    """hooks.on_login, after the access check: the owner's login answer sends him to /paris-home (a redirect-to in the address still wins).
    Nobody else is touched; an impersonation session is never the owner (owner.is_owner)."""
    from paris_erp import owner as OW

    user = getattr(login_manager, "user", None)
    if not user or user == "Guest" or not OW.is_designated(user) or OW._impersonated():
        return
    frappe.local.flags.home_page = PATH


# ---------------------------------------------------------------- the page, its manifest and icons (no data in any of them)
def manifest():
    return {"name": "PARIS - الرئيسية", "short_name": "PARIS", "lang": "ar", "dir": "rtl", "start_url": "/paris-home", "scope": "/paris-home",
            "display": "standalone", "background_color": "#ffffff", "theme_color": "#0b3d91",
            "icons": [{"src": f"/{name}", "sizes": f"{size}x{size}", "type": "image/png", "purpose": "any"} for name, size in ICONS.items()]}


def _png(size):
    """A plain icon (a white square on the brand blue), drawn here so no image file or build step is needed."""
    blue, white = b"\x0b\x3d\x91", b"\xff\xff\xff"
    lo, hi = size * 3 // 10, size * 7 // 10
    edge, mid = blue * size, blue * lo + white * (hi - lo) + blue * (size - hi)
    raw = b"".join(b"\x00" + (mid if lo <= y < hi else edge) for y in range(size))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))


REFUSED_PAGE = ("<!doctype html><html lang=\"ar\" dir=\"rtl\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
                "<title>PARIS</title><body style=\"font-family:sans-serif;padding:24px\"><h2>الصفحة دي لصاحب الشركة بس</h2>"
                "<p><a href=\"/desk\">رجوع للنظام</a></p></body></html>")


def _with_nav(html):
    """MENU (24 Dec): the fixed bar and «رجوع» (public/js/paris_nav.js, inlined with this page's nonce; paris_erp.menu.with_nav)."""
    from paris_erp import menu

    return menu.with_nav(html)


class OwnerHomePage:
    """hooks.page_renderer: /paris-home (the owner only), /paris-home.webmanifest and the icons (public: they carry no data)."""

    def __init__(self, path=None, http_status_code=None):
        self.path = (path or "").strip("/ ")

    def can_render(self):
        return self.path == PATH or self.path == MANIFEST or self.path in ICONS

    @staticmethod
    def _headers(r, nonce=None):
        r.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "same-origin"
        if nonce:
            r.headers["Content-Security-Policy"] = (f"default-src 'self'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src 'self' data:; "
                                                    "connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        return r

    def render(self):
        if self.path == MANIFEST:
            r = Response(json.dumps(manifest(), ensure_ascii=False), status=200, mimetype="application/manifest+json")
            r.headers["Cache-Control"] = "public, max-age=3600"
            return r
        if self.path in ICONS:
            r = Response(_png(ICONS[self.path]), status=200, mimetype="image/png")
            r.headers["Cache-Control"] = "public, max-age=86400"
            return r
        user = frappe.session.user
        if not user or user == "Guest":
            r = Response("", status=302)
            r.headers["Location"] = "/login?redirect-to=/paris-home"
            return self._headers(r)
        if not has_permission(user):
            _refuse("The owner home page /paris-home", user)
            return self._headers(Response(REFUSED_PAGE, status=403, mimetype="text/html"))
        nonce = secrets.token_urlsafe(16)
        with open(HTML, encoding="utf-8") as f:
            body = _with_nav(f.read()).replace("{{NONCE}}", nonce)
        return self._headers(Response(body, status=200, mimetype="text/html"), nonce)
