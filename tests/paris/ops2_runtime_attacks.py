"""OPS-2 (D-128 (c)): a dry run of the FIRST stocktake of a branch (the Paris branch pilot) with the existing stocktake feature (F4), on a
real site, with fake data at a branch's scale: a new branch warehouse with no stock, 1,500 variants (100 models x 3 colours x 5 sizes)
loaded with a barcode, a cost and a retail price, about 10,000 pieces counted blind by two named counters (grid entries and barcode
scans), the second count, reasons, the owner's approval and the opening stock posted.
Run in `bench --site frontend console` by paris-features.yml. Fake data only (TEST users with random passwords, a TEST warehouse and
items); nothing is sent (the owner's WhatsApp message is only queued, Pending). Only CHECK lines are printed (with the timings in their
detail); an unexpected error prints a FAIL line.
The checks state how the feature behaves today for an opening count. Some of them record friction rather than a defect (every item goes to
a second count; every line needs a reason; the opening shows as surplus in the shrinkage report): docs/OPS2_paris_stocktake.md reports
them to Michael with the options; nothing is changed in the feature by this script.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import random
import secrets
import time

import frappe
from frappe.utils import flt, nowdate

SYS = "paris_ops2"
DT = "PARIS Stocktake"
CDT = "PARIS Stocktake Count"
LDT = "PARIS Stocktake Line"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
MODELS, COLOURS, SIZES = 100, ("BLK", "WHT", "NVY"), ("S", "M", "L", "XL", "2XL")
SCANNED = 200            # items whose pieces are all scanned one by one (the rest typed in the grid)
MISCOUNT = 10            # items counted one piece too many the first time, right the second time


def _out(name, ok, detail=""):
    print(f"CHECK {SYS} {name}={'PASS' if ok else 'FAIL'} {detail}".rstrip(), flush=True)


def _err(e):
    msg = str(e)
    if not msg.strip():
        log = [str(m.get("message") if isinstance(m, dict) else m) for m in (getattr(frappe.local, "message_log", None) or [])][-1:]
        msg = " ".join(log)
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


def raises(fn, code):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return (code in str(e) or code in _err(e)), _err(e)[:160]
    return False, "no error"


def as_user(user, fn):
    from paris_erp import branch as B
    from paris_erp import stocktake as S
    frappe.set_user(user)
    B.clear_cache()
    S._clear_counter_cache()
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()
        S._clear_counter_cache()


def make_user(key, roles):
    email = f"ops2.{key}.{TAG}@example.com"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"OPS2 {key}", "send_welcome_email": 0,
                        "new_password": "T-" + secrets.token_hex(10) + "-Aa9!"})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST OPS2 {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 1,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST OPS2 stocktake dry run profile made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def run():
    from paris_erp import owner as OW
    from paris_erp import stocktake as S
    frappe.set_user("Administrator")
    rnd = random.Random(20261219)
    t = {}
    # ---------------------------------------------------------------- the branch and the item list (what Michael prepares)
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST OPS2 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    WH = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"TEST OPS2 Paris {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
    U = {"mgr": make_user("mgr", ["PARIS Branch Manager"]), "mgr2": make_user("mgr2", ["PARIS Branch Manager"])}
    make_profile(WH, [U["mgr"], U["mgr2"]], cust)
    group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
    t0 = time.time()
    ITEMS = []          # (code, barcode, cost, true pieces on the shelf)
    for m in range(MODELS):
        cost = 80 + 5 * (m % 40)
        for c in COLOURS:
            for s in SIZES:
                code = f"TEST-OPS2-{m:03d}-{c}-{s}-{TAG}"
                bc = f"62{secrets.randbelow(10 ** 11):011d}"
                frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": f"TEST Paris model {m:03d} {c} {s}", "item_group": group,
                                "stock_uom": "Nos", "is_stock_item": 1, "valuation_rate": cost, "barcodes": [{"barcode": bc}]}).insert(ignore_permissions=True)
                frappe.get_doc({"doctype": "Item Price", "item_code": code, "price_list": "TEST RETAIL", "price_list_rate": cost * 2}).insert(ignore_permissions=True)
                ITEMS.append((code, bc, cost, rnd.choice((1, 2, 2, 3, 4, 5, 6, 8, 10, 12))))
        if m % 20 == 19:
            frappe.db.commit()
    frappe.db.commit()
    t["load"] = time.time() - t0
    N, PIECES = len(ITEMS), sum(x[3] for x in ITEMS)
    VALUE = round(sum(x[2] * x[3] for x in ITEMS), 2)
    check("dryrun_items_loaded_with_barcode_cost_price", lambda: (N == MODELS * len(COLOURS) * len(SIZES)
                                                                  and frappe.db.count("Item Barcode", {"parent": ["like", f"TEST-OPS2-%-{TAG}"]}) == N,
                                                                  f"items={N} pieces={PIECES} value={VALUE} load_seconds={t['load']:.0f}"))
    check("dryrun_branch_starts_empty", lambda: (not frappe.db.sql("select sum(actual_qty) from tabBin where warehouse=%s", WH)[0][0], ""))
    OWNER = OW.owner_account() or "Administrator"

    # ---------------------------------------------------------------- open and count blind (two counters)
    ST = as_user(U["mgr"], lambda: S.open_count(WH, [U["mgr"], U["mgr2"]], note="TEST OPS2 first stocktake of a branch"))["name"]
    frappe.db.commit()
    scanned = set(x[0] for x in ITEMS[:SCANNED])
    wrong = set(x[0] for x in ITEMS[SCANNED:SCANNED + MISCOUNT])
    t0 = time.time()
    n_scans = 0
    for i, (code, bc, cost, qty) in enumerate(ITEMS):
        who = U["mgr"] if i % 2 == 0 else U["mgr2"]
        if code in scanned:
            for _ in range(qty):
                as_user(who, lambda bc=bc: S.add_count(ST, None, barcode=bc))
                n_scans += 1
        else:
            as_user(who, lambda code=code, qty=qty: S.add_count(ST, qty + (1 if code in wrong else 0), item_code=code))
        if i % 100 == 99:
            frappe.db.commit()
    frappe.db.commit()
    t["count"] = time.time() - t0
    entries = frappe.db.count(CDT, {"stocktake": ST})
    check("dryrun_counted_blind_two_counters", lambda: (frappe.db.get_value(DT, ST, "status") == "Counting" and frappe.db.count(LDT, {"stocktake": ST}) == 0
                                                        and flt(frappe.db.sql(f"select sum(qty) from `tab{CDT}` where stocktake=%s", ST)[0][0]) == PIECES + MISCOUNT,
                                                        f"entries={entries} scans={n_scans} count_seconds={t['count']:.0f} ms_per_entry={1000 * t['count'] / max(entries, 1):.0f}"))

    # ---------------------------------------------------------------- first submission: what goes to the second count
    t0 = time.time()
    s1 = as_user(U["mgr"], lambda: S.submit(ST))
    frappe.db.commit()
    t["submit1"] = time.time() - t0
    rec = [x["item_code"] for x in s1.get("recount_items") or []]
    over3 = sorted(x[0] for x in ITEMS if x[3] + (1 if x[0] in wrong else 0) > S.limits()[0])
    # FRICTION (reported, not changed): from an empty branch every item above the per-item limit differs from zero, so it is counted twice
    check("dryrun_first_count_sends_every_item_above_the_limit_to_a_second_count", lambda: (s1.get("status") == "Recount" and sorted(rec) == over3,
                                                                                         f"second_count_items={len(rec)} of {N} submit_seconds={t['submit1']:.0f}"))

    # ---------------------------------------------------------------- second count of those items (the miscounted ones right this time)
    truth = {x[0]: x[3] for x in ITEMS}
    t0 = time.time()
    for i, code in enumerate(rec):
        who = U["mgr"] if i % 2 == 0 else U["mgr2"]
        as_user(who, lambda code=code: S.add_count(ST, truth[code], item_code=code))
        if i % 100 == 99:
            frappe.db.commit()
    frappe.db.commit()
    t["recount"] = time.time() - t0
    t0 = time.time()
    as_user(U["mgr"], lambda: S.submit(ST))
    frappe.db.commit()
    t["submit2"] = time.time() - t0
    lines = {r.item_code: r for r in frappe.get_all(LDT, filters={"stocktake": ST}, fields=["item_code", "system_qty", "counted_qty", "diff_qty"],
                                                   limit_page_length=0)}
    wrong_small = [c for c in wrong if c not in rec]       # one too many but within the limit: not recounted, stays one too many
    check("dryrun_submitted_large_one_line_per_item", lambda: (frappe.db.get_value(DT, ST, ["status", "tier"]) == ("Submitted", "Large") and len(lines) == N,
                                                               f"lines={len(lines)} recount_seconds={t['recount']:.0f} submit_seconds={t['submit2']:.0f}"))
    check("dryrun_counted_equals_shelf_after_second_count", lambda: (all(flt(lines[c].counted_qty) == truth[c] + (1 if c in wrong_small else 0) for c in truth)
                                                                     and all(flt(lines[c].system_qty) == 0 for c in truth),
                                                                     f"miscounted_within_limit_not_recounted={len(wrong_small)} of {MISCOUNT}"))
    # FRICTION: every line of an opening count is a difference and needs one of theft / damage / error / unknown
    check("dryrun_approval_needs_a_reason_on_every_line", lambda: raises(lambda: as_user(OWNER, lambda: S.approve(ST)), "STK_REASON_REQUIRED"))
    frappe.db.rollback()
    t0 = time.time()
    for i, code in enumerate(lines):
        as_user(U["mgr"], lambda code=code: S.set_reason(ST, code, "Unknown"))
        if i % 200 == 199:
            frappe.db.commit()
    frappe.db.commit()
    t["reasons"] = time.time() - t0
    check("dryrun_reasons_set", lambda: (frappe.db.count(LDT, {"stocktake": ST, "reason": ["is", "set"]}) == N, f"reason_seconds={t['reasons']:.0f}"))
    check("dryrun_branch_manager_cannot_approve_the_opening", lambda: raises(lambda: as_user(U["mgr"], lambda: S.approve(ST)), "NOT_ALLOWED"))
    frappe.db.rollback()

    # ---------------------------------------------------------------- the owner approves: the opening stock is posted
    sr0 = frappe.db.count("Stock Reconciliation")
    t0 = time.time()
    as_user(OWNER, lambda: S.approve(ST, note="TEST OPS2 opening stock approved"))
    frappe.db.commit()
    t["approve"] = time.time() - t0
    RE = frappe.db.get_value(DT, ST, "receipt_entry")
    bins = dict(frappe.db.sql("select item_code, actual_qty from tabBin where warehouse=%s", WH))
    posted = sum(flt(v) for v in bins.values())
    expect = PIECES + len(wrong_small)
    check("dryrun_opening_posted_as_one_material_receipt", lambda: (frappe.db.get_value(DT, ST, "status") == "Posted"
                                                                     and frappe.db.get_value("Stock Entry", RE, ["purpose", "docstatus"]) == ("Material Receipt", 1)
                                                                     and not frappe.db.get_value(DT, ST, "issue_entry")
                                                                     and frappe.db.count("Stock Reconciliation") == sr0,
                                                                     f"approve_seconds={t['approve']:.0f}"))
    check("dryrun_stock_on_hand_equals_the_count", lambda: (posted == expect and all(flt(bins.get(c)) == flt(lines[c].counted_qty) for c in truth),
                                                            f"pieces={posted} expected={expect}"))
    sval = flt(frappe.db.sql("select sum(stock_value_difference) from `tabStock Ledger Entry` where voucher_no=%s and is_cancelled=0", RE)[0][0])
    expect_val = round(VALUE + sum(truth_c[2] for truth_c in ITEMS if truth_c[0] in wrong_small), 2)
    check("dryrun_opening_valued_at_the_loaded_cost", lambda: (abs(sval - expect_val) < 0.01, f"stock_value={sval} expected={expect_val}"))
    check("dryrun_owner_alert_queued_not_sent", lambda: (bool(frappe.get_all("PARIS WhatsApp Message", filters={"status": "Pending", "message": ["like", f"%{ST}%"]},
                                                                            limit=1)) if frappe.db.exists("DocType", "PARIS WhatsApp Message") else True,
                                                         ""))
    # FRICTION: the opening shows in the month's shrinkage report as surplus with the reason "unknown"
    def report():
        r = as_user(OWNER, lambda: S.shrinkage_report(nowdate()[:7]))
        mine = [x for x in r.get("lines") or [] if x.get("stocktake") == ST]
        return len(mine) == N, f"opening_lines_in_shrinkage_report={len(mine)}"
    check("dryrun_opening_counts_as_surplus_in_the_shrinkage_report", report)
    print(f"CHECK {SYS} dryrun_timings=PASS " + " ".join(f"{k}={v:.0f}s" for k, v in t.items()) + f" stocktake={ST}", flush=True)


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_ops2_runtime", "exec"), {"__name__": "__paris_ops2__"})

print("INFO paris_ops2 end of script", flush=True)
