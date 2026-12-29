"""The owner's daily exceptions report (owner decision D-027 B). In the app only: no WhatsApp, no e-mail.

Source: PARIS Audit Log, where every out-of-policy action is written by the server in the same transaction as the
action itself (rows nobody can change or delete):
  pos_exception          a POS sale or closing created / submitted / cancelled / deleted outside the cashier screen
                         (Accounts Manager / System Manager with a reason), closing cancels included
  limit_change           a PARIS limit changed (POS Profile caps and discount caps, PARIS Settings shift limit and gift
                         card maximum), with the values before and after
  exceptional_discount   a sale with a discount above the cashier cap (allowed by the manager cap)
  backoffice_discount    F37b (D-120): a discount on a Sales Invoice made outside the cashier screen (desk, REST, wholesale), and the
                         refused attempts (backoffice_discount_refused)
  refund_mode_override   a refund paid in another way than the sale was paid (approved)
  return_approval        a manager's or the owner's decision on a return approval
  return_approval_used   an approved return executed (by another person than the approver)
  cross_branch_approval  a manager acting for another branch with a PARIS Branch Authority
  authority_change       a PARIS Branch Authority granted, changed, enabled or disabled
  figures_grant          a user allowed (or no longer allowed) to see his branch's sales figures (D-034), by the owner only
  stock_chain_grant      chain-wide stock (read of every branch's stock documents) granted / changed / revoked for a person, by the owner only (D-075 part 2)
  cash_limit_approval    a cash move above the limits approved or rejected
Each row: employee, branch, transaction, action, value before and after, reason, timestamp.

daily_exceptions(day) shows one day; the scheduled job (hooks.scheduler_events) writes one PARIS Exceptions Digest per
day for the day that ended, rebuilt from the log when run again (one digest per day, each log row once). Only the owner
(System Manager / PARIS Owner) reads either."""
import json

import frappe
from frappe import _
from frappe.utils import add_days, cint, getdate, now_datetime, nowdate

from paris_erp.reason_rules import day_bounds

READERS = ("System Manager", "PARIS Owner")
DIGEST = "PARIS Exceptions Digest"
LABELS = {
    "pos_exception": "POS exception outside the cashier screen",
    "limit_change": "Limit changed",
    "exceptional_discount": "Discount above the cashier cap",
    "backoffice_discount": "Discount on an invoice made outside the cashier screen (F37b)",
    "backoffice_discount_refused": "Refused discount on an invoice made outside the cashier screen (F37b)",
    "refund_mode_override": "Refund paid another way than the sale",
    "return_approval": "Return approval decided",
    "return_approval_used": "Approved return executed",
    "cross_branch_approval": "Action for another branch (branch authority)",
    "authority_change": "Branch authority granted / changed",
    "stock_receipt_difference": "Inter-branch transfer received with a quantity difference (D-075)",
    "transfer_suggestion_approved": "Transfer suggestion approved: draft transfer made (F18, D-084)",
    "transfer_suggestion_draft_deleted": "Draft transfer of an approved suggestion deleted (F18, D-084)",
    "figures_grant": "Right to see sales figures granted / removed (D-034)",
    "stock_chain_grant": "CHAIN-WIDE STOCK granted / revoked for a person (D-075)",
    "cash_limit_approval": "Cash move above the limit decided",
    "shift_closed_late": "Shift closed late (opened on an earlier day, D-145)",
    "owner_drawer_made": "The owner made his own drawer (D-148)",
    "owner_shift_opened": "The owner opened his own shift (done and approved by the owner himself, D-148)",
    "owner_shift_closed": "The owner closed his own shift (done and approved by the owner himself, D-148)",
    "owner_drawer_refused": "Refused attempt on the owner's own drawer (D-148)",
    "update_requested": "The owner asked to install an update (D-149)",
    "update_refused": "Refused attempt at the update button (D-149)",
    "control_change_refused": "Refused attempt to change a limit or control",
    "gift_card_cancel": "Gift card issue / top-up cancelled",
    "cash_move_cancel": "Posted cash move cancelled",
    "credit_limit_change": "Customer credit limit changed",
    "access_would_refuse": "Access change the owner-only rule would refuse (audit mode, not refused)",
    "access_change": "Access, role or permission changed",
    "credential_change": "Password or sign-in credential changed",
    "credential_self": "Own password changed",
    "security_setting_change": "Security setting changed",
    "customisation_change": "Script, template or customisation changed",
    "reset_requested": "Password reset requested",
    "access_refused": "Access change refused (owner only)",
    "access_mode_change": "Access guard mode changed",
    "stepup_verified": "Owner entered a second-factor code (step-up)",
    "stepup_refused": "Owner step-up code refused",
    "privileged_login": "Privileged sign-in",
    # D-066 / review D: shown FIRST in the digest
    "emergency_requested": "EMERGENCY switch requested from the server",
    "emergency_approved": "EMERGENCY switch approved and active",
    "emergency_restored": "Emergency switch ended, protection restored",
    "emergency_expired": "Emergency request expired (nobody approved it)",
    "emergency_cancelled": "Emergency request cancelled",
    "emergency_approver": "Emergency approver changed",
    "config_drift": "PROTECTION CHANGED OUTSIDE THE APPLICATION",
    "integrity_restored": "PARIS protection found changed and restored",
    "backup_download": "A backup file was downloaded",
    "backup_restore": "A point-in-time restore was requested (B3: into a NEW site)",
    "backup_alert": "BACKUP problem (failed, late, drill failed or settings change refused)",
    # EXCH-1 (D-130 / D-131)
    "exchange": "Exchange at the till (return of old pieces + sale of new ones)",
    "exchange_cash_back": "Exchange for a cheaper piece paid back in cash (D-131)",
    "exchange_sync_flagged": "OFFLINE EXCHANGE NOT POSTED: waits for the branch manager's review (D-130)",
}
URGENT = ("stock_chain_grant", "backup_alert", "config_drift", "emergency_requested", "emergency_approved", "integrity_restored",
          "emergency_approver", "emergency_expired", "emergency_restored", "emergency_cancelled")


def is_reader(user=None):
    user = user or frappe.session.user
    return user == "Administrator" or bool(set(frappe.get_roles(user)) & set(READERS))


def _only_owner():
    try:
        frappe.only_for(READERS)
    except frappe.PermissionError:
        frappe.local.message_log = []
        frappe.throw(_("[PERMISSION] The daily exceptions report is for the owner only."), frappe.PermissionError)


def _action(event, det, reference_doctype):
    label = LABELS.get(event, event)
    extra = det.get("action") or det.get("decision")
    if event == "pos_exception":
        return f"{label}: {extra} {reference_doctype}" if extra else label
    if event == "limit_change":
        return f"{label}: {', '.join(det.get('fields') or [])}" + (" (first configuration)" if det.get("initial") else "")
    return f"{label}: {extra}" if extra else label


def row(log, names=None):
    try:
        det = json.loads(log.details or "{}")
    except ValueError:
        det = {}
    names = names if names is not None else {}
    return {"log": log.name, "timestamp": str(log.logged_at), "employee": log.user, "employee_name": names.get(log.user) or log.user,
            "roles": log.roles, "branch": log.branch, "pos_profile": log.pos_profile, "event": log.event,
            "transaction": f"{log.reference_doctype} {log.reference_name}" if log.reference_name else None,
            "reference_doctype": log.reference_doctype, "reference_name": log.reference_name,
            "action": _action(log.event, det, log.reference_doctype), "before": det.get("before"), "after": det.get("after"),
            "reason": log.reason, "requested_by": det.get("requested_by"),
            "decision": (det.get("decision") or "").lower() or None,       # review 8 R8-6: approved / rejected
            "amount": det.get("amount") if det.get("amount") is not None else _after_amount(det)}


def _after_amount(det):
    """EXCH-1 finding: a row whose "after" is not a dict (a permission_rule row stores the decision there, e.g. "Block") made the whole day's
    report fail with AttributeError; such a row simply has no amount."""
    after = det.get("after")
    return after.get("amount") if isinstance(after, dict) else None


APPROVAL_EVENTS = ("cash_limit_approval", "cross_branch_approval", "return_approval")


def mutual_approvals(rows, window_rows=None, window_days=1):
    """Owner decision D-032 (4), changed by review 8 R8-6: approvals two people gave EACH OTHER (A approved B's request and B
    approved A's): both parties, every operation each way with its amount and reason. Shown for monitoring; no block.
    Only APPROVED decisions count (a rejection is not an approval, however the other side decided), and the two approvals
    may lie anywhere in a rolling window (window_rows: the log rows of the last window_days days up to the report's day;
    default 7, PARIS Settings 'Mutual approvals: window'), not only on the same day. `rows` are the report day's own rows:
    each is flagged mutual_approval when it is one of the operations shown."""
    edges = {}
    for r in window_rows if window_rows is not None else rows:
        approver, requester = r.get("employee"), r.get("requested_by")
        if r.get("event") in APPROVAL_EVENTS and r.get("decision") == "approved" and approver and requester and approver != requester:
            edges.setdefault((approver, requester), []).append(
                {"log": r["log"], "event": r["event"], "transaction": r["transaction"], "amount": r.get("amount"), "reason": r.get("reason"),
                 "branch": r.get("branch"), "timestamp": r["timestamp"], "approved_by": approver, "requested_by": requester})
    out, seen = [], set()
    for (a, b) in sorted(edges):
        if (b, a) in edges and frozenset((a, b)) not in seen:
            seen.add(frozenset((a, b)))
            ops = sorted(edges[(a, b)] + edges[(b, a)], key=lambda x: x["timestamp"])
            out.append({"parties": sorted([a, b]), "operations": ops, "count": len(ops), "window_days": window_days,
                        "amount_total": round(sum(float(x["amount"] or 0) for x in ops), 2)})
    logs = {o["log"] for m in out for o in m["operations"]}
    for r in rows:
        r["mutual_approval"] = r["log"] in logs
    return out


def collect_range(first, last):
    """Every log row of the days first..last (both included), like collect() for one day."""
    start, _end = day_bounds(getdate(first))
    _start, end = day_bounds(getdate(last))
    logs = frappe.get_all("PARIS Audit Log", filters=[["logged_at", ">=", start], ["logged_at", "<", end]],
                          fields=["name", "event", "user", "roles", "logged_at", "reference_doctype", "reference_name", "pos_profile",
                                  "branch", "reason", "details"], order_by="logged_at asc, name asc", limit_page_length=0)
    users = {lg.user for lg in logs}
    names = {u.name: u.full_name for u in frappe.get_all("User", filters={"name": ["in", list(users)]}, fields=["name", "full_name"])} if users else {}
    rows = [row(lg, names) for lg in logs]
    return sorted(rows, key=lambda r: 0 if r.get("event") in URGENT else 1)        # D-066: emergency and out-of-band rows at the top (stable: time order kept)


def collect(day):
    return collect_range(day, day)


def mutual_for(day, rows):
    """The mutual approvals shown on `day`: from the rolling window ending on that day."""
    from paris_erp.limits import mutual_window_days

    window = mutual_window_days()
    d = getdate(day)
    return mutual_approvals(rows, collect_range(add_days(d, -(window - 1)), d), window), window


def chain_stock_warning():
    """D-075 part 2: every daily report names who holds chain-wide stock now (None when nobody does). Rows whose seal or user no longer holds are named too: they open nothing."""
    from paris_erp.capabilities import has_capability

    if not frappe.db.table_exists("PARIS Stock Chain Grant"):
        return None
    users = frappe.get_all("PARIS Stock Chain Grant", pluck="name", order_by="name", limit_page_length=200)
    active = [u for u in users if has_capability(u, "STK-CHAIN")]
    return ("CHAIN-WIDE STOCK is granted to: " + ", ".join(active) + ". It lets them read the stock documents of every branch and, by default (D-084, F18), approve transfer suggestions into DRAFT transfers; the sending branch's keeper still submits and the receiving branch confirms (D-075). It never lets them submit stock or see cost. Revoke it in PARIS Stock Chain Grant, or block TRS-APPROVE for a person (PARIS Permission Rule).") if active else None


def _warnings(setup):
    chain = chain_stock_warning()
    return [w for w in (setup, chain) if w]


def setup_mode_warning():
    """Review 8 R8-4: a warning for every day the setup load mode is on (None when it is off)."""
    from paris_erp.limits import setup_load_expired

    if not cint(frappe.db.get_single_value("PARIS Settings", "setup_load_mode")):
        return None
    ends = frappe.db.get_single_value("PARIS Settings", "setup_load_mode_expires")
    if setup_load_expired():
        return f"WARNING: the setup load mode is still switched on although it ended on {ends}; the daily job switches it off."
    return ("WARNING: the setup load mode is ON" + (f" (it switches itself off on {ends})" if ends else " (no end date yet)")
            + ": the initial data load (customer credit limits, a POS Profile's first limits) needs no typed reason while it is on. "
              "Switch it off when the setup is done.")


@frappe.whitelist(methods=["GET", "POST"])
def daily_exceptions(day: str | None = None):
    """The owner's report for one day (default: today so far)."""
    frappe.only_for(READERS) if is_reader() else _only_owner()
    d = getdate(day or nowdate())
    rows = collect(d)
    mutual, window = mutual_for(d, rows)
    warning = setup_mode_warning()
    return {"day": str(d), "count": len(rows), "rows": rows, "mutual_approvals": mutual, "mutual_window_days": window,
            "setup_load_mode": cint(frappe.db.get_single_value("PARIS Settings", "setup_load_mode")),
            "setup_load_mode_expires": str(frappe.db.get_single_value("PARIS Settings", "setup_load_mode_expires") or "") or None,
            "warnings": _warnings(warning),
            "anomalies": _anomalies(d)}


def _anomalies(d):
    """F15: the anomalies found that day, counts per rule, for the owner alone (a non-owner System Manager reads this report too, D-036).
    Not written into the stored digest, which other readers can open."""
    try:
        from paris_erp import anomaly

        return anomaly.owner_counts(d)
    except Exception:  # noqa: BLE001
        frappe.log_error(title="paris_erp anomalies in the daily report")
        return None


def _write_digest(d):
    rows = collect(d)
    mutual, window = mutual_for(d, rows)
    warning = setup_mode_warning()
    values = {"rows": json.dumps(rows, default=str, ensure_ascii=False, indent=1), "row_count": len(rows),
              "mutual_approvals": json.dumps(mutual, default=str, ensure_ascii=False, indent=1), "mutual_count": len(mutual),
              "mutual_window_days": window, "setup_load_mode": cint(frappe.db.get_single_value("PARIS Settings", "setup_load_mode")),
              "warnings": "\n".join(_warnings(warning)) or None, "generated_on": now_datetime(), "generated_by": frappe.session.user}
    name = frappe.db.get_value(DIGEST, {"day": d}, "name", for_update=True)
    doc = frappe.get_doc(DIGEST, name) if name else frappe.get_doc(dict(values, doctype=DIGEST, day=d))
    doc.update(values)
    doc.flags.ignore_permissions = True
    doc.flags.paris_exceptions_digest = True
    doc.save() if name else doc.insert()
    return doc.name


def build_digest(day):
    """Write (or rewrite) the one digest of that day from the log, and commit it; returns its name.

    Review 3 F6: builds of the same day at the same moment (the scheduler and the owner, or several owners) are
    serialised by a named database lock (GET_LOCK) held until the digest is committed, so the second build reads the
    first one and rewrites it: no duplicate, no deadlock. A deadlock or a duplicate that still happens (another path,
    lock timeout) is retried after a rollback, up to 5 times. This runs in its own request / job, so the commit and the
    rollback concern the digest only."""
    import random
    import time

    d = getdate(day)
    key = f"paris_digest:{frappe.local.site}:{d}"
    for attempt in range(5):
        got = frappe.db.sql("SELECT GET_LOCK(%s, %s)", (key, 60))
        try:
            # a build that waited for the lock must read what the build before it committed: end the read snapshot this request may
            # already hold (an earlier read, e.g. the request's own permission checks) so that the next read is a fresh one
            frappe.db.commit()  # nosemgrep: nothing is written yet in this request / job
            name = _write_digest(d)
            frappe.db.commit()  # nosemgrep: the digest is the whole work of this request / job
            return name
        except (frappe.QueryDeadlockError, frappe.DuplicateEntryError, frappe.QueryTimeoutError):
            frappe.db.rollback()
            if attempt == 4:
                raise
            time.sleep(0.2 + random.random() * 0.5)
        finally:
            if got and got[0][0] == 1:
                frappe.db.sql("SELECT RELEASE_LOCK(%s)", (key,))


def scheduled_digest():
    """Scheduler entry (hooks.scheduler_events): the digest of the day that has just ended."""
    name = build_digest(add_days(nowdate(), -1))
    frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
    # review 8 R8-4: after the digest (which warns while the mode is on), a setup load mode past its end date is switched off
    from paris_erp.limits import expire_setup_load_mode

    expire_setup_load_mode()
    return name


@frappe.whitelist(methods=["POST"])
def run_daily_digest(day: str | None = None):
    """The owner rebuilds one day's digest now (default: yesterday), the same code as the scheduled job."""
    frappe.only_for(READERS) if is_reader() else _only_owner()
    d = getdate(day or add_days(nowdate(), -1))
    if d > getdate(nowdate()):
        frappe.throw(_("[BAD_PAYLOAD] {0} is in the future").format(d))
    name = build_digest(d)
    doc = frappe.get_doc(DIGEST, name)
    return {"digest": name, "day": str(d), "row_count": doc.row_count, "logs": [r["log"] for r in json.loads(doc.rows or "[]")]}
