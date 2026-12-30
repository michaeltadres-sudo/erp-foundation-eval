"""MFG-TRIAL on a real site (fake data only; only CHECK / INFO lines): ONE BELLA model made in ERPNext's own manufacturing with this program
installed. What must hold (CHECK paris_mfg_trial <name>=PASS|FAIL): only the owner drafts a model's cost from his piece rates (never a D-036
account; a stage with no rate is refused); the draft BOM's cost of a piece is materials + the stages' rates; once he submits it, a Work Order of
10 pieces goes through ERPNext's own stock entries (materials to work in progress, then the finished pieces) past this program's stock
guards; the finished pieces are in stock at materials + labour each; the materials left the store. INFO lines report what a Manufacturing User
reads on a BOM (facts for the owner's decision, nothing decided here). Script shape: one raw string run by exec() in a fresh namespace."""
SRC = r'''
import json
import secrets

import frappe
import frappe.client  # noqa: F401
from frappe.utils import flt, nowdate

SYS = "paris_mfg_trial"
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
    email = f"mfg.{key}.{TAG}@example.com"
    pwd = "T-" + secrets.token_hex(10) + "-Aa9!"
    PASSWORDS[email] = pwd
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"MFG {key}", "send_welcome_email": 0, "new_password": pwd})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_warehouse(key):
    w = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"MFG {key} {TAG}", "company": COMPANY})
    w.insert(ignore_permissions=True)
    return w.name


def make_item(key, group, stock=1, uom="Nos"):
    code = f"TEST-MFG-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": f"TEST MFG {key}", "item_group": group, "stock_uom": uom,
                    "is_stock_item": stock}).insert(ignore_permissions=True)
    return code


def make_operation(key):
    d = frappe.get_doc({"doctype": "Operation", "description": f"TEST MFG {key}"})
    d.insert(ignore_permissions=True, set_name=f"TEST MFG {key} {TAG}")
    return d.name


def receive(wh, lines):
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": COMPANY,
                         "to_warehouse": wh, "items": [{"item_code": i, "qty": q, "t_warehouse": wh, "basic_rate": r} for i, q, r in lines]})
    se.insert(ignore_permissions=True)
    se.submit()


def bin_of(item, wh):
    b = frappe.db.get_value("Bin", {"item_code": item, "warehouse": wh}, ["actual_qty", "valuation_rate"], as_dict=True)
    return b or frappe._dict(actual_qty=0, valuation_rate=0)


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
    from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry
    from paris_erp import access_control as AC
    from paris_erp import manufacturing as MF
    from paris_erp import owner as OW
    from paris_erp import payroll as PY
    frappe.set_user("Administrator")
    AC._stepup_needed = lambda: False          # the owner's step-up code is entered
    U = {"mfg": make_user("mfg", ["Manufacturing User"]), "stock": make_user("stk", ["Stock User"]), "boss": make_user("boss", ["Manufacturing Manager"]), "sysmgr": make_user("sys", ["System Manager"]),
         "owner2": make_user("own", ["System Manager"])}
    OWNER = OW.owner_account() or "Administrator"
    parent = frappe.get_all("Item Group", filters={"is_group": 1}, pluck="name", order_by="lft asc", limit=1)[0]
    g = frappe.get_doc({"doctype": "Item Group", "item_group_name": f"TEST MFG {TAG}", "parent_item_group": parent, "is_group": 0})
    g.insert(ignore_permissions=True)
    STORE, WIP, FG = make_warehouse("STORE"), make_warehouse("WIP"), make_warehouse("FG")
    # review 1 #1: fabric is bought by the metre (a fraction of a metre per piece); "Nos" takes whole numbers only
    if not frappe.db.exists("UOM", "Meter"):
        frappe.get_doc({"doctype": "UOM", "uom_name": "Meter", "must_be_whole_number": 0}).insert(ignore_permissions=True)
    frappe.db.set_value("UOM", "Meter", "must_be_whole_number", 0)
    FABRIC, THREAD, MODEL = make_item("FABRIC", g.name, uom="Meter"), make_item("THREAD", g.name), make_item("DRESS", g.name)
    LACE = make_item("LACE", g.name)        # counted in whole pieces
    OPS = {k: make_operation(k) for k in ("CUT", "SEW", "IRON", "PRESS")}
    receive(STORE, [(FABRIC, 100, 40), (THREAD, 50, 3)])
    comp = frappe.get_doc("Company", COMPANY)
    if not comp.default_operating_cost_account:
        acc = frappe.get_all("Account", filters={"company": COMPANY, "root_type": "Expense", "is_group": 0}, pluck="name", order_by="name", limit=1)
        frappe.db.set_value("Company", COMPANY, "default_operating_cost_account", acc[0] if acc else None)
    month = nowdate()[:7]
    why = lambda: f"TEST MFG {TAG} the rate of this stage for the trial {secrets.token_hex(2)}"   # noqa: E731

    def prate(op, rate, item=None):
        return as_user(OWNER, lambda: frappe.get_doc({"doctype": "PARIS Piece Rate", "operation": op, "item": item, "rate": rate, "from_month": month,
                                                     "reason": why()}).insert().name)
    prate(OPS["CUT"], 1.5)
    prate(OPS["SEW"], 4)
    prate(OPS["SEW"], 6, item=MODEL)          # this model's own sewing rate
    prate(OPS["IRON"], 1)
    frappe.db.commit()
    stages = [OPS["CUT"], OPS["SEW"], OPS["IRON"]]
    mats = [{"item_code": FABRIC, "qty": 2.5}, {"item_code": THREAD, "qty": 1}]

    def draft(user, st=stages):
        return as_user(user, lambda: MF.draft_bom(MODEL, json.dumps(mats), json.dumps(st), 1, None, COMPANY))

    check("a_manufacturing_manager_does_not_draft_the_cost", lambda: refused(lambda: draft(U["boss"]), "OWNER_ONLY"))
    check("a_system_manager_does_not_draft_the_cost", lambda: refused(lambda: draft(U["sysmgr"])))
    # review 1 #4: D-036 with a designated owner (CI has none: one is named for these checks only, restored at once)
    orig_owner = OW.owner_account
    OW.owner_account = lambda: U["owner2"]
    try:
        check("d036_administrator_does_not_draft_the_cost", lambda: refused(lambda: draft("Administrator"), "COMPANY_FIGURES"))
        check("d036_a_system_manager_does_not_draft_the_cost", lambda: refused(lambda: draft(U["sysmgr"]), "COMPANY_FIGURES"))
        check("d036_administrator_refused_at_the_route", lambda: refused(lambda: PY.refuse_request("Administrator", "/api/method/paris_erp.manufacturing.draft_bom", {}),
                                                                         "COMPANY_FIGURES"))
    finally:
        OW.owner_account = orig_owner
    frappe.db.rollback()
    check("a_fraction_of_a_whole_piece_is_refused", lambda: raises(lambda: as_user(OWNER, lambda: MF.draft_bom(MODEL, json.dumps(mats + [{"item_code": LACE, "qty": 0.5}]),
                                                                                                             json.dumps(stages), 1, None, COMPANY)), "BAD_PAYLOAD"))
    check("a_quantity_of_zero_is_refused", lambda: raises(lambda: as_user(OWNER, lambda: MF.draft_bom(MODEL, json.dumps(mats), json.dumps(stages), 0, None, COMPANY)), "BAD_PAYLOAD"))
    frappe.db.rollback()
    check("a_stage_with_no_rate_is_refused", lambda: raises(lambda: draft(OWNER, stages + [OPS["PRESS"]]), "NO_RATE"))
    frappe.db.rollback()
    D = draft(OWNER)
    frappe.db.commit()
    _info(f"draft {D}")
    check("the_cost_of_a_piece_is_materials_and_labour", lambda: (D["materials_per_piece"] == 103 and D["labour_per_piece"] == 8.5 and D["cost_per_piece"] == 111.5, str(D)))
    check("it_is_a_draft", lambda: (frappe.db.get_value("BOM", D["bom"], "docstatus") == 0, ""))
    check("the_draft_is_logged_without_amounts", lambda: (bool(frappe.get_all("PARIS Audit Log", filters={"event": "model_cost_drafted", "reference_name": D["bom"]}, limit=1))
                                                           and "8.5" not in (frappe.db.get_value("PARIS Audit Log", {"event": "model_cost_drafted", "reference_name": D["bom"]}, "details") or ""), ""))
    # the owner looks at it and submits it in ERPNext; then a Work Order of 10 pieces
    as_user(OWNER, lambda: frappe.get_doc("BOM", D["bom"]).submit())
    frappe.db.commit()

    def make_wo():
        w = frappe.get_doc({"doctype": "Work Order", "production_item": MODEL, "bom_no": D["bom"], "qty": 10, "company": COMPANY, "wip_warehouse": WIP,
                            "fg_warehouse": FG, "source_warehouse": STORE, "planned_start_date": frappe.utils.now_datetime(), "use_multi_level_bom": 0})
        w.insert()
        w.submit()
        return w.name
    made = []
    ok_wo = check("a_work_order_of_ten_pieces", lambda: (bool(made.append(as_user(OWNER, make_wo)) or made[0]), ""))
    if ok_wo:
        wo = made[0]
        frappe.db.commit()

        def entry(purpose):
            def go():
                se = frappe.get_doc(make_stock_entry(wo, purpose, 10))
                se.insert()
                se.submit()
                return se.name
            return as_user(OWNER, go)
        ok_t = check("the_materials_go_to_work_in_progress", lambda: (bool(entry("Material Transfer for Manufacture")), ""))
        frappe.db.commit()
        if ok_t:
            check("the_store_gave_the_materials", lambda: (bin_of(FABRIC, STORE).actual_qty == 75 and bin_of(THREAD, STORE).actual_qty == 40,
                                                           f"{bin_of(FABRIC, STORE)} {bin_of(THREAD, STORE)}"))
            ok_m = check("the_ten_pieces_are_made", lambda: (bool(entry("Manufacture")), ""))
            frappe.db.commit()
            if ok_m:
                fg = bin_of(MODEL, FG)
                check("the_pieces_are_in_stock_at_materials_and_labour", lambda: (fg.actual_qty == 10 and abs(flt(fg.valuation_rate) - 111.5) < 0.01, str(fg)))
                check("nothing_is_left_in_work_in_progress", lambda: (bin_of(FABRIC, WIP).actual_qty == 0 and bin_of(THREAD, WIP).actual_qty == 0, ""))
                ste = frappe.get_all("Stock Entry", filters={"work_order": wo, "purpose": "Manufacture", "docstatus": 1}, pluck="name", limit=1)
                for who in ("stock", "mfg"):
                    try:
                        x = as_user(U[who], lambda: frappe.client.get("Stock Entry", ste[0]))
                        _info(f"{who}_reads_the_manufacture_entry labour_line={'shown' if flt(x.get('total_additional_costs')) else 'hidden'} "
                              f"piece_cost={'shown' if any(flt(i.get('valuation_rate')) for i in x.get('items') or []) else 'hidden'}")
                    except Exception as e:  # noqa: BLE001
                        _info(f"{who}_reads_the_manufacture_entry refused {type(e).__name__}")
                check("the_work_order_is_done", lambda: (frappe.db.get_value("Work Order", wo, "status") == "Completed", frappe.db.get_value("Work Order", wo, "status")))
    # facts for the owner (no decision here): what a Manufacturing User reads on a BOM
    for who in ("mfg", "boss"):
        _info(f"{who} reads the BOM")
        try:
            b = as_user(U[who], lambda who=who: frappe.client.get("BOM", D["bom"]))
            _info(f"{who}_reads_bom total_cost={'shown' if flt(b.get('total_cost')) else 'hidden'} operating_cost={'shown' if flt(b.get('operating_cost')) else 'hidden'} "
                  f"material_rate={'shown' if any(flt(i.get('rate')) for i in b.get('items') or []) else 'hidden'}")
        except BaseException as e:  # noqa: BLE001 - a fact line, whatever stops the read
            _info(f"{who}_reads_bom refused {type(e).__name__}")


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_mfg_trial_runtime", "exec"), {"__name__": "__paris_mfg_trial__"})

print("INFO paris_mfg_trial end of script", flush=True)
