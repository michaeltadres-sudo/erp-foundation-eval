"""Review D RD-1 (D-064): Frappe's scheduler runs `frappe.get_attr(Scheduled Job Type.method)()` as Administrator for every job type. Who may make or change a job
type is the access guard's rule AC-CUSTOM-SCHEDULED-JOB-TYPE (ENFORCED: the designated owner with his code and passkey). This module adds what no person needs:
a job type runs only a scheduler event an installed app declares in its hooks (or a Server Script's, whose own rule is the owner's), for everybody (the owner
included); the bench and install / migrate keep Frappe's own sync.

Census of the ways the scheduler / queue makes code run as Administrator (or stops PARIS's jobs), and what closes each:
  Scheduled Job Type (method, server_script, stopped, cron, frequency, last run, delete)   AC-CUSTOM-SCHEDULED-JOB-TYPE enforced + this method rule
  Server Script of type Scheduler Event                                                      AC-CUSTOM-SERVER-SCRIPT enforced (D-051 RA-6)
  Scheduled Job Log (edit / delete: the evidence)                                            AC-SCHEDULED-JOB-LOG enforced (inserts by the scheduler are not changes)
  RQ Job (delete), rq_job.stop_job, rq_job.remove_failed_jobs                                 AC-RQ-JOB enforced; the two methods owner-only (guarded_methods)
  scheduled_job_type.execute_event / skip_next_execution                                      owner-only methods (guarded_methods)
  System Settings.enable_scheduler                                                           AC-SYSTEM-SETTINGS enforced for that field
  Automation Flow / Flow Trigger schedules                                                   owner-only + automation_guard (no run as the owner / a never-list account)
  Notification (Days Before / After, Value Change), Webhook, Auto Email Report               CODE_BEARING / report_doc_guard: owner-only or refused (WP3 / R10-5)
  Auto Repeat (runs as its own creator), Email Queue (sends as its owner)                     no identity switch to Administrator; the documents they make meet the guard
  site config (pause_scheduler, maintenance_mode), `bench` commands                          shell only (D-059 residual)
The PARIS jobs themselves are checked by paris_erp.integrity (restored and the owner alerted)."""
import frappe
from frappe import _
from frappe.utils import cstr


def _allowed_methods():
    out = set()
    for events in (frappe.get_hooks("scheduler_events") or {}).values():
        if isinstance(events, dict):
            for methods in events.values():
                out.update(methods or [])
        else:
            out.update(events or [])
    return out


def validate_job_type(doc, method=None):
    if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall:
        return
    from paris_erp import owner_guard

    if owner_guard._console():
        return
    if doc.get("server_script"):
        return                                          # a Server Script's own job (its script is the owner's: RA-6)
    from paris_erp import access_control as AC

    if AC.mode() == "enforce" and not AC._owner_himself():
        return                                          # in enforce a non-owner is refused by the access guard (AC-CUSTOM-SCHEDULED-JOB-TYPE): one refusal, its row
    m = cstr(doc.get("method"))
    if m and m not in _allowed_methods():
        from paris_erp import audit_log

        audit_log.defer("control_change_refused", doc.doctype, doc.name or "(new)", reason=f"scheduled job method refused: {m}",
                        details={"control": "scheduled job method", "method": m, "before": {}, "after": {"method": m}})
        frappe.throw(_("[SCHEDULER_METHOD] A scheduled job runs only a scheduler event declared by an installed app (or a Server Script): {0} is not one.").format(m),
                     frappe.PermissionError)
