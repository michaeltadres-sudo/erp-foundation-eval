"""D-143 (owner, 25 Dec 2026, «آه، امشي على كده»): PAGES PER ROLE, EACH PERSON ON HIS OWN BRANCH ONLY, REFUSED ON THE SERVER (not only hidden).

  branch manager: daily report, damaged goods, month close, his branch's ranking card, attendance;
  accountant: damaged goods, month close, attendance (his branch reach stays as today: the accounts roles see every branch until the owner answers);
  cashier and salesperson: their own attendance only.
What must hold (CHECK d143 <name>=PASS|FAIL): each screen opens exactly these pages among the ones tried, and the server's route guard refuses the
rest; each page's own server answers the branch manager for his branch and refuses another branch's data; the cashier and the salesperson are
refused every figure page and see their own attendance. Fake data only (two TEST branches, TEST users and employees). Script shape: one raw string
run by exec() in a fresh namespace."""
SRC = r'''
import re
import secrets

import frappe

SYS = "d143"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
ITEMS = []
SETTINGS_KEYS = ("owner_account",)


def _clean(s, n=400):
    return re.sub(r"\s+", " ", str(s or "")).replace("=", ":").replace("Traceback", "Tb")[:n]


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {_clean(detail)}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        msg = " ".join(log)
    return f"{type(e).__name__}: {msg[:300]}".replace("\n", " ")


def _code(text):
    m = re.search(r"\[([A-Z][A-Z0-9_]{2,})\]", text or "")
    return m.group(1) if m else None


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def attempt(user, fn):
    """(ok, result or error text); the transaction is rolled back after a refusal."""
    try:
        r = as_user(user, fn)
        frappe.db.commit()
        return True, r
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        frappe.local.message_log = []
        return False, _err(e)


def make_user(key, roles):
    u = frappe.get_doc({"doctype": "User", "email": f"d143.{key}.{TAG}@example.com", "first_name": f"D143 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return u.name


def set_setting(field, value):
    frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (field,))
    if value is not None:
        frappe.db.sql("insert into `tabSingles` (doctype, field, value) values ('PARIS Settings', %s, %s)", (field, str(value)))
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()


def run():
    frappe.set_user("Administrator")
    raw = {k: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (k,)) for k in SETTINGS_KEYS}
    try:
        _run()
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback()
        for k, v in raw.items():
            set_setting(k, v[0][0] if v else None)
        try:
            for code in ITEMS:
                frappe.db.set_value("Item", code, "disabled", 1, update_modified=False)
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"items not disabled: {_err(e)}")
        _info("settings restored, items disabled")


def _run():
    from paris_erp import attendance as AT
    from paris_erp import branch_rank as BR
    from paris_erp import daily_report as DR
    from paris_erp import damaged as DM
    from paris_erp import month_close as MC
    from paris_erp import owner as OW
    from paris_erp import role_screens as RS
    from paris_erp import role_screens_logic as L

    ROLES_OWNER = ["System Manager", "Accounts Manager", "Sales Manager", "Sales Master Manager", "Stock Manager", "Purchase Manager",
                   "Purchase Master Manager", "Item Manager", "PARIS Owner"]
    had_owner = OW.owner_account()
    BMA = make_user("bma", ["PARIS Branch Manager", "PARIS Cashier"])
    BMB = make_user("bmb", ["PARIS Branch Manager", "PARIS Cashier"])
    CA = make_user("cash", ["PARIS Cashier"])
    CB = make_user("cashb", ["PARIS Cashier"])
    ACC = make_user("acc", ["Accounts User"])
    SPU = make_user("sp", ["PARIS Salesperson"]) if frappe.db.exists("Role", "PARIS Salesperson") else None
    if not had_owner:
        owner = make_user("owner", ROLES_OWNER)
        frappe.db.commit()
        set_setting("owner_account", owner)
    frappe.db.commit()
    OWNER = OW.owner_account()

    comp = frappe.get_doc("Company", COMPANY)
    cur = comp.default_currency or "EGP"
    PL = frappe.get_doc({"doctype": "Price List", "price_list_name": f"TEST D143 {TAG}", "selling": 1, "currency": cur}).insert(ignore_permissions=True).name
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    walkin = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST D143 walkin {TAG}", "customer_type": "Individual",
                             "customer_group": base.customer_group, "territory": base.territory}).insert(ignore_permissions=True).name
    WA = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"D143 WA {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    WB = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"D143 WB {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")

    def make_profile(key, wh, users):
        def go():
            p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST D143 {key} {TAG}", "company": COMPANY, "customer": walkin, "warehouse": wh,
                                "currency": cur, "selling_price_list": PL, "write_off_account": comp.write_off_account,
                                "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                                "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                                "applicable_for_users": [{"user": u, "default": 0} for u in users], "paris_cash_move_cap": 503,
                                "paris_max_discount_percent": 10, "paris_max_discount_percent_manager": 20,
                                "paris_limit_change_reason": f"TEST D143 pages per role profile {key} for the runtime run {TAG}"})
            p.insert(ignore_permissions=True)
            return p.name
        return as_user(OWNER, go)
    make_profile("PA", WA, [CA, BMA])
    make_profile("PB", WB, [CB, BMB])
    frappe.db.commit()

    # employees for the attendance of the till staff (fake people)
    def make_employee(user, branch, key):
        if not frappe.get_meta("Employee").has_field("paris_branch"):
            return None
        e = frappe.get_doc({"doctype": "Employee", "first_name": f"TEST D143 {key} {TAG}", "company": COMPANY, "gender": "Male",
                            "date_of_birth": "1990-01-01", "date_of_joining": "2025-01-01", "status": "Active", "user_id": user, "paris_branch": branch})
        e.flags.ignore_permissions = True
        e.insert()
        return e.name
    EMP = {}
    for u, b, k in ((CA, WA, "ca"), (CB, WB, "cb"), (SPU, WA, "sp"), (BMA, WA, "bma")):
        if u:
            try:
                EMP[k] = make_employee(u, b, k)
                frappe.db.commit()          # D-072 (29 Dec, run 52551692542): a later refused employee's rollback no longer undoes this one
            except Exception as e:  # noqa: BLE001
                frappe.db.rollback()
                _info(f"employee for {k} not made: {_err(e)}")
    frappe.db.commit()

    # ---------------------------------------------------------------- the pages each simple screen opens (role_screens, the server's guard)
    PAGES = ("paris-daily-report", "paris-damaged", "paris-month-close", "paris-branch-rank", "paris-attendance", "paris-campaigns",
             "paris-morning-summary")
    WANT = {"BMA": {"paris-daily-report", "paris-damaged", "paris-month-close", "paris-branch-rank", "paris-attendance"},
            "ACC": {"paris-damaged", "paris-month-close", "paris-attendance"}, "CA": {"paris-attendance"}, "SPU": {"paris-attendance"}}
    PEOPLE = {"BMA": BMA, "ACC": ACC, "CA": CA, "SPU": SPU}
    for key, user in PEOPLE.items():
        if not user:
            _info(f"{key}: role missing on this site, not tried")
            continue
        h = RS.held(user)
        got = {p for p in PAGES if L.page_allowed(h, p)}
        _out(f"pages_{key}_open_exactly_the_owner_list", got == WANT[key], f"held={h} got={sorted(got)}")

        def route(p):
            try:
                as_user(user, lambda: RS.request_rule(user, f"/desk/{p}", {}))
                return True
            except Exception:  # noqa: BLE001
                frappe.local.message_log = []
                return False
        closed = [p for p in PAGES if p not in WANT[key] and route(p)]
        _out(f"pages_{key}_server_refuses_the_rest", not closed, f"opened={closed}")

    # ---------------------------------------------------------------- each page's own server: own branch yes, another branch no
    def tries(user, fn):
        ok, r = attempt(user, fn)
        return ok, r

    ok, r = tries(BMA, lambda: DR.get_daily_report(None, WA))
    _out("bm_daily_report_own_branch", ok, str(r)[:160] if not ok else "")
    ok, r = tries(BMA, lambda: DR.get_daily_report(None, WB))
    _out("bm_daily_report_other_branch_refused", not ok, str(r)[:160])
    ok, r = tries(BMA, lambda: DR.get_daily_report(None, None))
    _out("bm_daily_report_all_shows_only_his", ok and [b.get("branch") for b in r.get("branches", [])] == [WA], str([b.get("branch") for b in (r.get("branches", []) if ok else [])]))
    ok, r = tries(BMA, lambda: BR.get_ranking(None, WB))
    _out("bm_ranking_other_branch_refused", not ok, str(r)[:160])
    ok, r = tries(BMA, lambda: BR.get_ranking())
    rows = (r.get("rows") or r.get("branches") or []) if ok and isinstance(r, dict) else []
    _out("bm_ranking_only_his_card", ok and [x.get("branch") for x in rows] == [WA], f"ok={ok} rows={[x.get('branch') for x in rows]} {str(r)[:120] if not ok else ''}")
    from paris_erp import branch_rank_logic as BRL
    leaked = sorted({k for x in rows for k in x if k in BRL.COST_KEYS or k in ("score", "points")} | ({"chain_summary"} if ok and "chain_summary" in r else set()))
    _out("bm_ranking_card_has_no_cost_score_or_points", ok and bool(rows) and not leaked, f"leaked={leaked}")
    ok, r = tries(BMA, lambda: DM.list_lots(None, WB))
    _out("bm_damaged_other_branch_refused", not ok, str(r)[:160])
    ok, r = tries(BMA, lambda: DM.list_lots(None, WA))
    _out("bm_damaged_own_branch", ok, str(r)[:160] if not ok else "")
    _out("bm_damaged_no_values", ok and not r.get("values_shown"), f"values_shown={r.get('values_shown') if ok else r}")
    ok, r = tries(BMA, lambda: DM.monthly_report())
    _out("bm_damaged_month_report_only_his", ok and r.get("branches") == [WA], str(r.get("branches") if ok else r)[:160])
    ok, r = tries(BMA, lambda: DM.record("TEST-NONE", 1, WB, "TEST D143 a damaged piece of the other branch", ""))
    _out("bm_damaged_record_other_branch_refused", not ok and ("NOT_YOUR_BRANCH" in r or "PermissionError" in r), str(r)[:160])
    ok, r = tries(BMA, lambda: AT.month_sheet(None, WB))
    _out("bm_attendance_other_branch_refused", not ok, str(r)[:160])
    ok, r = tries(BMA, lambda: AT.month_sheet(None, WA))
    _out("bm_attendance_own_branch", ok and all(x.get("branch") == WA for x in r.get("rows", [])) and (not EMP.get("ca") or EMP["ca"] in [x.get("employee") for x in r.get("rows", [])]),
         str([(x.get("employee"), x.get("branch")) for x in r.get("rows", [])] if ok else r)[:200])
    today = frappe.utils.nowdate()
    for key in ("cb", "bma"):
        if EMP.get(key):
            ok, r = tries(BMA, lambda: AT.correct_day(EMP[key], today, f"{today} 09:00:00", f"{today} 17:00:00", "TEST D143 correcting a day out of his reach"))
            _out(f"bm_attendance_correct_day_{'other_branch' if key == 'cb' else 'his_own'}_refused", not ok, str(r)[:160])
    ok, r = tries(BMA, lambda: AT.set_branch_shift(WB, "09:00", "17:00", reason="TEST D143 changing another branch's shift"))
    _out("bm_attendance_other_branch_shift_refused", not ok, str(r)[:160])
    ok, r = tries(BMA, lambda: MC.checklist())
    _out("bm_month_close_opens", ok, str(r)[:160] if not ok else "")
    _out("bm_month_close_no_other_branch_row", ok and WB not in str(r), "WB named" if ok and WB in str(r) else "")
    # Gemini review of group A part 1 (1 Jan 2027), claim 3: the check above also passed on an answer that names no branch at all. Now a draft
    # stock entry of this month sits in EACH branch: the owner must see both (the data is there), then the branch manager his own and not the other.
    month = frappe.utils.nowdate()[:7]

    def named_branches(res):
        out = set()
        for co in (res or {}).get("companies") or []:
            for line in co.get("lines") or []:
                out.update(x.get("branch") for x in line.get("by_branch") or [] if x.get("branch"))
        return out
    drafts = []
    try:
        items = frappe.get_all("Item Price", filters={"price_list": "TEST RETAIL", "price_list_rate": [">", 0]}, pluck="item_code",
                               order_by="item_code asc", limit=20)
        code = [i for i in items if frappe.db.get_value("Item", i, "has_variants") == 0 and not frappe.db.get_value("Item", i, "disabled")][0]
        for wh in (WA, WB):
            x = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": COMPANY, "posting_date": frappe.utils.nowdate(),
                                "set_posting_time": 1, "to_warehouse": wh, "items": [{"item_code": code, "qty": 1, "t_warehouse": wh, "basic_rate": 10, "cost_center": comp.cost_center}]})
            x.insert(ignore_permissions=True)
            drafts.append(x.name)
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"month close drafts not made: {_err(e)}")
    _out("month_close_test_drafts_made_in_both_branches", len(drafts) == 2, f"made={drafts}")
    ok, r = tries(OWNER, lambda: MC.checklist(month))
    seen = named_branches(r) if ok else set()
    _out("owner_month_close_names_both_branches", ok and {WA, WB} <= seen, str(r)[:160] if not ok else f"named={sorted(seen & {WA, WB})}")
    ok, r = tries(BMA, lambda: MC.checklist(month))
    seen = named_branches(r) if ok else set()
    _out("bm_month_close_names_his_own_branch", ok and WA in seen, str(r)[:160] if not ok else f"named={sorted(seen)}")
    _out("bm_month_close_other_branch_absent_with_data_there", ok and WA in seen and WB not in seen and WB not in str(r),
         str(r)[:160] if not ok else f"named={sorted(seen)}")
    for n in drafts:
        try:
            frappe.delete_doc("Stock Entry", n, ignore_permissions=True, force=True)
        except Exception as e:  # noqa: BLE001
            _info(f"draft {n} not deleted: {_err(e)}")
    frappe.db.commit()
    ok, r = tries(BMA, lambda: MC.close_month(frappe.utils.nowdate()[:7], COMPANY))
    _out("bm_month_close_close_refused", not ok, str(r)[:160])
    # the accountant: the three pages answer (his reach stays chain-wide until the owner answers, D-143 open question)
    for name, fn in (("damaged", lambda: DM.list_lots()), ("month_close", lambda: MC.checklist()), ("attendance", lambda: AT.month_sheet(None, None))):
        ok, r = tries(ACC, fn)
        _out(f"ACC_{name}_opens", ok, str(r)[:160] if not ok else "")

    for key in ("CA", "SPU"):
        user = PEOPLE[key]
        if not user:
            continue
        for name, fn in (("daily_report", lambda: DR.get_daily_report(None, None)), ("ranking", lambda: BR.get_ranking()),
                         ("damaged", lambda: DM.list_lots()), ("month_close", lambda: MC.checklist()), ("attendance_sheet_other", lambda: AT.month_sheet(None, WB))):
            ok, r = tries(user, fn)
            _out(f"{key}_{name}_refused", not ok, str(r)[:140] if ok else "")
        ok, r = tries(user, lambda: AT.my_status())
        ek = "ca" if key == "CA" else "sp"
        _out(f"{key}_own_attendance_opens", ok and (r.get("branch") == WA if EMP.get(ek) else r.get("branch") in (WA, None)), str(r)[:160])
        if EMP.get(ek):
            ok, r = tries(user, lambda: AT.month_sheet(None, None))
            got = [x.get("employee") for x in r.get("rows", [])] if ok else r
            _out(f"{key}_attendance_sheet_only_his_row", ok and got == [EMP[ek]], str(got)[:200])

try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_d143_runtime", "exec"), {"__name__": "__paris_d143__"})

print("INFO d143 end of script", flush=True)
