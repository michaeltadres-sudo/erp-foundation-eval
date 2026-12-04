"""Review D RD-1 / RD-2 (D-064): PARIS checks its own protections and puts them back.

What is checked (check()):
  - every PARIS scheduler event (hooks.scheduler_events of paris_erp: the sealer, the digest, the nightly sweep, the authority expiry, this check) has a Scheduled Job
    Type with that method, not stopped, with the hooks' frequency / cron, and no last run in the future (which would postpone it);
  - the RA-15 cost permission levels and the D-033 company figure levels (Property Setters of module PARIS ERP) are present with their level;
  (switching the scheduler off is the owner's alone: AC-SYSTEM-SETTINGS enforced for enable_scheduler; the bench command is a shell residual, D-059.)
What was changed behind the guard (a database edit) is restored inside the registered derived flow integrity_restore (inserts / updates of Property Setter and
Scheduled Job Type only), one PARIS Audit Log row (event integrity_restored, rule AC-INTEGRITY, owner sensitivity) and a desk notification to the owner.
When: every five minutes from the scheduler, and - so that a stopped scheduler does not silence it - at most every five minutes from any request (enqueued)."""
import frappe
from frappe.utils import cint, cstr, get_datetime, now_datetime

THROTTLE_KEY = "paris_integrity_last"
EVERY = 300


def _paris_events():
    """(method, frequency, cron) of paris_erp's own scheduler events."""
    out = []
    for kind, events in (frappe.get_hooks("scheduler_events", app_name="paris_erp") or {}).items():
        if isinstance(events, dict):
            for cron, methods in events.items():
                out += [(m, "Cron", cron) for m in methods or []]
        else:
            freq = {"all": "All", "hourly": "Hourly", "daily": "Daily", "weekly": "Weekly", "monthly": "Monthly", "hourly_long": "Hourly Long",
                    "daily_long": "Daily Long", "weekly_long": "Weekly Long", "monthly_long": "Monthly Long"}.get(kind, kind)
            out += [(m, freq, "") for m in events or []]
    return out


def _jobs(fix):
    found = []
    for method, freq, cron in _paris_events():
        row = frappe.db.get_value("Scheduled Job Type", {"method": method}, ["name", "stopped", "frequency", "cron_format", "last_execution"], as_dict=True)
        if not row:
            found.append(f"job missing: {method}")
            if fix:
                doc = frappe.get_doc({"doctype": "Scheduled Job Type", "method": method, "frequency": freq, "cron_format": cron or None})
                doc.flags.ignore_permissions = True
                doc.insert()
            continue
        values = {}
        if cint(row.stopped):
            values["stopped"] = 0
        if cstr(row.frequency) != freq or (freq == "Cron" and cstr(row.cron_format) != cron):
            values.update(frequency=freq, cron_format=cron or None)
        if row.last_execution and get_datetime(row.last_execution) > now_datetime():
            values["last_execution"] = None
        if values:
            found.append(f"job changed: {method} {sorted(values)}")
            if fix:
                frappe.db.set_value("Scheduled Job Type", row.name, values, update_modified=False)
    return found


def _setters(fix):
    from paris_erp import cost_guard, install

    found = []
    want = [(dt, f, str(cost_guard.COST_LEVEL)) for dt, fs in cost_guard.COST_FIELDS.items() if frappe.db.exists("DocType", dt) for f in fs
            if frappe.get_meta(dt).has_field(f)]
    want += [("Company", f, "1") for f in install.COMPANY_FIGURE_FIELDS if frappe.get_meta("Company").has_field(f)]
    for dt, f, level in want:
        v = frappe.db.get_value("Property Setter", {"doc_type": dt, "field_name": f, "property": "permlevel"}, ["value", "module"], as_dict=True)
        if not v or cstr(v.value) != level or cstr(v.module) != "PARIS ERP":
            found.append(f"permission level changed: {dt}.{f} ({'missing' if not v else cstr(v.value)})")
    if found and fix:
        cost_guard.ensure_cost_fields()
        install.ensure_company_figures()
    return found


def check(fix=True):
    """Returns what was found (and restored). Runs as whoever started it; it writes only PARIS's own protections, through the derived flow."""
    from paris_erp import access_control as AC

    if "paris_erp" not in frappe.get_installed_apps():
        return []                                           # a job queued before an uninstall puts nothing back
    found = []
    with AC.system_flow("integrity_restore", cause="PARIS integrity check"):
        found += _jobs(fix)
        found += _setters(fix)
    if found:
        _alert(found, fix)
        frappe.db.commit()  # nosemgrep: a restored protection and its record are kept even if the caller rolls back
    return found


def _alert(found, fix):
    from paris_erp import audit_log
    from paris_erp.owner import owner_account

    audit_log.log("integrity_restored" if fix else "integrity_finding", "PARIS Settings", "PARIS Settings", reason="PARIS integrity: " + "; ".join(found)[:1500],
                  branch="(access control)", sensitivity="owner", outcome="allowed", rule="AC-INTEGRITY",
                  details={"control": "PARIS integrity", "found": found[:50], "restored": bool(fix), "before": {"found": len(found)}, "after": {"restored": bool(fix)}})
    owner = owner_account()
    if owner and owner != "UNRESOLVED":
        try:
            n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "document_type": "PARIS Settings", "document_name": "PARIS Settings",
                                "subject": frappe.utils.escape_html(f"PARIS integrity: {len(found)} protection(s) found changed and {'restored' if fix else 'reported'}")})
            n.flags.ignore_permissions = True
            n.insert()
        except Exception as exc:  # noqa: BLE001
            frappe.log_error(title="paris_erp integrity alert", message=str(exc)[:300])


def scheduled():
    check(fix=True)


def request_tick():
    """before_request: at most every five minutes, the check is queued (it does not run in the request; a stopped scheduler does not stop it)."""
    try:
        if frappe.cache.get_value(THROTTLE_KEY):
            return
        frappe.cache.set_value(THROTTLE_KEY, 1, expires_in_sec=EVERY)
        frappe.enqueue("paris_erp.integrity.scheduled", queue="short", enqueue_after_commit=False)
    except Exception:  # noqa: BLE001  (a tick that cannot be queued never stops a request)
        pass
