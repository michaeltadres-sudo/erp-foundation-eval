"""D-146 (owner, 26 Dec 2026, «حطهم»): (1) MONTHLY PAYROLL and (2) BONUSES AND PENALTIES («كشف المرتبات», /desk/paris-payroll).

Frappe HR is not on this base (F16, check hrms_absent...), so the pay stays the owner's to pay; this program prepares his monthly sheet:
- PARIS Pay Rate: an employee's monthly salary from a month on. Owner only (OWNER_ONLY), a new reason each change, logged before / after
  (pay_rate_set), never deleted (PAY_LOCKED).
- PARIS Pay Adjustment: a bonus or a penalty in a month. record_adjustment: the owner, or PAY-ADJ-RECORD (D-097; default the accountant
  chain-wide and a branch manager for an employee of HIS branch), never about himself (SELF), a reason (reason.check); Pending until the OWNER
  decides it (decide_adjustment: nobody else, it is pay); a decided one is never decided again; a rejection carries a reason; nothing is deleted;
  written only through these two calls (validate_adjustment refuses any other way).
- monthly_sheet(month) / monthly_sheet_csv(month): READ ONLY, it posts nothing. Per employee: the salary of that month, the commission of his
  sales as the sales team screen (F5) computes it from his salesperson's own rule (per piece or percent, returns taken back; review 1 #4), with the
  owner's share held back against returns until the season ends (PARIS Settings commission_held_percent, 15 %), the approved bonuses and penalties, the
  advance deducted that month (F16 PARIS Advance Deduction), and the net. Who: the owner; PAY-VIEW (default the accountant), chain-wide only;
  never a branch manager or a cashier; never a D-036 account (salaries are personal data, the totals company figures)."""
import frappe
from frappe import _
from frappe.utils import cstr, flt, now_datetime

from paris_erp import branch as B
from paris_erp import payroll_logic as L
from paris_erp import permission_rules as PR

RATE, ADJ, DED, ADV, SP = "PARIS Pay Rate", "PARIS Pay Adjustment", "PARIS Advance Deduction", "PARIS Employee Advance", "Sales Person"
PATH = "app/paris-payroll"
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
    """The held-back share. Read from tabSingles itself: on a site made before this field, there is no row, and get_single_value would give 0
    (review 1 #3); no row means his rule, 15 %."""
    row = frappe.db.sql("select `value` from `tabSingles` where `doctype` = 'PARIS Settings' and `field` = 'commission_held_percent'")
    v = row[0][0] if row else None
    return 15.0 if v in (None, "") else max(0.0, min(100.0, flt(v)))


def _month(text):
    try:
        return L.month(text)
    except ValueError:
        _refuse("BAD_PAYLOAD", _("A month is YYYY-MM."), frappe.ValidationError)


def _emp_user(emp):
    return frappe.db.get_value("Employee", emp, "user_id")


def _emp_users(emp):
    """Every login of an employee: his own, and the one of each salesperson linked to him (review 1 #8)."""
    users = {u for u in [_emp_user(emp)] if u}
    users |= {u for u in frappe.get_all(SP, filters={"employee": emp}, pluck="paris_user") if u}
    return users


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
    frappe.db.sql("select `name` from `tabEmployee` where `name` = %s for update", (doc.employee,))      # one salary per month (review 1 #12)
    if frappe.db.sql(f"select `name` from `tab{RATE}` where `employee` = %s and `from_month` = %s and `name` != %s for update",
                     (doc.employee, doc.from_month, doc.name or "")):
        _refuse("DUPLICATE", _("This employee already has a salary from that month: change that one."), frappe.ValidationError)
    before = None if doc.is_new() else doc.get_doc_before_save()
    reason = limits._fresh_reason(doc, "reason", before)
    if not reason:
        _refuse("LIMIT_REASON_REQUIRED", _("A change of a salary is logged; write a new reason."), frappe.ValidationError)
    RQ.check(reason, 10, _("Salary"), RATE, doc.name)
    doc.set_by = frappe.session.user
    doc.flags.paris_rate_change = {"reason": reason, "before": bool(before)}


def on_update_rate(doc, method=None):
    from paris_erp import audit_log

    ch = doc.flags.get("paris_rate_change")
    if ch:
        # no amount in the log: any System Manager reads it (review 1 #2); the amounts are on the record, read by the owner and the sheet's readers
        audit_log.log("pay_rate_set", RATE, doc.name, reason=ch["reason"],
                      details={"employee": doc.employee, "from_month": doc.from_month, "new": not ch["before"]})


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
    if any(same_user(u, user) for u in _emp_users(employee)):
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
                  details={"employee": employee, "month": mon, "kind": kind})
    return {"name": doc.name, "status": doc.status}


def _yes_no(v):
    if v in (1, True, "1", "true", "True", "yes"):
        return True
    if v in (0, False, "0", "false", "False", "no"):
        return False
    _refuse("BAD_PAYLOAD", _("Say approve (1) or reject (0)."), frappe.ValidationError)


@frappe.whitelist(methods=["POST"])
def decide_adjustment(name: str, approve, note: str | None = None):
    from paris_erp import audit_log
    from paris_erp import reason as RQ
    from paris_erp.expenses import _owner_session

    ok = _yes_no(approve)                   # required and strict (review 1 #10): a missing or odd value never approves
    if not _is_owner(frappe.session.user):
        _refuse("OWNER_ONLY", _("Only the owner approves or rejects a bonus or a penalty."))
    _owner_session("decision on a bonus or a penalty")
    row = frappe.db.sql(f"select `name`, `status` from `tab{ADJ}` where `name` = %s for update", (name,), as_dict=True)
    if not row:
        _refuse("NOT_FOUND", _("No such bonus or penalty."), frappe.ValidationError)
    if row[0].status != "Pending":
        _refuse("PAY_LOCKED", _("This one is already decided."), frappe.ValidationError)
    if not ok:
        RQ.check(note, 10, _("Rejecting a bonus or a penalty"), ADJ, name)
    doc = frappe.get_doc(ADJ, name)
    doc.update({"status": "Approved" if ok else "Rejected", "approved_by": frappe.session.user, "decided_on": now_datetime(),
                "decision_note": cstr(note).strip() or None})
    doc.flags.paris_pay_writing = True
    doc.flags.ignore_permissions = True
    doc.save()
    audit_log.log("pay_adjustment_decided", ADJ, name, branch=doc.branch, reason=cstr(note).strip() or None,
                  details={"status": doc.status, "employee": doc.employee, "kind": doc.kind})
    return {"name": name, "status": doc.status}


@frappe.whitelist(methods=["GET"])
def pending_adjustments():
    """The bonuses and penalties waiting for the owner (review 1 #9): the owner only."""
    if not _is_owner(frappe.session.user):
        _refuse("OWNER_ONLY", _("Only the owner approves or rejects a bonus or a penalty."))
    rows = frappe.get_all(ADJ, filters={"status": "Pending"}, fields=["name", "employee", "month", "kind", "amount", "reason", "branch", "recorded_by"],
                          order_by="creation asc", limit_page_length=200)
    names = dict(frappe.get_all("Employee", filters={"name": ["in", [r.employee for r in rows] or [""]]}, fields=["name", "employee_name"], as_list=True))
    for r in rows:
        r["employee_name"] = names.get(r.employee) or r.employee
    return rows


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
    """The same answer as _view, asked quietly (review 1 #5): no refusal, no audit row, no owner alert, no commit, inside a permission hook."""
    from paris_erp import blind

    if not user or user == "Guest":
        return False
    if _is_owner(user):
        return True
    if blind.owner_only_figures(user) or B.is_restricted(user):
        return False
    return PR.decide(user, "PAY-VIEW", ACTIONS["PAY-VIEW"]) == "Grant"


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
    held = _settings()
    # the commission is F5's (review 1 #4): the salesperson's own rule on each sale's day, returns of his sales taken back
    from paris_erp import sales_team as ST
    from paris_erp import sales_team_logic as SL

    sales, rets = ST._month_data(start, end)
    people = {x.sales_person for x in sales} | {x.sales_person for x in rets}
    rep = SL.report([dict(x) for x in sales], [dict(x) for x in rets], [dict(r) for r in ST._rules_of(people)], {}, detail=False)
    due, npieces, norule = {}, {}, set()
    for r in rep["rows"]:
        due[r["sales_person"]] = due.get(r["sales_person"], 0.0) + flt(r["commission_due"])
        npieces[r["sales_person"]] = npieces.get(r["sales_person"], 0.0) + flt(r["net_pieces"])
        if r.get("no_rule"):
            norule.add(r["sales_person"])
    sps = {s.name: s for s in frappe.get_all(SP, filters={"name": ["in", sorted(people) or [""]]}, fields=["name", "sales_person_name", "employee", "paris_user", "paris_branch"])}
    by_user = dict(frappe.get_all("Employee", filters={"user_id": ["in", [s.paris_user for s in sps.values() if s.paris_user] or [""]]}, fields=["user_id", "name"], as_list=True))
    comm, pieces, sp_only, emp_norule = {}, {}, {}, set()
    for spn in sorted(people):
        s = sps.get(spn)
        emp = (s.employee or by_user.get(s.paris_user)) if s else None
        if emp:
            comm[emp] = comm.get(emp, 0.0) + due.get(spn, 0.0)
            pieces[emp] = pieces.get(emp, 0.0) + npieces.get(spn, 0.0)
            if spn in norule:
                emp_norule.add(emp)
        else:
            sp_only[spn] = {"name": s.sales_person_name if s else spn, "branch": s.paris_branch if s else None, "due": due.get(spn, 0.0),
                            "pieces": npieces.get(spn, 0.0), "no_rule": spn in norule}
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
    info = {e.name: e for e in frappe.get_all("Employee", filters={"name": ["in", list(emps) or [""]]}, fields=["name", "employee_name", "status", "relieving_date"])}
    # who left before the month starts is off the sheet unless the month still pays him something (review 1 #11)
    gone = {e for e, x in info.items() if x.status != "Active" and x.relieving_date and str(x.relieving_date) < start}
    emps = {e for e in emps if e not in gone or e in pieces or e in adj or e in adv}
    # review 2 #2: who left before the month (or is marked Left with no date) gets no salary for it, even when a return or an advance
    # keeps him on the sheet; a leaver in the month is flagged for the owner (no pro-rating: his decision)
    left = gone | {e for e, x in info.items() if x.status == "Left" and not x.relieving_date}
    leaving = {e for e, x in info.items() if x.relieving_date and start <= str(x.relieving_date) <= end}
    names = {e: x.employee_name for e, x in info.items()}
    rows = []
    for e in sorted(emps, key=lambda e: names.get(e) or e):
        c = L.held_split(comm.get(e, 0.0), held)
        sal = 0.0 if e in left else L.salary_for(rates.get(e, []), mon)
        b, p = (adj.get(e) or {}).get("Bonus", 0.0), (adj.get(e) or {}).get("Penalty", 0.0)
        rows.append({"employee": e, "employee_name": names.get(e) or e, "branch": _emp_branch(e), "salary": sal, "pieces": L.whole(pieces.get(e, 0.0)),
                     "commission_gross": c["gross"], "commission_held": c["held"], "commission_paid": c["paid"], "bonuses": b, "penalties": p,
                     "advance": adv.get(e, 0.0), "net": L.net_row(sal, c["paid"], b, p, adv.get(e, 0.0)), "no_commission_rule": e in emp_norule,
                     "left": e in left, "leaves_this_month": e in leaving})
    for name, s in sorted(sp_only.items()):
        c = L.held_split(s["due"], held)
        rows.append({"employee": None, "employee_name": s["name"], "branch": s["branch"], "salary": 0.0, "pieces": L.whole(s["pieces"]), "commission_gross": c["gross"],
                     "commission_held": c["held"], "commission_paid": c["paid"], "bonuses": 0.0, "penalties": 0.0, "advance": 0.0,
                     "net": c["paid"], "note": "salesperson with no employee record", "no_commission_rule": s["no_rule"]})
    totals = {k: round(sum(flt(r[k]) for r in rows), 2) for k in ("salary", "commission_gross", "commission_held", "commission_paid", "bonuses", "penalties", "advance", "net")}
    return {"month": mon, "rows": rows, "totals": totals, "labels": L.AR, "commission_held_percent": held}


@frappe.whitelist(methods=["GET"])
def monthly_sheet_csv(month: str):
    sheet = monthly_sheet(month)
    frappe.response["filename"] = f"paris-pay-{sheet['month']}.csv"
    frappe.response["filecontent"] = L.csv_text(sheet["rows"]).encode("utf-8")
    frappe.response["type"] = "download"


# ---------------------------------------------------------------- D-036 at every route (review 1 #1: Frappe skips has_permission hooks for Administrator)
def refuse_request(user, path, fd):
    from paris_erp import blind

    if not user or user == "Guest" or not blind.owner_only_figures(user):
        return None
    fd = fd or {}
    path = cstr(path)
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    if fd.get("parent") in (RATE, ADJ):
        named.add(fd.get("parent"))
    try:
        method = cstr(blind.method_of(path, fd))
    except Exception:  # noqa: BLE001
        method = ""
    if named & {RATE, ADJ} or method.startswith("paris_erp.payroll.") or path.strip("/") in (PATH, "desk/paris-payroll"):
        frappe.local.message_log = []
        _refuse("COMPANY_FIGURES", _("Salaries, bonuses and penalties (personal data) are for the owner and the accountants only (D-036)."))
    return None


def before_request():
    request_obj = getattr(frappe.local, "request", None)
    if request_obj is None:
        return
    try:
        user = frappe.session.user
    except AttributeError:
        return
    path = getattr(request_obj, "path", "") or ""
    fd = frappe.local.form_dict or {}
    if path.startswith(("/api/", "/printview", "/app/", "/desk/")) or fd.get("cmd"):
        refuse_request(user, path, fd)


def after_auth():
    """The same check once an API key / token request is authenticated (its before_request ran as Guest; see blind.after_auth)."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()
