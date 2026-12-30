"""PIECE-1 piece pay on a real site (fake data only; only CHECK / INFO lines). What must hold (CHECK paris_piece <name>=PASS|FAIL): a worker is paid
by the month or by the piece (a piece worker has no salary); only the owner sets a rate per piece (a reason, logged, never deleted, one per stage,
model and month); a supervisor records a worker's pieces of a day (never his own, never for a monthly worker, never a future day, whole pieces);
someone else decides them (never who recorded them, never the worker; once; a rejection with a reason); nothing is written any other way; the
pay sheet adds the approved days at the month's rate, a defective piece as the owner's setting says, a stage with no rate flagged; who reads what.
Script shape: one raw string run by exec() in a fresh namespace."""
SRC = r'''
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, nowdate

SYS = "paris_piece"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        import traceback
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        where = [f"{f.name}:{f.lineno}" for f in traceback.extract_tb(e.__traceback__)[-4:]]
        msg = f"{' '.join(log)} at {' < '.join(reversed(where))}"
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def check(name, fn):
    try:
        r = fn()
        ok, detail = (r if isinstance(r, tuple) else (r, ""))
        _out(name, bool(ok), detail)
        return bool(ok)
    except Exception as e:  # noqa: BLE001
        _out(name, False, _err(e))
        return False


def refused(fn, code=None):
    try:
        fn()
    except frappe.PermissionError as e:
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        return False, "not a PermissionError: " + _err(e)
    return False, "not refused"


def raises(fn, code=None):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return (code is None or code in str(e)), _err(e)
    return False, "not refused"


def reads_none(user, doctype):
    """No rows, or refused outright (a role with no read at all gets a PermissionError from get_list)."""
    try:
        rows = as_user(user, lambda: frappe.get_list(doctype, pluck="name"))
    except frappe.PermissionError:
        return True, "refused"
    return not rows, f"{len(rows)} rows"


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


PASSWORDS = {}      # the manager's password is kept for setting his approval PIN (fixture only; nothing printed)


def make_user(key, roles):
    email = f"piece.{key}.{TAG}@example.com"
    pwd = "T-" + secrets.token_hex(10) + "-Aa9!"
    PASSWORDS[email] = pwd
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"PIECE {key}", "send_welcome_email": 0, "new_password": pwd})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_employee(key, user=None):
    gender = frappe.get_all("Gender", pluck="name", limit=1)
    e = frappe.get_doc({"doctype": "Employee", "first_name": f"TEST PIECE {key} {TAG}", "gender": gender[0] if gender else "Male",
                        "date_of_birth": "1990-01-01", "date_of_joining": "2020-01-01", "company": COMPANY, "status": "Active", "user_id": user})
    e.insert(ignore_permissions=True)
    return e.name


def make_operation(key):
    d = frappe.get_doc({"doctype": "Operation", "description": f"TEST PIECE {key}"})
    d.insert(ignore_permissions=True, set_name=f"TEST PIECE {key} {TAG}")
    return d.name


def make_item(key):
    parent = frappe.get_all("Item Group", filters={"is_group": 1}, pluck="name", order_by="lft asc", limit=1)[0]
    g = frappe.get_doc({"doctype": "Item Group", "item_group_name": f"TEST PIECE {key} {TAG}", "parent_item_group": parent, "is_group": 0})
    g.insert(ignore_permissions=True)
    it = frappe.get_doc({"doctype": "Item", "item_code": f"TEST-PIECE-{key}-{TAG}", "item_name": f"TEST PIECE {key}", "item_group": g.name,
                         "stock_uom": "Nos", "is_stock_item": 1})
    it.insert(ignore_permissions=True)
    return it.name


def run():
    from paris_erp import access_control as AC
    st0 = AC._stepup_needed
    try:
        _run()
    finally:
        frappe.db.rollback()
        frappe.set_user("Administrator")
        AC._stepup_needed = st0
        frappe.db.commit()


def _run():
    from paris_erp import access_control as AC
    from paris_erp import owner as OW
    from paris_erp import payroll as PY
    frappe.set_user("Administrator")
    AC._stepup_needed = lambda: False          # the owner's step-up code is entered
    U = {"sup": make_user("sup", ["Manufacturing User"]), "boss": make_user("boss", ["Manufacturing Manager"]), "acc": make_user("acc", ["Accounts Manager"]),
         "sysmgr": make_user("sys", ["System Manager"]), "mgr": make_user("mgr", ["PARIS Branch Manager"])}
    OWNER = OW.owner_account() or "Administrator"
    E = {"piece": make_employee("PIECE"), "monthly": make_employee("MONTHLY"), "sup": make_employee("SUP", user=U["sup"])}
    OPS = {"sew": make_operation("SEW"), "iron": make_operation("IRON"), "cut": make_operation("CUT")}
    M1 = make_item("M1")
    frappe.db.commit()
    month = nowdate()[:7]
    why = lambda: f"TEST PIECE {TAG} the reason for this change {secrets.token_hex(2)}"   # noqa: E731

    def pay(user, emp, salary, mode):
        return as_user(user, lambda: frappe.get_doc({"doctype": "PARIS Pay Rate", "employee": emp, "monthly_salary": salary, "from_month": month,
                                                    "pay_mode": mode, "reason": why()}).insert().name)

    def prate(user, op, rate, item=None, from_month=month):
        return as_user(user, lambda: frappe.get_doc({"doctype": "PARIS Piece Rate", "operation": op, "item": item, "rate": rate, "from_month": from_month,
                                                    "reason": why()}).insert().name)

    check("a_piece_worker_has_no_salary", lambda: raises(lambda: pay(OWNER, E["piece"], 3000, "Piece"), "PIECE_HAS_SALARY"))
    frappe.db.rollback()
    pay(OWNER, E["piece"], 0, "Piece")
    pay(OWNER, E["monthly"], 4000, "Monthly")
    pay(OWNER, E["sup"], 0, "Piece")
    frappe.db.commit()
    check("only_the_owner_sets_a_rate_per_piece", lambda: refused(lambda: prate(U["acc"], OPS["sew"], 9)))
    frappe.db.rollback()
    R1 = prate(OWNER, OPS["sew"], 2)
    R2 = prate(OWNER, OPS["sew"], 3, item=M1)
    frappe.db.commit()
    check("the_rate_is_logged", lambda: bool(frappe.get_all("PARIS Audit Log", filters={"event": "piece_rate_set", "reference_name": R1}, limit=1)))
    check("one_rate_per_stage_model_and_month", lambda: raises(lambda: prate(OWNER, OPS["sew"], 5), "DUPLICATE"))
    frappe.db.rollback()
    check("a_rate_is_never_deleted", lambda: raises(lambda: frappe.get_doc("PARIS Piece Rate", R1).run_method("on_trash"), "PAY_LOCKED"))
    check("a_rate_is_never_deleted_by_the_desk", lambda: (raises(lambda: as_user(OWNER, lambda: frappe.delete_doc("PARIS Piece Rate", R1)))[0]
                                                          and bool(frappe.db.exists("PARIS Piece Rate", R1)), "refused and still there"))
    frappe.db.rollback()

    def edit_rate(user, name, **kw):
        def go():
            d = frappe.get_doc("PARIS Piece Rate", name)
            d.update(kw)
            d.save()
        return as_user(user, go)
    check("a_rate_keeps_its_stage", lambda: raises(lambda: edit_rate(OWNER, R1, operation=OPS["iron"], reason=why()), "PAY_LOCKED"))
    frappe.db.rollback()
    check("a_rate_change_needs_a_new_reason", lambda: raises(lambda: edit_rate(OWNER, R1, rate=4), "REASON"))
    frappe.db.rollback()
    check("a_system_manager_does_not_change_a_rate", lambda: refused(lambda: edit_rate(U["sysmgr"], R1, rate=50, reason=why())))
    frappe.db.rollback()
    check("a_system_manager_does_not_add_a_rate", lambda: refused(lambda: as_user(U["sysmgr"], lambda: frappe.client.insert({"doctype": "PARIS Piece Rate",
        "operation": OPS["iron"], "rate": 50, "from_month": month, "reason": why()}))))
    frappe.db.rollback()

    def rec(user, emp, op, good, bad=0, item=None, day=None):
        return as_user(user, lambda: PY.record_production(emp, op, day or nowdate(), good, bad, item=item))

    L1 = rec(U["sup"], E["piece"], OPS["sew"], 100, 10)
    L2 = rec(U["sup"], E["piece"], OPS["sew"], 50, 0, item=M1)
    L3 = rec(U["sup"], E["piece"], OPS["iron"], 30)
    frappe.db.commit()
    check("the_supervisor_records_pending_days", lambda: (all(x.get("status") == "Pending" for x in (L1, L2, L3)), f"{L1} {L2} {L3}"))
    check("nobody_records_his_own_pieces", lambda: refused(lambda: rec(U["sup"], E["sup"], OPS["sew"], 5), "SELF"))
    check("a_monthly_worker_has_no_pieces", lambda: raises(lambda: rec(U["sup"], E["monthly"], OPS["sew"], 5), "NOT_PIECE"))
    check("a_future_day_is_refused", lambda: raises(lambda: rec(U["sup"], E["piece"], OPS["sew"], 5, day=add_days(nowdate(), 1)), "FUTURE"))
    for good, bad in ((0, 0), (1.5, 0), (-3, 0)):
        check(f"bad_pieces_are_refused_{str(good).replace('.', '_').replace('-', 'm')}", lambda good=good, bad=bad: raises(lambda: rec(U["sup"], E["piece"], OPS["sew"], good, bad), "BAD_PAYLOAD"))
    check("an_empty_day_is_refused", lambda: raises(lambda: as_user(U["sup"], lambda: PY.record_production(E["piece"], OPS["sew"], "", 5)), "BAD_PAYLOAD"))
    check("a_day_before_last_month_is_refused", lambda: raises(lambda: rec(U["sup"], E["piece"], OPS["sew"], 5, day=add_days(nowdate()[:8] + "01", -40)), "TOO_OLD"))
    check("the_same_day_twice_is_refused", lambda: raises(lambda: rec(U["sup"], E["piece"], OPS["sew"], 7), "DUPLICATE"))
    check("an_accountant_does_not_record", lambda: refused(lambda: rec(U["acc"], E["piece"], OPS["sew"], 5)))
    check("a_branch_manager_does_not_record", lambda: refused(lambda: rec(U["mgr"], E["piece"], OPS["sew"], 5)))
    check("a_direct_insert_is_refused", lambda: raises(lambda: as_user(U["sup"], lambda: frappe.get_doc(
        {"doctype": "PARIS Production Log", "work_date": nowdate(), "employee": E["piece"], "operation": OPS["sew"], "good_qty": 5,
         "status": "Approved"}).insert(ignore_permissions=True)), "PAY_LOCKED"))
    frappe.db.rollback()
    # CI run 52680623488: a supervisor without PROD-APPROVE is refused before SELF is looked at; SELF is proved with the manager, who holds both
    check("a_supervisor_without_the_right_does_not_decide", lambda: refused(lambda: as_user(U["sup"], lambda: PY.decide_production(L1["name"], 1)), "NOT_ALLOWED"))
    L5 = rec(U["boss"], E["piece"], OPS["iron"], 4, item=M1)
    frappe.db.commit()
    check("who_recorded_does_not_decide", lambda: refused(lambda: as_user(U["boss"], lambda: PY.decide_production(L5["name"], 1)), "SELF"))
    as_user(OWNER, lambda: PY.decide_production(L5["name"], 0, why()))
    frappe.db.commit()
    check("an_accountant_does_not_decide", lambda: refused(lambda: as_user(U["acc"], lambda: PY.decide_production(L1["name"], 1))))
    for x in (L1, L2, L3):
        as_user(U["boss"], lambda x=x: PY.decide_production(x["name"], 1))
    frappe.db.commit()
    check("the_manager_approves", lambda: (frappe.db.get_value("PARIS Production Log", L1["name"], "status") == "Approved", ""))
    check("a_decided_day_is_not_decided_again", lambda: raises(lambda: as_user(U["boss"], lambda: PY.decide_production(L1["name"], 0, why())), "PAY_LOCKED"))
    L4 = rec(U["sup"], E["piece"], OPS["cut"], 999)
    frappe.db.commit()
    check("a_rejection_needs_a_reason", lambda: raises(lambda: as_user(U["boss"], lambda: PY.decide_production(L4["name"], 0, "")), "REASON"))
    as_user(U["boss"], lambda: PY.decide_production(L4["name"], 0, why()))
    frappe.db.commit()
    # PIECE-2: the factory's phone screen
    L6 = rec(U["sup"], E["piece"], OPS["cut"], 12, item=M1)
    frappe.db.commit()
    fs, fb = as_user(U["sup"], lambda: PY.production_form()), as_user(U["boss"], lambda: PY.production_form())
    ws = {w["employee"] for w in fs["workers"]}
    check("the_form_lists_the_piece_workers_only", lambda: (E["piece"] in ws and E["monthly"] not in ws and E["sup"] not in ws, str(ws)))
    check("the_supervisor_has_nothing_to_decide", lambda: (fs["can_record"] and not fs["can_decide"] and not fs["waiting"], ""))
    check("the_manager_sees_the_day_waiting", lambda: (L6["name"] in {w["name"] for w in fb["waiting"]}, ""))
    WK = {"name", "work_date", "employee", "employee_name", "operation", "item", "good_qty", "defective_qty", "recorded_by", "note"}
    check("the_form_carries_no_money", lambda: (set(fb) == {"can_record", "can_decide", "month", "workers", "stages", "waiting", "more_waiting", "today", "oldest_day"}
                                                and all(set(w) == {"employee", "employee_name"} for w in fs["workers"]) and all(set(w) <= WK for w in fb["waiting"]),
                                                str(sorted(fb))))
    fo = as_user(OWNER, lambda: PY.production_form())
    check("the_owner_records_and_decides", lambda: (fo["can_record"] and fo["can_decide"] and L6["name"] in {w["name"] for w in fo["waiting"]}, ""))
    check("a_system_manager_has_no_factory_form", lambda: refused(lambda: as_user(U["sysmgr"], lambda: PY.production_form())))
    check("a_branch_manager_has_no_factory_form", lambda: refused(lambda: as_user(U["mgr"], lambda: PY.production_form()), "NOT_ALLOWED"))
    as_user(U["boss"], lambda: PY.decide_production(L6["name"], 0, why()))
    frappe.db.commit()

    def sheet_row(user=None):
        sh = as_user(user or OWNER, lambda: PY.monthly_sheet(month))
        return next((r for r in sh["rows"] if r["employee"] == E["piece"]), None), sh
    def set_defect(user, value, reason=True):
        def go():
            st = frappe.get_single("PARIS Settings")
            st.piece_defect_pay = value
            if reason:
                st.limit_change_reason = f"TEST PIECE run {TAG} how a defective piece is paid {secrets.token_hex(2)}"
            st.save(ignore_permissions=True)
        return as_user(user, go)
    before_defect = frappe.db.get_single_value("PARIS Settings", "piece_defect_pay")
    check("a_system_manager_does_not_set_the_defect_pay", lambda: refused(lambda: set_defect(U["sysmgr"], "Full"), "OWNER_ONLY"))
    frappe.db.rollback()
    if OW.owner_account() and OW.owner_account() != "Administrator":
        check("administrator_does_not_set_the_defect_pay", lambda: refused(lambda: set_defect("Administrator", "Full"), "OWNER_ONLY"))
        frappe.db.rollback()
    check("the_owner_sets_the_defect_pay_with_a_reason_only", lambda: raises(lambda: set_defect(OWNER, "Full" if before_defect != "Full" else "Half", reason=False), "REASON"))
    frappe.db.rollback()
    frappe.db.sql("delete from `tabSingles` where `doctype` = 'PARIS Settings' and `field` = 'piece_defect_pay'")
    row, sh = sheet_row()
    # sewing 100 good + 10 defective at 2 (defect: None until he chooses) + 50 of M1 at its own 3; ironing has no rate: 0, flagged; the rejected day counts nothing
    check("the_sheet_adds_the_approved_pieces", lambda: (row and row["piece_pay"] == 2 * 100 + 3 * 50 and row["salary"] == 0 and row["piece_no_rate"] == [OPS["iron"]]
                                                       and row["net"] == row["piece_pay"] and row["pieces_made"] == 180 and row["pieces_defective"] == 10, str(row)))
    set_defect(OWNER, "Half")
    row_h, _sh = sheet_row()
    check("a_defective_piece_as_the_owner_set_it", lambda: (row_h and row_h["piece_pay"] == 2 * (100 + 5) + 3 * 50, str(row_h)))
    frappe.db.rollback()
    check("the_sheet_totals_the_piece_pay", lambda: (sh["totals"]["piece_pay"] >= 350, str(sh["totals"])))
    # review #2: the owner turns the worker back to a monthly salary for this month: his approved days pay nothing, flagged, never both
    frappe.db.set_value("PARIS Pay Rate", frappe.get_all("PARIS Pay Rate", filters={"employee": E["piece"]}, pluck="name")[0], {"pay_mode": "Monthly", "monthly_salary": 1234},
                        update_modified=False)
    row_m, _sh = sheet_row()
    check("no_piece_pay_in_a_salary_month", lambda: (row_m and row_m["piece_pay"] == 0 and row_m["salary"] == 1234 and row_m.get("piece_mode_mismatch"), str(row_m)))
    frappe.db.rollback()
    jes = frappe.db.count("Journal Entry")
    sheet_row()
    check("the_sheet_still_posts_nothing", lambda: (frappe.db.count("Journal Entry") == jes, ""))
    check("the_monthly_worker_keeps_his_salary", lambda: (next(r for r in sh["rows"] if r["employee"] == E["monthly"])["salary"] == 4000, ""))
    check("the_accountant_reads_the_sheet", lambda: (bool(sheet_row(U["acc"])[0]), ""))
    check("the_manager_reads_the_days", lambda: (L1["name"] in as_user(U["boss"], lambda: frappe.get_list("PARIS Production Log", pluck="name")), ""))
    sees = as_user(U["sup"], lambda: frappe.get_list("PARIS Production Log", pluck="name"))
    _info(f"a supervisor linked to an employee record sees {len(sees)} production days in the desk list (ERPNext's user permission on Employee)")
    # CI run 52680623488: a supervisor linked to an Employee record sees, by ERPNext's own user permission on Employee, only days of that record
    # in the desk list (the program's calls are not affected); the reads are proved with the manager, who has no Employee record
    check("the_manager_reads_every_worker_s_days", lambda: (len(as_user(U["boss"], lambda: frappe.get_list("PARIS Production Log", pluck="name"))) >= 3, ""))
    check("a_branch_manager_reads_no_days", lambda: reads_none(U["mgr"], "PARIS Production Log"))
    check("a_system_manager_reads_no_rate_per_piece", lambda: reads_none(U["sysmgr"], "PARIS Piece Rate"))
    check("the_supervisor_reads_no_rate_per_piece", lambda: reads_none(U["sup"], "PARIS Piece Rate"))
    check("the_owner_reads_the_rates", lambda: (R2 in as_user(OWNER, lambda: frappe.get_list("PARIS Piece Rate", pluck="name")), ""))
    if OW.owner_account():
        for path in (f"/api/resource/PARIS Piece Rate/{R1}", f"/api/resource/PARIS Production Log/{L1['name']}", "/api/method/paris_erp.payroll.record_production"):
            check("d036_administrator_refused_" + path.split("/")[3].replace(".", "_").replace(" ", "_")[:30],
                  lambda path=path: refused(lambda: PY.refuse_request("Administrator", path, {}), "COMPANY_FIGURES"))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_piece_runtime", "exec"), {"__name__": "__paris_piece__"})

print("INFO paris_piece end of script", flush=True)
