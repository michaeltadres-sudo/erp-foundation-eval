You are an independent senior reviewer (Frappe 16 / ERPNext 16 and application security). Review ONE feature of a custom Frappe app, "paris_erp", for a chain of clothing shops in Egypt. Only test data exists; nothing is live.

Feature: F29 "Owner approvals inbox". Everything you need is below: the feature description (acceptance criteria), then the full code of the feature. The app never changes ERPNext/Frappe core; Frappe has_permission hooks can only deny; Administrator skips hooks; "D-036" means: once an owner is designated, Administrator and a System Manager who is not an accountant must never see company figures. "D-097" is the per-person permission system: a PARIS Permission Rule gives one person Grant / Ask / Block for one action, optionally for one branch; "Ask" means the person's attempt becomes a request the owner answers.

What to check, and report ONLY real problems you can point to in the code:
1. Access: can anyone other than the owner see or decide something through this feature that they should not? Think of: cashier, branch manager (with and without a Grant), plain user, Guest, Administrator / System Manager after D-036, another branch's or another person's item, owner-only kinds.
2. Wrong outcomes: does every decision do exactly what the description says and nothing more? Think of: the document sources, permission requests and the rules they create, the audit log, the notifications, the daily reminder.
3. The owner's reminder setting: can anyone but the owner change it?
4. Robustness: bad or unusual arguments, the same call repeated or made by two people at once, anything that writes data while reading, the daily job running twice.
5. Anything in the "Known limits" section that is really a bug.

Output format (strict). For each finding:
- Claim N: one line title
- Severity: security / money-or-stock correctness / minor
- File and function (and line if you can)
- What goes wrong, concretely
- How to reproduce it: which user, which call (method name and arguments), what they get, what they should get
If you find nothing in a category, say "None found" for it. Do not suggest style changes. Do not invent code that is not shown. If something depends on code that is not shown, say "depends on <name>, not shown" instead of guessing.

=====================================================================

===== FILE: docs/features/F29.md =====
```
# F29 — Owner approvals inbox (D-086) / صندوق الموافقات

Built by Claude Duet on `paris-f-approvals` from `paris-audit` d51a473. Test build, fake data only.

## What it does
One phone page that lists everything waiting for the owner, from every feature, oldest first: amount, branch, who asked, how long it has
waited, a link to the document and to its evidence (receipt / photo) when the document has one. Approve or reject in one tap (a reject needs a
reason of at least 10 characters; an approve takes an optional note).

The inbox never decides anything itself: each kind of request is a **source** in a registry (`paris_erp/approvals_logic.py: SOURCES`), and
the buttons call **the document's own approve / reject method** as the person who tapped, with the same arguments the document's own screen
uses. So every rule of the document applies unchanged: its roles and D-097 actions, branch checks, step-up (session-level, the same
`[STEP_UP_REQUIRED]` / `AC-STEPUP` refusal), single decision, logging. Before calling it the inbox also:
- refuses a source whose feature is not installed (`[SOURCE_MISSING]`), a source decided only on its own screen (`[DECIDE_ON_ITS_SCREEN]`);
- decides only an item that still matches the source's "waiting" filter (`[NOT_WAITING]`: decided, changed or unknown);
- for a person other than the owner: runs the source's own request guard (`refuse_request`, D-036 / scope), and the item must be in that
  person's own list (`frappe.get_list` + `has_permission`), else `[NOT_FOUND]`;
- logs `approval_inbox_decision` in PARIS Audit Log (who, source, decision, reason, branch).

**Feature detection:** a source whose module, doctype table or marker field is missing is shown as "غير مركّب بعد" and skipped; a source
that errors is shown as "خطأ في التحميل" and never hides the others.

| Source (screen label) | Document / method it calls | State on paris-audit | Merge point |
|---|---|---|---|
| مصروفات الفروع (expenses, F12) | PARIS Branch Expense, `Pending Approval`; `paris_erp.expenses.approve(name, note)` / `reject(name, reason)` | not installed | F12 branch: names as on w12; check after merge |
| شيكات (cheques, F10) | PARIS Cheque, `Pending Confirmation`; `paris_erp.cheques.set_status(name, status="In Hand" / "Cancelled", reason)` | not installed | F10: confirm the status names after merge |
| خصومات فوق الحد (discounts, F37) | PARIS Discount Approval, `Pending`, today only; `paris_erp.discounts.decide_discount_approval(approval, approve, note)` | not installed | F37 |
| مرتجعات تحتاج موافقة (refunds) | PARIS Return Approval, `Pending`; `paris_erp.api.pos.decide_return_approval` | **live** (tested) | — |
| سحب نقدية (cash moves) | PARIS Cash Move, Pending + draft; `paris_erp.api.pos.approve_cash_move(cash_move, approve)` (no text argument) | live (not decided in the runtime test: needs an open shift) | — |
| جرد (stocktake differences, F4) | PARIS Stocktake, `Submitted`; `paris_erp.stocktake.approve` / `reject` | not installed | F4 |
| تحويلات مقترحة (transfer suggestions, F18) | PARIS Transfer Suggestion, `Open`; `paris_erp.transfer_suggest.approve` / `dismiss(names=[...], note)` | not installed | F18 |
| أوامر شراء مقترحة (PO drafts, F22) | draft Purchase Order with `paris_auto_po`; approve = ERPNext submit (`check_permission("submit")`, F22's own APO-APPROVE hook); no reject in the inbox | not installed | F22 |
| سلف (advances) | placeholder `paris_erp.advances` / PARIS Employee Advance | not installed (no such feature yet) | the advances feature: fix the names when it exists |
| إقفال الشهر (month close, F17) | link only (opens the month close screen) | live: previous month not closed per company | F17: `month_close_logic.period_name` |
| طلبات صلاحية (permission requests, D-097 "Ask") | the inbox's own answer: approve = a Grant **for that branch, valid today only** (through the rule's own validate); reject = answered | live (tested) | — |
| طلبات الطوارئ (emergency requests) | link only (approval needs the approver's passkey) | live | — |

Cash handover (F25) is not a source: it is the receiver confirming an amount, not an owner approval.

## How Michael uses it from his phone
1. Open **صندوق الموافقات** (`/app/paris-approvals`). The title shows the count; each card: the kind, "منذ N ساعة", the amount, "الفرع",
   "الطالب", and the links **فتح المستند** / **الإثبات**.
2. Tap **موافقة** (optional note) or **رفض** — the box asks "سبب الرفض (10 أحرف على الأقل)". If the document needs a fresh code, the same
   step-up as on the document appears; nothing changes until it passes.
3. Under the list, each source shows its state: غير مركّب بعد (not installed), غير متاح لك (no access), خطأ في التحميل (error), للمالك فقط
   (owner only).
4. A permission request (someone hit "Ask") is approved for **today and that branch only**; to give more, he edits the person's rule.

Badge: `paris_erp.approvals.badge` returns the count only.
Daily reminder (09:00): if items wait longer than his hours, one desk alert and one **PARIS WhatsApp Message queued Pending** (never sent),
counts per kind only — no amounts, names or document numbers; once a day.

## Settings (owner only)
PARIS Settings → "Owner approvals inbox (F29) / صندوق الموافقات" → `approvals_reminder_hours` (default 24; 0 = default; 1..720).
Permission level 1, guarded like the other owner limits (`limits.APPROVALS_OWNER_FIELDS`: owner only, step-up when enforcing, reason logged).

## Permissions (D-097)
| Action | Default | Meaning |
|---|---|---|
| APR-VIEW | nobody (owner only) | see the inbox (only what the person's own permissions show; owner-only kinds hidden; fields above permlevel 0 dropped) |
| APR-DECIDE | nobody (owner only) | decide through the inbox (also needs APR-VIEW); the document's own rules still apply |

Fixed (no rule changes them): the designated owner always; a PARIS Cashier never, even with a Grant; D-036 — a System Manager or Administrator
who is not the designated owner gets `[COMPANY_FIGURES]`; permission requests, month close and emergency are owner only; a granted person
never decides another branch's or another person's item (`[NOT_FOUND]`).

## Tests
- `tests/paris/test_f29_approvals.py` (pure, 14): registry soundness, every task source listed, methods inside paris_erp and each document
  source calling its own module, decisions, reasons, call arguments, order, reminder hours / text, grant plan.
- `tests/paris/f29_runtime_attacks.py` (bench console, paris-features): a fake source with its own rules (ToDo), a missing and a broken
  source; owner lists; plain user / branch manager without grant / cashier (even with a Grant) refused; self grant refused; granted manager sees
  only his own items, never owner-only sources; VIEW without DECIDE has no buttons and cannot decide; another manager's item `[NOT_FOUND]` and
  unchanged; the document's step-up refusal comes back unchanged and nothing changes; reject reasons; decided twice `[NOT_WAITING]`; unlisted
  document refused; unknown source / decision; real refunds approved and rejected through `decide_return_approval`; permission requests
  (branch grant today, answered twice, no-branch ask → `[ASK_RULE_EDIT]`, reject); daily reminder (Pending, counts only, once a day); owner-only
  setting; D-036 with a designated owner. Every negative check has a positive control.

## Known limits
- The other features' adapters are written from their branches (w12, w10, w37, w18, w4, w22, w17) and checked only by feature detection
  here; after each merge, run the runtime test with that feature installed.
- Advances: no such feature yet; names are placeholders.
- Cash move approval is listed but not decided in the runtime test (needs an open POS shift).
- PO drafts are approved (submitted) only; rejecting a draft is done on its own screen.
- A granted (non-owner) person sees nothing from sources whose doctype his roles cannot read (e.g. refunds).

```

===== FILE: apps/paris_erp/paris_erp/approvals.py =====
```
"""F29 OWNER APPROVALS INBOX (owner decision D-086). The rules are in approvals_logic.py; this is the Frappe side.

- inbox(): one list of everything waiting for the owner across the app, from the registry of sources (approvals_logic.SOURCES): amount,
  branch, who asked, age in hours and the evidence link of each item, oldest first. A source whose module, doctype or field is missing on this
  site is skipped cleanly (feature detection; shown as "not installed"); a source that fails is shown as an error and the others still load.
- decide(source, name, decision, reason): approve / reject in one tap. The inbox never writes a source document: it calls the document's OWN
  approve / reject method (the registry names it) as the person who tapped, so every rule of the document applies unchanged (who decides,
  branch, four eyes, states, reasons, step-up) and the refusal comes back with the document's own code. Approval through the inbox is never
  weaker than on the document itself. Before the call the inbox also runs the source's own request guard (refuse_request) for a person who is
  not the owner, and decides only what it lists (the item must still match the source's waiting filter). A rejection always needs a reason.
  Every decision is a PARIS Audit Log row (approval_inbox_decision).
- Who: the owner, by default only (D-097 actions APR-VIEW / APR-DECIDE, default roles none). A person the owner grants sees only what the
  source's own list rules show him (frappe.get_list as that person, fields above permission level 0 left out) and never the owner-only
  sources (permission requests, month close, emergency). Fixed, never configurable: Guest, a PARIS Cashier, and (D-036, once an owner is
  designated) Administrator and a System Manager who is no accountant see nothing.
- Permission requests (D-097 "Ask"): the owner approves one with a Grant for the asked branch valid TODAY only, beside his general Ask rule
  (approvals_logic.grant_plan: his Ask rule is never lost); when that is not possible he changes the rule on its own screen. A rejection is
  recorded and the person is told.
- badge(): the count only. scheduled(): every morning one desk alert and one WhatsApp message to the owner (QUEUED as PARIS WhatsApp Message,
  Pending; nothing is sent here) when items wait longer than the owner's hours (PARIS Settings approvals_reminder_hours, owner only), counts
  per source only, at most once a day. Nothing posts or changes a price by itself."""
import importlib
import importlib.util
import json

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, cstr, flt, get_datetime, getdate, now_datetime

from paris_erp import approvals_logic as L
from paris_erp import branch as B
from paris_erp import clock
from paris_erp import permission_rules as PR

ACTIONS = {"APR-VIEW": (), "APR-DECIDE": ()}          # D-097: the owner only, unless he grants a person (PARIS Permission Rule)
WHAT = {"APR-VIEW": "Viewing the owner approvals inbox", "APR-DECIDE": "Deciding from the owner approvals inbox"}
CASHIER_ROLE = "PARIS Cashier"
SETTING = "approvals_reminder_hours"
OWNER_ONLY_KINDS = ("grant", "month_close", "emergency")
LIMIT = 200
ASK_EVENT, ANSWERED_EVENT = "permission_ask", "approval_ask_answered"
ASK_DAYS = 7
TEST_SOURCES = []           # runtime tests only (read while frappe.flags.paris_f29_test_sources is set by Python code): fake sources


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(is_owner(user))


def _refuse(code, msg, exc=frappe.PermissionError):
    frappe.throw(_("[{0}] {1}").format(code, msg), exc, title=_("PARIS approvals"))


def has_permission(action, user=None):
    """The inbox's own gate (D-097): "owner" for the owner, "granted" for a person he granted; everybody else is refused."""
    from paris_erp import audit_log, blind

    user = user or frappe.session.user
    if _is_owner(user):
        return "owner"
    if not user or user == "Guest":
        _refuse("NOT_ALLOWED", _("Sign in first."))
    if blind.owner_only_figures(user):          # D-036: fixed, whatever the owner's rule
        audit_log.defer("permission_refused", None, None, reason=WHAT[action], details={"action": action, "user": user, "fixed": "D-036"})
        _refuse("COMPANY_FIGURES", _("The owner approvals inbox is the designated owner's (D-036)."))
    if CASHIER_ROLE in frappe.get_roles(user):     # fixed: a till account never reaches the owner's inbox
        audit_log.defer("permission_refused", None, None, reason=WHAT[action], details={"action": action, "user": user, "fixed": "cashier"})
        _refuse("NOT_ALLOWED", _("The owner approvals inbox is not open to a cashier account."))
    PR.require(action, ACTIONS[action], WHAT[action], code="NOT_ALLOWED")
    return "granted"


# ================================================================ the registry
def sources():
    out = list(L.SOURCES)
    if frappe.flags.get("paris_f29_test_sources"):
        out += list(TEST_SOURCES)
    return out


def _source(key):
    if not isinstance(key, str):
        _refuse("BAD_PAYLOAD", _("Unknown source."), frappe.ValidationError)
    for s in sources():
        if s.key == key:
            return s
    _refuse("BAD_PAYLOAD", _("Unknown source."), frappe.ValidationError)


def _method(path):
    try:
        return frappe.get_attr(path)
    except Exception:  # noqa: BLE001
        return None


def _offered(c):
    if c is None:
        return False
    if c.method in ("submit", "grant"):
        return True
    return _method(c.method) is not None


def present(src):
    """Feature detection: the source's module imports, its doctype has a table, its marker field exists."""
    try:
        if importlib.util.find_spec(src.module) is None:
            return False
        importlib.import_module(src.module)
    except Exception:  # noqa: BLE001
        return False
    if src.doctype:
        if not frappe.db.table_exists(src.doctype):
            return False
        if src.requires_field and not frappe.get_meta(src.doctype).has_field(src.requires_field):
            return False
    return True


def _guard(src, user, name=None):
    """The source's own request guard (D-036 / scope on every route) for a person who is not the owner: never weaker than the source."""
    try:
        mod = importlib.import_module(src.module)
    except Exception:  # noqa: BLE001
        return
    fn = getattr(mod, "refuse_request", None)
    if callable(fn) and src.doctype:
        fd = {"doctype": src.doctype}
        if name:
            fd["name"] = name
        fn(user, "/api/method/paris_erp.approvals.decide", frappe._dict(fd))


# ================================================================ the items
def _slug(doctype):
    return frappe.scrub(doctype).replace("_", "-")


def _who(user):
    if not user:
        return None
    try:
        return frappe.utils.get_fullname(user)
    except Exception:  # noqa: BLE001
        return user


def _item(src, name, amount=None, branch=None, by=None, on=None, link=None, evidence=None, title=None, now=None, actions=True):
    return {"source": src.key, "label": src.label, "name": name, "title": title, "amount": None if amount is None else flt(amount, 2),
            "branch": branch, "by": by, "by_name": _who(by), "on": str(on) if on else None, "age_hours": L.age_hours(get_datetime(on) if on else None, now),
            "link": link, "evidence": evidence,
            "can_approve": bool(actions and _offered(src.approve)), "can_reject": bool(actions and _offered(src.reject))}


def _doc_rows(src, user, owner_mode, now):
    meta = frappe.get_meta(src.doctype)
    wanted = [f for f in ("name", src.amount, src.branch, src.branch_from_profile, src.by, src.on, src.evidence) if f]
    if not owner_mode:          # a granted person: no field above permission level 0 (cost, values)
        wanted = [f for f in wanted if not (meta.get_field(f) and cint(meta.get_field(f).permlevel) > 0)]
    fields = list(dict.fromkeys(wanted))
    filters = dict(src.pending)
    if src.today_only and src.on:
        filters[src.on] = [">=", str(clock.today())]
    getter = frappe.get_all if owner_mode else frappe.get_list
    rows = getter(src.doctype, filters=filters, fields=fields, order_by="creation asc", limit_page_length=LIMIT)
    out = []
    for r in rows:
        branch = r.get(src.branch) if src.branch else (B.branch_of_profile(r.get(src.branch_from_profile)) if src.branch_from_profile and r.get(src.branch_from_profile) else None)
        out.append(_item(src, r.name, amount=r.get(src.amount) if src.amount else None, branch=branch, by=r.get(src.by), on=r.get(src.on),
                         link=f"/app/{_slug(src.doctype)}/{r.name}", evidence=r.get(src.evidence) if src.evidence else None, now=now))
    return out


def _asks(open_only=True):
    since = add_to_date(now_datetime(), days=-ASK_DAYS)
    rows = frappe.get_all("PARIS Audit Log", filters={"event": ASK_EVENT, "logged_at": [">=", since]},
                          fields=["name", "user", "reason", "details", "logged_at", "reference_doctype", "reference_name"], order_by="logged_at desc",
                          limit_page_length=1000)
    if not rows or not open_only:
        return rows
    answered = set(frappe.get_all("PARIS Audit Log", filters={"event": ANSWERED_EVENT, "reference_doctype": "PARIS Audit Log",
                                                              "reference_name": ["in", [r.name for r in rows]]}, pluck="reference_name",
                                  limit_page_length=0))
    return [r for r in rows if r.name not in answered]


def _ask_key(r):
    d = _details(r)
    return (cstr(d.get("user") or r.user), cstr(d.get("action")), cstr(d.get("branch") or ""))


def _details(r):
    try:
        d = json.loads(r.details or "{}")
    except (TypeError, ValueError):
        d = {}
    return d if isinstance(d, dict) else {}


def _grant_rows(src, now):
    out, seen = [], set()
    for r in _asks():
        k = _ask_key(r)
        if k in seen or not k[1]:
            continue            # the newest request of the same person, action and branch stands for the others
        seen.add(k)
        out.append(_item(src, r.name, branch=k[2] or None, by=k[0], on=r.logged_at, title=f"{cstr(r.reason)[:200]} ({k[1]})",
                         link=f"{src.route}?user={k[0]}", now=now))
    return out


def _emergency_rows(src, now):
    rows = frappe.get_all(src.doctype, filters={"status": "Waiting"}, fields=["name", "switch", "reason", "requested_at"], order_by="requested_at asc",
                          limit_page_length=LIMIT)
    return [_item(src, r.name, on=r.requested_at, title=f"{r.switch}: {cstr(r.reason)[:200]}", link=f"{src.route}/{r.name}", now=now, actions=False)
            for r in rows]


def _month_rows(src, now):
    from paris_erp import month_close_logic as M

    first = getdate(clock.today()).replace(day=1)
    start = add_to_date(first, months=-1)
    out = []
    for c in frappe.get_all("Company", fields=["name", "abbr"], limit_page_length=0):
        pname = M.period_name(c.abbr, getdate(start))
        if frappe.db.exists("Accounting Period", {"period_name": pname, "disabled": 0}):
            continue
        out.append(_item(src, f"{c.name}|{getdate(start):%Y-%m}", title=f"{c.name}: {getdate(start):%Y-%m}", on=get_datetime(first), link=src.route,
                         now=now, actions=False))
    return out


def _rows(src, user, owner_mode, now):
    if src.kind == "doc":
        return _doc_rows(src, user, owner_mode, now)
    if not owner_mode:
        return []
    if src.kind == "grant":
        return _grant_rows(src, now)
    if src.kind == "emergency":
        return _emergency_rows(src, now)
    if src.kind == "month_close":
        return _month_rows(src, now)
    return []


def collect(user=None, owner_mode=True):
    """Every waiting item this viewer may see, and the state of each source (ok / not installed / no access / error / owner only)."""
    now = now_datetime()
    items, states = [], []
    for src in sources():
        st = {"key": src.key, "label": src.label, "state": "ok", "count": 0}
        states.append(st)
        if not owner_mode and src.kind in OWNER_ONLY_KINDS:
            st["state"] = "owner_only"
            continue
        if not present(src):
            st["state"] = "not_installed"
            continue
        try:
            frappe.db.savepoint("paris_approvals_source")
            if not owner_mode:
                _guard(src, user)
            got = _rows(src, user, owner_mode, now)
        except frappe.PermissionError:
            frappe.db.rollback(save_point="paris_approvals_source")
            frappe.local.message_log = []
            st["state"] = "no_access"
            continue
        except Exception as exc:  # noqa: BLE001  (one broken source never hides the others)
            frappe.db.rollback(save_point="paris_approvals_source")
            frappe.local.message_log = []
            frappe.log_error(title="paris_erp approvals inbox source", message=f"{src.key}: {str(exc)[:300]}")
            st["state"] = "error"
            continue
        st["count"] = len(got)
        items += got
    return L.sort_items(items), states


@frappe.whitelist(methods=["GET", "POST"])
def inbox():
    """صندوق الموافقات: what waits for the owner (or what a person he granted may see)."""
    user = frappe.session.user
    mode = has_permission("APR-VIEW")
    items, states = collect(user, owner_mode=(mode == "owner"))
    if not _decides(user):
        for x in items:
            x["can_approve"] = x["can_reject"] = False
    return {"items": items, "sources": states, "count": len(items), "viewer": mode, "reminder_hours": _hours()}


def _decides(user):
    return _is_owner(user) or PR.decide(user, "APR-DECIDE", ACTIONS["APR-DECIDE"]) == "Grant"


@frappe.whitelist(methods=["GET", "POST"])
def badge():
    """The number on the owner's badge (the count only)."""
    user = frappe.session.user
    mode = has_permission("APR-VIEW")
    items, _states = collect(user, owner_mode=(mode == "owner"))
    return {"count": len(items)}


# ================================================================ the decision
def _visible(src, name, user):
    rows = frappe.get_list(src.doctype, filters=dict(src.pending, name=name), pluck="name", limit_page_length=1)
    return bool(rows) and frappe.has_permission(src.doctype, "read", doc=name, user=user)


@frappe.whitelist(methods=["POST"])
def decide(source: str, name: str, decision: str, reason: str | None = None):
    """موافقة / رفض: the document's OWN approve / reject method, called as the person who tapped (never weaker than the document)."""
    from paris_erp import audit_log

    user = frappe.session.user
    mode = has_permission("APR-DECIDE")
    if mode != "owner":
        has_permission("APR-VIEW")          # a person who may decide but not see the inbox decides nothing through it
    src = _source(source)
    try:
        decision = L.check_decision(decision)
        text = L.check_text(decision, reason)
    except ValueError as e:
        _refuse("REASON_REQUIRED" if "reason" in str(e) else "BAD_PAYLOAD", str(e), frappe.ValidationError)
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        _refuse("BAD_PAYLOAD", _("Unknown item."), frappe.ValidationError)
    if not present(src):
        _refuse("SOURCE_MISSING", _("This kind of request is not installed on this site."), frappe.ValidationError)
    c = src.approve if decision == "approve" else src.reject
    if not _offered(c):
        _refuse("DECIDE_ON_ITS_SCREEN", _("This request is decided on its own screen (open it from the link)."), frappe.ValidationError)
    if mode != "owner":
        if src.kind != "doc":
            _refuse("NOT_ALLOWED", _("This kind of request is the owner's alone."))
        _guard(src, user, name)
        if not _visible(src, name, user):
            _refuse("NOT_FOUND", _("This request is not in your inbox."))
    elif src.kind == "doc" and not frappe.db.exists(src.doctype, dict(src.pending, name=name)):
        _refuse("NOT_WAITING", _("This request is no longer waiting (decided, changed or unknown)."), frappe.ValidationError)
    branch = None
    if src.kind == "doc" and src.branch:
        branch = frappe.db.get_value(src.doctype, name, src.branch)
    result = _run(src, c, name, decision, text)
    audit_log.log("approval_inbox_decision", src.doctype if src.kind == "doc" else "PARIS Audit Log", name, reason=text, branch=branch,
                  details={"source": src.key, "decision": decision, "method": c.method, "viewer": mode})
    return {"source": src.key, "name": name, "decision": decision, "result": _plain(result)}


def _plain(v):
    try:
        return json.loads(frappe.as_json(v))
    except Exception:  # noqa: BLE001
        return cstr(v)[:500]


def _run(src, c, name, decision, text):
    if c.method == "grant":
        return _decide_ask(name, decision, text)
    if c.method == "submit":
        doc = frappe.get_doc(src.doctype, name)
        doc.check_permission("submit")          # ERPNext's own rule, then the feature's own submit hooks (F22: APO-APPROVE)
        doc.submit()
        return {"name": doc.name, "docstatus": doc.docstatus}
    fn = _method(c.method)
    return fn(**L.call_kwargs(c, name, text))


# ================================================================ permission requests (D-097 "Ask")
def _decide_ask(name, decision, text):
    from paris_erp import audit_log
    from paris_erp.owner import is_owner

    if not is_owner(frappe.session.user):
        _refuse("OWNER_ONLY", _("Only the owner answers a permission request."))
    row = frappe.get_all("PARIS Audit Log", filters={"name": name, "event": ASK_EVENT}, fields=["name", "user", "reason", "details", "logged_at"])
    if not row:
        _refuse("NOT_FOUND", _("Unknown permission request."), frappe.ValidationError)
    row = row[0]
    key = _ask_key(row)
    same = [r.name for r in _asks() if _ask_key(r) == key]
    if name not in same:
        _refuse("ALREADY_ANSWERED", _("This permission request was already answered."), frappe.ValidationError)
    who, action, branch = key[0], key[1], key[2] or None
    if not who or not action or not frappe.db.exists("User", who):
        _refuse("BAD_PAYLOAD", _("This permission request names no person or action."), frappe.ValidationError)
    rule = None
    if decision == "approve":
        rules = frappe.get_all(PR.DT, filters={"user": who, "action": action},
                               fields=["name", "decision", "branch", "valid_until", "user_creation"])
        live = [r for r in rules if PR._live(r, who)]
        if L.grant_plan(branch, [dict(r) for r in live]) != "branch_grant_today":
            _refuse("ASK_RULE_EDIT", _("This request cannot be approved for today alone without changing your rule: open the person's rule and "
                                       "change it there."), frappe.ValidationError)
        note = f"F29 inbox: approved for today only ({clock.today()}). {text or ''}".strip()
        old = [r for r in rules if (r.branch or None) == branch]
        if old:         # an expired rule of that branch (a live one would have stopped above): renewed for today, through the rule's own checks
            doc = frappe.get_doc(PR.DT, old[0].name)
            doc.decision, doc.valid_until, doc.reason = "Grant", clock.today(), note[:500]
            doc.save()
        else:
            doc = frappe.get_doc({"doctype": PR.DT, "user": who, "action": action, "decision": "Grant", "branch": branch,
                                  "valid_until": clock.today(), "reason": note[:500]})
            doc.insert()           # the rule's own validate: the owner only, never for himself, one rule per person / action / branch
        rule = doc.name
    for n in same:
        audit_log.log(ANSWERED_EVENT, "PARIS Audit Log", n, reason=text or decision, target_user=who,
                      details={"decision": decision, "action": action, "branch": branch, "rule": rule})
    _notify(who, f"PARIS: your request ({action}) was {'approved for today' if decision == 'approve' else 'refused'}"
            + (f": {text}" if text and decision == "reject" else ""))
    return {"request": name, "decision": decision, "rule": rule}


def _notify(user, subject):
    try:
        frappe.db.savepoint("paris_approvals_notify")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": user, "type": "Alert", "subject": frappe.utils.escape_html(subject)[:140],
                            "email_content": frappe.utils.escape_html(subject)})
        n.flags.ignore_permissions = True
        n.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_approvals_notify")
        frappe.log_error(title="paris_erp approvals notify", message=str(exc)[:300])


# ================================================================ settings and the daily reminder
def _hours():
    from paris_erp import settings_read

    try:
        return L.reminder_hours(settings_read.raw(SETTING))
    except ValueError:
        return L.REMINDER_DEFAULT_HOURS


def validate_settings(doc, method=None):
    if _skip():
        return
    try:
        L.reminder_hours(doc.get(SETTING))
    except ValueError as e:
        _refuse("BAD_PAYLOAD", str(e), frappe.ValidationError)


def scheduled():
    """Every morning: one reminder to the owner of the items waiting longer than his hours (desk alert, WhatsApp QUEUED Pending; once a day)."""
    from paris_erp.owner import owner_account

    hours = _hours()
    items, _states = collect(None, owner_mode=True)
    text = L.reminder_text(items, hours, {s.key: s.label for s in sources()})
    if not text:
        return None
    today = getdate(clock.today())
    if frappe.db.exists("PARIS WhatsApp Message", {"message": ["like", L.MARKER + "%"], "creation": [">=", str(today)]}):
        return None          # already reminded today
    owner = owner_account() or "Administrator"
    _notify(owner, text)
    try:
        frappe.db.savepoint("paris_approvals_whatsapp")
        phone = frappe.db.get_value("User", owner, "mobile_no") or "(no phone on file)"
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": owner, "message": text[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_approvals_whatsapp")
        frappe.log_error(title="paris_erp approvals reminder", message=str(exc)[:300])
        return None
    frappe.db.commit()  # nosemgrep: the reminder of a scheduled job
    return m.name

```

===== FILE: apps/paris_erp/paris_erp/approvals_logic.py =====
```
"""F29 OWNER APPROVALS INBOX (D-086): the pure rules (no Frappe). The Frappe side is approvals.py.

The inbox is a REGISTRY of sources. Each source names the module and doctype it needs (feature detection: a source whose module or doctype is
missing on the site is skipped cleanly), how its waiting items are found, and the document's OWN approve / reject method. The inbox never
writes a source document itself: it calls that method as the person who tapped, so every rule of the document (who may decide, branch,
four eyes, step-up, reasons, states) applies unchanged and approval through the inbox is never weaker than on the document itself.

A source with no approve (or reject) method here is shown with its evidence link only: the decision is taken on its own screen."""
from collections import namedtuple
from datetime import datetime

MIN_REASON = 10
MAX_TEXT = 500
REMINDER_DEFAULT_HOURS = 24
REMINDER_MAX_HOURS = 720
DECISIONS = ("approve", "reject")
MARKER = "PARIS - موافقات"           # the first words of the owner's daily reminder (one per day)

# call: (method, name argument, text argument or None, fixed keyword arguments, the name is sent as a list)
Call = namedtuple("Call", "method name_arg text_arg fixed as_list")
Source = namedtuple("Source", "key label module doctype pending amount branch branch_from_profile by on evidence approve reject kind "
                              "requires_field today_only route")


def _src(key, label, module, doctype=None, pending=None, amount=None, branch=None, branch_from_profile=None, by="owner", on="creation",
         evidence=None, approve=None, reject=None, kind="doc", requires_field=None, today_only=False, route=None):
    return Source(key, label, module, doctype, pending or {}, amount, branch, branch_from_profile, by, on, evidence, approve, reject, kind,
                  requires_field, today_only, route)


def call(method, name_arg, text_arg=None, fixed=None, as_list=False):
    return Call(method, name_arg, text_arg, dict(fixed or {}), as_list)


# The order is the order on the owner's screen (money first). Each line: what the document's OWN screen uses; merge points in docs/features/F29.md.
SOURCES = (
    _src("expense", "مصروفات الفروع", "paris_erp.expenses", "PARIS Branch Expense", {"status": "Pending Approval"}, amount="amount",
         branch="branch", by="recorded_by", on="recorded_on", evidence="receipt",
         approve=call("paris_erp.expenses.approve", "name", "note"), reject=call("paris_erp.expenses.reject", "name", "reason")),
    _src("cheque", "شيكات في انتظار التأكيد", "paris_erp.cheques", "PARIS Cheque", {"status": "Pending Confirmation"}, amount="amount",
         branch="branch", by="registered_by", on="creation",
         approve=call("paris_erp.cheques.set_status", "name", "reason", {"status": "In Hand"}),
         reject=call("paris_erp.cheques.set_status", "name", "reason", {"status": "Cancelled"})),
    _src("discount", "خصم فوق الحد", "paris_erp.discounts", "PARIS Discount Approval", {"status": "Pending"}, amount="discount_total",
         branch="branch", by="requested_by", on="requested_on", today_only=True,
         approve=call("paris_erp.discounts.decide_discount_approval", "approval", "note", {"approve": 1}),
         reject=call("paris_erp.discounts.decide_discount_approval", "approval", "note", {"approve": 0})),
    _src("refund", "مرتجعات تحتاج موافقة", "paris_erp.api.pos", "PARIS Return Approval", {"status": "Pending"}, amount="amount",
         branch="receiving_branch", by="requested_by", on="requested_on",
         approve=call("paris_erp.api.pos.decide_return_approval", "approval", "note", {"approve": 1}),
         reject=call("paris_erp.api.pos.decide_return_approval", "approval", "note", {"approve": 0})),
    _src("cash_move", "صرف/إيداع نقدية فوق الحد", "paris_erp.api.pos", "PARIS Cash Move", {"approval_status": "Pending", "docstatus": 0},
         amount="amount", branch_from_profile="pos_profile", by="owner", on="creation",
         approve=call("paris_erp.api.pos.approve_cash_move", "cash_move", None, {"approve": 1}),
         reject=call("paris_erp.api.pos.approve_cash_move", "cash_move", None, {"approve": 0})),
    _src("stocktake", "فروق الجرد", "paris_erp.stocktake", "PARIS Stocktake", {"status": "Submitted"}, amount="short_value", branch="branch",
         by="submitted_by", on="submitted_on",
         approve=call("paris_erp.stocktake.approve", "name", "note"), reject=call("paris_erp.stocktake.reject", "name", "reason")),
    _src("transfer", "اقتراحات التحويل بين الفروع", "paris_erp.transfer_suggest", "PARIS Transfer Suggestion", {"status": "Open"}, amount=None,
         branch="to_branch", by="run_by", on="run_on",
         approve=call("paris_erp.transfer_suggest.approve", "names", "note", as_list=True),
         reject=call("paris_erp.transfer_suggest.dismiss", "names", "note", as_list=True)),
    _src("purchase_order", "اقتراحات أوامر الشراء", "paris_erp.auto_po", "Purchase Order", {"docstatus": 0, "paris_auto_po": ["is", "set"]},
         amount="grand_total", branch="set_warehouse", by="owner", on="creation", requires_field="paris_auto_po",
         approve=call("submit", "name"), reject=None),
    _src("advance", "سلف الموظفين", "paris_erp.advances", "PARIS Employee Advance", {"status": "Pending"}, amount="amount", branch="branch",
         by="requested_by", on="creation",
         approve=call("paris_erp.advances.approve", "name", "note"), reject=call("paris_erp.advances.reject", "name", "reason")),
    _src("month_close", "إقفال الشهر", "paris_erp.month_close", None, kind="month_close", route="/app/paris-month-close"),
    _src("grant", "طلبات صلاحية", "paris_erp.permission_rules", "PARIS Permission Rule", kind="grant", route="/app/paris-permission-rule",
         approve=call("grant", "name"), reject=call("grant", "name", "reason")),
    _src("emergency", "طلبات الطوارئ", "paris_erp.emergency", "PARIS Emergency Request", kind="emergency", route="/app/paris-emergency-request"),
)


def by_key(sources=None):
    return {s.key: s for s in (sources or SOURCES)}


def registry_problems(sources=None):
    """Problems of a registry (pure test): unique keys, every method inside paris_erp (or the generic submit / grant), list args."""
    out, seen = [], set()
    for s in sources or SOURCES:
        if s.key in seen:
            out.append(f"{s.key}: duplicate key")
        seen.add(s.key)
        if not s.module.startswith("paris_erp."):
            out.append(f"{s.key}: module outside paris_erp")
        if s.kind not in ("doc", "month_close", "grant", "emergency"):
            out.append(f"{s.key}: unknown kind {s.kind}")
        if s.kind == "doc" and (not s.doctype or not s.pending):
            out.append(f"{s.key}: a document source needs its doctype and its waiting filter")
        for c in (s.approve, s.reject):
            if c is None:
                continue
            if c.method not in ("submit", "grant") and not c.method.startswith("paris_erp."):
                out.append(f"{s.key}: method {c.method} outside paris_erp")
            if not c.name_arg:
                out.append(f"{s.key}: no name argument")
    return out


def check_decision(decision):
    d = (decision or "").strip().lower() if isinstance(decision, str) else ""
    if d not in DECISIONS:
        raise ValueError("decision must be approve or reject")
    return d


def check_text(decision, text):
    """A rejection needs its reason (at least MIN_REASON characters); an approval's note is optional. Both are cut at MAX_TEXT."""
    t = text.strip() if isinstance(text, str) else ""
    if decision == "reject" and len(t) < MIN_REASON:
        raise ValueError(f"write the reason of the rejection (at least {MIN_REASON} characters)")
    return t[:MAX_TEXT] or None


def call_kwargs(c, name, text):
    """The keyword arguments of the document's own method: its own name argument, its own text argument (when it takes one), its fixed ones."""
    kw = dict(c.fixed)
    kw[c.name_arg] = [name] if c.as_list else name
    if c.text_arg and text:
        kw[c.text_arg] = text
    return kw


def age_hours(on, now):
    if not on:
        return 0.0
    if isinstance(on, str):
        on = datetime.fromisoformat(on[:19])
    if not isinstance(on, datetime):
        on = datetime(on.year, on.month, on.day)
    return max(0.0, round((now - on).total_seconds() / 3600.0, 1))


def sort_items(items):
    """Oldest first (what waits longest is on top), then by source and name: the same order every time."""
    return sorted(items, key=lambda x: (-float(x.get("age_hours") or 0), x.get("source") or "", x.get("name") or ""))


def reminder_hours(v):
    """The owner's setting: an item older than this many hours is in the daily reminder (empty / 0 = the default)."""
    try:
        h = int(float(v)) if v not in (None, "") else 0
    except (TypeError, ValueError):
        raise ValueError("approvals_reminder_hours must be a whole number of hours") from None
    if h == 0:
        return REMINDER_DEFAULT_HOURS
    if h < 1 or h > REMINDER_MAX_HOURS:
        raise ValueError(f"approvals_reminder_hours must be between 1 and {REMINDER_MAX_HOURS}")
    return h


def stale(items, hours):
    return [x for x in items if float(x.get("age_hours") or 0) >= hours]


def reminder_text(items, hours, labels):
    """The owner's daily reminder: counts per source only (no amount, no name, no customer); empty when nothing is old enough."""
    old = stale(items, hours)
    if not old:
        return ""
    counts = {}
    for x in old:
        counts[x["source"]] = counts.get(x["source"], 0) + 1
    parts = [f"{labels.get(k, k)}: {n}" for k, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    return f"{MARKER}: {len(old)} طلب منتظر أكثر من {hours} ساعة - " + "، ".join(parts)


def grant_plan(ask_branch, rules):
    """How an [ASK_OWNER] request is approved from the inbox without losing the owner's Ask rule (D-097): a Grant for the asked branch, valid
    TODAY only, beside a general Ask rule (a branch rule beats a general one; the general rule comes back tomorrow). When the Ask rule is itself
    for that branch, or the request named no branch, the inbox cannot add a narrower rule: the owner changes the rule on its own screen.
    rules: the person's live rules for the action, as dicts {branch, decision}."""
    if not ask_branch:
        return "edit_rule"
    if any((r.get("branch") or None) == ask_branch for r in rules):
        return "edit_rule"
    return "branch_grant_today"

```

===== FILE: apps/paris_erp/paris_erp/permission_rules.py =====
```
"""D-097 (Michael, 11 Dec): every permission a feature checks is the OWNER's per-person choice: Grant, Ask (needs his approval) or Block.

Each feature names its actions (ids such as "CHQ-CONFIRM") and their DEFAULT roles in its own module, and checks them here only:

    permission_rules.require(action, default_roles, what, branch=None)      refuses (PermissionError) unless the decision is Grant
    permission_rules.decide(user, action, default_roles, branch=None)       "Grant" / "Ask" / "Block"

The decision: the designated owner always Grant (D-033); else the owner's PARIS Permission Rule for this person and action (a rule for the
branch beats one for every branch; it is bound to the User record it was made for, like a figures grant, R9-3; an expired rule counts as
none); else the default: Grant when the person holds one of the default roles, else Block.
What is NEVER configurable here (D-097, the owner's own protection): only the owner writes a rule and nobody gives himself a rule; a rule
never opens another branch (each feature still checks branch isolation on its own); the D-036 company figures, logging and the owner /
Administrator exemptions are outside these rules. "Ask" refuses the act with [ASK_OWNER], logs the request and alerts the owner (desk, and
a WhatsApp message queued Pending); the owner answers by changing the rule (an approve-by-tap flow comes with the owner permissions screen)."""
import frappe
from frappe import _
from frappe.utils import getdate

from paris_erp import clock

DT = "PARIS Permission Rule"
DECISIONS = ("Grant", "Ask", "Block")


def _rules(user, action):
    try:
        return frappe.get_all(DT, filters={"user": user, "action": action}, fields=["name", "decision", "branch", "valid_until", "user_creation"])
    except Exception as exc:  # noqa: BLE001
        if frappe.db.is_table_missing(exc):     # install / migrate only; any other error must not drop a Block or Ask rule to the default
            return []
        raise


def _live(r, user):
    if r.valid_until and getdate(r.valid_until) < clock.today():
        return False
    created = frappe.db.get_value("User", user, "creation")
    return bool(created) and str(r.user_creation or "")[:19] == str(created)[:19]


def decide(user, action, default_roles, branch=None):
    from paris_erp.owner import is_owner

    if not user or user == "Guest":
        return "Block"
    if is_owner(user):
        return "Grant"
    live = [r for r in _rules(user, action) if _live(r, user) and r.decision in DECISIONS]
    specific = [r for r in live if r.branch and branch and r.branch == branch]
    general = [r for r in live if not r.branch]
    for group in (specific, general):
        if group:
            # the strictest decision of the same level wins (two rows can only come from a race)
            return max((r.decision for r in group), key=lambda d: ("Grant", "Ask", "Block").index(d))
    return "Grant" if set(frappe.get_roles(user)) & set(default_roles) else "Block"


def require(action, default_roles, what, branch=None, reference=None, user=None, code="NOT_ALLOWED"):
    user = user or frappe.session.user
    d = decide(user, action, default_roles, branch)
    if d == "Grant":
        return True
    from paris_erp import audit_log

    if d == "Ask":
        # the refusal rolls the request's transaction back: the record and the owner's alert are written after it (deferred), never lost
        audit_log.defer("permission_ask", reference[0] if reference else None, reference[1] if reference else None, reason=what,
                        details={"action": action, "branch": branch, "user": user}, extra={"outcome": "refused"})
        # one alert per (person, action, document) within the hour, whatever the wording (the wording cannot bypass the limit)
        _queue_ask(f"{user} asks to: {what} ({action})", key=f"{user} {action} {reference[1] if reference else (branch or '')}")
        frappe.throw(_("[ASK_OWNER] {0}: this needs the owner's approval; the request was sent to him.").format(what), frappe.PermissionError,
                     title=_("PARIS permissions"))
    audit_log.defer("permission_refused", reference[0] if reference else None, reference[1] if reference else None, reason=what,
                    details={"action": action, "branch": branch, "user": user})
    # code: a feature that refused with its own code before D-097 keeps it, so its old attack tests stay as they were (D-072)
    frappe.throw(_("[{0}] {1}: you do not have this permission (the owner can give it).").format(code, what), frappe.PermissionError,
                 title=_("PARIS permissions"))


def _queue_ask(text, key=None):
    if not getattr(frappe.local, "request", None) and not frappe.flags.in_test:
        frappe.enqueue("paris_erp.permission_rules.alert_owner", queue="short", enqueue_after_commit=False, text=text, key=key)
        return
    pend = getattr(frappe.local, "paris_permission_asks", None)
    if pend is None:
        pend = frappe.local.paris_permission_asks = []
    if (text, key) not in pend:
        pend.append((text, key))


def flush_asks(response=None, request=None):
    """after_request: the owner's alerts of the requests refused with [ASK_OWNER] in this request, each in its own commit."""
    pend = getattr(frappe.local, "paris_permission_asks", None)
    if not pend:
        return
    frappe.local.paris_permission_asks = []
    for item in pend[:20]:
        text, key = item if isinstance(item, tuple) else (item, None)
        alert_owner(text, key=key)
    try:
        frappe.db.commit()  # nosemgrep: the owner's alert of a refused request survives the refusal
    except Exception:  # noqa: BLE001
        frappe.db.rollback()


def alert_owner(text, key=None):
    from paris_erp.owner import owner_account

    owner = owner_account() or "Administrator"
    subject = frappe.utils.escape_html(f"PARIS permission request: {key}" if key else f"PARIS: {text}")[:140]
    if frappe.db.exists("Notification Log", {"for_user": owner, "subject": subject, "creation": [">", frappe.utils.add_to_date(None, hours=-1)]}):
        return          # the same request within the hour: one alert (repeated tries do not flood his phone)
    try:
        frappe.db.savepoint("paris_permission_ask")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "subject": subject,
                            "email_content": frappe.utils.escape_html(text)})
        n.flags.ignore_permissions = True
        n.insert()
        phone = frappe.db.get_value("User", owner, "mobile_no") or "(no phone on file)"
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": owner, "message": f"PARIS - طلب صلاحية: {text}"[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_permission_ask")
        frappe.log_error(title="paris_erp permission ask alert", message=str(exc)[:300])

```
