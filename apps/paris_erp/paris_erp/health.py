"""MON-1 (D-133 (3)): WATCHING THE PROGRAM (مراقبة البرنامج). The pure rules are in health_logic.py (shared with the outside watchdog,
scripts/paris_health_watchdog.py); docs/MON1_watch_and_update.md explains it to the owner.

- Every 5 minutes (scheduler, `scheduled`) the health job reads: response time of the site, how long since the scheduler last ran a job, the
  background workers, the oldest waiting job, free disk and memory, the standby lag (B4), the age of the last backup (B1) and of the last shipped
  binary log (B3), failed jobs and errors in the last hour, and the outside watchdog's status file. Each reader is a small function in READERS
  (tests replace them: run(readers=...)); a reader that fails is "unknown", never a crash.
- ONE owner alert per problem and ONE recovery note (health_logic.step); when the checks did not run at all for a while (scheduler or server
  stopped) the next run says so after the fact (health_logic.gap_event). The backup, binary-log and standby ages are shown, but alerted by their own
  features (they already alert the owner): never twice.
- An alert = a PARIS Health Event row + a desk notification to the owner + a QUEUED owner-only PARIS WhatsApp Message (status Pending; nothing is
  sent until the WhatsApp decision, D-067 / D-068) + the owner's alert e-mail only if he switched it on (B6, off by default) + an audit row.
- The job rewrites a heartbeat file (sites/<site>/private/paris_health.hb, mode 0600) that the OUTSIDE watchdog reads: when the scheduler or the
  whole application is stuck, the watchdog (outside the site) alerts.
- The owner's status page /paris-health (status: GET) shows every check now, the open problems, the latest events, the outside watchdog and the
  update reports (paris_erp.update_check); his settings (thresholds, the monthly update day/hour, the watched add-ons) are saved by save_settings
  (POST), logged. A line in the morning summary (morning_line).

Who: THE OWNER ONLY (owner.is_owner: before an owner is designated Administrator, D-033). Everybody else, Administrator once an owner is designated
(D-036: Frappe skips has_permission hooks for him, so before_request refuses a request naming these doctypes), Guest and an impersonation session are
refused on the page, the methods, lists, names and shares; every refusal is a PARIS Audit Log row. The rows are written by this code only."""
import json
import os
import re
import secrets
import shutil
import time

import frappe
from frappe import _
from frappe.utils import cint, cstr, escape_html, now_datetime
from werkzeug.wrappers import Response

from paris_erp import health_logic as HL

SETTINGS = "PARIS Health Settings"
EVENT = "PARIS Health Event"
REPORT = "PARIS Update Report"
DOCTYPES = (SETTINGS, EVENT, REPORT)
WA = "PARIS WhatsApp Message"
PATH = "paris-health"
RULE = "OWNER-HEALTH"
LOCK = "paris_health"
HTML = os.path.join(os.path.dirname(__file__), "public", "html", "health.html")
REFUSED_PAGE = ("<!doctype html><html lang=\"ar\" dir=\"rtl\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width\">"
                "<title>PARIS</title></head><body><p>مش مسموح لك تشوف الصفحة دي.</p></body></html>")
APP_CODES = tuple(c[0] for c in HL.CHECKS if c[7] in ("app", "both"))
EN = {"raise": "PARIS health alert", "clear": "PARIS health: back to normal", "gap": "PARIS health: the checks did not run"}


# ---------------------------------------------------------------- who
def owner_view(user=None):
    from paris_erp import owner as OW

    user = user or frappe.session.user
    return bool(user) and user != "Guest" and bool(OW.is_owner(user))


def _refuse(what, user=None):
    from paris_erp import audit_log

    user = user or frappe.session.user
    if user and user != "Guest":
        try:
            audit_log.log("access_refused", "(health)", cstr(what)[:140], reason=f"{RULE}: {what} refused (owner only)", branch="(health)",
                          details={"control": "health", "rule": RULE, "attempt": what, "user": user, "request": audit_log.route(),
                                   "before": {"health": "owner account only"}, "after": {"attempted": what}},
                          sensitivity="sensitive", rule=RULE, route=audit_log.route(), outcome="refused")
            frappe.db.commit()  # nosemgrep: the record of a refused attempt must survive
        except Exception:  # noqa: BLE001
            frappe.db.rollback()
    frappe.local.message_log = []
    frappe.throw(_("[OWNER_ONLY] {0} is for the owner only.").format(what), frappe.PermissionError, title=_("PARIS"))


def _require_reader(what):
    """The gate of every method here (named so paris-audit's static check GATES sees it): the owner, or a logged refusal."""
    if not owner_view():
        _refuse(what)


def _stepup(what):
    """The owner in his own interactive session once an owner is designated and the access guard enforces (as the morning summary settings)."""
    from paris_erp import access_control as AC
    from paris_erp.owner import owner_account

    if owner_account() and AC.mode() == "enforce" and not AC._owner_himself():
        AC._refuse_direct("AC-STEPUP", what, why="owner session required")


def has_permission(doc=None, ptype=None, user=None, **kwargs):
    return owner_view(user)


def query_conditions(user=None, doctype=None):
    return "" if owner_view(user) else "1=0"


def guard_share(doc, method=None):
    """A DocShare opens a document past every has_permission hook: these rows are shared with nobody."""
    if doc.get("share_doctype") in DOCTYPES:
        frappe.throw(_("[OWNER_ONLY] The health and update records are not shared."), frappe.PermissionError)


def refuse_request(user, path, fd):
    from paris_erp import blind

    if not user or user == "Guest" or owner_view(user):
        return
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    for k in ("share_doctype", "reference_doctype", "ref_doctype"):
        if isinstance(fd.get(k), str):
            named.add(fd.get(k))
    if named & set(DOCTYPES):
        _refuse("The health and update records")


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
    """An API key / token request is authenticated after before_request: the same check again."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()


# ---------------------------------------------------------------- settings and state
def settings():
    s = frappe.db.get_singles_dict(SETTINGS) or {}          # raw read: a Property Setter cannot change what the job does
    try:
        th = HL.clean_thresholds(json.loads(s.get("thresholds_json") or "{}"))
    except (ValueError, TypeError):
        th = HL.defaults()
    try:
        state = json.loads(s.get("state_json") or "{}")
    except ValueError:
        state = {}
    return {"enabled": cint(s.get("health_enabled")) if s.get("health_enabled") is not None else 1, "thresholds": th,
            "probe_url": cstr(s.get("probe_url") or ""), "watchdog_expected": cint(s.get("watchdog_expected")),
            "watchdog_status_file": cstr(s.get("watchdog_status_file") or ""),
            "update_check_enabled": cint(s.get("update_check_enabled")) if s.get("update_check_enabled") is not None else 1,
            "update_day": cint(s.get("update_day") or 1), "update_hour": cint(s.get("update_hour") if s.get("update_hour") is not None else 4),
            "addon_watch": [x.strip() for x in cstr(s.get("addon_watch") or "").splitlines() if x.strip()],
            "state": state if isinstance(state, dict) else {}, "last_run": float(s.get("last_run")) if s.get("last_run") else None,
            "last_monthly": s.get("last_monthly"), "last_daily": s.get("last_daily"),
            "security_reported": {x for x in cstr(s.get("security_reported") or "").splitlines() if x.strip()}}


def _set(**values):
    for k, v in values.items():
        frappe.db.set_single_value(SETTINGS, k, v, update_modified=False)


def reset_state():
    """Bench / tests: forget the open alerts and the last run (no gap is reported on the next run)."""
    _set(state_json="{}", last_run=None)


def set_last_run(ts):
    """Bench / tests: pretend the last run was at UNIX time `ts` (the simulated stopped scheduler)."""
    _set(last_run=float(ts))


def heartbeat_path():
    return os.path.abspath(frappe.get_site_path("private", "paris_health.hb"))


def watchdog_path():
    return settings()["watchdog_status_file"] or os.path.abspath(frappe.get_site_path("private", "paris_health_watchdog.json"))


def _write_private(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


# ---------------------------------------------------------------- readers (each returns a number, None when it does not apply here, or (number, note))
def _minutes_since(dt):
    return max(0, int((now_datetime() - frappe.utils.get_datetime(dt)).total_seconds() // 60))


def r_response(ctx):
    import requests

    url = ((ctx or {}).get("probe_url") or frappe.utils.get_url()).rstrip("/")
    t0 = time.monotonic()
    try:
        r = requests.get(url + "/api/method/ping", timeout=10, headers={"Host": frappe.local.site}, proxies={"http": None, "https": None})
    except Exception as exc:  # noqa: BLE001
        return HL.UNKNOWN, f"{type(exc).__name__}"
    ms = int((time.monotonic() - t0) * 1000)
    return (ms, "") if r.status_code == 200 and "pong" in r.text else (HL.UNKNOWN, f"HTTP {r.status_code}")


def r_scheduler(ctx):
    from frappe.utils.scheduler import is_scheduler_disabled

    if is_scheduler_disabled():
        return 99999, "the scheduler is switched off"
    # last_execution is written by every run of every job type (Scheduled Job Log rows exist only for the job types that keep a log)
    r = frappe.db.sql("select max(last_execution) from `tabScheduled Job Type` where stopped = 0")
    if not r or not r[0][0]:
        return HL.UNKNOWN, "no scheduled job has run yet"
    return _minutes_since(r[0][0])


def r_workers(ctx):
    from frappe.utils.background_jobs import get_workers

    return len(get_workers())


def r_queue_wait(ctx):
    import datetime

    from frappe.utils.background_jobs import get_queues
    from rq.job import Job

    oldest = 0
    for q in get_queues():
        ids = q.get_job_ids(0, 1)
        if not ids:
            continue
        j = Job.fetch(ids[0], connection=q.connection)
        if j.enqueued_at:
            at = j.enqueued_at.replace(tzinfo=None)
            oldest = max(oldest, int((datetime.datetime.utcnow() - at).total_seconds()))
    return oldest


def r_disk(ctx):
    out = []
    for p in {os.path.abspath(frappe.get_site_path()), os.path.abspath(frappe.get_site_path("..", ".."))}:
        u = shutil.disk_usage(p)
        out.append(round(100.0 * u.free / u.total, 1) if u.total else 0.0)
    return min(out)


def r_ram(ctx):
    vals = {}
    with open("/proc/meminfo", encoding="ascii") as fh:
        for line in fh:
            k, _sep, rest = line.partition(":")
            vals[k.strip()] = int(rest.split()[0])
    return round(100.0 * vals["MemAvailable"] / vals["MemTotal"], 1)


def r_replica(ctx):
    from paris_erp import replica

    if not cint(replica.settings().get("replica_enabled")):
        return None
    last = replica._cache_get("last") or {}
    return HL.UNKNOWN if last.get("lag") is None else (float(last["lag"]), cstr(last.get("state") or ""))


def r_backup(ctx):
    from paris_erp import backup

    if not backup.settings()["enabled"]:
        return None
    last = backup._last("Backup")
    if not last:
        return 99999, "no successful backup yet"
    return round(_minutes_since(last) / 60.0, 1)


def r_binlog(ctx):
    from paris_erp import binlog

    if not cint(binlog.settings().get("binlog_enabled")):
        return None
    r = frappe.db.sql("select max(modified) from `tabPARIS Binlog Segment` where t1_status = 'Shipped'")
    if not r or not r[0][0]:
        return 99999, "nothing shipped yet"
    return _minutes_since(r[0][0])


def r_failed(ctx):
    """Failed scheduled jobs (the job types that keep a log) and failed background jobs (RQ's failed registry, ended in the last hour)."""
    import datetime

    since = frappe.utils.add_to_date(now_datetime(), hours=-1)
    n = cint(frappe.db.sql("select count(*) from `tabScheduled Job Log` where status = 'Failed' and creation >= %s", (since,))[0][0])
    try:
        from frappe.utils.background_jobs import get_queues
        from rq.job import Job
        from rq.registry import FailedJobRegistry

        cut = datetime.datetime.utcnow() - datetime.timedelta(hours=1)
        for q in get_queues():
            reg = FailedJobRegistry(queue=q)
            for jid in reg.get_job_ids(0, 199):
                j = Job.fetch(jid, connection=q.connection)
                if j.ended_at and j.ended_at.replace(tzinfo=None) >= cut:
                    n += 1
    except Exception:  # noqa: BLE001  (the queue cannot be read: the scheduled-job count stands)
        pass
    return n


def r_errors(ctx):
    since = frappe.utils.add_to_date(now_datetime(), hours=-1)
    return cint(frappe.db.sql("select count(*) from `tabError Log` where creation >= %s", (since,))[0][0])


def r_watchdog(ctx):
    s = settings()
    p = watchdog_path()
    if not os.path.exists(p):
        return (99999, "no status file of the outside watchdog") if s["watchdog_expected"] else None
    with open(p, encoding="utf-8") as fh:
        st = HL.parse_status(fh.read(HL.STATUS_MAX_BYTES + 1), time.time())
    if st is None:
        return HL.UNKNOWN, "the watchdog's status file is not readable"
    return st["age_min"], (f"{st['name']}: {st['summary']}" + (f" ({', '.join(st['problems'])})" if st["problems"] else ""))


READERS = {"response_ms": r_response, "scheduler_age_min": r_scheduler, "workers": r_workers, "queue_wait_s": r_queue_wait, "disk_free_pct": r_disk,
           "ram_free_pct": r_ram, "replica_lag_s": r_replica, "backup_age_h": r_backup, "binlog_age_min": r_binlog, "failed_jobs_1h": r_failed,
           "errors_1h": r_errors, "watchdog_age_min": r_watchdog}


def run_readings(readers=None, s=None):
    s = s or settings()
    out = {}
    for code, fn in (readers or READERS).items():
        if code not in APP_CODES:
            continue
        try:
            out[code] = fn(s)
        except Exception as exc:  # noqa: BLE001
            out[code] = (HL.UNKNOWN, type(exc).__name__)
    return HL.evaluate(out, s["thresholds"])


# ---------------------------------------------------------------- delivery (queued only)
def _owner_and_phone():
    from paris_erp.owner import owner_account

    owner = owner_account()
    owner = owner if owner and owner != "UNRESOLVED" else "Administrator"
    phone = cstr(frappe.db.get_value("User", owner, "mobile_no") or frappe.db.get_value("User", owner, "phone") or "")
    return owner, phone


def notify(text_ar, subject_en, key):
    """The owner's message: a desk notification and a QUEUED owner-only WhatsApp row (Pending: never sent here), plus the alert e-mail when the owner
    switched it on (B6). Returns the queued row's name."""
    owner, phone = _owner_and_phone()
    name = None
    frappe.flags.paris_morning_summary_writer = True          # the owner-only queue writer (morning_summary.validate_whatsapp)
    try:
        m = frappe.get_doc({"doctype": WA, "status": "Pending", "phone": phone or "(no phone on file)", "customer_name": owner,
                            "message": ("PARIS - " + cstr(text_ar))[:1000], "owner_only": 1})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.flags.ignore_version = True
        m.insert()
        name = m.name
    finally:
        frappe.flags.paris_morning_summary_writer = False
    try:
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "subject": escape_html(cstr(text_ar))[:140],
                            "email_content": escape_html(cstr(text_ar)), "document_type": None})
        n.flags.ignore_permissions = True
        n.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="PARIS health notification", message=type(exc).__name__)
    try:
        from paris_erp import alert_mail

        alert_mail.send_alert(subject_en, cstr(text_ar), key=key)        # nothing unless the owner switched the alert e-mail on
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="PARIS health alert e-mail", message=type(exc).__name__)
    return name


def _deliver(kind, code, text, value=None, source="health job"):
    from paris_erp import audit_log

    wa = notify(text, f"{EN.get(kind, 'PARIS health')}: {code}", key=f"health:{code}:{kind}")
    ev = frappe.get_doc({"doctype": EVENT, "at": now_datetime(), "kind": kind, "code": code, "value": value if isinstance(value, (int, float)) else None,
                         "text": cstr(text)[:1000], "source": source, "whatsapp_message": wa})
    ev.flags.paris_health_writer = True
    ev.flags.ignore_permissions = True
    ev.insert()
    audit_log.log({"raise": "health_alert", "clear": "health_recovered", "gap": "health_gap"}.get(kind, "health_alert"), EVENT, ev.name,
                  reason=cstr(text)[:300], branch="(health)", sensitivity="owner", rule="MON-1",
                  details={"code": code, "kind": kind, "value": value, "queued_whatsapp": wa})
    return ev.name


# ---------------------------------------------------------------- the job
def run(now=None, readers=None):
    """One health run: read, judge, deliver each new alert / recovery note / gap, keep the state, rewrite the heartbeat file."""
    now = float(now if now is not None else time.time())
    got = frappe.db.sql("select get_lock(%s, 10)", (LOCK,))
    if not got or not got[0][0]:
        return {"events": [], "skipped": True}
    try:
        s = settings()
        th = s["thresholds"]
        results = run_readings(readers, s)
        events, state = HL.step(s["state"], results, now, confirm_runs=th.get("confirm_runs", 2), th=th)
        g = HL.gap_event(s["last_run"], now, th.get("gap_minutes", 20))
        out = []
        if g:
            _deliver("gap", g[1], g[2], value=g[3])
            out.append(g[:3])
        for kind, code, text in events:
            _deliver(kind, code, text, value=(results.get(code) or {}).get("value"))
            out.append((kind, code, text))
        _set(state_json=json.dumps(state, sort_keys=True, default=str), last_run=now)
        try:
            _write_private(heartbeat_path(), f"{int(now)} {HL.summary(results)}\n")
        except Exception as exc:  # noqa: BLE001
            frappe.log_error(title="PARIS health heartbeat file", message=type(exc).__name__)
        return {"events": out, "results": results, "summary": HL.summary(results)}
    finally:
        frappe.db.sql("select release_lock(%s)", (LOCK,))


def scheduled():
    """Scheduler (every 5 minutes)."""
    if not settings()["enabled"]:
        return
    try:
        run()
        frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="PARIS health job", message=f"{type(exc).__name__}: {cstr(exc)[:200]}")


# ---------------------------------------------------------------- the morning line, the status page
def morning_line(readers=None):
    """One Arabic line for the morning summary (F20), or None when the health checks are switched off."""
    s = settings()
    if not s["enabled"]:
        return None
    from paris_erp import clock
    from paris_erp.reason_rules import day_bounds

    start, end = day_bounds(frappe.utils.add_days(clock.today(), -1))
    rows = frappe.get_all(EVENT, filters=[["at", ">=", start], ["at", "<", end]], fields=["kind", "value"], limit_page_length=0)
    return HL.morning_line(len([r for r in rows if r.kind == "raise"]), [int(r.value or 0) for r in rows if r.kind == "gap"], run_readings(readers, s))


def status_block(readers=None):
    s = settings()
    results = run_readings(readers, s)
    wd = None
    try:
        p = watchdog_path()
        if os.path.exists(p):
            with open(p, encoding="utf-8") as fh:
                wd = HL.parse_status(fh.read(HL.STATUS_MAX_BYTES + 1), time.time())
    except OSError:
        wd = None
    events = frappe.get_all(EVENT, fields=["name", "at", "kind", "code", "text"], order_by="creation desc", limit=20)
    reports = frappe.get_all(REPORT, fields=["name", "kind", "status", "checked_at", "text_ar", "whats_new", "lab_result"], order_by="creation desc", limit=5)
    return {"summary": HL.summary(results), "rows": HL.rows(results, s["thresholds"]),
            "last_run_min": int((time.time() - s["last_run"]) // 60) if s["last_run"] else None,
            "open": [{"code": c, "label": dict((x[0], x[1]) for x in HL.CHECKS).get(c, c)} for c in (s["state"].get("alerted") or {})],
            "events": events, "watchdog": wd, "reports": reports,
            "settings": {"enabled": s["enabled"], "thresholds": s["thresholds"], "watchdog_expected": s["watchdog_expected"],
                         "update_check_enabled": s["update_check_enabled"], "update_day": s["update_day"], "update_hour": s["update_hour"],
                         "addon_watch": s["addon_watch"]},
            "checks": [{"code": c[0], "label": c[1], "unit": c[2], "direction": c[3], "alert_by": c[6]} for c in HL.CHECKS if c[0] in APP_CODES]}


@frappe.whitelist(methods=["GET"])
def status():
    """The owner's status page data (live readings, read only)."""
    _require_reader(_("The program health page"))
    return status_block()


def _bool(v):
    if isinstance(v, bool):
        return int(v)
    if cstr(v).strip() not in ("0", "1"):
        raise ValueError("must be 0 or 1")
    return int(cstr(v).strip())


@frappe.whitelist(methods=["POST"])
def save_settings(**values):
    """The owner's thresholds and schedule. Every change is a PARIS Audit Log row (limit_change) with the values before and after."""
    from paris_erp import audit_log
    from paris_erp import update_check_logic as UL

    _require_reader(_("A change of the program health settings"))
    _stepup("change of the program health settings")
    before = settings()
    new = {}
    try:
        if values.get("thresholds") not in (None, ""):
            t = values["thresholds"]
            t = json.loads(t) if isinstance(t, str) else t
            if not isinstance(t, dict):
                raise ValueError("thresholds must be an object")
            new["thresholds_json"] = json.dumps(HL.clean_thresholds(t, before["thresholds"]), sort_keys=True)
        for k in ("health_enabled", "watchdog_expected", "update_check_enabled"):
            if values.get(k) not in (None, ""):
                new[k] = _bool(values[k])
        if values.get("update_day") not in (None, ""):
            new["update_day"] = HL._num(values["update_day"], "update_day", 1, 28)
        if values.get("update_hour") not in (None, ""):
            new["update_hour"] = HL._num(values["update_hour"], "update_hour", 0, 23)
        if values.get("probe_url") is not None:
            u = cstr(values["probe_url"]).strip()
            if u and not re.match(r"^https?://[A-Za-z0-9.-]{1,200}(:\d{1,5})?/?$", u):
                raise ValueError("the address is http(s)://host[:port] only")
            new["probe_url"] = u.rstrip("/")
        if values.get("addon_watch") is not None:
            slugs = [x.strip() for x in cstr(values["addon_watch"]).splitlines() if x.strip()]
            if len(slugs) > 10 or not all(UL.valid_slug(x) for x in slugs):
                raise ValueError("add-ons: at most 10, each written owner/repo")
            new["addon_watch"] = "\n".join(slugs)
    except ValueError as exc:
        frappe.throw(_("[BAD_SETTING] {0}").format(cstr(exc)), frappe.ValidationError)
    if not new:
        return {"saved": False}
    old = frappe.db.get_singles_dict(SETTINGS) or {}
    _set(**new)
    changed = {k: [cstr(old.get(k))[:500], cstr(v)[:500]] for k, v in new.items() if cstr(old.get(k)) != cstr(v)}
    audit_log.log("limit_change", SETTINGS, SETTINGS, reason="program health settings changed", branch="(health)", sensitivity="owner", rule="MON-1",
                  details={"control": "program health settings", "changed": list(changed), "before": {k: v[0] for k, v in changed.items()},
                           "after": {k: v[1] for k, v in changed.items()}})
    return {"saved": True, "changed": list(changed)}


# ---------------------------------------------------------------- the page
class HealthPage:
    """hooks.page_renderer: /paris-health (the owner only). The page holds no figure: it calls status (GET), save_settings and
    paris_erp.update_check.decide (POST) and writes every answer as text only."""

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
        if not owner_view(user):
            try:
                _refuse("The program health page /paris-health", user)
            except frappe.PermissionError:
                pass
            return self._headers(Response(REFUSED_PAGE, status=403, mimetype="text/html"))
        nonce = secrets.token_urlsafe(16)
        try:
            token = "".join(c for c in cstr(frappe.sessions.get_csrf_token()) if c.isalnum() or c in "-_")
        except Exception:  # noqa: BLE001
            token = ""
        with open(HTML, encoding="utf-8") as fh:
            body = fh.read().replace("{{NONCE}}", nonce).replace("{{CSRF}}", token)
        return self._headers(Response(body, status=200, mimetype="text/html"), nonce)
