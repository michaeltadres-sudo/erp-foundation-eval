"""D-145 item 8 (owner, 26 Dec 2026; the study of 20 Dec, docs/OPS1_offline_copy_study.md, point 4): SALES NOT SENT FROM A DEVICE.

A sale made without internet waits on the till's device until it reaches the server. The longer it waits there, the more a broken or lost
device costs. Two alerts, to the owner and to the managers of the till's branch, by desk notification only (no WhatsApp: no sender is
linked to his numbers):
- report(pos_profile, pending, oldest_at): the till, online but still holding sales that do not go (a refusal, a fault), says how many and
  since when. Two hours or more since the oldest: one alert per till and oldest sale (never repeated every few minutes).
- late_arrivals(entries, results): called by the offline sync, a sale that reached the server two hours or more after it was made alerts
  them once per batch ("arrived late"). It never fails the sync.
A device that never comes back online cannot be seen here: the till's own red line is the alert then (NOT TESTED by the server)."""
import frappe
from frappe import _
from frappe.utils import add_to_date, cint, cstr, get_datetime, now_datetime

from paris_erp import branch as B

HOURS = 2                   # the study's two hours (the owner said "after two hours"); fixed in code, not a setting
MAX_PENDING = 100000
DEDUPE_SECONDS = 24 * 3600


def _refuse(code, msg, exc=frappe.ValidationError):
    frappe.throw(f"[{code}] {msg}", exc, title=_("PARIS"))


def _when(value):
    """A device time as the site's, or None: not a date, in the future (5 minutes' grace for a device clock) or older than 60 days."""
    if not value:
        return None
    try:
        d = get_datetime(cstr(value)[:19])
    except Exception:  # noqa: BLE001
        return None
    now = get_datetime(now_datetime())
    if not d or d > add_to_date(now, minutes=5) or d < add_to_date(now, days=-60):
        return None
    return d


def _hours_since(d):
    return (get_datetime(now_datetime()) - d).total_seconds() / 3600.0


def _recipients(pos_profile):
    from paris_erp.owner import owner_account

    out = []
    o = owner_account()
    if o and frappe.db.exists("User", o):
        out.append(o)
    branch = B.branch_of_profile(pos_profile)
    if branch:
        managers = frappe.get_all("Has Role", filters={"role": B.MANAGER_ROLE, "parenttype": "User"}, pluck="parent", distinct=True)
        for u in managers:
            if u not in out and cint(frappe.db.get_value("User", u, "enabled")) and B.manages_branch(branch, u):
                out.append(u)
    return out, branch


def _alert(pos_profile, kind, count, oldest, user):
    from paris_erp import audit_log

    who, branch = _recipients(pos_profile)
    hours = int(_hours_since(oldest))
    if kind == "late":
        text = _("Sales arrived late: {0} sale(s) from till {1} ({2}) reached the server {3} hour(s) after they were made.").format(
            count, pos_profile, branch or "", hours)
    else:
        text = _("Sales not sent: till {0} ({1}) still holds {2} sale(s) not sent, the oldest {3} hour(s) ago.").format(
            pos_profile, branch or "", count, hours)
    for u in who:
        try:
            n = frappe.get_doc({"doctype": "Notification Log", "for_user": u, "type": "Alert", "document_type": "POS Profile",
                                "document_name": pos_profile, "subject": frappe.utils.escape_html(text)[:140],
                                "email_content": frappe.utils.escape_html(text)})
            n.flags.ignore_permissions = True
            n.insert()
        except Exception as exc:  # noqa: BLE001  (an alert that fails never undoes the till's work)
            frappe.log_error(title="paris_erp unsent alert", message=cstr(exc)[:300])
    audit_log.log("unsent_sales_alert", "POS Profile", pos_profile, branch=branch,
                  details={"kind": kind, "count": count, "oldest": str(oldest)[:19], "hours": hours, "reported_by": user, "told": who})
    return who


def _dedupe(key):
    """True the first time a key is seen within a day (one alert per till and oldest sale)."""
    c = frappe.cache()
    k = f"paris_unsent_alert:{key}"
    if c.get_value(k):
        return False
    c.set_value(k, 1, expires_in_sec=DEDUPE_SECONDS)
    return True


@frappe.whitelist(methods=["POST"])
def report(pos_profile: str, pending, oldest_at: str | None = None):
    user = frappe.session.user
    if not isinstance(pos_profile, str) or pos_profile not in (B.allowed_profiles(user) or []):
        _refuse("NOT_YOUR_PROFILE", _("This till is not one of yours."), frappe.PermissionError)
    try:
        n = int(pending)
    except (TypeError, ValueError):
        n = -1
    if isinstance(pending, bool) or n < 0 or n > MAX_PENDING:
        _refuse("BAD_PAYLOAD", _("pending is the number of sales not sent (0 or more)."))
    if n == 0:
        return {"alerted": False, "hours": HOURS}
    oldest = _when(oldest_at)
    if oldest is None:
        _refuse("BAD_PAYLOAD", _("oldest_at is the time of the oldest sale not sent, as the till saved it."))
    if _hours_since(oldest) < HOURS:
        return {"alerted": False, "hours": HOURS}
    if not _dedupe(f"{pos_profile}|{user}|{str(oldest)[:19]}"):
        return {"alerted": False, "hours": HOURS}
    _alert(pos_profile, "stuck", n, oldest, user)
    return {"alerted": True, "hours": HOURS}


def late_arrivals(entries, results):
    """After an offline sync: the sales posted now that were made two hours or more before, one alert per till. Returns how many were late.
    Never raises (the sync's answer is what matters)."""
    try:
        done = {cstr(r.get("client_uuid")) for r in (results if isinstance(results, list) else []) if isinstance(r, dict)
                and r.get("status") == "created"}
        late = {}
        for e in entries if isinstance(entries, list) else []:
            if not isinstance(e, dict) or cstr(e.get("client_uuid")) not in done or not isinstance(e.get("pos_profile"), str):
                continue
            d = _when(e.get("offline_created_at"))
            if d is not None and _hours_since(d) >= HOURS:
                n, oldest = late.get(e["pos_profile"], (0, d))
                late[e["pos_profile"]] = (n + 1, min(oldest, d))
        for profile, (n, oldest) in late.items():
            _alert(profile, "late", n, oldest, frappe.session.user)
        return sum(n for n, _o in late.values())
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp unsent late arrivals", message=cstr(exc)[:300])
        return 0
