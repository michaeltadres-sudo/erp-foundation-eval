"""D-146 (owner, 26 Dec 2026, «حطهم»): (1) MONTHLY PAYROLL and (2) BONUSES AND PENALTIES («كشف المرتبات», /desk/paris-payroll).

Frappe HR is not on this base (F16, check hrms_absent...), so the pay stays the owner's to pay; this program prepares his monthly sheet:
- PARIS Pay Rate: an employee's monthly salary from a month on. Owner only (OWNER_ONLY), a new reason each change, logged before / after
  (pay_rate_set), never deleted (PAY_LOCKED).
- PARIS Pay Adjustment: a bonus or a penalty in a month. record_adjustment: the owner, or PAY-ADJ-RECORD (D-097; default the accountant
  chain-wide and a branch manager for an employee of HIS branch), never about himself (SELF), a reason (reason.check); Pending until the OWNER
  decides it (decide_adjustment: nobody else, it is pay); a decided one is never decided again; a rejection carries a reason; nothing is deleted;
  written only through these two calls (validate_adjustment refuses any other way).
- monthly_sheet(month) / monthly_sheet_csv(month): READ ONLY, it posts nothing. Per employee: the salary of that month, the commission of his
  sales (pieces sold on the lines that name his salesperson x the owner's rate per piece; the owner's share held back against returns until the
  season ends: PARIS Settings commission_per_piece / commission_held_percent, his rule 1 EGP and 15 %), the approved bonuses and penalties, the
  advance deducted that month (F16 PARIS Advance Deduction), and the net. Who: the owner; PAY-VIEW (default the accountant), chain-wide only;
  never a branch manager or a cashier; never a D-036 account (salaries are personal data, the totals company figures)."""
import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, now_datetime

from paris_erp import branch as B
from paris_erp import payroll_logic as L
from paris_erp import permission_rules as PR

RATE, ADJ, DED, ADV, SP = "PARIS Pay Rate", "PARIS Pay Adjustment", "PARIS Advance Deduction", "PARIS Employee Advance", "Sales Person"
ACTIONS = {"PAY-VIEW": ("Accounts Manager",), "PAY-ADJ-RECORD": ("Accounts Manager", B.MANAGER_ROLE)}


def _refuse(code, msg, exc=frappe.PermissionError):
    frappe.throw(_("[{0}] {1}").format(code, msg), exc, title=_("PARIS pay"))


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _is_owner(user):
    from paris_erp.owner import is_owner, owner_account

    return bool(is_owner(user)) or (user == "Administrator" and not owner_account())


def _d036(user, what):
    from paris_erp import blind

    if blind.owner_only_figures(user):
        blind._closed(what)


def _settings():
    per = frappe.db.get_single_value("PARIS Settings", "commission_per_piece")
    held = frappe.db.get_single_value("PARIS Settings", "commission_held_percent")
    return (1.0 if per in (None, "") else flt(per)), (15.0 if held in (None, "") else flt(held))


def _month(text):
    try:
        return L.month(text)
    except ValueError:
        _refuse("BAD_PAYLOAD", _("A month is YYYY-MM."), frappe.ValidationError)


def _emp_user(emp):
    return frappe.db.get_value("Employee", emp, "user_id")


def _emp_branch(emp):
    """The branch of an employee: his salesperson's branch, else the branch of his login's till, else none."""
    user = _emp_user(emp)
    sp = frappe.db.get_value(SP, {"employee": emp}, "paris_branch") or (frappe.db.get_value(SP, {"paris_user": user}, "paris_branch") if user else None)
    if sp:
        return sp
    br = B.user_branches(user) if user else []
    return br[0] if br else None


# ---------------------------------------------------------------- the salary (owner only)
def validate_rate(doc, method=None):
    from paris_erp import limits
    from paris_erp import reason as RQ

    if _skip():
        return
    if not _is_owner(frappe.session.user):
        _refuse("OWNER_ONLY", _("Only the owner sets a salary."))
    from paris_erp.expenses import _owner_session

    _owner_session("change of a salary", step_up=True)
    doc.from_month = _month(doc.from_month)
    if flt(doc.monthly_salary) < 0:
        _refuse("BAD_PAYLOAD", _("A salary is 0 or more."), frappe.ValidationError)
    if frappe.db.exists(RATE, {"employee": doc.employee, "from_month": doc.from_month, "name": ["!=", doc.name or ""]}):
        _refuse("DUPLICATE", _("This employee already has a salary from that month: change that one."), frappe.ValidationError)
    before = None if doc.is_new() else doc.get_doc_before_save()
    reason = limits._fresh_reason(doc, "reason", before)
    if not reason:
        _refuse("LIMIT_REASON_REQUIRED", _("A change of a salary is logged; write a new reason."), frappe.ValidationError)
    RQ.check(reason, 10, _("Salary"), RATE, doc.name)
    doc.set_by = frappe.session.user
    doc.flags.paris_rate_change = {"reason": reason, "before": {"monthly_salary": flt(before.monthly_salary), "from_month": before.from_month} if before else None}


def on_update_rate(doc, method=None):
    from paris_erp import audit_log

    ch = doc.flags.get("paris_rate_change")
    if ch:
        audit_log.log("pay_rate_set", RATE, doc.name, reason=ch["reason"],
                      details={"employee": doc.employee, "before": ch["before"], "after": {"monthly_salary": flt(doc.monthly_salary), "from_month": doc.from_month}})


def on_trash_locked(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    _refuse("PAY_LOCKED", _("Pay records are never deleted."))


# ---------------------------------------------------------------- bonuses and penalties
def validate_adjustment(doc, method=None):
    if _skip():
        return
    if not doc.flags.get("paris_pay_writing"):
        _refuse("PAY_LOCKED", _("A bonus or a penalty is recorded and decided through the pay screen only."))


@frappe.whitelist(methods=["POST"])
def record_adjustment(employee: str, month: str, kind: str, amount=None, reason: str | None = None):
    from paris_erp import audit_log
    from paris_erp import reason as RQ
    from paris_erp.owner import same_user

    user = frappe.session.user
    if not user or user == "Guest":
        _refuse("NOT_ALLOWED", _("Sign in first."))
    _d036(user, _("Pay"))
    if not isinstance(employee, str) or not frappe.db.exists("Employee", employee):
        _refuse("NOT_FOUND", _("No such employee."), frappe.ValidationError)
    mon = _month(month)
    if L.adjustment_problem(kind, amount, reason):
        _refuse("BAD_PAYLOAD", _("A bonus or a penalty is an amount more than 0."), frappe.ValidationError)
    emp_user = _emp_user(employee)
    if emp_user and same_user(emp_user, user):
        _refuse("SELF", _("Nobody records a bonus or a penalty about himself."))
    branch = _emp_branch(employee)
    if not _is_owner(user):
        if B.is_restricted(user):
            if not branch or branch not in B.user_branches(user) or not B.manages_branch(branch, user):
                _refuse("NOT_YOUR_BRANCH", _("This employee is not in a branch you manage."))
            PR.require("PAY-ADJ-RECORD", ACTIONS["PAY-ADJ-RECORD"], _("Recording a bonus or a penalty"), branch=branch, user=user)
        else:
            PR.require("PAY-ADJ-RECORD", ACTIONS["PAY-ADJ-RECORD"], _("Recording a bonus or a penalty"), user=user)
    RQ.check(reason, 10, _("Bonus or penalty"), "Employee", employee)
    doc = frappe.get_doc({"doctype": ADJ, "employee": employee, "month": mon, "kind": kind, "amount": flt(amount), "reason": cstr(reason).strip(),
                          "branch": branch, "status": "Pending", "recorded_by": user})
    doc.flags.paris_pay_writing = True
    doc.flags.ignore_permissions = True
    doc.insert()
    audit_log.log("pay_adjustment_recorded", ADJ, doc.name, branch=branch, reason=doc.reason,
                  details={"employee": employee, "month": mon, "kind": kind, "amount": flt(amount)})
    return {"name": doc.name, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def decide_adjustment(name: str, approve=1, note: str | None = None):
    from paris_erp import audit_log
    from paris_erp import reason as RQ
    from paris_erp.expenses import _owner_session

    if not _is_owner(frappe.session.user):
        _refuse("OWNER_ONLY", _("Only the owner approves or rejects a bonus or a penalty."))
    _owner_session("decision on a bonus or a penalty")
    row = frappe.db.sql(f"select `name`, `status` from `tab{ADJ}` where `name` = %s for update", (name,), as_dict=True)
    if not row:
        _refuse("NOT_FOUND", _("No such bonus or penalty."), frappe.ValidationError)
    if row[0].status != "Pending":
        _refuse("PAY_LOCKED", _("This one is already decided."), frappe.ValidationError)
    ok = bool(cint(approve))
    if not ok:
        RQ.check(note, 10, _("Rejecting a bonus or a penalty"), ADJ, name)
    doc = frappe.get_doc(ADJ, name)
    doc.update({"status": "Approved" if ok else "Rejected", "approved_by": frappe.session.user, "decided_on": now_datetime(),
                "decision_note": cstr(note).strip() or None})
    doc.flags.paris_pay_writing = True
    doc.flags.ignore_permissions = True
    doc.save()
    audit_log.log("pay_adjustment_decided", ADJ, name, branch=doc.branch, reason=cstr(note).strip() or None,
                  details={"status": doc.status, "employee": doc.employee, "kind": doc.kind, "amount": flt(doc.amount)})
    return {"name": name, "status": doc.status}


# ---------------------------------------------------------------- the monthly sheet (read only)
def _view(user, what):
    if not user or user == "Guest":
        _refuse("NOT_ALLOWED", _("Sign in first."))
    if _is_owner(user):
        return
    _d036(user, what)
    if B.is_restricted(user):
        _refuse("NOT_ALLOWED", _("{0}: chain-wide only (the owner and the accountant).").format(what))
    PR.require("PAY-VIEW", ACTIONS["PAY-VIEW"], what, user=user)


def _can_view(user):
    try:
        _view(user, _("Pay"))
        return True
    except frappe.PermissionError:
        frappe.local.message_log = []
        return False


def pay_permission(doc=None, ptype=None, user=None):
    """has_permission of PARIS Pay Rate / Pay Adjustment: salaries are personal data. The owner; for reading, whoever reads the pay sheet
    (PAY-VIEW); nobody else, whatever his roles (a non-owner System Manager included). Writes go through this module only."""
    user = user or frappe.session.user
    if _is_owner(user):
        return True
    return ptype in ("read", "report", "print", "export") and _can_view(user)


def pay_query(user=None):
    user = user or frappe.session.user
    return "" if _is_owner(user) or _can_view(user) else "1=0"


@frappe.whitelist(methods=["GET"])
def monthly_sheet(month: str):
    _view(frappe.session.user, _("The monthly pay sheet"))
    mon = _month(month)
    import calendar

    y, m = int(mon[:4]), int(mon[5:])
    start, end = f"{mon}-01", f"{mon}-{calendar.monthrange(y, m)[1]:02d}"
    per, held = _settings()
    sold = frappe.db.sql("""select sii.paris_sales_person as sp, sum(sii.qty) as qty from `tabSales Invoice Item` sii
                            join `tabSales Invoice` si on si.name = sii.parent
                            where si.docstatus = 1 and si.is_return = 0 and si.posting_date between %s and %s and ifnull(sii.paris_sales_person, '') != ''
                            group by sii.paris_sales_person""", (start, end), as_dict=True) if frappe.db.has_column("Sales Invoice Item", "paris_sales_person") else []
    sps = {s.name: s for s in frappe.get_all(SP, filters={"name": ["in", [x.sp for x in sold] or [""]]}, fields=["name", "sales_person_name", "employee", "paris_user", "paris_branch"])}
    by_user = dict(frappe.get_all("Employee", filters={"user_id": ["in", [s.paris_user for s in sps.values() if s.paris_user] or [""]]}, fields=["user_id", "name"], as_list=True))
    pieces, sp_only = {}, {}
    for x in sold:
        s = sps.get(x.sp)
        emp = (s.employee or by_user.get(s.paris_user)) if s else None
        if emp:
            pieces[emp] = pieces.get(emp, 0.0) + flt(x.qty)
        else:
            sp_only[x.sp] = {"name": s.sales_person_name if s else x.sp, "branch": s.paris_branch if s else None, "qty": flt(x.qty)}
    rates = {}
    for r in frappe.get_all(RATE, fields=["employee", "monthly_salary", "from_month"], limit_page_length=0):
        rates.setdefault(r.employee, []).append(r)
    adj = {}
    for a in frappe.get_all(ADJ, filters={"month": mon, "status": "Approved"}, fields=["employee", "kind", "amount"], limit_page_length=0):
        t = adj.setdefault(a.employee, {"Bonus": 0.0, "Penalty": 0.0})
        t[a.kind] += flt(a.amount)
    adv = {}
    if frappe.db.table_exists(DED):
        for d in frappe.db.sql(f"""select employee, sum(amount) as amount from `tab{DED}` where status = 'Active' and month between %s and %s
                                   group by employee""", (start, end), as_dict=True):
            adv[d.employee] = flt(d.amount)
    emps = set(pieces) | set(adj) | set(adv) | {e for e, rs in rates.items() if L.salary_for(rs, mon) > 0}
    names = dict(frappe.get_all("Employee", filters={"name": ["in", list(emps) or [""]]}, fields=["name", "employee_name"], as_list=True))
    rows = []
    for e in sorted(emps, key=lambda e: names.get(e) or e):
        c = L.commission(pieces.get(e, 0), per, held)
        sal = L.salary_for(rates.get(e, []), mon)
        b, p = (adj.get(e) or {}).get("Bonus", 0.0), (adj.get(e) or {}).get("Penalty", 0.0)
        rows.append({"employee": e, "employee_name": names.get(e) or e, "branch": _emp_branch(e), "salary": sal, "pieces": c["pieces"],
                     "commission_gross": c["gross"], "commission_held": c["held"], "commission_paid": c["paid"], "bonuses": b, "penalties": p,
                     "advance": adv.get(e, 0.0), "net": L.net_row(sal, c["paid"], b, p, adv.get(e, 0.0))})
    for name, s in sorted(sp_only.items()):
        c = L.commission(s["qty"], per, held)
        rows.append({"employee": None, "employee_name": s["name"], "branch": s["branch"], "salary": 0.0, "pieces": c["pieces"], "commission_gross": c["gross"],
                     "commission_held": c["held"], "commission_paid": c["paid"], "bonuses": 0.0, "penalties": 0.0, "advance": 0.0,
                     "net": c["paid"], "note": "salesperson with no employee record"})
    totals = {k: round(sum(flt(r[k]) for r in rows), 2) for k in ("salary", "commission_gross", "commission_held", "commission_paid", "bonuses", "penalties", "advance", "net")}
    return {"month": mon, "rows": rows, "totals": totals, "labels": L.AR, "commission_per_piece": per, "commission_held_percent": held}


@frappe.whitelist(methods=["GET"])
def monthly_sheet_csv(month: str):
    sheet = monthly_sheet(month)
    frappe.response["filename"] = f"paris-pay-{sheet['month']}.csv"
    frappe.response["filecontent"] = L.csv_text(sheet["rows"]).encode("utf-8")
    frappe.response["type"] = "download"
