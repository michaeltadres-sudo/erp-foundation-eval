"""MON-1 (D-133 (3), D-071): THE UPDATE ROUTINE (روتين التحديثات). The rules are in update_check_logic.py.

- Hourly the scheduler calls `scheduled`; on the owner's day and hour (PARIS Health Settings, default the 1st at 04:00) it runs the MONTHLY check
  of Frappe, ERPNext and HRMS version 16 against the public GitHub tags (no token) and the "what is new" note (new features of the newer versions
  and the latest version of each watched FREE add-on); every other day at that hour a quick look for a new SECURITY release, reported at once and
  once only. Each finding is a PARIS Update Report row and a message to the owner (desk notification + queued owner-only WhatsApp, never sent).
- NOTHING IS EVER APPLIED BY THE APPLICATION. A report with a newer version waits for the lab test (the full regression on the lab copy, run by
  the lab operator: record_lab_result, bench console only), then for Michael (decide, his page, POST). Even his "approve" only records his yes:
  the update itself is done by a person in the night window after a fresh backup whose restore was tested (D-071 red lane / yellow not active).
- Fetching uses only https://api.github.com/repos/<owner>/<repo>/tags and /releases (read-only, public, no token, 15 s time limit); FETCH can be
  replaced by recorded answers (tests)."""
import json
import urllib.request

import frappe
from frappe import _
from frappe.utils import cstr, now_datetime

from paris_erp import health as HM
from paris_erp import update_check_logic as UL

REPORT = HM.REPORT
MAX_BYTES = 2 * 1024 * 1024


def fetch_json(url):
    if not url.startswith(UL.API):
        raise ValueError("only the public GitHub API is read")
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "paris-erp-update-check"})
    with urllib.request.urlopen(req, timeout=15) as r:          # noqa: S310 (https only, fixed host checked above)
        return json.loads(r.read(MAX_BYTES).decode("utf-8"))


FETCH = fetch_json


def installed():
    from frappe.utils.change_log import get_versions

    v = get_versions()
    return {app: (v.get(app) or {}).get("version") for app, _slug, _t in UL.APPS}


def _fetch_all(fetch, addons):
    fetched = {}
    for app, slug, _t in UL.APPS:
        t_url, r_url = UL.urls(slug)
        try:
            tags = fetch(t_url)
        except Exception as exc:  # noqa: BLE001
            fetched[app] = {"error": f"{type(exc).__name__}"}
            continue
        try:
            rel = fetch(r_url)
        except Exception:  # noqa: BLE001
            rel = None                      # the versions are still found; the report says the notes were missing
        fetched[app] = {"tags": tags, "releases": rel}
    add = {}
    for slug in addons:
        if not UL.valid_slug(slug):
            continue
        try:
            add[slug] = fetch(UL.urls(slug)[0])
        except Exception:  # noqa: BLE001
            continue
    return fetched, add


def _write(doc):
    doc.flags.paris_health_writer = True
    doc.flags.ignore_permissions = True
    return doc


def run(kind="monthly", now=None, fetch=None, force=False):
    """One check ("monthly" or "security"). Returns the PARIS Update Report name, or None (a security look that found nothing new)."""
    s = HM.settings()
    fetch = fetch or FETCH
    addons = (s["addon_watch"] or list(UL.DEFAULT_ADDONS)) if kind == "monthly" else []
    fetched, add = _fetch_all(fetch, addons)
    inst = installed()
    report = UL.plan(inst, fetched)
    today = (now or now_datetime()).date()
    fresh = UL.new_security(report, s["security_reported"])
    if kind == "security":
        HM._set(last_daily=today)
        if not fresh:
            return None
    else:
        HM._set(last_monthly=today, last_daily=today)
    text = UL.report_text(report, kind)
    doc = _write(frappe.get_doc({"doctype": REPORT, "kind": kind, "status": report["status"], "checked_at": now_datetime(),
                                 "installed": json.dumps(inst, sort_keys=True), "findings": json.dumps(report, ensure_ascii=False, sort_keys=True)[:60000],
                                 "text_ar": text, "whats_new": UL.whats_new(report, add) if kind == "monthly" else None}))
    doc.insert()
    if fresh:
        HM._set(security_reported="\n".join(sorted(s["security_reported"] | set(fresh))))
    HM.notify(text, f"PARIS update report ({kind}): {report['status']}", key=f"update:{doc.name}")
    from paris_erp import audit_log

    audit_log.log("update_report", REPORT, doc.name, reason=f"{kind}: {report['status']}", branch="(health)", sensitivity="owner", rule="MON-1",
                  details={"kind": kind, "status": report["status"], "installed": inst, "newer": [(a["app"], a["latest"]) for a in report["apps"] if a["newer"]]})
    return doc.name


def scheduled():
    """Hourly: the monthly check on the owner's day and hour, else the daily security look at that hour."""
    from paris_erp import clock

    s = HM.settings()
    if not s["update_check_enabled"]:
        return
    kind = UL.due(clock.now(), s["update_day"], s["update_hour"], s["last_monthly"], s["last_daily"])
    if not kind:
        return
    try:
        run(kind)
        frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="PARIS update check", message=f"{type(exc).__name__}: {cstr(exc)[:200]}")


def _move(name, result, who, note=None):
    doc = frappe.get_doc(REPORT, name)
    try:
        new = UL.next_status(doc.status, result)
    except ValueError as exc:
        frappe.throw(_("[UPDATE_LANE] {0}").format(cstr(exc)), frappe.ValidationError)
    old = doc.status
    _write(doc)
    doc.status = new
    if result in ("pass", "fail"):
        doc.lab_result, doc.lab_note = result, cstr(note)[:1000]
    else:
        doc.decided_by, doc.decided_at = who, now_datetime()
    doc.save()
    from paris_erp import audit_log

    audit_log.log("update_report", REPORT, doc.name, reason=f"{result}: {old} -> {new}", branch="(health)", sensitivity="owner", rule="MON-1",
                  details={"result": result, "before": {"status": old}, "after": {"status": new}, "note": cstr(note)[:300]})
    return new


def record_lab_result(name, result, note=""):
    """The lab operator records the full regression's result (bench console only: the lab is not this server). pass -> waits for Michael."""
    if getattr(frappe.local, "request", None) is not None:
        raise frappe.PermissionError("record_lab_result is for the bench console only")
    if result not in ("pass", "fail"):
        raise ValueError("result is pass or fail")
    new = _move(name, result, "bench", note)
    text = (f"نتيجة تجربة التحديث على المعمل: {'نجحت' if result == 'pass' else 'فشلت'}. "
            + ("مستني موافقتك عشان يتطبق على البرنامج الحقيقي بالليل." if result == "pass" else "مش هيتطبق. هنشوف السبب الأول."))
    HM.notify(text, f"PARIS update {name}: lab {result}", key=f"update:{name}:lab")
    return new


@frappe.whitelist(methods=["POST"])
def decide(report=None, decision=None):
    """Michael's answer to a report that PASSED the lab: approve or reject. It records his answer; it applies nothing."""
    HM._require_reader(_("A decision on an update"))
    HM._stepup("decision on an update")
    if decision not in ("approve", "reject") or not isinstance(report, str) or not frappe.db.exists(REPORT, report):
        frappe.throw(_("[UPDATE_LANE] Unknown report or decision."), frappe.ValidationError)
    return {"status": _move(report, decision, frappe.session.user)}
