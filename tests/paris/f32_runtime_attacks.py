"""F32 (D-086) staff attendance from the phone on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only,
TEST users with random passwords; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
Checks: HRMS presence recorded (evidence for docs/AGENT_STATUS.md); the owner-only branch check (Wi-Fi / IP range or GPS radius) with a reason,
logged before / after; check-in / out by the employee himself only (another employee, outside the branch, missing / spoofed coordinates,
poor accuracy, a client-sent time, a double check-in: all refused); one reading kept as pass + distance, never coordinates or the IP; a spoofed
X-Forwarded-For through the real proxy refused, with the real address as positive control; the record is written by the PARIS actions only
(edit, insert, delete, rename, share refused, no Version rows); scope (own record, own branch, never another branch); shifts per branch; late /
overtime; corrections with a reason by the manager of the branch only, never his own record, never in a closed month; the monthly sheet per
scope; the F33 contract branch_month_rates and the F5 / F16 merge points; D-097 per-person rules (Block, Ask); D-036.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import secrets
import socket

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, add_to_date, cint, get_datetime, getdate

SYS = "paris_f32"
DT = "PARIS Attendance"
BR = "PARIS Attendance Branch"
CL = "PARIS Attendance Close"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PW = {}
CENTER = (30.0444, 31.2357)
NEAR = (30.0448, 31.2358)        # about 45 m
FAR = (30.0534, 31.2357)         # about 1 km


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
        frappe.db.rollback()
        _out(name, False, _err(e))
        return False


def refused(fn, code=None):
    try:
        fn()
    except frappe.PermissionError as e:
        frappe.db.rollback()
        return (code is None or code in str(e)), _err(e)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return False, "not a PermissionError: " + _err(e)
    return False, "not refused"


def raises(fn, code=None):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        return (code is None or code in str(e)), _err(e)
    return False, "not refused"


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def make_user(key, roles):
    email = f"f32.{key}.{TAG}@example.com"
    pw = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"F32 {key}", "send_welcome_email": 0, "new_password": pw})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    PW[email] = pw
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST F32 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST F32 attendance profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_employee(key, user, joined):
    # the login is linked by the PARIS action (set_employee_branch), not on the Employee insert: ERPNext's Employee.on_update would give the
    # login the Employee role (refused for staff listed on a POS Profile, D-032) and a User Permission that hides the branch from a manager
    gender = (frappe.get_all("Gender", pluck="name", limit=1) or ["Male"])[0]
    e = frappe.get_doc({"doctype": "Employee", "first_name": f"F32 {key} {TAG}", "gender": gender, "date_of_birth": "1995-05-05",
                        "date_of_joining": str(joined), "company": COMPANY, "status": "Active"})
    e.insert(ignore_permissions=True)
    return e.name


def owner_rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST F32 rule for run {TAG} ({action} {decision})"})
        r.insert()
        return r.name
    return as_user(owner_user, mk)


def why(n):
    return f"TEST F32 run {TAG} reason number {n} {secrets.token_hex(3)} written for the check"


def punch(user, kind, **kw):
    from paris_erp import attendance as A
    fn = A.check_in if kind == "in" else A.check_out
    return as_user(user, lambda: fn(**kw))


def at(lat_lon, acc=15):
    return {"latitude": lat_lon[0], "longitude": lat_lon[1], "accuracy": acc}


def rec_of(emp, day):
    return frappe.db.get_value(DT, {"employee": emp, "att_date": day}, "*", as_dict=True)


def run():
    global TODAY
    from paris_erp import attendance as A
    from paris_erp import clock
    from paris_erp import owner as OW
    TODAY = clock.today()
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- HRMS presence: the evidence for the status doc
    apps = frappe.get_installed_apps()
    has = {dt: bool(frappe.db.exists("DocType", dt)) for dt in ("Attendance", "Employee Checkin", "Shift Type", "Salary Slip", "Employee Advance", "Employee")}
    _info(f"installed apps={','.join(apps)} doctypes={has} employee_module={frappe.db.get_value('DocType', 'Employee', 'module')}")
    check("hrms_presence_recorded", lambda: (True, f"apps={','.join(apps)} hrms_installed={'hrms' in apps} attendance_doctype={has['Attendance']} "
                                                   f"employee_checkin={has['Employee Checkin']} salary_slip={has['Salary Slip']}"))
    check("hrms_absent_so_paris_attendance_is_used", lambda: (("hrms" not in apps and not has["Attendance"]) == (A.hrms_attendance() is None),
                                                              f"hrms_attendance()={A.hrms_attendance()}"))
    check("erpnext_employee_doctype_present", lambda: (has["Employee"], ""))
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST F32 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    U = {"emp_a": make_user("empa", []), "emp_a2": make_user("empa2", []), "emp_b": make_user("empb", []), "stranger": make_user("strg", []),
         "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_a2": make_user("mgra2", ["PARIS Branch Manager"]),
         "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]), "acc": make_user("acc", ["Accounts Manager"]),
         "cashier": make_user("cash", ["PARIS Cashier"]), "sysmgr": make_user("sys", ["System Manager"]), "owner_t": make_user("ownr", ["System Manager"])}
    make_profile("A", wa, [U["cashier"], U["mgr_a"], U["mgr_a2"]], cust)
    make_profile("B", wb, [U["mgr_b"]], cust)
    joined = add_days(TODAY, -3)
    E = {k: make_employee(k, U[k], joined) for k in ("emp_a", "emp_a2", "emp_b", "mgr_a", "mgr_a2")}
    frappe.db.commit()
    OWNER = OW.owner_account() or "Administrator"
    _info(f"branches A={wa} B={wb} owner={'designated' if OW.owner_account() else 'Administrator'} employees={E}")
    # ---------------------------------------------------------------- employees on branches: the owner or the branch manager, never across branches
    check("non_manager_cannot_place_employee", lambda: refused(lambda: as_user(U["emp_a"], lambda: A.set_employee_branch(E["emp_a2"], wa, reason=why(1))),
                                                                "NOT_ALLOWED"))
    check("manager_b_cannot_place_into_branch_a", lambda: refused(lambda: as_user(U["mgr_b"], lambda: A.set_employee_branch(E["emp_a"], wa, reason=why(2))),
                                                                   "NOT_YOUR_BRANCH"))
    def owner_places():
        for k, b in (("emp_a", wa), ("emp_a2", wa), ("mgr_a", wa), ("mgr_a2", wa)):
            as_user(OWNER, lambda k=k, b=b: A.set_employee_branch(E[k], b, user_id=U[k], reason=why("p" + k)))
        as_user(U["mgr_b"], lambda: A.set_employee_branch(E["emp_b"], wb, user_id=U["emp_b"], reason=why("pb")))
        frappe.db.commit()
        return all(frappe.db.get_value("Employee", E[k], ["paris_branch", "user_id"]) == (b, U[k]) for k, b in
                   (("emp_a", wa), ("emp_a2", wa), ("mgr_a", wa), ("emp_b", wb))), ""
    check("owner_and_own_manager_place_employees", owner_places)
    check("manager_cannot_take_employee_of_other_branch", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.set_employee_branch(E["emp_b"], wa,
                                                                                                                                    reason=why(3))), "NOT_YOUR_BRANCH"))
    def employee_form_change(user, field, value):
        def go():
            d = frappe.get_doc("Employee", E["emp_a2"])
            d.set(field, value)
            d.flags.ignore_permissions = True
            d.save()
        return as_user(user, go)
    check("manager_cannot_link_his_login_to_another_employee", lambda: refused(lambda: employee_form_change(U["mgr_b"], "user_id", U["mgr_b"])))
    check("system_manager_cannot_relink_attendance_login_on_the_form", lambda: refused(lambda: employee_form_change(U["sysmgr"], "user_id", U["stranger"]),
                                                                                       "NOT_ALLOWED"))
    check("employee_branch_unchanged_after_refusals", lambda: (frappe.db.get_value("Employee", E["emp_a2"], ["paris_branch", "user_id"]) == (wa, U["emp_a2"]), ""))
    # ---------------------------------------------------------------- the owner's branch check (owner only, reason, logged)
    def set_loc(user, branch, **kw):
        args = {"method": "GPS Radius", "latitude": CENTER[0], "longitude": CENTER[1], "radius_m": 100, "reason": why("loc" + secrets.token_hex(2))}
        args.update(kw)
        return as_user(user, lambda: A.set_branch_location(branch, **args))
    check("system_manager_cannot_set_branch_check", lambda: refused(lambda: set_loc(U["sysmgr"], wa), "OWNER_ONLY"))
    check("manager_cannot_set_branch_check", lambda: refused(lambda: set_loc(U["mgr_a"], wa), "OWNER_ONLY"))
    def granted_location():
        owner_rule(OWNER, U["mgr_a2"], "ATT-LOCATION-SET", "Grant")
        frappe.db.commit()
        return refused(lambda: set_loc(U["mgr_a2"], wa), "OWNER_ONLY")
    check("owner_grant_rule_cannot_open_the_branch_check", granted_location)
    check("owner_branch_check_needs_reason", lambda: raises(lambda: set_loc(OWNER, wa, reason=""), "REASON"))
    check("owner_branch_check_too_wide_refused", lambda: raises(lambda: set_loc(OWNER, wa, radius_m=50000), "BAD_PAYLOAD"))
    check("owner_branch_ip_any_refused", lambda: raises(lambda: set_loc(OWNER, wb, method="IP Range", ip_ranges="0.0.0.0/0"), "BAD_PAYLOAD"))
    def owner_sets():
        set_loc(OWNER, wa)
        set_loc(OWNER, wb, method="IP Range", ip_ranges="203.0.113.0/24", latitude=None, longitude=None, radius_m=None)
        frappe.db.commit()
        return frappe.db.get_value(BR, wa, "method") == "GPS Radius" and frappe.db.get_value(BR, wb, "method") == "IP Range", ""
    check("owner_sets_branch_checks", owner_sets)
    check("branch_check_change_logged_before_after", lambda: (lambda rows: (bool(rows) and '"after"' in (rows[0].details or "") and '"before"' in (rows[0].details or ""),
                                                                            str(len(rows))))(
        frappe.get_all("PARIS Audit Log", filters={"reference_doctype": BR, "reference_name": wa, "event": "attendance_branch_check"},
                       fields=["details"], order_by="creation desc", limit=1)))
    check("branch_rule_cannot_be_edited_directly", lambda: refused(lambda: as_user(OWNER, lambda: frappe.client.set_value(BR, wa, "radius_m", 900))))
    def admin_rule_save():
        d = frappe.get_doc(BR, wa)
        d.radius_m = 900
        d.save(ignore_permissions=True)
    check("branch_rule_cannot_be_saved_even_by_administrator", lambda: refused(admin_rule_save, "ATT_LOCKED"))
    # ---------------------------------------------------------------- check-in: the employee himself, inside the branch, server time
    t0 = clock.now()
    r1 = {}
    def checkin_ok():
        r1.update(punch(U["emp_a"], "in", **at(NEAR)))
        frappe.db.commit()                   # a request commits; the refusals checked next roll the console's transaction back
        rec = rec_of(E["emp_a"], TODAY)
        ok = bool(rec) and rec.in_method == "GPS Radius" and 20 <= cint(rec.in_distance_m) <= 80 and abs((get_datetime(rec.check_in) - t0).total_seconds()) < 120
        return ok, f"{rec and rec.name} d={rec and rec.in_distance_m} at={rec and rec.check_in} now={t0}"
    check("checkin_inside_branch_passes", checkin_ok)
    def no_coordinates_kept():
        fields = [f.fieldname for f in frappe.get_meta(DT).fields]
        bad = [f for f in fields if any(w in f for w in ("latitude", "longitude", "lat_", "lon_", "ip_", "_ip", "location", "accuracy"))]
        rec = rec_of(E["emp_a"], TODAY) or {}
        vals = " ".join(str(v) for v in rec.values())
        return not bad and str(NEAR[0]) not in vals and str(NEAR[1]) not in vals, f"fields={bad}"
    check("record_keeps_pass_and_distance_only", no_coordinates_kept)
    check("double_checkin_refused", lambda: raises(lambda: punch(U["emp_a"], "in", **at(NEAR)), "ALREADY"))
    check("checkin_for_another_employee_refused", lambda: refused(lambda: punch(U["emp_a2"], "in", employee=E["emp_a"], **at(NEAR)), "NOT_YOURSELF"))
    check("checkin_for_another_employee_left_no_record", lambda: (not rec_of(E["emp_a2"], TODAY), ""))
    check("client_sent_time_refused", lambda: refused(lambda: punch(U["emp_a2"], "in", time="2026-01-01 08:00:00", **at(NEAR)), "CLIENT_TIME"))
    check("client_sent_check_in_refused", lambda: refused(lambda: punch(U["emp_a2"], "in", check_in=str(add_days(TODAY, -1)) + " 08:00:00", **at(NEAR)),
                                                          "CLIENT_TIME"))
    check("checkin_outside_branch_refused", lambda: refused(lambda: punch(U["emp_a2"], "in", **at(FAR)), "OUTSIDE"))
    check("checkin_missing_coordinates_refused", lambda: refused(lambda: punch(U["emp_a2"], "in"), "NO_LOCATION"))
    for nm, kw in (("text", {"latitude": "abc", "longitude": "31.2", "accuracy": 10}), ("out_of_range", {"latitude": 200, "longitude": 31.2, "accuracy": 10}),
                   ("null_island", {"latitude": 0, "longitude": 0, "accuracy": 10}), ("nan", {"latitude": "nan", "longitude": 31.2, "accuracy": 10})):
        check(f"checkin_spoofed_coordinates_{nm}_refused", lambda kw=kw: refused(lambda: punch(U["emp_a2"], "in", **kw), "BAD_LOCATION"))
    check("checkin_poor_accuracy_refused", lambda: refused(lambda: punch(U["emp_a2"], "in", **at(NEAR, acc=5000)), "LOW_ACCURACY"))
    check("refused_attempts_left_no_record", lambda: (not rec_of(E["emp_a2"], TODAY), ""))
    check("user_without_employee_refused", lambda: refused(lambda: punch(U["stranger"], "in", **at(NEAR)), "NO_EMPLOYEE"))
    check("ip_branch_without_network_refused_in_console", lambda: refused(lambda: punch(U["emp_b"], "in", **at(CENTER)), "OUTSIDE_NETWORK"))
    # ---------------------------------------------------------------- through the real proxy: a forged X-Forwarded-For does not pass, the real address does
    def http_checkin(user, xff):
        import requests
        s = requests.Session()
        base_url = "http://frontend:8080"
        s.post(base_url + "/api/method/login", data={"usr": user, "pwd": PW[user]}, headers={"X-Forwarded-For": xff} if xff else {},
               timeout=60).raise_for_status()
        r = s.post(base_url + "/api/method/paris_erp.attendance.check_in", data={}, headers={"X-Forwarded-For": xff} if xff else {}, timeout=60)
        return r.status_code, r.text[:400]
    my_ip = None
    try:
        my_ip = socket.gethostbyname(socket.gethostname())
    except Exception as e:  # noqa: BLE001
        _info(f"own address unknown: {_err(e)}")
    def forged():
        st, body = http_checkin(U["emp_b"], "203.0.113.9")
        frappe.db.rollback()
        return st == 403 and "OUTSIDE_NETWORK" in body and not rec_of(E["emp_b"], TODAY), f"{st} {body[:160]}"
    check("http_forged_forwarded_for_refused", forged)
    def frappe_ip_evidence():
        frappe.db.rollback()
        row = frappe.get_all("Activity Log", filters={"user": U["emp_b"], "operation": "Login"}, fields=["ip_address"], order_by="creation desc", limit=1)
        msg = (f"frappe request_ip of the forged login (Activity Log) = {row and row[0].ip_address} (forged 203.0.113.9; real {my_ip}): "
               f"{'CLIENT-CONTROLLED' if row and row[0].ip_address == '203.0.113.9' else 'not client-controlled'}")
        _info(msg)
        return True, msg
    check("frappe_request_ip_evidence_recorded", frappe_ip_evidence)
    def real_ip():
        set_loc(OWNER, wb, method="IP Range", ip_ranges=f"{my_ip}/32", latitude=None, longitude=None, radius_m=None)
        frappe.db.commit()
        st, body = http_checkin(U["emp_b"], "203.0.113.9")
        frappe.db.rollback()
        rec = rec_of(E["emp_b"], TODAY)
        return st == 200 and bool(rec) and rec.in_method == "IP Range" and rec.in_distance_m in (None, 0), f"{st} {body[:160]}"
    if my_ip:
        check("http_real_address_in_range_passes_positive_control", real_ip)
    # ---------------------------------------------------------------- D-097: the owner blocks or asks per person
    def block_then_unblock():
        name = owner_rule(OWNER, U["emp_a2"], "ATT-SELF", "Block")
        frappe.db.commit()
        try:
            return refused(lambda: punch(U["emp_a2"], "in", **at(NEAR)), "NOT_ALLOWED")
        finally:
            as_user(OWNER, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))
            frappe.db.commit()
    check("owner_block_rule_stops_checkin", block_then_unblock)
    check("employee_a2_checks_in_positive_control", lambda: (bool(punch(U["emp_a2"], "in", **at(NEAR)).get("name")), ""))
    check("mgr_a_checks_in_positive_control", lambda: (bool(punch(U["mgr_a"], "in", **at(NEAR)).get("name")), ""))
    frappe.db.commit()
    # ---------------------------------------------------------------- check-out
    check("checkout_passes", lambda: (lambda r: (bool(r.get("check_out")) and bool(rec_of(E["emp_a"], TODAY).check_out), str(r)))(
        punch(U["emp_a"], "out", **at(NEAR))))
    check("second_checkout_refused", lambda: raises(lambda: punch(U["emp_a"], "out", **at(NEAR)), "NO_OPEN"))
    check("checkout_outside_refused", lambda: refused(lambda: punch(U["emp_a2"], "out", **at(FAR)), "OUTSIDE"))
    frappe.db.commit()
    # ---------------------------------------------------------------- the record is written by the PARIS actions only
    rec_a = rec_of(E["emp_a"], TODAY).name
    check("employee_cannot_edit_his_record", lambda: refused(lambda: as_user(U["emp_a"], lambda: frappe.client.set_value(DT, rec_a, "check_in",
                                                                                                                         str(TODAY) + " 07:00:00"))))
    check("manager_cannot_edit_record_directly", lambda: refused(lambda: as_user(U["mgr_a"], lambda: frappe.client.set_value(DT, rec_a, "late_minutes", 0))))
    def admin_save():
        d = frappe.get_doc(DT, rec_a)
        d.check_in = str(TODAY) + " 06:00:00"
        d.save(ignore_permissions=True)
    check("administrator_cannot_edit_record_directly", lambda: refused(admin_save, "ATT_LOCKED"))
    check("client_insert_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: frappe.client.insert({
        "doctype": DT, "employee": E["emp_a2"], "att_date": str(add_days(TODAY, -2)), "check_in": str(add_days(TODAY, -2)) + " 09:00:00",
        "branch": wa}))))
    check("delete_refused", lambda: refused(lambda: frappe.delete_doc(DT, rec_a, ignore_permissions=True), "ATT_LOCKED"))
    check("rename_refused", lambda: (lambda r: (r[0] and frappe.db.exists(DT, rec_a), r[1]))(raises(lambda: frappe.rename_doc(DT, rec_a, rec_a + "X", force=True))))
    def share():
        frappe.get_doc({"doctype": "DocShare", "share_doctype": DT, "share_name": rec_a, "user": U["mgr_b"], "read": 1}).insert(ignore_permissions=True)
    check("share_refused", lambda: refused(share, "ATT_NO_SHARE"))
    check("no_version_rows", lambda: (not frappe.get_all("Version", filters={"ref_doctype": DT, "docname": rec_a}), ""))
    # ---------------------------------------------------------------- scope
    rec_a2 = rec_of(E["emp_a2"], TODAY).name
    check("employee_reads_his_own_record", lambda: as_user(U["emp_a"], lambda: (frappe.client.get(DT, rec_a)["name"] == rec_a, "")))
    check("employee_cannot_read_colleague", lambda: as_user(U["emp_a"], lambda: refused(lambda: frappe.client.get(DT, rec_a2))))
    check("employee_list_has_only_his_own", lambda: as_user(U["emp_a"], lambda: (lambda n: (n == {E["emp_a"]}, str(n)))(
        set(frappe.get_list(DT, pluck="employee")))))
    check("manager_reads_own_branch", lambda: as_user(U["mgr_a"], lambda: (bool(frappe.get_list(DT, filters={"name": rec_a2})), "")))
    check("other_branch_manager_cannot_read", lambda: as_user(U["mgr_b"], lambda: refused(lambda: frappe.client.get(DT, rec_a))))
    check("other_branch_manager_list_has_none", lambda: as_user(U["mgr_b"], lambda: (not frappe.get_list(DT, filters={"branch": wa}), "")))
    check("cashier_reads_nothing", lambda: as_user(U["cashier"], lambda: (not frappe.get_list(DT), "")))
    # ---------------------------------------------------------------- shifts per branch
    check("employee_cannot_set_shift", lambda: refused(lambda: as_user(U["emp_a"], lambda: A.set_branch_shift(wa, "10:00", "22:00", 10, "", reason=why(5))),
                                                       "NOT_ALLOWED"))
    check("manager_cannot_set_other_branch_shift", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.set_branch_shift(wb, "10:00", "22:00", 10, "",
                                                                                                                          reason=why(6))), "NOT_YOUR_BRANCH"))
    check("bad_shift_refused", lambda: raises(lambda: as_user(U["mgr_a"], lambda: A.set_branch_shift(wa, "26:00", "22:00", 10, "", reason=why(7))),
                                              "BAD_PAYLOAD"))
    now = clock.now()
    start = (now - __import__("datetime").timedelta(minutes=40)).strftime("%H:%M")
    end = (now + __import__("datetime").timedelta(hours=8)).strftime("%H:%M")
    check("manager_sets_own_branch_shift", lambda: (as_user(U["mgr_a"], lambda: A.set_branch_shift(wa, start, end, 5, "", reason=why(8))) and
                                                    str(frappe.db.get_value(BR, wa, "shift_start")).zfill(8)[:5] == start, start))
    check("employee_cannot_change_branch_check_through_shift", lambda: (frappe.db.get_value(BR, wa, "radius_m") == 100, ""))
    # late: the shift began 40 minutes ago (5 minutes grace): a check-in now is about 40 minutes late
    if 1 <= now.hour <= 21:
        check("late_minutes_from_server_time", lambda: (lambda r: (35 <= cint(r.get("late_minutes")) <= 45, str(r)))(punch(U["mgr_a2"], "in", **at(NEAR))))
    else:
        _info("late check skipped near midnight (shift would cross the day)")
    frappe.db.commit()
    # ---------------------------------------------------------------- corrections: the manager of the branch, a reason, never his own record
    y = add_days(TODAY, -1)
    def corr(user, emp, day, ci, co, reason):
        return as_user(user, lambda: A.correct_day(emp, str(day), check_in=ci, check_out=co, reason=reason))
    yi, yo = f"{y} 10:05:00", f"{y} 21:00:00"
    check("correction_without_reason_refused", lambda: raises(lambda: corr(U["mgr_a"], E["emp_a2"], y, yi, yo, ""), "REASON"))
    check("correction_placeholder_reason_refused", lambda: raises(lambda: corr(U["mgr_a"], E["emp_a2"], y, yi, yo, "test test test"), "REASON"))
    check("correction_by_other_branch_manager_refused", lambda: refused(lambda: corr(U["mgr_b"], E["emp_a2"], y, yi, yo, why(9)), "NOT_YOUR_BRANCH"))
    check("correction_of_own_record_refused", lambda: refused(lambda: corr(U["mgr_a"], E["mgr_a"], y, yi, yo, why(10)), "SELF"))
    check("correction_by_employee_refused", lambda: refused(lambda: corr(U["emp_a"], E["emp_a2"], y, yi, yo, why(11)), "NOT_ALLOWED"))
    check("correction_future_refused", lambda: raises(lambda: corr(U["mgr_a"], E["emp_a2"], add_days(TODAY, 1), f"{add_days(TODAY, 1)} 10:00:00", None,
                                                                   why(12)), "BAD_PAYLOAD"))
    check("correction_in_past_day_with_reason_passes", lambda: (lambda r: (bool(rec_of(E["emp_a2"], y)) and cint(rec_of(E["emp_a2"], y).corrected) == 1, str(r)))(
        corr(U["mgr_a"], E["emp_a2"], y, yi, yo, why(13))))
    frappe.db.commit()
    check("correction_logged_before_after", lambda: (lambda rows: (bool(rows) and '"before"' in (rows[0].details or "") and '"after"' in (rows[0].details or ""),
                                                                   str(len(rows))))(
        frappe.get_all("PARIS Audit Log", filters={"reference_doctype": DT, "event": "attendance_corrected"}, fields=["details"], limit=1)))
    check("correction_owner_whatsapp_queued_pending", lambda: (lambda m: (bool(m) and all(x.status == "Pending" for x in m), str(len(m))))(
        frappe.get_all("PARIS WhatsApp Message", filters={"message": ["like", f"%{E['emp_a2']}%"]}, fields=["status"])))
    def ask_rule():
        name = owner_rule(OWNER, U["mgr_a2"], "ATT-CORRECT", "Ask")
        frappe.db.commit()
        frappe.flags.in_test = True          # the owner's alert is written at the end of a request; no background job from the console
        try:
            return refused(lambda: corr(U["mgr_a2"], E["emp_a"], y, yi, yo, why(14)), "ASK_OWNER")
        finally:
            frappe.flags.in_test = False
            frappe.local.paris_permission_asks = []
            as_user(OWNER, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))
            frappe.db.commit()
    check("owner_ask_rule_holds_correction", ask_rule)
    check("other_manager_of_branch_corrects_positive_control", lambda: (bool(corr(U["mgr_a2"], E["mgr_a"], y, yi, yo, why(15))), ""))
    frappe.db.commit()
    # ---------------------------------------------------------------- the month is approved (closed): no correction after it
    prev_month = str(add_days(getdate(f"{TODAY.year}-{TODAY.month:02d}-01"), -1))[:7]
    pday = add_days(getdate(f"{TODAY.year}-{TODAY.month:02d}-01"), -1)
    check("manager_cannot_close_month", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.close_month(wa, prev_month, reason=why(16))), "NOT_ALLOWED"))
    check("current_month_cannot_be_closed", lambda: raises(lambda: as_user(U["acc"], lambda: A.close_month(wa, str(TODAY)[:7], reason=why(17))), "BAD_PAYLOAD"))
    check("accountant_closes_previous_month", lambda: (bool(as_user(U["acc"], lambda: A.close_month(wa, prev_month, reason=why(18)))), prev_month))
    frappe.db.commit()
    check("correction_in_closed_month_refused", lambda: refused(lambda: corr(U["mgr_a"], E["emp_a2"], pday, f"{pday} 10:00:00", f"{pday} 18:00:00", why(19)),
                                                                "MONTH_CLOSED"))
    check("closing_twice_refused", lambda: raises(lambda: as_user(U["acc"], lambda: A.close_month(wa, prev_month, reason=why(20))), "ALREADY"))
    # ---------------------------------------------------------------- the monthly sheet, per scope
    month = str(TODAY)[:7]
    def sheet(user, **kw):
        return as_user(user, lambda: A.month_sheet(month=month, **kw))
    def emps(res):
        return {r["employee"] for r in res["rows"]}
    check("owner_sheet_has_both_branches", lambda: (lambda s: ({E["emp_a"], E["emp_b"]} <= emps(s), str(len(s["rows"]))))(sheet(OWNER)))
    check("manager_sheet_own_branch_only", lambda: (lambda s: (E["emp_a"] in emps(s) and E["emp_b"] not in emps(s), str(sorted(emps(s)))))(sheet(U["mgr_a"])))
    check("manager_sheet_other_branch_refused", lambda: refused(lambda: sheet(U["mgr_a"], branch=wb), "NOT_YOUR_BRANCH"))
    check("employee_sheet_only_himself", lambda: (lambda s: (emps(s) == {E["emp_a"]}, str(emps(s))))(sheet(U["emp_a"])))
    check("cashier_without_employee_sheet_refused", lambda: refused(lambda: sheet(U["cashier"]), "NOT_ALLOWED"))
    def figures():
        s = sheet(OWNER)
        row = [r for r in s["rows"] if r["employee"] == E["emp_a"]][0]
        keys = {"scheduled_days", "present_days", "absent_days", "late_days", "late_minutes", "overtime_minutes", "worked_minutes", "rate", "branch"}
        return keys <= set(row) and row["present_days"] >= 1, str({k: row.get(k) for k in sorted(keys)})
    check("sheet_row_has_payroll_figures", figures)
    if TODAY.day > 3:
        check("absent_days_counted", lambda: (lambda r: (r["absent_days"] >= 1, str(r)))(
            [x for x in sheet(OWNER)["rows"] if x["employee"] == E["emp_a"]][0]))
    # ---------------------------------------------------------------- merge points: F33, F5, F16, payroll
    from paris_erp import attendance as A2
    def f33():
        first = getdate(f"{TODAY.year}-{TODAY.month:02d}-01")
        got = A2.branch_month_rates([wa, wb, f"TEST NO BRANCH {TAG}"], first, TODAY)
        ok = (set(got) == {wa, wb, f"TEST NO BRANCH {TAG}"} and got[f"TEST NO BRANCH {TAG}"] is None
              and all(v is None or (isinstance(v, float) and 0 <= v <= 100) for v in got.values()) and got[wa] is not None)
        return ok, str(got)
    check("f33_contract_branch_month_rates", f33)
    try:
        from paris_erp import branch_rank as RK
        check("f33_detects_the_source", lambda: (RK.attendance_source() is not None, ""))
    except ImportError:
        _info("F33 branch_rank not on this branch (merge point only)")
    check("f5_f16_employee_month", lambda: (lambda r: (r["employee"] == E["emp_a"] and r["user_id"] == U["emp_a"] and "absent_days" in r, str(r)))(
        A2.employee_month(E["emp_a"], month)))
    check("month_rows_by_branch", lambda: (lambda rows: (all(r["branch"] == wb for r in rows) and E["emp_b"] in {r["employee"] for r in rows}, str(len(rows))))(
        A2.month_rows(month, branches=[wb])))
    check("my_status_for_the_phone_page", lambda: as_user(U["emp_a"], lambda: (lambda s: (s["employee"] == E["emp_a"] and s["method"] == "GPS Radius" and
                                                                                       bool(s["today"]["check_in"]) and "latitude" not in s, str(s)[:200]))(A.my_status())))
    # ---------------------------------------------------------------- D-036: a non-owner System Manager with an owner designated
    had_owner = OW.owner_account()
    try:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()                   # the refusals below roll back: the designation must survive them
        check("d036_owner_designated_for_this_block", lambda: (bool(OW.owner_account()), ""))
        check("d036_system_manager_refused_chain_sheet", lambda: refused(lambda: as_user(U["sysmgr"], lambda: A.month_sheet(month=month)), "COMPANY_FIGURES"))
        check("d036_system_manager_list_empty", lambda: as_user(U["sysmgr"], lambda: (not frappe.get_list(DT), "")))
        check("d036_owner_reads_sheet_positive_control", lambda: as_user(OW.owner_account(), lambda: (bool(A.month_sheet(month=month)["rows"]), "")))
        check("d036_accountant_reads_sheet_positive_control", lambda: as_user(U["acc"], lambda: (bool(A.month_sheet(month=month)["rows"]), "")))
        from paris_erp import stepup
        if as_user(OW.owner_account(), lambda: stepup.needed()):
            check("owner_branch_check_needs_step_up", lambda: refused(lambda: set_loc(OW.owner_account(), wa), "STEP_UP"))
        else:
            _info("step-up not required on this site: the step-up refusal is not exercised")
    finally:
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()


TODAY = None
try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_f32_runtime", "exec"), {"__name__": "__paris_f32__"})

print("INFO paris_f32 end of script", flush=True)
