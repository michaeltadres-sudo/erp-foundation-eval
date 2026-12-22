"""F20 (D-084): the morning owner summary on WhatsApp. Every morning, from the owner's time on (PARIS Settings, PARIS time zone), ONE short Arabic
message (at most 10 lines) with the numbers the owner ticked (at most 5), QUEUED as a PARIS WhatsApp Message (status Pending): nothing is sent
here; sending waits for the official WhatsApp decision (D-067 / D-068 (3)). Once per day (PARIS Audit Log event morning_summary_queued, reason =
the day, under a database lock). Built on T3 (daily_report): the sales and drawer figures are read the same way.

Owner-only, fixed (D-036: these are company-wide figures; no per-person rule opens them, see docs/features/F20.md):
- the preview (preview()) is the owner's alone; Administrator only while no owner is designated (D-033);
- the settings (morning_summary_* in PARIS Settings, permission level 1) are the owner's alone: a fresh reason, logged before and after
  (limits.py), and the step-up when an owner is designated and the access guard is in enforce;
- the recipient is the owner account's own mobile number (its User record, which nobody but the owner changes, D-036 (3)); never a customer;
- the queued row is marked owner_only: hidden from everybody but the owner in lists, by name, through shares and on every route (Administrator
  too once an owner is designated: Frappe skips has_permission hooks for him, so before_request refuses a request naming such a row); nobody
  edits, deletes or forges one (only this module writes it; the future sending service sets frappe.flags.paris_whatsapp_sender).
The message holds numbers and branch names only (morning_summary_logic.assert_no_personal).

Sources (feature detection: a feature not installed on the site is skipped, the message says nothing about it):
sales per branch and drawer differences (T3, always), cash handover differences (F25, PARIS Cash Handover), anomalies (F15, PARIS Anomaly),
overdue receivables (F7, paris_erp.overdue.overdue_rows), cheques due today (F10, PARIS Cheque), dead stock value (F19, paris_erp.dead_stock),
stocktakes waiting for a decision (F4, PARIS Stocktake), branch expenses waiting for approval (F12, PARIS Branch Expense)."""
import importlib.util

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, getdate

from paris_erp import clock
from paris_erp import daily_report as DR
from paris_erp import daily_report_logic as DL
from paris_erp import morning_summary_logic as L

WA = "PARIS WhatsApp Message"
EVENT = "morning_summary_queued"
ACTIONS = {"MSUM-OWNER": ()}          # fixed: the owner alone (D-036 company-wide figures); not a per-person rule
WHAT = "Morning owner summary"
LOCK = "paris_morning_summary"


# ---------------------------------------------------------------- who
def _owner_view(user):
    from paris_erp.owner import is_owner, owner_account

    return is_owner(user) or (user == "Administrator" and not owner_account())


def _refuse(code, what):
    from paris_erp import audit_log

    audit_log.defer("permission_refused", None, None, reason=what, details={"action": "MSUM-OWNER", "code": code, "user": frappe.session.user})
    frappe.local.message_log = []
    frappe.throw(_("[{0}] {1}").format(code, what), frappe.PermissionError, title=_("PARIS morning summary"))


def has_permission(user=None):
    """The gate of the preview: the owner alone (Administrator only while no owner is designated). Fixed, not a per-person rule (D-036)."""
    return _owner_view(user or frappe.session.user)


def _refuse_not_owner(what):
    from paris_erp import blind

    user = frappe.session.user
    if blind.owner_only_figures(user):
        blind._closed(what)                        # D-036: [COMPANY_FIGURES], logged
    _refuse("OWNER_ONLY", f"{what}: the owner's alone")


# ---------------------------------------------------------------- settings
def settings():
    from paris_erp import settings_read

    try:
        return L.norm_settings({f: settings_read.raw(f) for f in L.settings_fields()})
    except ValueError as e:
        frappe.throw(_("[MSUM_SETUP] The morning summary settings are not valid ({0}); the owner corrects them in PARIS Settings.").format(cstr(e)),
                     frappe.ValidationError, title=_("PARIS"))


def _v(x):
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return cstr(x)


def validate_settings(doc, method=None):
    """The ticks and the time are the owner's (limits.py already asks a fresh reason and logs before and after for these fields)."""
    from paris_erp import limits, settings_read
    from paris_erp.owner import owner_account

    if limits._skip():
        return
    d = L.defaults()
    now = {f: _v(d[f] if settings_read.raw(f) in (None, "") else settings_read.raw(f)) for f in L.settings_fields()}
    new = {f: _v(d[f] if doc.get(f) in (None, "") else doc.get(f)) for f in L.settings_fields()}
    changed = [f for f in L.settings_fields() if now[f] != new[f]]
    if not changed:
        return
    if not _owner_view(frappe.session.user):          # the owner; Administrator only while no owner is designated (D-033)
        frappe.throw(_("[OWNER_ONLY] Only the owner changes the morning summary ({0}).").format(", ".join(changed)), frappe.PermissionError)
    from paris_erp import access_control as AC

    if owner_account() and AC.mode() == "enforce" and not AC._owner_himself():
        AC._refuse_direct("AC-STEPUP", "change of the morning summary", why="owner session required")
    try:
        L.norm_settings(new)
    except ValueError as e:
        frappe.throw(_("[BAD_PAYLOAD] Morning summary: {0}.").format(cstr(e)), frappe.ValidationError)


# ---------------------------------------------------------------- the figures (feature detection)
def _has_doctype(dt, *fields):
    if not frappe.db.exists("DocType", dt):
        return False
    meta = frappe.get_meta(dt)
    return all(meta.has_field(f) for f in fields)


def _has_module(name):
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _invoices(profiles, day):
    if not profiles:
        return []
    return frappe.get_all("Sales Invoice", filters={"docstatus": 1, "posting_date": day, "pos_profile": ["in", profiles]},
                          fields=["name", "is_return", "grand_total", "rounded_total"])


def f_sales(day):
    """Yesterday's net sales (sales minus returns, what the drawers took) per branch and the same weekday a week earlier."""
    rows, total, last = [], 0.0, 0.0
    for b in DR.all_branches():
        profiles = frappe.get_all("POS Profile", filters={"warehouse": b, "disabled": 0}, pluck="name")
        cur = DL.sales_block(_invoices(profiles, day))["net_total"]
        prev = DL.sales_block(_invoices(profiles, add_days(day, -7)))["net_total"]
        abbr = frappe.db.get_value("Company", frappe.db.get_value("Warehouse", b, "company"), "abbr")
        rows.append({"branch": b, "abbr": abbr, "total": cur, "last_week": prev})
        total, last = total + cur, last + prev
    return {"total": DL.money(total), "last_week": DL.money(last), "branches": rows}


def f_cash(day):
    """Yesterday's drawer differences (submitted POS Closing Entries, counted - expected, T3's reading) and, when F25 is installed, the cash
    handovers confirmed yesterday with a difference."""
    heads = [c.name for c in frappe.get_all("POS Closing Entry", filters={"docstatus": 1, "posting_date": day}, fields=["name", "status"])
             if (c.status or "") != "Failed"]
    rows = DR._trusted_children("POS Closing Entry Detail", "POS Closing Entry", heads, ["expected_amount", "closing_amount"])
    per = {}
    for r in rows:
        per[r.parent] = per.get(r.parent, 0.0) + flt(r.closing_amount) - flt(r.expected_amount)
    diffs = [v for v in per.values() if abs(v) > DL.TOL]
    out = {"closings": len(heads), "diff_count": len(diffs), "short": DL.money(abs(sum(v for v in diffs if v < 0))), "over": DL.money(sum(v for v in diffs if v > 0))}
    if _has_doctype("PARIS Cash Handover", "difference", "confirmed_on", "status"):
        from paris_erp.reason_rules import day_bounds

        start, end = day_bounds(day)
        h = frappe.get_all("PARIS Cash Handover", filters=[["status", "=", "Confirmed with Difference"], ["confirmed_on", ">=", start], ["confirmed_on", "<", end]],
                           pluck="difference")
        out.update({"handover_count": len(h), "handover_diff": DL.money(sum(flt(x) for x in h))})
    return out


def f_anomalies(day):
    if not _has_doctype("PARIS Anomaly", "day", "rule_label"):
        return None
    labels = frappe.get_all("PARIS Anomaly", filters={"day": day}, pluck="rule_label")
    count = {}
    for lbl in labels:
        count[lbl or "?"] = count.get(lbl or "?", 0) + 1
    return {"count": len(labels), "top": sorted(count.items(), key=lambda x: (-x[1], x[0]))[:2]}


def f_overdue(today):
    if not _has_module("paris_erp.overdue"):
        return None
    from paris_erp import overdue

    if not hasattr(overdue, "overdue_rows"):
        return None
    rows = overdue.overdue_rows(today)
    return {"total": DL.money(sum(flt(r.get("overdue_amount")) for r in rows)), "customers": len({r.get("customer") for r in rows})}


OPEN_CHEQUE = ("Pending Confirmation", "In Hand", "Deposited")


def f_cheques(today):
    if not _has_doctype("PARIS Cheque", "direction", "cheque_date", "status", "amount"):
        return None
    rows = frappe.get_all("PARIS Cheque", filters={"cheque_date": today, "status": ["in", OPEN_CHEQUE]}, fields=["direction", "amount"])
    rin = [flt(r.amount) for r in rows if r.direction == "Received"]
    rout = [flt(r.amount) for r in rows if r.direction == "Issued"]
    return {"in_count": len(rin), "in_total": DL.money(sum(rin)), "out_count": len(rout), "out_total": DL.money(sum(rout))}


def f_dead_stock(today):
    if not _has_module("paris_erp.dead_stock"):
        return None
    from paris_erp import dead_stock

    if not all(hasattr(dead_stock, f) for f in ("compute", "branches", "settings")):
        return None
    rows, _notes = dead_stock.compute(dead_stock.branches(), dead_stock.settings(), chain=False, want_value=True)
    rows = [r for r in rows if not r.get("chain")]
    values = [r.get("fifo_value") for r in rows]
    known = [flt(v) for v in values if v is not None]
    return {"items": len(rows), "value": DL.money(sum(known)) if known or not rows else None,
            "complete": all(v is not None for v in values) and all(r.get("cost_complete", True) for r in rows)}


def f_stocktake(today):
    if not _has_doctype("PARIS Stocktake", "status", "short_value", "over_value"):
        return None
    rows = frappe.get_all("PARIS Stocktake", filters={"status": "Submitted"}, fields=["short_value", "over_value"])
    return {"count": len(rows), "short": DL.money(sum(flt(r.short_value) for r in rows)), "over": DL.money(sum(flt(r.over_value) for r in rows))}


def f_expenses(today):
    if not _has_doctype("PARIS Branch Expense", "status", "amount"):
        return None
    rows = frappe.get_all("PARIS Branch Expense", filters={"status": "Pending Approval"}, pluck="amount")
    return {"count": len(rows), "total": DL.money(sum(flt(x) for x in rows))}


READERS = {"sales": (f_sales, "yesterday"), "cash_diff": (f_cash, "yesterday"), "anomalies": (f_anomalies, "yesterday"), "overdue": (f_overdue, "today"),
           "cheques": (f_cheques, "today"), "dead_stock": (f_dead_stock, "today"), "stocktake": (f_stocktake, "today"), "expenses": (f_expenses, "today")}


def facts(picks, today):
    """{metric: dict, or None when the feature is not installed or its reading failed (logged without any figure)}."""
    out = {}
    for mid in picks:
        fn, which = READERS[mid]
        try:
            out[mid] = fn(add_days(today, -1) if which == "yesterday" else today)
        except Exception as exc:  # noqa: BLE001
            out[mid] = None
            frappe.log_error(title="paris_erp morning summary source", message=f"{mid}: {type(exc).__name__}")
    return out


def _people_names():
    """Names that must never appear in the message: the customers (a branch named after one is caught too)."""
    return frappe.get_all("Customer", pluck="customer_name", limit_page_length=0)


def build(today=None, cfg=None):
    today = getdate(today or clock.today())
    cfg = cfg or settings()
    f = facts(cfg["picks"], today)
    text, used, skipped = L.build_message(str(today), cfg["picks"], f, names=_people_names())
    return {"text": text, "used": used, "skipped": skipped, "day": str(today)}


# ---------------------------------------------------------------- the queue (once a day)
def queued_on(day):
    """The PARIS WhatsApp Message queued for `day`, or None."""
    r = frappe.db.get_value("PARIS Audit Log", {"event": EVENT, "reason": str(day)}, ["name", "target_name"], as_dict=True)
    return (r.target_name or r.name) if r else None


def _owner_phone():
    from paris_erp.owner import owner_account

    owner = owner_account() or "Administrator"
    return owner, (frappe.db.get_value("User", owner, "mobile_no") or "").strip()


def run(now=None, force_time=False):
    """Queues today's summary when it is on, the owner's time has come (force_time: the test's shortcut) and none was queued today.
    Returns the PARIS WhatsApp Message name, or None."""
    from paris_erp import audit_log

    cfg = settings()
    now = now or clock.now()
    today = getdate(now)
    if not cfg["on"] or not (force_time or L.is_due(now.hour, now.minute, cfg["hour"], cfg["minute"])):
        return None
    got = frappe.db.sql("select get_lock(%s, 10)", (LOCK,))
    if not got or not got[0][0]:
        return None
    try:
        if queued_on(today):
            return None
        b = build(today, cfg)
        owner, phone = _owner_phone()
        text = b["text"][:1000]
        from paris_erp import ai_brief

        ai = _ai_part(today) if ai_brief.enabled() else None      # AI-1: off by default; switched off, the message is exactly as before
        if ai and ai["section"]:
            text = f"{text}\n\n{ai['section']}"
        frappe.flags.paris_morning_summary_writer = True
        try:
            m = frappe.get_doc({"doctype": WA, "status": "Pending", "phone": phone or "(no phone on file)", "customer_name": owner,
                                "message": text, "owner_only": 1})
            m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
            m.flags.ignore_version = True          # no Version row holding the figures
            m.insert()
        finally:
            frappe.flags.paris_morning_summary_writer = False
        # the log names the row and the numbers chosen, never a figure (the audit log is read by more people than the owner)
        # paris-lab merge: a complete row for the owner's daily exceptions report (review 5 N03: transaction, before, after); chain-wide, no branch
        details = {"day": str(today), "used": b["used"], "skipped": b["skipped"], "phone_on_file": bool(phone),
                   "before": {"queued for the day": "no"}, "after": {"queued for the day": "yes", "numbers": len(b["used"])}}
        if ai:
            details["ai_brief"] = ai["reason"]          # the reason only (ok, off, number, unavailable...), never the text
        audit_log.log(EVENT, WA, m.name, reason=str(today), target_doctype=WA, target_name=m.name, details=details)
        return m.name
    finally:
        frappe.db.sql("select release_lock(%s)", (LOCK,))


def _ai_part(today):
    """AI-1 (D-127 (1)): the owner's AI brief (called only while it is switched on). A fault never stops the summary: no AI part then."""
    from paris_erp import ai_brief

    try:
        return ai_brief.owner_brief(today)
    except Exception as exc:  # noqa: BLE001
        frappe.local.message_log = []
        frappe.log_error(title="paris_erp morning summary ai brief", message=type(exc).__name__)
        return {"mode": "fallback", "reason": "error", "actions": [], "section": ""}


def scheduled():
    """Scheduler (every 15 minutes): queues the summary once, from the owner's time on."""
    run()
    frappe.db.commit()  # nosemgrep: a scheduled job commits its own work


@frappe.whitelist(methods=["GET"])
def preview():
    """The owner's preview: the text that would be queued now, the numbers used and skipped (feature not installed), the settings."""
    if not has_permission():
        _refuse_not_owner(WHAT)
    cfg = settings()
    b = build(clock.today(), cfg)
    owner, phone = _owner_phone()
    return {"text": b["text"], "used": b["used"], "skipped": b["skipped"], "settings": cfg, "queued_today": queued_on(clock.today()) or None,
            "phone_on_file": bool(phone), "metrics": [{"id": m[0], "field": m[1], "label": m[2]} for m in L.METRICS]}


# ---------------------------------------------------------------- the queued row: the owner's alone
def _is_owner_row(name):
    return bool(name) and isinstance(name, str) and bool(frappe.db.get_value(WA, name, "owner_only"))


def q_whatsapp(user=None, doctype=None):
    """The branch rule of the queue (branch.q_whatsapp) and, for everybody but the owner, no owner-only row."""
    from paris_erp import branch as B

    user = user or frappe.session.user
    cond = B.q_whatsapp(user, doctype) or ""
    if _owner_view(user):
        return cond
    mine = "ifnull(`tabPARIS WhatsApp Message`.`owner_only`, 0) = 0"
    return f"({cond}) and {mine}" if cond else mine


def has_permission_whatsapp(doc, ptype=None, user=None, **kwargs):
    from paris_erp import branch as B

    user = user or frappe.session.user
    if doc.get("owner_only") and not _owner_view(user):
        return False
    return B.has_permission(doc, ptype=ptype, user=user, **kwargs)


def validate_whatsapp(doc, method=None):
    """Nobody forges, re-addresses, rewrites, unmarks or marks an owner-only row; only this module writes one, and the future sending
    service (frappe.flags.paris_whatsapp_sender) changes its status and error alone."""
    if frappe.flags.get("paris_morning_summary_writer"):
        doc.flags.ignore_version = True          # no Version row holding the figures
        return
    before = None if doc.is_new() else frappe.db.get_value(WA, doc.name, ["owner_only", "phone", "message", "customer_name", "sales_invoice"], as_dict=True)
    was = bool(before and before.owner_only)
    if not was and not cint(doc.get("owner_only")):
        return
    if was and frappe.flags.get("paris_whatsapp_sender") and cint(doc.get("owner_only")) and all(
            cstr(before.get(f)) == cstr(doc.get(f)) for f in ("phone", "message", "customer_name", "sales_invoice")):
        doc.flags.ignore_version = True
        return
    frappe.throw(_("[OWNER_ONLY] The owner's morning summary is written by PARIS alone; it is not created, changed or unmarked by hand."),
                 frappe.PermissionError, title=_("PARIS morning summary"))


def on_trash_whatsapp(doc, method=None):
    if (doc.get("owner_only") or _is_owner_row(doc.name)) and not frappe.flags.get("paris_morning_summary_writer"):
        frappe.throw(_("[OWNER_ONLY] The owner's morning summary is not deleted."), frappe.PermissionError, title=_("PARIS morning summary"))


def validate_share(doc, method=None):
    """A DocShare opens a document even when has_permission refuses (F9 / F11): an owner-only row is shared with nobody."""
    if doc.get("share_doctype") == WA and _is_owner_row(doc.get("share_name")):
        frappe.throw(_("[OWNER_ONLY] The owner's morning summary is not shared."), frappe.PermissionError, title=_("PARIS morning summary"))


# ---------------------------------------------------------------- every route (Administrator skips has_permission hooks)
NAME_KEYS = ("name", "docname", "dn", "doc_name", "names", "filters", "share_name", "docnames")


def _names_in(path, fd):
    import json

    from paris_erp import blind

    out = set()
    for prefix in blind.RESOURCE_PREFIXES:
        if path.startswith(prefix):
            parts = path[len(prefix):].split("/")
            if len(parts) > 1:
                from urllib.parse import unquote

                out.add(unquote(parts[1]))
    for k in NAME_KEYS + ("doc",):
        v = fd.get(k)
        if isinstance(v, str) and v.strip()[:1] in ("{", "["):
            try:
                v = json.loads(v)
            except ValueError:
                pass
        if isinstance(v, str):
            out.add(v)
        elif isinstance(v, dict):
            for kk in ("name", "docname"):
                if isinstance(v.get(kk), str):
                    out.add(v[kk])
            if isinstance(v.get("name"), (list, tuple)) and len(v["name"]) == 2 and isinstance(v["name"][1], str):
                out.add(v["name"][1])
        elif isinstance(v, (list, tuple)):
            out |= {x for x in v if isinstance(x, str)}
    return {n for n in out if n and len(n) < 141}


def refuse_request(user, path, fd):
    from paris_erp import blind

    if not user or user == "Guest" or _owner_view(user):
        return
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    for k in ("share_doctype", "reference_doctype", "ref_doctype"):
        if isinstance(fd.get(k), str):
            named.add(fd.get(k))
    if WA not in named:
        return
    hits = [n for n in _names_in(path, fd) if _is_owner_row(n)]
    if hits:
        frappe.throw(_("[OWNER_ONLY] The owner's morning summary is not open to you."), frappe.PermissionError)


def before_request():
    request = getattr(frappe.local, "request", None)
    if request is None:
        return
    try:
        user = frappe.session.user
    except AttributeError:
        return
    path = getattr(request, "path", "") or ""
    fd = frappe.local.form_dict or {}
    if path.startswith(("/api/", "/printview", "/app/")) or fd.get("cmd"):
        refuse_request(user, path, fd)


def after_auth():
    """ARCH-1: an API key / token request is authenticated after before_request; the same check again."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()
