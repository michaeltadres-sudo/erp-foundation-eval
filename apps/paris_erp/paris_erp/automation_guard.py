"""D-062 (NEW-A2-2): automations never run as the owner.

Frappe 16 ships an automation engine (Automation Flow: run_as "Automation User" + automation_user, "Triggering User", "Document Owner") and Flow Triggers (run_as),
whose runners switch identity with frappe.set_user. The PoC (paris-poc-a2new, run 47054305325) proved that a non-owner System Manager or Administrator could
configure a flow that runs AS the designated owner and make a figures grant in his name. Three layers, all independent of the access guard mode:
  1. creator: Automation Flow and Flow Trigger are owner-only documents (access_registry.CODE_BEARING; the access guard, audit records / enforce refuses);
  2. execution identity: at save, in every mode and for everybody (the owner too), the owner and every never-list account (Administrator, PARIS IT, PARIS Cashier,
     a non-owner System Manager) are refused as automation_user / Flow Trigger run_as, and a Flow Trigger must name its run_as (empty = its creator);
  3. execution: an Automation Run whose identity is the owner or a never-list account is refused before any step runs, in every mode (run_started, D-063 #6);
  4. permissions: inside any job the owner counts as the owner only with a valid proof of his own request (paris_erp.owner.is_owner / jobproof, RA-5), so a flow run as
     "Triggering User" when the owner happens to trigger it gets no owner power; every audit row written inside a job names the job, who enqueued it and, for an
     Automation Flow, the flow and its author (audit_log.real_author)."""
import frappe
from frappe import _
from frappe.utils import cstr


def _forbidden_identity(user):
    from paris_erp import capabilities
    from paris_erp.owner import is_designated

    if not user:
        return "no user"
    if is_designated(user):
        return "the designated owner"
    if user == "Administrator" or capabilities._never(user):
        return "an account on the never-list (Administrator, PARIS IT, PARIS Cashier, a non-owner System Manager)"
    return None


def _refuse(doc, field, user, why):
    from paris_erp import audit_log

    audit_log.defer("control_change_refused", doc.doctype, doc.name or "(new)", reason=f"automation identity refused: {field} = {user} ({why})",
                    details={"control": "automation identity", "field": field, "user": user, "why": why, "before": {}, "after": {field: user}})
    frappe.throw(_("[AUTOMATION_IDENTITY] {0} cannot be {1}: {2}. Name a dedicated automation user without owner or administrator powers.").format(
        user or "(empty)", field, why), frappe.PermissionError)


def validate_flow(doc, method=None):
    if frappe.flags.in_install or frappe.flags.in_migrate:
        return
    run_as = cstr(doc.get("run_as")) or "Automation User"
    if run_as == "Automation User":
        user = cstr(doc.get("automation_user")) or "Administrator"          # Frappe defaults an empty automation_user to Administrator
        why = _forbidden_identity(user)
        if why:
            _refuse(doc, "automation_user", user, why)


def validate_trigger(doc, method=None):
    if frappe.flags.in_install or frappe.flags.in_migrate:
        return
    user = cstr(doc.get("run_as")) or cstr(doc.get("owner")) or frappe.session.user     # Frappe runs an empty run_as as the trigger's creator
    why = _forbidden_identity(user)
    if why:
        _refuse(doc, "run_as", user, why)


def run_started(doc, method=None):
    """doc_events Automation Run before_insert: the runner records the run (with the user it will switch to) before it switches identity.
    D-063 #6 (unconditional, every guard mode): a run whose identity is the designated owner or a never-list account is refused here, so no step runs; this closes
    run_as "Triggering User" / "Document Owner" (no identity to refuse at save) when the owner triggers or owns the document. The flow fails; the row names its author."""
    flow = {}
    try:
        flow = frappe.db.get_value("Automation Flow", doc.get("automation"), ["name", "owner", "modified_by", "run_as"], as_dict=True) or {}
        frappe.local.paris_automation = {"automation_flow": flow.get("name"), "flow_created_by": flow.get("owner"), "flow_last_changed_by": flow.get("modified_by"),
                                         "runs_as": doc.get("user")}
    except Exception:  # noqa: BLE001  (a record of the author is a help, never a reason to stop a run)
        frappe.local.paris_automation = None
    if frappe.flags.in_install or frappe.flags.in_migrate or doc.flags.get("paris_refused_record"):
        return
    user = cstr(doc.get("user"))
    why = _forbidden_identity(user)
    if not why:
        return
    from paris_erp import audit_log

    author = dict(audit_log.real_author() or {}, **(frappe.local.paris_automation or {}))
    audit_log.defer("control_change_refused", "Automation Flow", cstr(doc.get("automation")) or "(unknown)",
                    reason=f"automation run refused: it would run as {user} ({why}); run_as {cstr(flow.get('run_as'))}, flow made by {cstr(flow.get('owner'))}",
                    details={"control": "automation identity at run", "field": "run_as", "user": user, "why": why, "run_as": flow.get("run_as"),
                             "reference": [doc.get("reference_doctype"), doc.get("reference_name")], "real_author": author})
    message = _("[AUTOMATION_IDENTITY] this automation would run as {0}: {1}. A job never runs with the owner's or an administrator's powers.").format(user, why)
    # the refusal rolls the run back with the drainer's savepoint; a Failed run with no step is recorded in its own commit, so the flow's history shows the refused run
    frappe.enqueue("paris_erp.automation_guard.record_refused_run", queue="short", enqueue_after_commit=False,
                   values={"automation": doc.get("automation"), "automation_title": doc.get("automation_title"), "reference_doctype": doc.get("reference_doctype"),
                           "reference_name": doc.get("reference_name"), "user": user, "depth": doc.get("depth"), "queue_row": doc.get("queue_row"),
                           "actions_snapshot": doc.get("actions_snapshot"), "error_summary": message})
    frappe.throw(message, frappe.PermissionError)


def record_refused_run(values):
    """Worker: the record of a run refused by run_started (status Failed, no step ran). One per queue row, however many times the drainer retries it."""
    from frappe.utils import now_datetime

    if values.get("queue_row") and frappe.db.exists("Automation Run", {"queue_row": values["queue_row"], "status": "Failed", "error_summary": ("like", "[AUTOMATION_IDENTITY]%")}):
        return
    run = frappe.new_doc("Automation Run")
    run.update(dict(values, status="Failed", started_at=now_datetime(), ended_at=now_datetime()))
    run.flags.ignore_links = True
    run.flags.ignore_permissions = True
    run.flags.paris_refused_record = True
    run.insert()
    frappe.db.commit()  # nosemgrep: the record of a refused run must survive (worker, its own transaction)
