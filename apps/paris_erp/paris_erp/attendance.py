"""F32 STAFF ATTENDANCE FROM THE PHONE (D-086, D-097, D-036). Rules in attendance_logic.py; this is the Frappe side (docs/features/F32.md).

- HRMS is not installed on the pinned ERPNext 16.60.0 image (no Attendance / Employee Checkin doctype; CI evidence in docs/AGENT_STATUS.md), so
  attendance is a PARIS doctype (PARIS Attendance) on ERPNext's own Employee (Employee.paris_branch = the branch's warehouse, Employee.user_id =
  the login that checks in). hrms_attendance() reports HRMS when a site has it (see the merge notes in docs/features/F32.md).
- Check-in / check-out (check_in / check_out): the employee HIMSELF (the Employee whose login is the session user; another employee's id is refused),
  at server time only (any client-sent time is refused), once per day, after the owner's check of his branch passes: the branch's Wi-Fi / internet
  address (the last X-Forwarded-For hop, the one our proxy adds), one GPS reading within a radius, or both. One reading at that moment; nothing in
  between. The record keeps pass, the method and the distance in metres; never the coordinates or the address. A refused try is logged with its
  code and distance only.
- The owner alone sets each branch's check (set_branch_location: owner account, his own session, step-up when enforced, a reason; logged before /
  after; never a per-person permission). The branch manager sets his branch's shift (set_branch_shift, ATT-SHIFT-SET) and places employees of his
  branch (set_employee_branch, ATT-STAFF-SETUP); the employee's branch and login change on any other route only with the same permission.
- Late / early leave / overtime / worked minutes per day against the branch's shift (snapshot on the record). A manager corrects a day of his
  branch (correct_day, ATT-CORRECT): a reason (D-027 B quality), never his own record, never a future time, never in an approved month; logged
  before / after; the owner's WhatsApp is QUEUED (PARIS WhatsApp Message, Pending; nothing is sent).
- An accountant approves (closes) a past month of a branch for payroll (close_month, ATT-CLOSE-MONTH); after it no correction of that month.
- month_sheet(month): one row per employee (scheduled / present / absent / late / overtime / worked, rate). Scope: the owner all; ATT-REPORT
  (back office and branch managers by default) his branches; anybody else his own row. D-036: Administrator / a System Manager who is no
  accountant see none of it once an owner is designated.
- Merge points (not whitelisted): branch_month_rates(branches, start, end) -> {branch: % 0-100 or None} (F33's contract), month_rows(month,
  branches=None, employees=None) and employee_month(employee, month) (payroll sheet, F5 commissions via Sales Person.employee, F16 advances).
- Records, branch settings and month approvals are written by this module only, keep no Version rows, are never shared, deleted or renamed."""
from contextlib import contextmanager
from datetime import timedelta
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.utils import cint, cstr, get_datetime, getdate

from paris_erp import attendance_logic as L
from paris_erp import branch as B
from paris_erp import clock
from paris_erp import permission_rules as PR

DT = "PARIS Attendance"
BR = "PARIS Attendance Branch"
CL = "PARIS Attendance Close"
DTS = (DT, BR, CL)
EMP = "Employee"
BACK_OFFICE = ("System Manager", "Accounts Manager", "Accounts User")
OWNER_ONLY = "ATT-LOCATION-SET"          # fixed: the owner alone (not a per-person permission)
# D-097: the actions of this feature and their DEFAULT roles; the owner changes them per person (PARIS Permission Rule)
ACTIONS = {
    "ATT-SELF": ("All",),                                   # check in / out himself, his own month
    "ATT-STAFF-SETUP": (B.MANAGER_ROLE,),                   # place an employee on his own branch, link the login
    "ATT-SHIFT-SET": (B.MANAGER_ROLE,),                     # the shift of his own branch
    "ATT-CORRECT": (B.MANAGER_ROLE,),                       # correct a day of an employee of his own branch (never his own)
    "ATT-REPORT": BACK_OFFICE + (B.MANAGER_ROLE,),          # the monthly sheet (his branches for a manager)
    "ATT-CLOSE-MONTH": ("Accounts Manager", "Accounts User"),   # approve a past month of a branch for payroll
}
WHAT = {"ATT-SELF": "Checking in or out", "ATT-STAFF-SETUP": "Placing an employee on a branch", "ATT-SHIFT-SET": "Setting a branch's shift",
        "ATT-CORRECT": "Correcting an employee's attendance", "ATT-REPORT": "The monthly attendance sheet",
        "ATT-CLOSE-MONTH": "Approving a month's attendance", OWNER_ONLY: "Setting how a branch's check-in is verified"}
CLIENT_TIME_KEYS = {"time", "timestamp", "datetime", "date", "at", "now", "check_in", "check_out", "att_date", "posting_time", "posting_date",
                    "server_time", "client_time", "time_in", "time_out", "in_time", "out_time"}
READ_TYPES = (None, "read", "select", "print", "email", "export", "report")
MESSAGES = {
    "OUTSIDE": "You are not at your branch (the location is {d} m away). Check in from inside the branch.",
    "OUTSIDE_NETWORK": "You are not on your branch's internet (Wi-Fi). Connect to the branch Wi-Fi and try again.",
    "NO_LOCATION": "The phone sent no location: allow location for this page and try again.",
    "BAD_LOCATION": "The location sent is not valid.",
    "LOW_ACCURACY": "The location is not accurate enough: go near a window or outside the door and try again.",
}
LABELS = {"scheduled_days": "أيام العمل المقررة", "present_days": "أيام الحضور", "absent_days": "أيام الغياب", "late_days": "أيام التأخير",
          "late_minutes": "دقائق التأخير", "early_leave_minutes": "دقائق الانصراف المبكر", "overtime_minutes": "دقائق الإضافي",
          "worked_minutes": "دقائق العمل", "off_day_worked": "أيام عمل في الإجازة", "open_days": "أيام بدون انصراف", "corrected_days": "أيام مصححة",
          "rate": "نسبة الحضور ٪", "closed": "معتمد"}


# ---------------------------------------------------------------- writing flag and locks
@contextmanager
def _writing():
    prev = getattr(frappe.local, "paris_attendance_writing", 0) or 0
    frappe.local.paris_attendance_writing = prev + 1
    try:
        yield
    finally:
        frappe.local.paris_attendance_writing = prev


def _is_writing():
    return bool(getattr(frappe.local, "paris_attendance_writing", 0))


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _locked(what):
    frappe.local.message_log = []
    frappe.throw(_("[ATT_LOCKED] {0}: attendance records, branch settings and month approvals are written by the PARIS attendance actions only.")
                 .format(what), frappe.PermissionError, title=_("PARIS attendance"))


def _bad(msg, code="BAD_PAYLOAD"):
    frappe.throw(_("[{0}] {1}").format(code, msg), frappe.ValidationError, title=_("PARIS attendance"))


def _refuse(msg, code="NOT_YOUR_BRANCH"):
    frappe.local.message_log = []
    frappe.throw(_("[{0}] {1}").format(code, msg), frappe.PermissionError, title=_("PARIS attendance"))


def validate_doc(doc, method=None):
    if _skip() or _is_writing():
        return
    _locked(_("{0} {1}").format(doc.doctype, doc.name or _("(new)")))


def on_trash_doc(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    _locked(_("Deleting {0} {1}").format(doc.doctype, doc.name))


def before_rename_doc(doc, method=None, *args, **kwargs):
    _locked(_("Renaming {0} {1}").format(doc.doctype, doc.name))


# ---------------------------------------------------------------- who
def hrms_attendance():
    """The HRMS Attendance doctype when HRMS is installed on this site (then its records can be fed from here, docs/features/F32.md), else None."""
    try:
        if "hrms" in frappe.get_installed_apps() and frappe.db.exists("DocType", "Attendance"):
            return "Attendance"
    except Exception:  # noqa: BLE001
        return None
    return None


def _owner_view(user):
    from paris_erp.owner import is_owner

    return bool(user) and user != "Guest" and bool(is_owner(user))


def _allowed(action, user=None, branch=None):
    return PR.decide(user or frappe.session.user, action, ACTIONS[action], branch) == "Grant"


def has_permission(action, branch=None, ref=None):
    """The gate of every action here: D-097 (Grant / Ask / Block per person; the owner always Grant), except the branch check, which is the
    owner's alone (his own session, step-up when enforced: never a per-person permission)."""
    if action == OWNER_ONLY:
        return _owner_guard(_(WHAT[action]), branch)
    return PR.require(action, ACTIONS[action], _(WHAT[action]), branch=branch, reference=ref)


def _owner_guard(what, branch=None):
    from paris_erp import access_control as AC
    from paris_erp import audit_log

    user = frappe.session.user
    if not _owner_view(user):
        audit_log.defer("control_change_refused", BR, branch, reason=what, details={"control": BR, "attempt": what, "user": user})
        _refuse(_("{0}: only the designated owner account may do this (D-033).").format(what), "OWNER_ONLY")
    if AC.mode() == "enforce" and not _skip():
        if not AC._owner_himself():
            _refuse(_("{0} with an API key or another kind of session").format(what), "OWNER_ONLY")
        if AC._stepup_needed():
            AC._refuse_direct("AC-STEPUP", f"{BR}: {what}", why="step-up required")
    return True


def _d036_blind(user):
    from paris_erp import blind

    return bool(blind.owner_only_figures(user))


def _in_scope(user, branch):
    """Branch isolation (never configurable): a branch-restricted user only his own branches."""
    if _owner_view(user) or not B.is_restricted(user):
        return True
    return bool(branch) and branch in set(B.user_branches(user))


def _own_employees(user):
    if not user or user == "Guest":
        return []
    return frappe.get_all(EMP, filters={"user_id": user, "status": "Active"},
                          fields=["name", "employee_name", "paris_branch", "user_id", "company", "date_of_joining"])


def _employee(name):
    if not name or not isinstance(name, str):
        _bad(_("Unknown employee."))
    e = frappe.db.get_value(EMP, name, ["name", "employee_name", "paris_branch", "user_id", "status", "company"], as_dict=True)
    if not e:
        _bad(_("Unknown employee."))
    return e


def _check_branch(branch):
    if not branch or not isinstance(branch, str) or not frappe.db.get_value("Warehouse", {"name": branch, "is_group": 0}, "name"):
        _bad(_("Unknown branch."))


def _reason(reason, what, ref=None):
    from paris_erp import reason as R

    R.check(cstr(reason), 10, what=what, reference_doctype=ref[0] if ref else None, reference_name=ref[1] if ref else None)
    return cstr(reason).strip()


def _rule(branch):
    if not branch:
        return None
    r = frappe.db.get_value(BR, branch, ["method", "ip_ranges", "latitude", "longitude", "radius_m", "max_accuracy_m", "shift_start", "shift_end",
                                         "grace_minutes", "weekly_off"], as_dict=True)
    return r or None


def _shift(rule):
    if not rule or not rule.get("shift_start") or not rule.get("shift_end"):
        return None
    return {"shift_start": L.parse_time(rule.shift_start).strftime("%H:%M:%S"), "shift_end": L.parse_time(rule.shift_end).strftime("%H:%M:%S"),
            "grace_minutes": cint(rule.grace_minutes)}


def _record_shift(doc):
    if not doc.get("shift_start") or not doc.get("shift_end"):
        return None
    return {"shift_start": L.parse_time(doc.shift_start).strftime("%H:%M:%S"), "shift_end": L.parse_time(doc.shift_end).strftime("%H:%M:%S"),
            "grace_minutes": cint(doc.grace_minutes)}


def _request_ip():
    req = getattr(frappe.local, "request", None)
    if req is None:
        return None
    return L.client_ip(frappe.get_request_header("X-Forwarded-For"), getattr(req, "remote_addr", None))


def _closed(branch, day):
    return bool(branch) and bool(frappe.db.exists(CL, f"{branch}::{str(day)[:7]}"))


def _queue_owner(text):
    from paris_erp.owner import owner_account

    owner = owner_account() or "Administrator"
    try:
        frappe.db.savepoint("paris_attendance_msg")
        phone = frappe.db.get_value("User", owner, "mobile_no") or "(no phone on file)"
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": owner, "message": text[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_attendance_msg")
        frappe.log_error(title="paris_erp attendance owner message", message=cstr(exc)[:300])


# ---------------------------------------------------------------- check-in / check-out (the employee himself, server time)
@frappe.whitelist(methods=["POST"])
def check_in(latitude=None, longitude=None, accuracy=None, employee=None, **kwargs):
    emp = _self_employee("in", employee, kwargs)
    has_permission("ATT-SELF", branch=emp.paris_branch)
    return _punch("in", emp, latitude, longitude, accuracy)


@frappe.whitelist(methods=["POST"])
def check_out(latitude=None, longitude=None, accuracy=None, employee=None, **kwargs):
    emp = _self_employee("out", employee, kwargs)
    has_permission("ATT-SELF", branch=emp.paris_branch)
    return _punch("out", emp, latitude, longitude, accuracy)


def _self_employee(kind, employee, kwargs):
    """The employee whose login is the session user (never another one), with no time sent by the phone."""
    from paris_erp import audit_log

    user = frappe.session.user
    if not user or user == "Guest":
        _refuse(_("Sign in first."), "NOT_ALLOWED")
    sent = sorted(k for k in (kwargs or {}) if cstr(k).lower() in CLIENT_TIME_KEYS)
    if sent:
        audit_log.defer("attendance_refused", DT, None, reason="CLIENT_TIME", details={"direction": kind, "fields": sent[:5]})
        _refuse(_("The time of a check-in is the server's; a time sent by the phone is not accepted."), "CLIENT_TIME")
    emps = _own_employees(user)
    if not emps:
        _refuse(_("Your login is not linked to an active employee: ask your branch manager."), "NO_EMPLOYEE")
    if len(emps) > 1:
        _refuse(_("Your login is linked to more than one employee: ask the owner to fix it."), "DUPLICATE")
    emp = emps[0]
    if employee not in (None, "") and cstr(employee) != emp.name:
        audit_log.defer("attendance_refused", DT, None, reason="NOT_YOURSELF", branch=emp.paris_branch,
                        details={"direction": kind, "employee": emp.name, "for": cstr(employee)[:140]})
        _refuse(_("You check in for yourself only."), "NOT_YOURSELF")
    if not emp.paris_branch:
        _refuse(_("You are not placed on a branch yet: ask your branch manager."), "NO_EMPLOYEE")
    return emp


def _punch(kind, emp, latitude, longitude, accuracy):
    from paris_erp import audit_log

    user = frappe.session.user
    now = clock.now()
    # one employee at a time: two taps at the same moment see each other
    frappe.db.sql("select `name` from `tabEmployee` where `name` = %(e)s for update", {"e": emp.name})
    doc = None
    branch = emp.paris_branch
    if kind == "out":
        open_rows = frappe.get_all(DT, filters={"employee": emp.name, "check_out": ["is", "not set"],
                                                "check_in": [">=", now - timedelta(hours=L.OPEN_HOURS)]},
                                   pluck="name", order_by="check_in desc", limit=1)
        if open_rows:
            doc = frappe.get_doc(DT, open_rows[0])
            branch = doc.branch
    rule = _rule(branch)
    res = L.verify(rule, _request_ip(), latitude, longitude, accuracy)
    if not res["ok"]:
        code = res["code"]
        audit_log.defer("attendance_refused", DT, doc.name if doc else None, reason=code, branch=branch,
                        details={"direction": kind, "employee": emp.name, "method": res["method"], "distance_m": res["distance_m"]})
        if code == "NOT_SET_UP":
            _bad(_("The owner has not set how check-in is verified for your branch yet."), "NOT_SET_UP")
        _refuse(_(MESSAGES.get(code, "Check-in refused.")).format(d=res["distance_m"]), code)
    if kind == "in":
        day = now.date()
        if frappe.db.exists(DT, {"employee": emp.name, "att_date": day}):
            _bad(_("You already checked in today."), "ALREADY")
        shift = _shift(rule)
        fig = L.day_figures(day, shift, now, None)
        doc = frappe.get_doc({"doctype": DT, "employee": emp.name, "employee_name": emp.employee_name, "user": user, "branch": branch,
                              "att_date": day, "check_in": now, "in_method": res["method"], "in_distance_m": res["distance_m"],
                              "shift_start": shift and shift["shift_start"], "shift_end": shift and shift["shift_end"],
                              "grace_minutes": shift and shift["grace_minutes"], **fig})
        try:
            with _writing():
                doc.insert(ignore_permissions=True)
        except frappe.DuplicateEntryError:
            frappe.db.rollback()
            _bad(_("You already checked in today."), "ALREADY")
    else:
        if doc is None:
            _bad(_("No open check-in to close (check in first)."), "NO_OPEN")
        doc.check_out, doc.out_method, doc.out_distance_m = now, res["method"], res["distance_m"]
        doc.update(L.day_figures(getdate(doc.att_date), _record_shift(doc), get_datetime(doc.check_in), now))
        with _writing():
            doc.save(ignore_permissions=True)
    audit_log.log(f"attendance_check_{kind}", DT, doc.name, branch=branch, details={"method": res["method"], "distance_m": res["distance_m"]})
    return {"name": doc.name, "employee": emp.name, "branch": branch, "check_in": str(doc.check_in), "check_out": str(doc.check_out or "") or None,
            "distance_m": res["distance_m"], "method": res["method"], "late_minutes": cint(doc.late_minutes),
            "overtime_minutes": cint(doc.overtime_minutes), "worked_minutes": cint(doc.worked_minutes)}


@frappe.whitelist()
def my_status():
    """For the phone page: who I am, my branch's check method (so the page asks the phone for a location only when needed), today, my month."""
    user = frappe.session.user
    emps = _own_employees(user)
    out = {"employee": None, "is_owner": _owner_view(user), "can_report": (not _d036_blind(user)) and (_owner_view(user) or _allowed("ATT-REPORT", user)),
           "labels": LABELS}
    if len(emps) != 1 or not emps[0].paris_branch:
        return out
    emp = emps[0]
    has_permission("ATT-SELF", branch=emp.paris_branch)
    rule = _rule(emp.paris_branch) or {}
    today = clock.today()
    rec = frappe.db.get_value(DT, {"employee": emp.name, "att_date": today}, ["check_in", "check_out", "late_minutes"], as_dict=True) or {}
    open_rows = frappe.get_all(DT, filters={"employee": emp.name, "check_out": ["is", "not set"],
                                            "check_in": [">=", clock.now() - timedelta(hours=L.OPEN_HOURS)]}, pluck="name", limit=1)
    month = str(today)[:7]
    rows = month_rows(month, employees=[emp.name])
    out.update(employee=emp.name, employee_name=emp.employee_name, branch=emp.paris_branch, method=rule.get("method") or None,
               needs_location=bool(rule.get("method") and "GPS" in rule.get("method")), shift=_shift(rule),
               today={"check_in": str(rec.get("check_in") or "") or None, "check_out": str(rec.get("check_out") or "") or None,
                      "late_minutes": cint(rec.get("late_minutes"))},
               open=bool(open_rows), month=month, month_row=rows[0] if rows else None,
               can_correct=_allowed("ATT-CORRECT", user, emp.paris_branch), can_shift=_allowed("ATT-SHIFT-SET", user, emp.paris_branch))
    return out


# ---------------------------------------------------------------- settings: the owner's check, the manager's shift, the employees
@frappe.whitelist(methods=["POST"])
def set_branch_location(branch, method, ip_ranges=None, latitude=None, longitude=None, radius_m=None, max_accuracy_m=None, reason=None):
    from paris_erp import audit_log

    has_permission(OWNER_ONLY, branch=branch)
    _check_branch(branch)
    reason = _reason(reason, _("Setting the branch check"), (BR, branch))
    try:
        r = L.check_rule({"method": method, "ip_ranges": ip_ranges, "latitude": latitude, "longitude": longitude, "radius_m": radius_m,
                          "max_accuracy_m": max_accuracy_m})
    except L.Refused as e:
        _bad(e.msg, e.code)
    fields = ("method", "ip_ranges", "latitude", "longitude", "radius_m", "max_accuracy_m")
    doc = frappe.get_doc(BR, branch) if frappe.db.exists(BR, branch) else frappe.get_doc({"doctype": BR, "branch": branch})
    before = {f: cstr(doc.get(f)) for f in fields} if not doc.is_new() else None
    doc.update({"method": r["method"], "ip_ranges": "\n".join(r["ip_ranges"]) or None, "latitude": r["latitude"], "longitude": r["longitude"],
                "radius_m": r["radius_m"], "max_accuracy_m": r["max_accuracy_m"], "location_reason": reason,
                "location_set_by": frappe.session.user, "location_set_on": clock.now()})
    with _writing():
        doc.save(ignore_permissions=True) if not doc.is_new() else doc.insert(ignore_permissions=True)
    audit_log.log("attendance_branch_check", BR, branch, reason=reason, branch=branch,
                  details={"before": before, "after": {f: cstr(doc.get(f)) for f in fields}})
    return {"branch": branch, "method": doc.method}


@frappe.whitelist(methods=["POST"])
def set_branch_shift(branch, shift_start, shift_end, grace_minutes=None, weekly_off=None, reason=None):
    from paris_erp import audit_log

    _check_branch(branch)
    has_permission("ATT-SHIFT-SET", branch=branch)
    if not _in_scope(frappe.session.user, branch):
        _refuse(_("The shift of another branch."))
    reason = _reason(reason, _("Setting the branch shift"), (BR, branch))
    try:
        s = L.check_shift(shift_start, shift_end, grace_minutes, weekly_off)
    except L.Refused as e:
        _bad(e.msg, e.code)
    fields = ("shift_start", "shift_end", "grace_minutes", "weekly_off")
    doc = frappe.get_doc(BR, branch) if frappe.db.exists(BR, branch) else frappe.get_doc({"doctype": BR, "branch": branch})
    before = {f: cstr(doc.get(f)) for f in fields} if not doc.is_new() else None
    doc.update(dict(s, shift_reason=reason, shift_set_by=frappe.session.user, shift_set_on=clock.now()))
    with _writing():
        doc.save(ignore_permissions=True) if not doc.is_new() else doc.insert(ignore_permissions=True)
    audit_log.log("attendance_branch_shift", BR, branch, reason=reason, branch=branch, details={"before": before, "after": s})
    return s


def _check_login(user, login, employee):
    from paris_erp.owner import is_designated, same_user

    if not frappe.db.get_value("User", {"name": login, "enabled": 1}, "name"):
        _bad(_("Unknown or disabled login."))
    if same_user(user, login) and not _owner_view(user):
        _refuse(_("Nobody links his own login to an employee (the owner or another manager does it)."), "SELF")
    if is_designated(login):
        _bad(_("The owner account is not an employee who checks in."))
    other = frappe.db.get_value(EMP, {"user_id": login, "name": ["!=", employee]}, "name")
    if other:
        _bad(_("Login {0} is already linked to employee {1}.").format(login, other), "DUPLICATE")


@frappe.whitelist(methods=["POST"])
def set_employee_branch(employee, branch, user_id=None, reason=None):
    """Place an employee on a branch (and link the login he checks in with). The fields are written directly: ERPNext's Employee save would also
    give the login the Employee role, which the PARIS cashier role list refuses (roles.py)."""
    from paris_erp import audit_log

    user = frappe.session.user
    emp = _employee(employee)
    _check_branch(branch)
    has_permission("ATT-STAFF-SETUP", branch=branch)
    for b in {x for x in (branch, emp.paris_branch) if x}:
        if not _in_scope(user, b):
            _refuse(_("An employee or a branch of another branch's staff."))
    reason = _reason(reason, _("Placing an employee on a branch"), (EMP, emp.name))
    new = {"paris_branch": branch}
    if user_id not in (None, "") and cstr(user_id) != cstr(emp.user_id):
        _check_login(user, cstr(user_id), emp.name)
        new["user_id"] = cstr(user_id)
    before = {"paris_branch": emp.paris_branch, "user_id": emp.user_id}
    frappe.db.set_value(EMP, emp.name, new, update_modified=True)
    audit_log.log("attendance_employee_placed", EMP, emp.name, reason=reason, branch=branch, target_user=new.get("user_id") or emp.user_id,
                  details={"before": before, "after": dict(before, **new)})
    return {"employee": emp.name, "branch": branch, "user_id": new.get("user_id") or emp.user_id}


def validate_employee(doc, method=None):
    """Employee validate (appended): the attendance branch and the login of an attendance employee change on any route only with ATT-STAFF-SETUP,
    within the branch, never one's own login (the PARIS action writes them directly and is not seen here)."""
    from paris_erp import audit_log

    if _skip() or _is_writing():
        return
    before = None if doc.is_new() else doc.get_doc_before_save()
    old_b, old_u = (before.get("paris_branch"), before.get("user_id")) if before else (None, None)
    new_b, new_u = doc.get("paris_branch"), doc.get("user_id")
    branch_changed = cstr(old_b) != cstr(new_b)
    login_changed = cstr(old_u) != cstr(new_u) and bool(old_b or new_b)
    if not (branch_changed or login_changed):
        return
    user = frappe.session.user
    for b in sorted({x for x in (old_b, new_b) if x}):
        has_permission("ATT-STAFF-SETUP", branch=b)
        if not _in_scope(user, b):
            _refuse(_("An employee of another branch."))
    if login_changed and new_u:
        _check_login(user, cstr(new_u), doc.name or "")
    audit_log.log("attendance_employee_saved", EMP, doc.name, branch=new_b or old_b, reason="changed on the Employee form",
                  details={"before": {"paris_branch": old_b, "user_id": old_u}, "after": {"paris_branch": new_b, "user_id": new_u}})


# ---------------------------------------------------------------- corrections and the month's approval
@frappe.whitelist(methods=["POST"])
def correct_day(employee, att_date, check_in=None, check_out=None, reason=None):
    from paris_erp import audit_log
    from paris_erp.owner import same_user

    user = frappe.session.user
    emp = _employee(employee)
    try:
        day = getdate(att_date)
        ci = get_datetime(check_in) if check_in not in (None, "") else None
        co = get_datetime(check_out) if check_out not in (None, "") else None
    except Exception:  # noqa: BLE001
        _bad(_("A date or time is not valid."))
    if day is None:
        _bad(_("Give the day to correct."))
    existing = frappe.db.get_value(DT, {"employee": emp.name, "att_date": day}, "name")
    doc = frappe.get_doc(DT, existing) if existing else None
    branch = doc.branch if doc else emp.paris_branch
    if not branch:
        _bad(_("The employee is not placed on a branch."))
    has_permission("ATT-CORRECT", branch=branch, ref=(DT, existing) if existing else None)
    if not _in_scope(user, branch):
        _refuse(_("An employee of another branch."))
    if emp.user_id and same_user(emp.user_id, user) and not _owner_view(user):
        _refuse(_("Nobody corrects his own attendance (another manager or the owner does it)."), "SELF")
    reason = _reason(reason, _("Correcting attendance"), (DT, existing) if existing else None)
    if _closed(branch, day):
        _refuse(_("The attendance of {0} is approved for payroll: it is not changed any more.").format(str(day)[:7]), "MONTH_CLOSED")
    try:
        L.correction_window(day, ci, co, clock.now())
    except L.Refused as e:
        _bad(e.msg, e.code)
    keys = ("check_in", "check_out", "late_minutes", "early_leave_minutes", "overtime_minutes", "worked_minutes")
    before = {k: cstr(doc.get(k)) for k in keys} if doc else None
    if doc is None:
        shift = _shift(_rule(branch))
        doc = frappe.get_doc({"doctype": DT, "employee": emp.name, "employee_name": emp.employee_name, "user": emp.user_id, "branch": branch,
                              "att_date": day, "in_method": "Correction", "shift_start": shift and shift["shift_start"],
                              "shift_end": shift and shift["shift_end"], "grace_minutes": shift and shift["grace_minutes"]})
    doc.check_in, doc.check_out = ci, co
    if co and not doc.get("out_method"):
        doc.out_method = "Correction"
    doc.update(L.day_figures(day, _record_shift(doc), ci, co))
    doc.update({"corrected": 1, "corrected_by": user, "corrected_on": clock.now(), "correction_reason": reason})
    with _writing():
        doc.save(ignore_permissions=True) if not doc.is_new() else doc.insert(ignore_permissions=True)
    after = {k: cstr(doc.get(k)) for k in keys}
    audit_log.log("attendance_corrected", DT, doc.name, reason=reason, branch=branch, target_user=emp.user_id,
                  details={"employee": emp.name, "day": str(day), "before": before, "after": after})
    _queue_owner(f"PARIS - تصحيح حضور: {emp.name} ({emp.employee_name}) يوم {day} - الفرع {branch} - "
                 f"حضور {after['check_in'][11:16] or '-'} انصراف {after['check_out'][11:16] or '-'} - بواسطة {user} - السبب: {reason}")
    return {"name": doc.name, **after}


@frappe.whitelist(methods=["POST"])
def close_month(branch, month, reason=None):
    from paris_erp import audit_log

    _check_branch(branch)
    has_permission("ATT-CLOSE-MONTH", branch=branch)
    if not _in_scope(frappe.session.user, branch):
        _refuse(_("Another branch."))
    try:
        first, _last = L.month_range(month)
    except L.Refused as e:
        _bad(e.msg, e.code)
    if first >= clock.today().replace(day=1):
        _bad(_("Only a past month is approved."))
    name = f"{branch}::{month}"
    if frappe.db.exists(CL, name):
        _bad(_("This month is already approved."), "ALREADY")
    doc = frappe.get_doc({"doctype": CL, "branch": branch, "month": month, "reason": cstr(reason)[:500] or None, "closed_by": frappe.session.user,
                          "closed_on": clock.now()})
    try:
        with _writing():
            doc.insert(ignore_permissions=True)
    except frappe.DuplicateEntryError:
        _bad(_("This month is already approved."), "ALREADY")
    audit_log.log("attendance_month_closed", CL, doc.name, reason=cstr(reason) or None, branch=branch, details={"month": month})
    return {"name": doc.name, "branch": branch, "month": month}


# ---------------------------------------------------------------- the month: sheet and merge points
def _holidays(list_name, first, last, cache):
    if not list_name:
        return set()
    key = (list_name, first, last)
    if key not in cache:
        cache[key] = {getdate(d) for (d,) in frappe.db.sql(
            "select `holiday_date` from `tabHoliday` where `parent` = %(p)s and `holiday_date` between %(a)s and %(b)s",
            {"p": list_name, "a": first, "b": last})}
    return cache[key]


def _rows(first, last, branches=None, employees=None):
    """One sheet row per employee for the days first..last (up to today)."""
    if branches is not None and not branches:
        return []
    filters = {}
    if employees is not None:
        if not employees:
            return []
        filters["name"] = ["in", list(employees)]
    if branches is not None:
        filters["paris_branch"] = ["in", list(branches)]
    elif employees is None:
        filters["paris_branch"] = ["is", "set"]
    emps = frappe.get_all(EMP, filters=filters, fields=["name", "employee_name", "user_id", "paris_branch", "date_of_joining", "relieving_date",
                                                         "status", "holiday_list", "company"], order_by="paris_branch asc, employee_name asc")
    emps = [e for e in emps if e.status == "Active" or (e.relieving_date and getdate(e.relieving_date) >= first)]
    if not emps:
        return []
    recs = {}
    for r in frappe.get_all(DT, filters={"employee": ["in", [e.name for e in emps]], "att_date": ["between", [first, last]]},
                            fields=["employee", "att_date", "late_minutes", "early_leave_minutes", "overtime_minutes", "worked_minutes", "complete",
                                    "corrected"]):
        r["att_date"] = getdate(r["att_date"])
        recs.setdefault(r.employee, []).append(r)
    rules, cache, out = {}, {}, []
    today = clock.today()
    for e in emps:
        if e.paris_branch not in rules:
            rules[e.paris_branch] = _rule(e.paris_branch) or {}
        hl = e.holiday_list or (frappe.get_cached_value("Company", e.company, "default_holiday_list") if e.company else None)
        sched = L.scheduled_days(first, last, rules[e.paris_branch].get("weekly_off") or "", _holidays(hl, first, last, cache),
                                 joined=getdate(e.date_of_joining) if e.date_of_joining else None,
                                 relieved=getdate(e.relieving_date) if e.relieving_date else None, until=today)
        row = L.sheet_row(sched, recs.get(e.name, []), today)
        row.update(employee=e.name, employee_name=e.employee_name, user_id=e.user_id, branch=e.paris_branch)
        out.append(row)
    return out


def month_rows(month, branches=None, employees=None):
    """Merge point (payroll sheet, F5, F16): the month's rows, for the given branches and / or employees (None = all). No permission check:
    the caller decides who sees what."""
    first, last = L.month_range(month)
    rows = _rows(first, last, branches, employees)
    for r in rows:
        r["month"] = month
        r["closed"] = _closed(r["branch"], first)
    return rows


def employee_month(employee, month):
    """Merge point for F16 advances / F5 commissions (Sales Person.employee) / payroll: one employee's month, or None."""
    rows = month_rows(month, employees=[employee])
    return rows[0] if rows else None


def branch_month_rates(branches, start, end):
    """F33's contract (paris_erp.branch_rank.attendance_source): {branch: attendance % 0-100 (present scheduled days / scheduled days) or None}."""
    start, end = getdate(start), getdate(end)
    names = [b for b in (branches or []) if b]
    out = {b: None for b in names}
    if not names:
        return out
    pairs = {}
    for r in _rows(start, end, branches=sorted(set(names))):
        pairs.setdefault(r["branch"], []).append((r["present_scheduled_days"], r["scheduled_days"]))
    for b in names:
        out[b] = L.branch_rate(pairs.get(b, []))
    return out


@frappe.whitelist()
def month_sheet(month=None, branch=None):
    user = frappe.session.user
    month = cstr(month or str(clock.today())[:7])
    try:
        L.month_range(month)
    except L.Refused as e:
        _bad(e.msg, e.code)
    if _d036_blind(user):
        _refuse(_("Staff attendance is for the owner account, the accountants and the branches (D-036)."), "COMPANY_FIGURES")
    if _owner_view(user) or _allowed("ATT-REPORT", user, branch):
        if _owner_view(user) or not B.is_restricted(user):
            branches = [branch] if branch else None
        else:
            mine = B.user_branches(user)
            if branch and branch not in mine:
                _refuse(_("The attendance of another branch."))
            branches = [branch] if branch else mine
        rows = month_rows(month, branches=branches)
    else:
        emps = _own_employees(user)
        if not emps:
            has_permission("ATT-REPORT", branch=branch)
        if branch and branch != emps[0].paris_branch:
            _refuse(_("The attendance of another branch."))
        has_permission("ATT-SELF", branch=emps[0].paris_branch)
        rows = month_rows(month, employees=[emps[0].name])
    return {"month": month, "rows": rows, "labels": LABELS}


# ---------------------------------------------------------------- scope hooks
def _report_branches(user):
    """None = every branch; a list = these branches only."""
    if not _allowed("ATT-REPORT", user):
        return []
    if not B.is_restricted(user):
        return None
    return B.user_branches(user)


def q_attendance(user=None, doctype=None):
    user = user or frappe.session.user
    if _owner_view(user):
        return ""
    if not user or user == "Guest" or _d036_blind(user):
        return "1=0"
    br = _report_branches(user)
    if br is None:
        return ""
    parts = []
    own = [e.name for e in _own_employees(user)]
    if own:
        parts.append(f"`tabPARIS Attendance`.`employee` in ({B._in_list(own)})")
    if br:
        parts.append(f"`tabPARIS Attendance`.`branch` in ({B._in_list(br)})")
    return "(" + " or ".join(parts) + ")" if parts else "1=0"


def _q_branch_table(table, user):
    if _owner_view(user):
        return ""
    if not user or user == "Guest" or _d036_blind(user):
        return "1=0"
    if not (_allowed("ATT-REPORT", user) or _allowed("ATT-SHIFT-SET", user)):
        return "1=0"
    if not B.is_restricted(user):
        return ""
    mine = B.user_branches(user)
    return f"`tab{table}`.`branch` in ({B._in_list(mine)})" if mine else "1=0"


def q_branch(user=None, doctype=None):
    return _q_branch_table(BR, user or frappe.session.user)


def q_close(user=None, doctype=None):
    return _q_branch_table(CL, user or frappe.session.user)


def doc_permission(doc, ptype=None, user=None, **kwargs):
    """Frappe 16 has_permission hook (False refuses; Administrator skips it: the route guard covers him). Read only: writes go through here."""
    user = user or frappe.session.user
    if ptype not in READ_TYPES:
        return False
    if _owner_view(user):
        return True
    if not user or user == "Guest" or _d036_blind(user):
        return False
    if doc is None or not hasattr(doc, "get"):
        return True
    branch = doc.get("branch")
    if doc.get("doctype") == DT:
        if doc.get("employee") and doc.get("employee") in {e.name for e in _own_employees(user)}:
            return True
        return _allowed("ATT-REPORT", user, branch) and _in_scope(user, branch)
    return (_allowed("ATT-REPORT", user, branch) or _allowed("ATT-SHIFT-SET", user, branch)) and _in_scope(user, branch)


# ---------------------------------------------------------------- shares, versions, the route guard (Administrator skips has_permission)
def guard_share(doc, method=None, *args, **kwargs):
    """DocShare validate: Frappe opens a shared document whatever its has_permission hook says: attendance is never shared."""
    dt, name = doc.get("share_doctype"), cstr(doc.get("share_name"))
    if dt in DTS or (dt == "Version" and bool(name) and frappe.db.get_value("Version", name, "ref_doctype") in DTS):
        _refuse(_("Attendance records are not shared; the owner gives access with a permission rule."), "ATT_NO_SHARE")


def q_version(user=None, doctype=None):
    if _owner_view(user or frappe.session.user):
        return ""
    return "ifnull(`tabVersion`.`ref_doctype`, '') not in ({0})".format(", ".join(frappe.db.escape(x) for x in DTS))


def version_permission(doc, ptype=None, user=None, **kwargs):
    if doc is None or not hasattr(doc, "get"):
        return True
    return not (doc.get("ref_doctype") in DTS and not _owner_view(user or frappe.session.user))


def _names_in_path(path, doctype):
    out = []
    p = unquote(cstr(path))
    for prefix in (f"/api/resource/{doctype}/", f"/api/v1/resource/{doctype}/", f"/api/v2/document/{doctype}/"):
        if p.startswith(prefix):
            out.append(p[len(prefix):].split("/")[0].split("?")[0])
    return [n for n in out if n]


def refuse_request(user, path, fd, method=None):
    """Every route: D-036 (Administrator / a System Manager who is no accountant, once an owner is designated) reaches no attendance record,
    branch setting or month approval; a Version row of one is the owner's alone."""
    from paris_erp import blind

    if not user or user == "Guest":
        return
    fd = fd or {}
    path = unquote(cstr(path))
    if _owner_view(user):
        return
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    texts = " ".join([path] + [v for v in fd.values() if isinstance(v, str)]).lower()
    mentioned = any(m.lower() in texts for m in DTS)
    if (named & set(DTS) or mentioned) and _d036_blind(user):
        _refuse(_("Staff attendance is not open to you (D-036)."), "COMPANY_FIGURES")
    if "Version" in named or _names_in_path(path, "Version") or path.startswith(("/api/resource/Version", "/api/v2/document/Version")):
        if mentioned:
            _refuse(_("The history of attendance records is not open to you."), "PERMISSION")
        for n in _names_in_path(path, "Version") + [v for k, v in fd.items() if k in ("name", "docname") and isinstance(v, str)]:
            if frappe.db.get_value("Version", n, "ref_doctype") in DTS:
                _refuse(_("The history of attendance records is not open to you."), "PERMISSION")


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
    if path.startswith(("/api/", "/printview", "/app/", "/desk/")) or fd.get("cmd"):
        refuse_request(user, path, fd, method=getattr(request, "method", None))


def after_auth():
    """An API key / token request is authenticated after before_request: the same guard then (as blind.after_auth)."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()
