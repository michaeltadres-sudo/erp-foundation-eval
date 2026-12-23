"""TEAM-1 T1 (D-139; design docs/design/TEAM1_DESIGN.md 2.12) the management team «فريقك» on a real site: run by paris-features.yml in `bench --site
frontend console` (fake data only, TEST users with random passwords; only CHECK / INFO lines are printed). Nothing is sent: the team writes
cards only.
Checks: off by default and off = nothing runs (R1, R3); the switch and settings are the owner's (reason, logged, bad values refused, the server's
switched-on time cannot be forged); ST1 through the real stocktake flow (one piece short; one short one over; decided by the branch before the
sweep; rejected; decided-not-seen stays open, seen-not-decided stays open, decided-and-seen closes; no dismiss / snooze / wrong / close); the
one-off key never comes back (C-O1); switching on over old facts (C-O2); EX2, ST4 and the parity of ST2, ST3, ST4 and EX1 with their sources;
the life (snooze, wake, dismiss not undone by the same facts, solved, back again, one-off expiry, stale tap); a missing feature and a failing
check are shown as such and never «كله تمام» (F1, F6, L9); two rounds the same day (K1) and the same fact twice (K2); access: every endpoint,
list, get, count and request route refused to cashier, branch manager, accountant, non-owner System Manager, plain user, Guest and Administrator
after designation (A1, A2); nobody writes, deletes, renames, shares or forges a team row (A7); run_now once in 10 minutes.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import datetime
import json
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import add_days, cint, flt, get_datetime, getdate, now_datetime, nowdate

SYS = "paris_team1"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
DT = "PARIS Team Card"
FIELDS = ("team_enabled", "team_round_hour", "team_round_minute", "team_urgent_on", "team_urgent_cap", "team_quiet_start", "team_quiet_end",
          "team_text_level", "team_started_on", "team_sweep_cursor", "team_last_run_now", "owner_account")


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _info(msg):
    print(f"INFO {SYS} {msg}", flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        import traceback
        msg = " < ".join(f"{f.name}:{f.lineno}" for f in reversed(traceback.extract_tb(e.__traceback__)[-6:]))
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


def empty_or_refused(fn):
    try:
        r = fn()
    except frappe.PermissionError as e:
        return True, "refused: " + _err(e)[:80]
    return (not r), f"got {r}"[:120]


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
    email = f"team1.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"T1 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"T1 {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST T1 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST T1 team profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, group):
    code = f"TEST-T1-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos", "is_stock_item": 1,
                    "valuation_rate": 50}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": "TEST RETAIL", "price_list_rate": 100}).insert(ignore_permissions=True)
    return code


def receive(wh, lines):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": 50} for i, q in lines]})
    se.insert(ignore_permissions=True)
    se.submit()
    return se.name


REASON_N = [0]
NEED_STEPUP = [False]


def save_settings(user, reason=True, **values):
    def mk():
        REASON_N[0] += 1
        doc = frappe.get_doc("PARIS Settings")
        for k, v in values.items():
            doc.set(k, v)
        doc.limit_change_reason = (f"TEST T1 management team settings change number {REASON_N[0]} for run {TAG}" if reason is True
                                   else (reason or doc.limit_change_reason))
        doc.save()
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        return True
    return as_user(user, mk)


def raw(field):
    got = frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (field,))
    return got[0][0] if got else None


def cards_of(check_id, identity=None, states=None):
    f = {"check_id": check_id}
    if identity is not None:
        f["identity"] = identity
    if states:
        f["state"] = ["in", states]
    return frappe.get_all(DT, filters=f, fields=["name", "identity", "state", "severity", "quantity", "amount", "branch", "close_reason", "source_status",
                                                 "back_again_of", "figures", "is_cost", "kind", "card_key", "open_key", "company", "evidence"],
                         limit_page_length=0)


def people_of(name):
    return set(frappe.get_all("PARIS Team Card Person", filters={"parent": name, "parenttype": DT}, pluck="user"))


def audit_has(event, name=None):
    f = {"event": event}
    if name:
        f["reference_name"] = name
    return bool(frappe.db.exists("PARIS Audit Log", f))


def run():
    from paris_erp import owner as OW
    frappe.set_user("Administrator")
    _info(f"start run {TAG}")
    had = {f: frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,)) for f in FIELDS}
    undo = {"bins": [], "openings": []}
    try:
        _run(undo)
    finally:
        frappe.db.rollback()
        frappe.set_user("Administrator")
        for wh, item, qty in undo["bins"]:
            frappe.db.sql("update `tabBin` set `actual_qty` = %s where `warehouse` = %s and `item_code` = %s", (qty, wh, item))
        for name in undo["openings"]:
            try:
                d = frappe.get_doc("POS Opening Entry", name)
                if d.docstatus == 1:
                    d.flags.ignore_permissions = True
                    d.cancel()
            except Exception as e:  # noqa: BLE001
                _info(f"opening {name} not cancelled: {_err(e)}")
        frappe.db.sql("update `tabItem` set `disabled` = 1 where `item_code` like %s", (f"TEST-T1-%-{TAG}",))
        for f, h in had.items():
            if h:
                frappe.db.set_single_value("PARIS Settings", f, h[0][0], update_modified=False)
            else:
                frappe.db.sql("delete from `tabSingles` where doctype='PARIS Settings' and field=%s", (f,))
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        frappe.db.commit()
        from paris_erp import team as T
        check("cleanup_team_back_off", lambda: (not T.enabled(), ""))
        check("cleanup_no_t1_item_is_the_first_priced_item", lambda: (not frappe.db.exists("Item", {"item_code": ["like", f"TEST-T1-%-{TAG}"], "disabled": 0}), ""))
        _info("settings restored")


def _run(undo):
    from paris_erp import anomaly as AN
    from paris_erp import anomaly_logic as ANL
    from paris_erp import owner as OW
    from paris_erp import stocktake as S
    from paris_erp import team as T
    from paris_erp import clock
    from paris_erp import team_checks as C
    from paris_erp import team_logic as L
    today = getdate(nowdate())

    # ---------------------------------------------------------------- installed, off
    check("doctypes_installed", lambda: (all(frappe.db.exists("DocType", d) for d in T.DOCTYPES), ""))
    check("settings_installed_off_by_default", lambda: (frappe.get_meta("PARIS Settings").has_field("team_enabled") and not T.enabled()
                                                       and cint(raw("team_enabled") or 0) == 0, str(raw("team_enabled"))))
    n0 = frappe.db.count(DT)
    check("off_round_does_nothing", lambda: (T.morning_round(force=True) is None and T.sweep() is None and frappe.db.count(DT) == n0, ""))

    # ---------------------------------------------------------------- setup
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST T1 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    WA, WB = make_warehouse("WA"), make_warehouse("WB")
    U = {"mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "mgr_b": make_user("mgrb", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]),
         "acc": make_user("acc", ["Accounts Manager"]), "sysmgr": make_user("sys", ["System Manager"]), "plain": make_user("plain", []),
         "owner_t": make_user("ownr", ["System Manager"])}
    PA = make_profile("PA", WA, [U["cashier"], U["mgr_a"]], cust)
    make_profile("PB", WB, [U["mgr_b"]], cust)
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    I1, I2, I3 = make_item("I1", group), make_item("I2", group), make_item("I3", group)
    receive(WA, [(I1, 10), (I2, 10), (I3, 10)])
    receive(WB, [(I1, 10), (I2, 10)])
    if not OW.owner_account():
        frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    OWNER = OW.owner_account()
    check("owner_designated_for_this_run", lambda: (bool(OWNER), ""))

    def anomaly(rule, branch, actor):
        f = ANL._finding(rule, f"T1|{rule}|{branch}|{TAG}|{secrets.token_hex(3)}", branch, actor, [actor], [("Sales Invoice", f"TEST-T1-{TAG}")],
                         f"TEST T1 {rule}")
        n = AN._store(f, today)
        frappe.db.commit()
        return n
    old_anomaly = anomaly("outside_hours", WA, U["cashier"])

    # ---------------------------------------------------------------- the switch and the settings: the owner's
    for who in ("sysmgr", "acc", "mgr_a"):
        def try_on(who=who):
            try:
                save_settings(U[who], team_enabled=1)
            except Exception as e:  # noqa: BLE001
                frappe.db.rollback()
                return True, "refused: " + _err(e)[:100]
            return cint(raw("team_enabled") or 0) == 0, f"saved, stored {raw('team_enabled')}"
        check(f"switch_on_refused_{who}", try_on)
    check("switch_on_refused_administrator_after_designation", lambda: refused(lambda: save_settings("Administrator", team_enabled=1), "OWNER_ONLY"))
    frappe.db.rollback()
    check("switch_on_needs_a_fresh_reason", lambda: raises(lambda: save_settings(OWNER, reason="", team_enabled=1), "REASON"))
    frappe.db.rollback()
    check("round_before_0745_refused", lambda: raises(lambda: save_settings(OWNER, team_round_hour=7, team_round_minute=0), "BAD_PAYLOAD"))
    frappe.db.rollback()
    check("urgent_cap_out_of_range_refused", lambda: raises(lambda: save_settings(OWNER, team_urgent_cap=50), "BAD_PAYLOAD"))
    frappe.db.rollback()
    check("still_off_after_refusals", lambda: (not T.enabled(), ""))
    T_on = now_datetime()
    from paris_erp import stepup
    NEED_STEPUP[0] = bool(as_user(OWNER, stepup.needed))
    if NEED_STEPUP[0]:
        # The access guard enforces with a second factor on this site (an earlier suite turned it on): the console has no authenticator, so the
        # proof here is the refusal, and the switch is then set as the owner's saved switch would set it (as f9 / f32 do).
        _info("step-up required for the owner in this console session: the save is proved refused, the switch is then set directly")
        check("switch_on_without_step_up_refused", lambda: raises(lambda: save_settings(OWNER, team_enabled=1), "STEP_UP"))
        frappe.db.rollback()
        frappe.db.set_single_value("PARIS Settings", "team_enabled", 1, update_modified=False)
        frappe.db.set_single_value("PARIS Settings", "team_started_on", str(now_datetime()), update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        _info("NOT TESTED here: the server's own switched-on time on a real save, and its audit row (step-up)")
    else:
        save_settings(OWNER, team_enabled=1, team_started_on="2001-01-01 00:00:00")
    frappe.db.commit()
    started = T.settings()["team_started_on"]
    check("owner_switches_on", lambda: (T.enabled(), ""))
    check("switched_on_time_is_the_servers", lambda: (started is not None and started >= T_on - datetime.timedelta(seconds=5), str(started)))
    if not NEED_STEPUP[0]:
        check("switch_logged", lambda: (audit_has("team_switch"), ""))

    # ---------------------------------------------------------------- facts after the switch
    new_anomaly = anomaly("price_edited", WA, U["cashier"])
    disc_anomaly = anomaly("high_discount", WB, U["mgr_b"])

    def add(user, name, qty, item):
        return as_user(user, lambda: S.add_count(name, qty, item_code=item))
    # S1: one piece short, decided by the branch manager BEFORE the sweep
    S1 = as_user(U["mgr_a"], lambda: S.open_count(WA, json.dumps([U["mgr_a"]]), note=f"TEST T1 count 1 {TAG}"))["name"]
    for it, q in ((I1, 10), (I2, 9), (I3, 10)):
        add(U["mgr_a"], S1, q, it)
    as_user(U["mgr_a"], lambda: S.submit(S1))
    frappe.db.commit()
    as_user(U["mgr_a"], lambda: S.set_reason(S1, I2, "Theft"))
    # the owner's small-difference limits decide the tier (one piece of 30 can be Large): a Small one the branch approves, a Large one the owner
    tier1 = frappe.db.get_value("PARIS Stocktake", S1, "tier")
    _info(f"S1 tier {tier1}")
    as_user(U["mgr_a"] if tier1 == "Small" else OWNER, lambda: S.approve(S1, note=f"TEST T1 decided {TAG}"))
    frappe.db.commit()
    check("setup_s1_posted", lambda: (frappe.db.get_value("PARIS Stocktake", S1, "status") == "Posted", frappe.db.get_value("PARIS Stocktake", S1, "status")))
    # S2: one short and one over (net zero), rejected
    S2 = as_user(U["mgr_b"], lambda: S.open_count(WB, json.dumps([U["mgr_b"]]), note=f"TEST T1 count 2 {TAG}"))["name"]
    for it, q in ((I1, 9), (I2, 11)):
        add(U["mgr_b"], S2, q, it)
    as_user(U["mgr_b"], lambda: S.submit(S2))
    frappe.db.commit()
    try:
        as_user(U["mgr_b"], lambda: S.reject(S2, f"TEST T1 count again please {TAG}"))
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"branch manager reject refused ({_err(e)[:80]}); the owner rejects")
        as_user(OWNER, lambda: S.reject(S2, f"TEST T1 count again please {TAG}"))
    frappe.db.commit()
    check("setup_s2_rejected", lambda: (frappe.db.get_value("PARIS Stocktake", S2, "status") == "Rejected", frappe.db.get_value("PARIS Stocktake", S2, "status")))
    # an old open shift (EX2) and a negative stock (ST4)
    op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": f"{add_days(today, -1)} 09:00:00", "posting_date": str(add_days(today, -1)),
                         "user": U["cashier"], "pos_profile": PA, "company": COMPANY, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]})
    op.flags.ignore_permissions = True
    op.insert()
    op.submit()
    undo["openings"].append(op.name)
    q3 = flt(frappe.db.get_value("Bin", {"warehouse": WA, "item_code": I3}, "actual_qty"))
    undo["bins"].append((WA, I3, q3))
    frappe.db.sql("update `tabBin` set `actual_qty` = -2 where `warehouse` = %s and `item_code` = %s", (WA, I3))
    frappe.db.commit()

    # ---------------------------------------------------------------- the urgent sweep: ST1
    frappe.db.set_single_value("PARIS Settings", "team_sweep_cursor", str(T_on - datetime.timedelta(minutes=1)), update_modified=False)
    frappe.db.commit()
    r_sw = T.sweep()
    frappe.db.commit()
    c1, c2 = cards_of("ST1", S1), cards_of("ST1", S2)
    check("sweep_ran", lambda: (bool(r_sw) and r_sw["results"].get("ST1") in ("cards", "ok"), str(r_sw)[:200]))
    check("st1_one_piece_short_makes_a_card", lambda: (len(c1) == 1 and flt(c1[0].quantity) == 1, str(c1)[:200]))
    check("st1_decided_before_the_sweep_still_reaches_the_owner", lambda: (c1 and c1[0].source_status == "Posted" and c1[0].state == "new", ""))
    check("st1_net_zero_still_makes_a_card", lambda: (len(c2) == 1 and flt(c2[0].quantity) == 2, str(c2)[:200]))
    check("st1_rejected_still_reaches_the_owner", lambda: (c2 and c2[0].source_status == "Rejected", ""))
    check("st1_people_hold_the_counter", lambda: (c1 and U["mgr_a"] in people_of(c1[0].name), ""))
    check("st1_values_marked_cost", lambda: (c1 and any(f.get("cost") for f in json.loads(c1[0].figures or "[]")), ""))
    for act in ("dismiss", "snooze", "wrong", "close"):
        check(f"st1_no_{act}", lambda act=act: raises(lambda: as_user(OWNER, lambda: T.act(c1[0].name, act, reason="a long enough reason here", days=1)),
                                                      "TEAM_STOCKTAKE_STAYS"))
    frappe.db.rollback()
    r_sw2 = T.sweep()
    frappe.db.commit()
    # CI 51209361346: the second sweep updates the cards it made; a card with no plain amount wrote NULL into a number column and the whole stock
    # check failed (so later stocktakes got no card)
    check("st1_second_sweep_updates_its_cards_cleanly", lambda: (bool(r_sw2) and r_sw2["results"].get("ST1") in ("cards", "ok"), str(r_sw2)[:200]))
    check("st1_decided_not_seen_stays_open", lambda: (cards_of("ST1", S1)[0].state == "new", cards_of("ST1", S1)[0].state))
    check("st1_second_sweep_no_second_card", lambda: (len(cards_of("ST1", S1)) == 1, ""))
    as_user(OWNER, lambda: T.act(c1[0].name, "seen"))
    frappe.db.commit()
    T.sweep()
    frappe.db.commit()
    check("st1_decided_and_seen_closes", lambda: (cards_of("ST1", S1)[0].state == "closed" and cards_of("ST1", S1)[0].close_reason == "decided_and_seen", ""))
    # D-072 (CI 51197986377): S3 counted one item of three in branch A, so the uncounted ones went to a second count (Recount) and no card was
    # made; S3 and S4 now count every item of branch B (10 and 10 on the shelf) with one piece short, so they stay Submitted
    S3 = as_user(U["mgr_b"], lambda: S.open_count(WB, json.dumps([U["mgr_b"]]), note=f"TEST T1 count 3 {TAG}"))["name"]
    for it, q in ((I1, 9), (I2, 10)):
        add(U["mgr_b"], S3, q, it)
    sub3 = as_user(U["mgr_b"], lambda: S.submit(S3))
    _info(f"S3 submit {str(sub3)[:120]}")
    frappe.db.commit()
    T.sweep()
    frappe.db.commit()
    c3 = cards_of("ST1", S3)
    as_user(OWNER, lambda: T.act(c3[0].name, "seen")) if c3 else None
    frappe.db.commit()
    T.sweep()
    frappe.db.commit()
    check("st1_seen_not_decided_stays_open", lambda: (len(cards_of("ST1", S3)) == 1 and cards_of("ST1", S3)[0].state == "seen", str(cards_of("ST1", S3))[:150]))
    # C-M1 / review M2: decided AFTER the sweep window opened on its submit (found by its decision time), and the owner's earlier «شفته» no
    # longer counts: the decided state must be seen again before the card closes
    frappe.db.set_single_value("PARIS Settings", "team_sweep_cursor", str(now_datetime()), update_modified=False)
    frappe.db.commit()
    try:
        as_user(U["mgr_b"], lambda: S.reject(S3, f"TEST T1 count again please {TAG}"))
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _info(f"branch manager reject of S3 refused ({_err(e)[:80]}); the owner rejects")
        as_user(OWNER, lambda: S.reject(S3, f"TEST T1 count again please {TAG}"))
    frappe.db.commit()
    T.sweep()
    frappe.db.commit()
    c3b = frappe.db.get_value(DT, c3[0].name, ["state", "source_status", "owner_seen_on"], as_dict=True) if c3 else None
    check("c_m1_decision_after_the_window_is_found", lambda: (c3b and c3b.source_status == "Rejected", str(c3b)))
    check("st1_seen_before_the_decision_must_be_seen_again", lambda: (c3b and c3b.state == "new" and not c3b.owner_seen_on, str(c3b)))
    # Gemini R31 claim 1: he saw the card while the count said Submitted, then it was decided. A pass that reaches the closing without the stock
    # check (housekeeping alone; a run of one manager that has no ST1) must not close it on the live decision: the card first shows the decision
    S4 = as_user(U["mgr_b"], lambda: S.open_count(WB, json.dumps([U["mgr_b"]]), note=f"TEST T1 count 4 {TAG}"))["name"]
    for it, q in ((I1, 9), (I2, 10)):
        add(U["mgr_b"], S4, q, it)
    as_user(U["mgr_b"], lambda: S.submit(S4))
    frappe.db.commit()
    T.sweep()
    frappe.db.commit()
    c4 = cards_of("ST1", S4)
    check("r31_c1_card_for_the_fourth_count", lambda: (len(c4) == 1 and c4[0].source_status == "Submitted", str(c4)[:150]))
    if c4:
        as_user(OWNER, lambda: T.act(c4[0].name, "seen"))
        frappe.db.commit()
        try:
            as_user(U["mgr_b"], lambda: S.reject(S4, f"TEST T1 count four again please {TAG}"))
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"branch manager reject of S4 refused ({_err(e)[:80]}); the owner rejects")
            as_user(OWNER, lambda: S.reject(S4, f"TEST T1 count four again please {TAG}"))
        frappe.db.commit()
        T.housekeeping()
        frappe.db.commit()
        check("r31_c1_housekeeping_alone_keeps_it_open", lambda: (frappe.db.get_value(DT, c4[0].name, "state") != "closed",
                                                                  str(frappe.db.get_value(DT, c4[0].name, ["state", "close_reason"]))))
        frappe.db.set_single_value("PARIS Settings", "team_last_run_now", None, update_modified=False)
        frappe.db.commit()
        as_user(OWNER, lambda: T.run_now(manager="exec"))
        frappe.db.commit()
        check("r31_c1_a_run_without_the_stock_check_keeps_it_open", lambda: (frappe.db.get_value(DT, c4[0].name, "state") != "closed",
                                                                             str(frappe.db.get_value(DT, c4[0].name, ["state", "close_reason"]))))
        T.sweep()
        frappe.db.commit()
        c4b = frappe.db.get_value(DT, c4[0].name, ["state", "source_status", "owner_seen_on"], as_dict=True)
        check("r31_c1_the_card_shows_the_decision_and_waits_for_him", lambda: (c4b.source_status == "Rejected" and c4b.state == "new"
                                                                              and not c4b.owner_seen_on, str(c4b)))
        as_user(OWNER, lambda: T.act(c4[0].name, "seen"))
        frappe.db.commit()
        T.housekeeping()
        frappe.db.commit()
        check("r31_c1_seen_after_the_decision_closes", lambda: (frappe.db.get_value(DT, c4[0].name, "state") == "closed"
                                                               and frappe.db.get_value(DT, c4[0].name, "close_reason") == "decided_and_seen", ""))

    # ---------------------------------------------------------------- the round
    r1 = T.morning_round(force=True)
    frappe.db.commit()
    res = (r1 or {}).get("results") or {}
    _info(f"round {json.dumps(res, sort_keys=True)}")
    # D-072 (T3 is built in steps): the round runs every check that is built (T1, and the T3 ones written so far)
    check("round_ran_every_built_check", lambda: (set(res) == set(T._built()) and set(L.built_checks(1)) <= set(res), str(sorted(res))))
    for cid in ("FI3", "FI4", "FI6", "FI2", "ST5", "ST6", "FI9", "PU2", "PU3", "PU4", "FI1", "FI5", "PU1", "FI7", "FI8", "SA1", "HR1", "HR2", "RI4", "RI6", "SA2", "RI3", "CU1", "SG1"):
        # review: «not installed» is accepted only where the source really is missing
        mod = {"FI3": ("cheques", "PARIS Cheque"), "FI4": ("overdue", None), "FI6": ("obligations", "PARIS Obligation"),
               "FI2": ("cash_handover", "PARIS Cash Handover"), "ST6": ("damaged", "PARIS Damaged Lot"), "FI9": ("month_close", None),
               "PU2": ("supplier_watch", "PARIS Supplier Alert"), "PU3": ("supplier_watch", "PARIS Supplier Alert"), "PU4": ("auto_po", None),
               "FI1": ("daily_report", None), "FI5": ("cashflow", None), "PU1": ("auto_po", None), "FI7": ("margin", None), "FI8": ("expenses", "PARIS Branch Expense"),
               "SA1": ("daily_report", None), "HR1": ("attendance", "PARIS Attendance"), "HR2": ("sales_team", "PARIS Sales Target"),
               "RI4": ("team_checks", "PARIS Sync Issue"), "RI6": ("exceptions_report", None),
               "SA2": ("daily_report", None), "RI3": ("daily_report", None),
               "CU1": ("deposits", "PARIS Deposit"), "SG1": ("branch_rank", None)}.get(cid)
        ok_out = ("ok", "cards") + (("not_installed",) if mod and not C.present(*mod) else ())
        check(f"t3_{cid.lower()}_ran", lambda cid=cid, ok_out=ok_out: (res.get(cid, {}).get("outcome") in ok_out, str(res.get(cid))))
    # T3 parity: each card's numbers are the source feature's own rows (the same calculator as its screen)
    if C.present("cheques", "PARIS Cheque"):
        from paris_erp import cheque_logic as Q
        from paris_erp import cheques as CQ
        due_rows = Q.due(CQ._open_rows(None), clock.today(), CQ.settings().days_ahead)
        fi3c = cards_of("FI3", None, list(L.OPEN_STATES))
        check("t3_fi3_parity_with_the_cheques_due_list", lambda: (round(sum(flt(c.amount) for c in fi3c), 2) == round(sum(flt(r["amount"]) for r in due_rows), 2)
                                                                and sum(flt(c.quantity) for c in fi3c) == len(due_rows), f"{len(fi3c)} {len(due_rows)}"))
    if C.present("overdue"):
        from paris_erp import overdue as OV
        od = OV.overdue_rows(today=clock.today())
        fi4c = cards_of("FI4", None, list(L.OPEN_STATES))
        check("t3_fi4_parity_with_the_overdue_list", lambda: (round(sum(flt(c.amount) for c in fi4c), 2) == round(sum(flt(r["overdue_amount"]) for r in od), 2)
                                                             and sum(flt(c.quantity) for c in fi4c) == len(od), f"{len(fi4c)} {len(od)}"))
    if C.present("auto_po"):
        from paris_erp import auto_po as AP
        lines_now, _n = AP.compute(AP.settings())
        want1 = sum(1 for x in lines_now if x.get("at_reorder_point"))
        c1s = cards_of("PU1", None, list(L.OPEN_STATES))
        check("t3_pu1_parity_with_the_purchase_suggestions", lambda: (sum(flt(c.quantity) for c in c1s) == want1, f"{want1} {len(c1s)}"))
    if C.present("month_close"):
        from paris_erp import month_close as MC
        sells = COMPANY in set(frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="company"))
        want9 = {f.strftime("%Y-%m") for f, last in L.months_to_check(clock.today(), T.settings()["team_started_on"], 3)
                 if sells and not MC.is_locked(COMPANY, last)}
        got9 = {c.identity for c in cards_of("FI9", None, list(L.OPEN_STATES)) if c.company == COMPANY}
        check("t3_fi9_parity_with_the_month_lock", lambda: (got9 == want9, f"want={sorted(want9)} got={sorted(got9)}"))
    if C.present("expenses", "PARIS Branch Expense"):
        d = clock.today()
        def tot(a, b):
            out = {}
            for r in frappe.get_all("PARIS Branch Expense", filters={"status": "Posted", "expense_date": ["between", [a, b]]}, fields=["branch", "amount"]):
                out[r.branch] = out.get(r.branch, 0) + flt(r.amount)
            return out
        c8, p8 = tot(*L.month_to_date(d)), tot(*L.same_days_last_month(d))
        want8 = {b for b in set(c8) | set(p8) if L.expense_rise(c8.get(b), p8.get(b)) is not None}
        got8 = {c.branch for c in cards_of("FI8", None, list(L.OPEN_STATES))}
        check("t3_fi8_parity_with_the_expenses", lambda: (got8 == want8, f"want={sorted(want8)} got={sorted(got8)}"))
    if frappe.db.exists("DocType", "PARIS Sync Issue"):
        want_r4 = {p for p in frappe.get_all("PARIS Sync Issue", filters={"status": "Open"}, pluck="pos_profile") if p}
        got_r4 = {c.identity for c in cards_of("RI4", None, list(L.OPEN_STATES))}
        check("t6_ri4_parity_with_the_open_sync_issues", lambda: (got_r4 == want_r4, f"want={sorted(want_r4)} got={sorted(got_r4)}"))
    if C.present("attendance", "PARIS Attendance"):
        from paris_erp import attendance as ATT
        d = clock.today()
        brs = sorted({w for w in frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="warehouse") if w})
        rates = ATT.branch_month_rates(brs, d.replace(day=1), d)
        want_h1 = {b for b, r in rates.items() if L.attendance_low(r)}
        got_h1 = {c.branch for c in cards_of("HR1", None, list(L.OPEN_STATES))}
        check("t6_hr1_parity_with_the_attendance_rates", lambda: (got_h1 == want_h1, f"want={sorted(want_h1)} got={sorted(got_h1)}"))
    tctx = {"day": clock.today(), "since": add_days(clock.today(), -7), "as_of": now_datetime()}
    if frappe.db.exists("DocType", "PARIS Deposit"):
        late = L.late_reservations(frappe.get_all("PARIS Deposit", filters={"status": "Open"}, fields=["name", "branch", "pickup_date", "deposit_amount"],
                                                  limit_page_length=0), clock.today())
        got_c1 = {c.branch: (flt(c.quantity), flt(c.amount)) for c in cards_of("CU1", None, list(L.OPEN_STATES))}
        check("t7_cu1_parity_with_the_open_reservations", lambda: (got_c1 == {g["branch"]: (float(g["count"]), float(g["deposits"])) for g in late},
                                                                   f"{late} {got_c1}"[:200]))
    from paris_erp import team_send as S7
    lname, _x = T.upsert(C.card("CU2", COMPANY, None, f"t7-learn-{TAG}", "High", "TEST T7 a learning card"), T._ctx("test"))
    frappe.db.commit()
    m7 = S7.compose_morning(clock.today())
    check("t7_a_learning_card_is_not_in_the_morning", lambda: (lname not in [c["name"] for c in m7["cards"]], ""))
    check("t7_a_learning_card_is_never_to_be_told", lambda: (not cint(frappe.db.get_value(DT, lname, "needs_notice")), ""))
    n7 = frappe.db.count("PARIS Team Message", {"cards": ["like", f"%{lname}%"]})
    S7.urgent(datetime.datetime.combine(clock.today(), datetime.time(15, 0)), cards=[dict(frappe.db.get_value(DT, lname, ["name", "check_id", "severity",
                                                                                                                      "amount", "identity", "headline", "is_cost", "manager"], as_dict=True), age=0, figures=[])])
    frappe.db.commit()
    check("t7_a_learning_card_never_makes_a_notice", lambda: (frappe.db.count("PARIS Team Message", {"cards": ["like", f"%{lname}%"]}) == n7, ""))
    if C.present("branch_rank"):
        from paris_erp import branch_rank as BR
        d7 = clock.today()
        last = d7.replace(day=1) - datetime.timedelta(days=1)
        rows = as_user(OWNER, lambda: BR.get_ranking(month=last.strftime("%Y-%m")))
        rows = rows.get("rows") if isinstance(rows, dict) else rows
        ups = [r["branch"] for r in rows or [] if r.get("prev_position") and r["position"] < r["prev_position"]]
        downs = [r["branch"] for r in rows or [] if r.get("prev_position") and r["position"] > r["prev_position"]]
        s1 = C.sg1({"day": d7, "since": d7, "as_of": now_datetime()})
        want = 1 if (ups or downs) else 0
        check("t7_sg1_parity_with_the_ranking_screen", lambda: (len(s1["cards"]) == want and (not s1["cards"] or
                                                               [f["value"] for f in s1["cards"][0]["figures"]] == [len(ups), len(downs)]), f"{ups} {downs} {s1['cards']}"[:200]))
    if C.present("exceptions_report"):
        # review: the check is called itself (apply would drop yesterday's one-off card as older than the switch-on: C-O2)
        from paris_erp import exceptions_report as XR
        from paris_erp.owner import is_owner
        y = add_days(clock.today(), -1)
        ex, ref = L.exception_counts([r for r in XR.collect(y) if not (r.get("employee") and is_owner(r.get("employee")))], set(XR.LABELS))
        r6 = C.ri6(tctx)
        check("t6_ri6_parity_with_yesterdays_exceptions", lambda: ((len(r6["cards"]) == 1) == bool(ex or ref)
                                                                  and (not r6["cards"] or flt(r6["cards"][0]["quantity"]) == ex + ref),
                                                                  f"{ex} {ref} {len(r6['cards'])}"))
    if C.present("daily_report"):
        from paris_erp import daily_report as DRP
        r1 = C.sa1(tctx)
        y = add_days(clock.today(), -1)
        bad = [c["branch"] for c in r1["cards"] if round(flt(DRP.branch_report(c["branch"], y)["sales"]["net_total"]), 2) != round(flt(c["amount"]), 2)]
        check("t6_sa1_ran_and_its_figure_is_the_daily_reports", lambda: (r1["outcome"] in ("ok", "cards", "incomplete") and not bad, f"{r1['outcome']} {bad}"))
        r2 = C.sa2(tctx)
        def share(c):
            rep = DRP.branch_report(c["branch"], y)
            return L.discount_share(rep["discounts"]["total"], rep["sales"]["total"])
        bad2 = [c["branch"] for c in r2["cards"] if share(c) != flt(c["figures"][0]["value"])]
        check("t6_sa2_ran_and_its_share_is_the_daily_reports", lambda: (r2["outcome"] in ("ok", "cards", "incomplete") and not bad2, f"{r2['outcome']} {bad2}"))
        r3 = C.ri3(dict(tctx, since=add_days(clock.today(), -2)))
        def day_ok(c):
            _x, wh, d = c["identity"].split("|")
            sb = DRP.branch_report(wh, getdate(d))["sales"]
            return int(c["quantity"]) == int(sb["returns_count"]) and round(flt(c["amount"]), 2) == round(flt(sb["returns_total"]), 2) and getdate(d) < clock.today()
        bad3 = [c["identity"] for c in r3["cards"] if c["identity"].startswith("day|") and not day_ok(c)]
        check("t6_ri3_day_cards_are_finished_days_with_the_daily_reports_figures", lambda: (r3["outcome"] in ("ok", "cards", "incomplete") and not bad3,
                                                                                           f"{r3['outcome']} {bad3}"))
    if C.present("damaged", "PARIS Damaged Lot"):
        from paris_erp import damaged_logic as DL
        lots = frappe.get_all("PARIS Damaged Lot", filters={"status": DL.OPEN}, fields=["name", "branch", "qty", "value", "recorded_on"], limit_page_length=0)
        want6 = sum(g["lots"] for g in L.damaged_groups(lots, now_datetime(), 7))
        c6s = cards_of("ST6", None, list(L.OPEN_STATES))
        wantq = sum(g["qty"] for g in L.damaged_groups(lots, now_datetime(), 7))
        check("t3_st6_parity_with_the_damaged_lots", lambda: (round(sum(flt(c.quantity) for c in c6s), 2) == round(wantq, 2), f"{want6} lots {wantq} pieces"))
        check("t3_st6_value_only_as_a_cost_figure", lambda: (all(flt(c.amount) == 0 and all(f.get("cost") for f in json.loads(c.figures or "[]") if f["label"] == "القيمة")
                                                                  for c in c6s), ""))
    if C.present("obligations", "PARIS Obligation"):
        ob = frappe.get_doc({"doctype": "PARIS Obligation", "title": f"TEST T3 rent {TAG}", "kind": "Rent", "company": COMPANY, "branch": WA,
                             "due_date": add_days(clock.today(), -1), "amount": 4321, "recurrence": "None"})
        ob.flags.ignore_permissions = True
        try:
            ob.insert()
            frappe.db.commit()
            r6 = T.morning_round(force=True)
            frappe.db.commit()
            c6 = [c for c in cards_of("FI6") if c.identity.startswith(ob.name + "|")]
            check("t3_fi6_a_late_obligation_makes_a_high_card", lambda: (len(c6) == 1 and c6[0].severity == "High" and flt(c6[0].amount) == 4321,
                                                                       f"{str(c6)[:160]} {str((r6 or {}).get('results', {}).get('FI6'))}"))
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"obligation setup refused ({_err(e)[:120]})")
    for cid in ("RI2", "RI5"):
        want = "not_installed" if not C.present({"RI2": "ai_cashier", "RI5": "health"}[cid]) else res.get(cid, {}).get("outcome")
        check(f"{cid.lower()}_missing_feature_is_said", lambda cid=cid, want=want: (res.get(cid, {}).get("outcome") == want, str(res.get(cid))))
    # T2 A9: opening the page (its GET endpoints) changes nothing
    def snap():
        return (frappe.db.count(DT), str(frappe.db.sql("select max(`modified`) from `tabPARIS Team Card`")[0][0]),
                frappe.db.count("PARIS Team Card Event"), frappe.db.count("PARIS Team Run"))
    before = snap()
    as_user(OWNER, lambda: (T.overview(), T.my_cards(), T.my_cards(state="closed")))
    check("t2_a9_the_page_reads_change_nothing", lambda: (snap() == before, f"{before} {snap()}"))
    check("t2_the_page_is_installed", lambda: (bool(frappe.db.exists("Page", "paris-team")), ""))
    from paris_erp import owner_home as OH
    acts = OH._actions()
    check("t2_owner_home_links_the_team_with_its_count", lambda: (any(a["k"] == "team" and a["u"] == "/desk/paris-team" and a.get("n", 0) >= 1 for a in acts),
                                                                 str(acts)[:200]))
    ov = as_user(OWNER, lambda: T.overview())
    check("no_all_clear_on_a_doubt_or_cards", lambda: (not ov["all_clear"] and ov["summary"] != L.ALL_CLEAR_AR, ov["summary"]))
    check("eleven_managers_on_the_overview", lambda: ([m["manager"] for m in ov["managers"]] == list(L.MANAGER_IDS), ""))
    ri = cards_of("RI1")
    mine = [c for c in ri if c.branch in (WA, WB)]
    check("ri1_new_fact_makes_a_card", lambda: (any(c.identity == f"price_edited|{today}" and c.branch == WA and c.severity == "High" for c in mine), str(mine)[:200]))
    check("ri1_old_fact_before_switch_on_makes_no_card", lambda: (not any(c.identity == f"outside_hours|{today}" and c.branch == WA for c in mine), ""))
    pe = [c for c in mine if c.identity == f"price_edited|{today}" and c.branch == WA]
    check("ri1_card_people_hold_the_cashier", lambda: (pe and U["cashier"] in people_of(pe[0].name), ""))
    ex2 = cards_of("EX2", op.name)
    check("ex2_old_open_shift_card", lambda: (len(ex2) == 1 and ex2[0].severity == "High" and U["cashier"] in people_of(ex2[0].name), str(ex2)[:150]))
    from paris_erp import month_close as MC
    neg = [g for g in MC.c_negative(frappe.get_all("Company", pluck="name"), today, today) if g["branch"] == WA]
    st4 = cards_of("ST4", WA, ["new", "seen", "snoozed", "dismissed"])
    check("st4_negative_stock_card_parity", lambda: (len(st4) == 1 and neg and flt(st4[0].quantity) == neg[0]["count"], f"{st4} {neg}"[:200]))
    n_open = frappe.db.count("PARIS Transfer Suggestion", {"status": "Open"}) if frappe.db.exists("DocType", "PARIS Transfer Suggestion") else 0
    st3 = cards_of("ST3", "open", ["new", "seen", "snoozed", "dismissed"])
    check("st3_parity", lambda: ((not n_open and not st3) or (len(st3) == 1 and flt(st3[0].quantity) == n_open), f"{n_open} {st3}"[:120]))
    from paris_erp import dead_stock as DS
    rows, _n = DS.compute(DS.branches(), DS.settings(), chain=False, want_value=True)
    want2 = {}
    for r in rows:
        want2[r["branch"]] = want2.get(r["branch"], 0) + flt(r.get("qty"))
    got2 = {c.branch: flt(c.quantity) for c in cards_of("ST2", None, ["new", "seen", "snoozed", "dismissed"])}
    check("st2_parity", lambda: (all(abs(got2.get(b, 0) - q) < 0.01 for b, q in want2.items()) and set(got2) <= set(want2), f"{want2} {got2}"[:200]))
    from paris_erp import approvals as AP
    items, _s = AP.collect(None, owner_mode=True)
    want1 = {}
    for x in items:
        if x.get("source") not in C.EX1_SKIP and L.approval_severity(x.get("age_hours")):
            want1[x["source"]] = want1.get(x["source"], 0) + 1
    got1 = {c.identity: flt(c.quantity) for c in cards_of("EX1", None, ["new", "seen", "snoozed", "dismissed"])}
    check("ex1_parity", lambda: (got1 == {k: float(v) for k, v in want1.items()}, f"{want1} {got1}"[:200]))

    # ---------------------------------------------------------------- K1, K2
    # D-072 (D-142, the owner's decision 3): the morning round is due from 10:00 now (was 9:00); the round's own checks are unchanged
    nine = datetime.datetime.combine(today, datetime.time(10, 0))
    wa0 = frappe.db.count("PARIS WhatsApp Message")
    import time as _time
    _t0 = _time.monotonic()
    a = T.morning_round(now=nine)
    # T4 «first load measurement» (design 2.13): the scheduled round with the message, on the fake data of this site; recorded, not judged
    _info(f"load morning_round seconds={_time.monotonic() - _t0:.1f} checks={len((a or {}).get('results') or {})} cards={frappe.db.count(DT)}")
    b = T.morning_round(now=nine)
    frappe.db.commit()
    check("k1_two_rounds_the_same_day_one_round", lambda: (b is None and frappe.db.count("PARIS Team Run", {"run_key": f"morning|{today}"}) == 1, f"{bool(a)} {bool(b)}"))
    ctx = T._ctx("test")
    card = C.card("ST4", COMPANY, WB, f"k2-{TAG}", "High", "TEST T1 k2", quantity=1)
    T.upsert(card, ctx)
    T.upsert(card, ctx)
    frappe.db.commit()
    check("k2_same_fact_twice_one_card", lambda: (len(cards_of("ST4", f"k2-{TAG}")) == 1, ""))

    # ---------------------------------------------------------------- T4: the morning message and the urgent notices, queued only (design 2.9)
    from paris_erp import team_send as S
    MSG = "PARIS Team Message"
    me = S.recipient()
    mkey = L.dedup("morning", today, me)
    check("t4_one_morning_message_a_day", lambda: (frappe.db.count(MSG, {"dedup": mkey}) == 1, str(frappe.db.count(MSG, {"dedup": mkey}))))
    mrow = frappe.db.get_value(MSG, {"dedup": mkey}, ["kind", "push_state", "wa_state", "expires_at", "text", "push_text", "notice_only"], as_dict=True) or {}
    check("t4_morning_row_queued_for_push_with_no_whatsapp_line", lambda: (mrow.get("kind") == "morning" and mrow.get("push_state") == "queued"
                                                                         and mrow.get("wa_state") == "no_line", str(mrow)[:160]))
    check("t4_morning_row_expires_at_22", lambda: (str(mrow.get("expires_at")) == f"{today} 22:00:00", str(mrow.get("expires_at"))))
    check("t4_morning_push_text_is_one_of_the_three", lambda: (mrow.get("push_text") in (L.PUSH_AR["cards"], L.PUSH_AR["all_clear"], L.PUSH_AR["doubt"]), ""))
    check("s18_no_whatsapp_line_no_queue_row", lambda: (frappe.db.count("PARIS WhatsApp Message") == wa0, f"{wa0} {frappe.db.count('PARIS WhatsApp Message')}"))
    from paris_erp import morning_summary as MS
    b2 = S.compose_morning(today, level=2)
    f20 = MS.build(today)["text"]
    check("t4_level_b_holds_the_f20_preview_as_it_is", lambda: (b2["notice_only"] or f20 in b2["text"], f"{b2.get('reason')} {len(b2['text'])}"))
    a1 = S.compose_morning(today, level=1)
    check("t4_fake_data_morning_is_not_the_notice_only", lambda: (not a1["notice_only"] and not b2["notice_only"], f"{a1.get('reason')} {b2.get('reason')}"))
    import re as _re
    check("s11_level_a_has_no_value_line", lambda: ("بقيمة" not in a1["text"] and not _re.search(r"(?m)^• جرد ينتظر قرارك: [\d,]+ \(", a1["text"]),
                                                    a1.get("reason") or ""))
    check("l7_morning_under_1000", lambda: (len(a1["text"]) < 1000 and len(b2["text"]) < 1000, f"{len(a1['text'])} {len(b2['text'])}"))
    # D-142 (the owner's decision 3, 23 Dec; added, no existing check changed, D-072): the 10:00 default and the message after the branches close
    meta142 = frappe.get_meta("PARIS Settings")
    check("d142_morning_at_10_quiet_to_10_closing_on_by_default", lambda: (str(meta142.get_field("team_round_hour").default) == "10"
          and str(meta142.get_field("team_quiet_end").default) == "10" and str(meta142.get_field("team_closing_on").default) == "1"
          and meta142.get_field("team_closing_on").permlevel == 1, ""))
    to142 = f"t142.{TAG}@example.com"
    check("d142_no_closing_message_before_noon", lambda: S.closing(datetime.datetime.combine(today, datetime.time(11, 0)), to=to142) is None)
    c142 = S.closing(datetime.datetime.combine(today, datetime.time(23, 30)), to=to142)
    frappe.db.commit()
    crow = frappe.db.get_value(MSG, c142, ["kind", "push_state", "wa_state", "text", "expires_at"], as_dict=True) if c142 else {}
    check("d142_closing_message_at_2330_queued_only", lambda: (crow.get("kind") == "closing" and crow.get("push_state") == "queued"
          and crow.get("wa_state") == "no_line", str(crow)[:160]))
    check("d142_closing_message_once_a_day", lambda: S.closing(datetime.datetime.combine(today, datetime.time(23, 45)), to=to142) is None)
    check("d142_closing_message_names_no_customer_or_supplier", lambda: (bool(crow) and not L.forbidden(crow.get("text") or "", S._names()), ""))
    check("d142_closing_message_expires_at_10_next_day", lambda: (str(crow.get("expires_at")) == f"{add_days(today, 1)} 10:00:00", str(crow.get("expires_at"))))
    check("s6_expired_rows_are_not_pending", lambda: (mkey not in {r.dedup for r in S.pending(datetime.datetime.combine(today, datetime.time(22, 0)))}
                                                     and mkey in {r.dedup for r in S.pending(nine)}, ""))
    day15 = datetime.datetime.combine(today, datetime.time(15, 0))
    night = datetime.datetime.combine(today, datetime.time(3, 0))
    u1, _x = T.upsert(C.card("ST4", COMPANY, WB, f"t4u1-{TAG}", "High", "TEST T4 urgent one", quantity=1), ctx)
    frappe.db.commit()
    S.urgent(day15)
    frappe.db.commit()
    def told(name):
        return [r.dedup for r in frappe.get_all(MSG, filters={"cards": ["like", f"%{name}%"]}, fields=["dedup"])]
    check("t4_high_in_the_day_is_told", lambda: (bool(told(u1)) and not cint(frappe.db.get_value(DT, u1, "needs_notice")), str(told(u1))))
    n_msg = frappe.db.count(MSG)
    S.urgent(day15)
    frappe.db.commit()
    check("t4_told_once", lambda: (frappe.db.count(MSG) == n_msg, f"{n_msg} {frappe.db.count(MSG)}"))
    u2, _x = T.upsert(C.card("ST4", COMPANY, WB, f"t4u2-{TAG}", "High", "TEST T4 urgent at night", quantity=1), ctx)
    u3, _x = T.upsert(C.card("ST4", COMPANY, WB, f"t4u3-{TAG}", "Critical", "TEST T4 critical at night", quantity=1), ctx)
    frappe.db.commit()
    u5, _x = T.upsert(C.card("ST1", COMPANY, WB, f"t4st-{TAG}", "Medium", "TEST T4 stocktake at night", quantity=1), ctx)
    frappe.db.commit()
    S.urgent(night)
    frappe.db.commit()
    check("l6_high_at_night_is_held", lambda: (not told(u2) and cint(frappe.db.get_value(DT, u2, "needs_notice")) == 1, str(told(u2))))
    check("l6_st1_at_night_is_held", lambda: (not told(u5) and cint(frappe.db.get_value(DT, u5, "needs_notice")) == 1, str(told(u5))))
    check("l6_critical_at_night_is_sent", lambda: (bool(told(u3)), ""))
    fake = f"team-t4-{TAG}@example.invalid"          # review: a test morning row never takes the real owner's key of another day
    S.morning(datetime.datetime.combine(add_days(today, 1), datetime.time(9, 0)), [], to=fake)
    frappe.db.commit()
    check("l6_held_at_night_reaches_the_next_morning", lambda: (L.dedup("morning", add_days(today, 1), fake) in told(u2)
                                                               and not cint(frappe.db.get_value(DT, u2, "needs_notice")), str(told(u2))))
    check("l6_st1_held_at_night_reaches_the_next_morning", lambda: (L.dedup("morning", add_days(today, 1), fake) in told(u5), str(told(u5))))
    extra = [T.upsert(C.card("ST4", COMPANY, WB, f"t4c{i}-{TAG}", "High", f"TEST T4 cap {i}", quantity=1), ctx)[0] for i in range(6)]
    frappe.db.commit()
    S.urgent(day15)
    frappe.db.commit()
    highs = frappe.db.count(MSG, {"kind": "urgent", "day": today, "severity": "High", "recipient": me})
    check("l6_cap_of_high_notices_a_day", lambda: (highs <= 5, str(highs)))
    check("l6_past_the_cap_one_merged_message", lambda: (frappe.db.count(MSG, {"dedup": L.dedup("merged", today, me)}) == 1
                                                        and all(told(x) for x in extra), str([bool(told(x)) for x in extra])))
    late = datetime.datetime.combine(today, datetime.time(23, 0))          # the merged message has expired: nothing more is added to it
    u6, _x = T.upsert(C.card("ST4", COMPANY, WB, f"t4u6-{TAG}", "High", "TEST T4 after the merged one expired", quantity=1), ctx)
    frappe.db.commit()
    S.urgent(late)
    frappe.db.commit()
    check("t4_past_an_expired_merged_message_the_card_waits_for_the_morning", lambda: (not told(u6) and cint(frappe.db.get_value(DT, u6, "needs_notice")) == 1,
                                                                                       str(told(u6))))
    frappe.db.set_single_value("PARIS Settings", "team_urgent_on", 0, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    u4, _x = T.upsert(C.card("ST4", COMPANY, WB, f"t4u4-{TAG}", "High", "TEST T4 urgent off", quantity=1), ctx)
    frappe.db.commit()
    S.urgent(day15)
    frappe.db.commit()
    check("r2_urgent_switched_off_holds_high", lambda: (not told(u4) and cint(frappe.db.get_value(DT, u4, "needs_notice")) == 1, ""))
    frappe.db.set_single_value("PARIS Settings", "team_urgent_on", 1, update_modified=False)
    frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    frappe.db.commit()
    check("s18_still_no_queue_row_after_the_urgent_ones", lambda: (frappe.db.count("PARIS WhatsApp Message") == wa0, ""))

    # ---------------------------------------------------------------- the life of a card
    T.morning_round(force=True)
    frappe.db.commit()
    check("c_o1_rerun_no_new_card", lambda: (len([c for c in cards_of("RI1") if c.branch == WA and c.identity == f"price_edited|{today}"]) == 1, ""))
    if pe:
        as_user(OWNER, lambda: T.act(pe[0].name, "close", reason="TEST T1 talked to the branch, settled"))
        frappe.db.commit()
        T.morning_round(force=True)
        frappe.db.commit()
        again = [c for c in cards_of("RI1") if c.branch == WA and c.identity == f"price_edited|{today}"]
        check("c_o1_closed_one_off_never_comes_back", lambda: (len(again) == 1 and again[0].state == "closed", str(again)[:150]))
    check("close_reason_required", lambda: raises(lambda: as_user(OWNER, lambda: T.act(cards_of("RI1", f"high_discount|{today}")[0].name, "close", reason="x")),
                                                  "REASON_REQUIRED"))
    frappe.db.rollback()
    hd = [c for c in cards_of("RI1", f"high_discount|{today}") if c.branch == WB]
    if hd:
        frappe.db.set_value(DT, hd[0].name, "owner_seen_on", now_datetime() - datetime.timedelta(days=15), update_modified=False)
        frappe.db.commit()
        T.morning_round(force=True)
        frappe.db.commit()
        check("one_off_leaves_14_days_after_seen", lambda: (frappe.db.get_value(DT, hd[0].name, "state") == "closed"
                                                            and frappe.db.get_value(DT, hd[0].name, "close_reason") == "expired", ""))
    st4c = cards_of("ST4", WA, ["new", "seen", "snoozed", "dismissed"])[0]
    as_user(OWNER, lambda: T.act(st4c.name, "snooze", days=3))
    frappe.db.commit()
    check("snooze_3_days", lambda: (frappe.db.get_value(DT, st4c.name, "state") == "snoozed", ""))
    frappe.db.set_value(DT, st4c.name, "snooze_until", now_datetime() - datetime.timedelta(minutes=1), update_modified=False)
    frappe.db.commit()
    T.morning_round(force=True)
    frappe.db.commit()
    check("snooze_ends_back_to_seen", lambda: (frappe.db.get_value(DT, st4c.name, "state") == "seen", frappe.db.get_value(DT, st4c.name, "state")))
    stale = as_user(OWNER, lambda: T.act(st4c.name, "dismiss", reason="TEST T1 the opening load is still being entered", expected_state="new"))
    check("k3_stale_tap_gets_the_current_card", lambda: (stale["changed"] is False and stale["card"]["state"] == "seen", ""))
    as_user(OWNER, lambda: T.act(st4c.name, "dismiss", reason="TEST T1 the opening load is still being entered", expected_state="seen"))
    frappe.db.commit()
    T.morning_round(force=True)
    frappe.db.commit()
    check("k4_dismiss_not_undone_by_the_same_facts", lambda: (frappe.db.get_value(DT, st4c.name, "state") == "dismissed", frappe.db.get_value(DT, st4c.name, "state")))
    check("action_logged_without_figures", lambda: (audit_has("team_card_action", st4c.name), ""))
    frappe.db.sql("update `tabBin` set `actual_qty` = %s where `warehouse` = %s and `item_code` = %s", (q3, WA, I3))
    frappe.db.commit()
    T.morning_round(force=True)
    frappe.db.commit()
    check("standing_problem_gone_is_solved", lambda: (frappe.db.get_value(DT, st4c.name, "state") == "closed"
                                                      and frappe.db.get_value(DT, st4c.name, "close_reason") == "solved", ""))
    frappe.db.sql("update `tabBin` set `actual_qty` = -1 where `warehouse` = %s and `item_code` = %s", (WA, I3))
    frappe.db.commit()
    T.morning_round(force=True)
    frappe.db.commit()
    back = cards_of("ST4", WA, ["new"])
    check("back_again_within_14_days", lambda: (len(back) == 1 and back[0].back_again_of == st4c.name, str(back)[:150]))
    frappe.db.sql("update `tabBin` set `actual_qty` = %s where `warehouse` = %s and `item_code` = %s", (q3, WA, I3))
    frappe.db.commit()

    # ---------------------------------------------------------------- F1: one failing check hides nothing
    real = C.CHECK_FUNCS["ST3"]

    def boom(ctx):
        raise RuntimeError("TEST T1 the check broke")
    C.CHECK_FUNCS["ST3"] = boom
    try:
        rf = T.morning_round(force=True)
        frappe.db.commit()
    finally:
        C.CHECK_FUNCS["ST3"] = real
    rr = (rf or {}).get("results") or {}
    check("f1_failing_check_is_failed_and_the_others_ran", lambda: (rr.get("ST3", {}).get("outcome") == "failed" and rr.get("ST4", {}).get("outcome") in ("ok", "cards")
                                                                    and rf["summary"] == "doubt", str(rr)[:200]))
    check("f1_failed_run_row_has_the_class_only", lambda: (frappe.db.exists("PARIS Team Run", {"check_id": "ST3", "error_class": "RuntimeError"}), ""))

    # ---------------------------------------------------------------- access (A1, A2)
    # Gemini team review R32 claim 3 (added; no existing check changed, D-072): a sweep whose urgent check failed keeps the cursor, so the next
    # sweep reads that window again; a clean sweep moves it (positive control)
    held_cur = (now_datetime() - datetime.timedelta(hours=2)).replace(microsecond=0)
    frappe.db.set_single_value("PARIS Settings", "team_sweep_cursor", str(held_cur), update_modified=False)
    frappe.db.commit()
    real_st1 = C.CHECK_FUNCS["ST1"]

    def broken_st1(ctx):
        raise RuntimeError("TEST broken ST1")

    C.CHECK_FUNCS["ST1"] = broken_st1
    try:
        T.sweep()
        frappe.db.commit()
    finally:
        C.CHECK_FUNCS["ST1"] = real_st1
    cur_after_fail = frappe.db.get_single_value("PARIS Settings", "team_sweep_cursor")
    check("r32_c3_a_failed_sweep_keeps_the_cursor", lambda: (get_datetime(cur_after_fail).replace(microsecond=0) == held_cur, f"{cur_after_fail} vs {held_cur}"))
    # D-072 (test fix): the site's own 5-minute sweep may hold the sweep lock for a moment (sweep() then returns None); try again a few times.
    # A clean sweep is made clean on purpose: on the fake data a real check may report itself incomplete (that keeps the cursor, by design),
    # so the positive control runs the urgent checks as clean stand-ins
    saved = dict(C.CHECK_FUNCS)
    for _cid in list(C.CHECK_FUNCS):
        if "U" in L.CHECKS.get(_cid, {}).get("when", ""):
            C.CHECK_FUNCS[_cid] = lambda ctx: C.result("ok")
    ok_res = None
    try:
        for _i in range(10):
            ok_res = T.sweep()
            frappe.db.commit()
            if ok_res is not None:
                break
            _time.sleep(3)
    finally:
        C.CHECK_FUNCS.clear()
        C.CHECK_FUNCS.update(saved)
    cur_after_ok = frappe.db.get_single_value("PARIS Settings", "team_sweep_cursor")
    check("r32_c3_a_clean_sweep_moves_the_cursor_positive_control", lambda: (get_datetime(cur_after_ok) > held_cur, f"{cur_after_ok} {ok_res}"[:200]))
    any_card = frappe.get_all(DT, pluck="name", limit=1)[0]
    any_msg = frappe.db.get_value("PARIS Team Message", {}, "name")
    others = {"cashier": U["cashier"], "branch_manager": U["mgr_a"], "accountant": U["acc"], "system_manager": U["sysmgr"], "plain": U["plain"],
              "administrator": "Administrator"}
    for who, user in others.items():
        check(f"a1_overview_refused_{who}", lambda user=user: refused(lambda: as_user(user, lambda: T.overview()), "OWNER_ONLY"))
        if who != "branch_manager":       # D-072 (T6 step 3): a TEAM-VIEW holder reads his own branch's allowed cards (the t6_staff checks)
            code = {"accountant": "OWNER_ONLY", "system_manager": "COMPANY_FIGURES", "administrator": "COMPANY_FIGURES"}.get(who)
            if code:
                check(f"a1_my_cards_refused_{who}", lambda user=user, code=code: refused(lambda: as_user(user, lambda: T.my_cards()), code))
            else:
                check(f"a1_my_cards_nothing_for_{who}", lambda user=user: empty_or_refused(lambda: (as_user(user, lambda: T.my_cards()) or {}).get("cards")))
        check(f"a1_act_refused_{who}", lambda user=user: refused(lambda: as_user(user, lambda: T.act(any_card, "seen")), "OWNER_ONLY"))
        check(f"a1_run_now_refused_{who}", lambda user=user: refused(lambda: as_user(user, lambda: T.run_now()), "OWNER_ONLY"))
        if user != "Administrator":
            check(f"a2_list_empty_{who}", lambda user=user: empty_or_refused(lambda: as_user(user, lambda: frappe.get_list(DT, pluck="name"))))
            check(f"a2_events_empty_{who}", lambda user=user: empty_or_refused(lambda: as_user(user, lambda: frappe.get_list("PARIS Team Card Event", pluck="name"))))
            check(f"a10_messages_empty_{who}", lambda user=user: empty_or_refused(lambda: as_user(user, lambda: frappe.get_list("PARIS Team Message", pluck="name"))))
            check(f"a10_message_count_zero_or_refused_{who}", lambda user=user: empty_or_refused(lambda: as_user(user, lambda: frappe.client.get_count("PARIS Team Message"))))
            check(f"a10_message_get_refused_{who}", lambda user=user: refused(lambda: as_user(user, lambda: frappe.client.get("PARIS Team Message", any_msg))))
            check(f"a2_get_refused_{who}", lambda user=user: refused(lambda: as_user(user, lambda: frappe.client.get(DT, any_card))))
            check(f"a2_count_zero_or_refused_{who}", lambda user=user: empty_or_refused(lambda: as_user(user, lambda: frappe.client.get_count(DT))))
            # Gemini team review R32 claim 1 (added, D-072): the child rows and the runs through their parent, and the report count, at the data level
            check(f"r32_c1_people_through_the_parent_empty_{who}", lambda user=user: empty_or_refused(lambda: as_user(user, lambda: frappe.get_list(
                "PARIS Team Card Person", parent_doctype=DT, fields=["user"], limit_page_length=5))))
            # D-072 (test fix): PARIS Team Card Event is not a child table (no parent column); its count is read the plain way
            check(f"r32_c1_events_count_zero_or_refused_{who}", lambda user=user: empty_or_refused(lambda: as_user(user, lambda: frappe.client.get_count(
                "PARIS Team Card Event"))))
            check(f"r32_c1_runs_empty_{who}", lambda user=user: empty_or_refused(lambda: as_user(user, lambda: frappe.get_list("PARIS Team Run", pluck="name"))))
            # D-072 (test fix): reportview.get_count reads its arguments from the request (form_dict), not from keyword arguments, and
            # frappe.set_user empties form_dict, so the request is set after the switch to the user
            def _report_count(user=user):
                from frappe.desk import reportview as RV

                def _as_request():
                    frappe.local.form_dict = frappe._dict(doctype=DT, filters="[]")
                    return RV.get_count()
                return as_user(user, _as_request)
            check(f"r32_c1_report_count_zero_or_refused_{who}", lambda f=_report_count: empty_or_refused(f))
        check(f"a2_request_route_refused_{who}", lambda user=user: refused(lambda: T.refuse_request(user, f"/api/resource/{DT}", {}), "OWNER_ONLY"))
        check(f"a10_message_route_refused_{who}", lambda user=user: refused(lambda: T.refuse_request(user, "/api/resource/PARIS Team Message", {}), "OWNER_ONLY"))
        check(f"a2_report_route_refused_{who}", lambda user=user: refused(lambda: T.refuse_request(user, "/api/method/frappe.desk.reportview.get",
                                                                                                    {"doctype": "PARIS Team Run"}), "OWNER_ONLY"))
    check("a1_guest_refused", lambda: refused(lambda: as_user("Guest", lambda: T.overview())))
    check("a2_owner_request_route_allowed", lambda: (T.refuse_request(OWNER, f"/api/resource/{DT}", {}) is None, ""))
    check("owner_reads_his_cards", lambda: (len(as_user(OWNER, lambda: T.my_cards())["cards"]) >= 1, ""))

    # ---------------------------------------------------------------- T6 step 3: the staff view (design 2.7; A1 to A6 with staff, A11)
    sctx = T._ctx("test")
    sv = {k: T.upsert(c, sctx)[0] for k, c in {
        "a": C.card("ST4", COMPANY, WA, f"t6s-a-{TAG}", "High", "TEST T6 staff A", quantity=1),
        "b": C.card("ST4", COMPANY, WB, f"t6s-b-{TAG}", "High", "TEST T6 staff B", quantity=1),
        "chain": C.card("HR2", COMPANY, None, f"t6s-chain-{TAG}", "Low", "TEST T6 chain", quantity=1),
        "cost": C.card("ST6", COMPANY, WA, f"t6s-cost-{TAG}", "Medium", "TEST T6 cost card", quantity=1, is_cost=True),
        "owner": C.card("FI5", COMPANY, WA, f"t6s-own-{TAG}", "High", "TEST T6 owner only", quantity=1),
        "self": C.card("FI1", COMPANY, WA, f"t6s-self-{TAG}", "High", "TEST T6 about him", amount=30, people=[U["mgr_a"]]),
        "dmg": C.card("ST6", COMPANY, WA, f"t6s-dmg-{TAG}", "Medium", "TEST T6 damaged", quantity=2, figures=[("قطع", 2), ("القيمة", 777, True)]),
    }.items()}
    frappe.db.commit()
    def seen(user):
        return {c["name"]: c for c in (as_user(user, lambda: T.my_cards()) or {}).get("cards") or []}
    ma = seen(U["mgr_a"])
    check("t6_staff_sees_his_branch_card", lambda: (sv["a"] in ma, str(list(ma))[:120]))
    for k in ("b", "chain", "cost", "owner", "self"):
        check(f"t6_staff_never_sees_the_{k}_card", lambda k=k: (sv[k] not in ma, ""))
    check("t6_staff_card_has_no_cost_figure", lambda: (sv["dmg"] in ma and [f["label"] for f in ma[sv["dmg"]]["figures"]] == ["قطع"]
                                                      and 777 not in [f["value"] for f in ma[sv["dmg"]]["figures"]], str(ma.get(sv["dmg"]))[:160]))
    check("t6_staff_card_names_no_people", lambda: (all("people" not in c and "amount" not in c for c in ma.values()), ""))
    mb = seen(U["mgr_b"])
    check("t6_other_manager_sees_only_his_branch", lambda: (sv["b"] in mb and sv["a"] not in mb, ""))
    check("t6_cashier_without_team_view_is_refused", lambda: refused(lambda: as_user(U["cashier"], lambda: T.my_cards())))
    check("t6_staff_reads_no_closed_history", lambda: (not (as_user(U["mgr_a"], lambda: T.my_cards(state="closed")) or {}).get("cards"), ""))
    own = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": f"{today} 08:00:00", "posting_date": str(today), "user": U["mgr_b"],
                          "pos_profile": frappe.db.get_value("POS Profile", {"warehouse": WB}, "name"), "company": COMPANY,
                          "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]})
    own.flags.ignore_permissions = True
    own.insert()
    own.submit()
    undo["openings"].append(own.name)
    frappe.db.commit()
    blind_b = as_user(U["mgr_b"], lambda: T.my_cards())
    check("t6_manager_with_his_own_open_shift_sees_no_card", lambda: (blind_b.get("blind") and not blind_b.get("cards"), str(blind_b)[:120]))
    od = frappe.get_doc("POS Opening Entry", own.name)
    od.flags.ignore_permissions = True
    od.cancel()
    undo["openings"].remove(own.name)
    frappe.db.commit()
    st_before = frappe.db.get_value(DT, sv["a"], "state")
    seen(U["mgr_a"])
    check("a9_staff_read_changes_nothing", lambda: (frappe.db.get_value(DT, sv["a"], "state") == st_before, ""))
    def block_dmg():
        return frappe.get_doc({"doctype": "PARIS Permission Rule", "user": U["mgr_a"], "action": "DMG-VIEW", "decision": "Block",
                               "reason": f"TEST T6 A11 block for run {TAG}"}).insert(ignore_permissions=True).name
    as_user(OWNER, block_dmg)
    frappe.db.commit()
    check("a11_a_blocked_source_hides_its_cards", lambda: (sv["dmg"] not in seen(U["mgr_a"]) and sv["a"] in seen(U["mgr_a"]), ""))
    def block_view():
        return frappe.get_doc({"doctype": "PARIS Permission Rule", "user": U["mgr_b"], "action": "TEAM-VIEW", "decision": "Block",
                               "reason": f"TEST T6 TEAM-VIEW block for run {TAG}"}).insert(ignore_permissions=True).name
    as_user(OWNER, block_view)
    frappe.db.commit()
    check("t6_team_view_blocked_refuses_the_page", lambda: refused(lambda: as_user(U["mgr_b"], lambda: T.my_cards())))

    # ---------------------------------------------------------------- A7: nobody writes a team row
    def forge():
        d = frappe.get_doc({"doctype": DT, "check_id": "ST1", "identity": "forged", "state": "new", "open_key": f"forged-{TAG}"})
        d.flags.ignore_permissions = True
        d.insert()
    check("a7_forge_card_refused_owner", lambda: refused(lambda: as_user(OWNER, forge), "TEAM_LOCKED"))
    check("a7_forge_card_refused_administrator", lambda: refused(forge, "TEAM_LOCKED"))

    def edit():
        d = frappe.get_doc(DT, any_card)
        d.headline = "forged"
        d.flags.ignore_permissions = True
        d.save()
    check("a7_edit_card_refused", lambda: refused(edit, "TEAM_LOCKED"))
    check("a7_delete_card_refused", lambda: raises(lambda: frappe.delete_doc(DT, any_card, ignore_permissions=True)))
    frappe.db.rollback()
    check("a7_rename_card_refused", lambda: raises(lambda: frappe.rename_doc(DT, any_card, f"x-{TAG}", force=True)))
    frappe.db.rollback()

    def forge_event():
        d = frappe.get_doc({"doctype": "PARIS Team Card Event", "card": any_card, "action": "forged"})
        d.flags.ignore_permissions = True
        d.insert()
    check("a7_forge_event_refused", lambda: refused(forge_event, "TEAM_LOCKED"))

    def forge_run():
        d = frappe.get_doc({"doctype": "PARIS Team Run", "run_key": f"morning|{add_days(today, 1)}", "check_id": "*"})
        d.flags.ignore_permissions = True
        d.insert()
    check("a7_forge_run_refused", lambda: refused(forge_run, "TEAM_LOCKED"))

    def share():
        frappe.get_doc({"doctype": "DocShare", "share_doctype": DT, "share_name": any_card, "user": U["mgr_a"], "read": 1}).insert(ignore_permissions=True)
    check("a7_share_refused", lambda: refused(share, "TEAM_LOCKED"))
    frappe.db.rollback()
    check("a7_card_unchanged", lambda: (frappe.db.get_value(DT, any_card, "headline") != "forged" and bool(frappe.db.exists(DT, any_card))
                                        and not frappe.db.exists(DT, {"identity": "forged"}), ""))

    # ---------------------------------------------------------------- F3 (design 2.5, 23 Dec): back at 21:50 the round runs, late; after 22:00 it is missed
    late_at = datetime.datetime.combine(add_days(today, -4), datetime.time(21, 50))
    rl = T.morning_round(now=late_at)
    frappe.db.commit()
    check("f3_back_at_21_50_the_round_runs_late", lambda: (bool(rl) and rl.get("late") is True
                                                           and "late" in (frappe.db.get_value("PARIS Team Run", {"run_key": f"morning|{late_at.date()}"}, "notes") or ""), str(rl)[:120]))
    past = datetime.datetime.combine(add_days(today, -3), datetime.time(22, 10))
    check("f3_back_at_22_10_the_round_is_recorded_missed", lambda: (T.morning_round(now=past) is None
                                                                   and frappe.db.get_value("PARIS Team Run", {"run_key": f"morning|{past.date()}"}, "outcome") == "missed", ""))
    frappe.db.commit()

    # ---------------------------------------------------------------- Gemini R31 claim 2: a busy answer does not use his 10 minutes
    frappe.db.set_single_value("PARIS Settings", "team_last_run_now", None, update_modified=False)
    frappe.db.commit()
    real_round = T.morning_round
    T.morning_round = lambda **k: None          # another worker holds the lock
    try:
        busy = as_user(OWNER, lambda: T.run_now())
    finally:
        T.morning_round = real_round
    frappe.db.commit()
    check("r31_c2_busy_says_busy", lambda: (busy == {"summary": "busy"}, str(busy)[:80]))
    try:
        again, err2 = as_user(OWNER, lambda: T.run_now()), ""
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        again, err2 = None, _err(e)
    frappe.db.commit()
    check("r31_c2_after_busy_he_can_run_again_at_once", lambda: (bool(again) and again.get("summary") in ("cards", "doubt", "all_clear"), err2[:150]))

    # ---------------------------------------------------------------- run now
    frappe.db.set_single_value("PARIS Settings", "team_last_run_now", None, update_modified=False)
    frappe.db.commit()
    rn = as_user(OWNER, lambda: T.run_now())
    frappe.db.commit()
    check("run_now_owner", lambda: (bool(rn) and rn.get("summary") in ("cards", "doubt", "all_clear"), str(rn)[:120]))
    check("run_now_again_waits", lambda: raises(lambda: as_user(OWNER, lambda: T.run_now()), "TEAM_WAIT"))
    frappe.db.rollback()
    frappe.db.set_single_value("PARIS Settings", "team_last_run_now", None, update_modified=False)
    frappe.db.commit()
    check("run_now_unknown_manager_refused", lambda: raises(lambda: as_user(OWNER, lambda: T.run_now(manager="nobody")), "BAD_PAYLOAD"))
    frappe.db.rollback()

    # ---------------------------------------------------------------- Gemini R31 claim 3: the run row counts the cards still open
    real_checks = T.run_checks
    T.run_checks = lambda ids, ctx, mode: {i: {"outcome": "ok", "cards": [], "complete": True} for i in ids}
    try:
        r3 = T.morning_round(force=True)
    finally:
        T.run_checks = real_checks
    frappe.db.commit()
    open_now = frappe.db.count(DT, {"state": ["in", list(L.OPEN_STATES)]})
    check("r31_c3_round_with_open_cards_is_not_all_clear", lambda: (open_now > 0 and bool(r3) and r3["summary"] != "all_clear"
                                                                   and frappe.db.get_value("PARIS Team Run", r3["run"], "outcome") != "all_clear",
                                                                   f"open={open_now} {str(r3)[:120]}"))

    # ---------------------------------------------------------------- off again (R1)
    if NEED_STEPUP[0]:
        frappe.db.set_single_value("PARIS Settings", "team_enabled", 0, update_modified=False)
        frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
    else:
        save_settings(OWNER, team_enabled=0)
    frappe.db.commit()
    n1 = frappe.db.count(DT)
    check("r1_switched_off_nothing_runs", lambda: (T.morning_round(force=True) is None and T.sweep() is None and frappe.db.count(DT) == n1, ""))
    check("r1_cards_stay_readable_by_the_owner", lambda: (len(as_user(OWNER, lambda: T.my_cards(state="closed"))["cards"]) >= 1, ""))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_team1_runtime", "exec"), {"__name__": "__paris_team1__"})

print("INFO paris_team1 end of script", flush=True)
