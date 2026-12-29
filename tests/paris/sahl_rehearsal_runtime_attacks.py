"""D-145 item 10 (owner, 26 Dec 2026, «آه، ابدأ فيهم»): A REHEARSAL OF THE MOVE FROM SAHL, ON INVENTED DATA. FAKE data only.

The data import wizard (F6) is checked piece by piece in f6_runtime_attacks.py. This is the whole move, in the order the real one would run,
at a shop-like size, with every total checked against the files afterwards: 30 models in 3 sizes and 3 colours (270 pieces' codes) and 10
plain items, with Arabic names, barcodes and prices; 80 customers (opening balances, credit limits, mobiles with their leading 0); 15
suppliers (what we owe them); the suppliers' invoice lines for the FIFO opening lots; opening stock in 3 branches. Then:
- every file's dry run is clean and leaves nothing; every commit makes what its dry run said;
- items: every code, variant, barcode and price is there; the Arabic names are kept;
- money: the customers' opening balances add up to the file's total, and so do the suppliers'; the opening entries balance (debit = credit);
- stock: each branch holds exactly its counted pieces, and the stock value equals the FIFO lots' cost;
- the timings of each step (INFO lines), so the real move can be planned;
- the undo, in the reverse order: stock, suppliers, customers, items, each back to nothing.
Prints CHECK sahl_rehearsal <name>=PASS|FAIL. The Sahl column names are the wizard's template (NOT confirmed against a real Sahl export)."""
import base64
import json
import random
import secrets
import time
import traceback

import frappe

import paris_erp.owner as OW
from paris_erp import data_import as DI
from paris_erp import import_logic as L

TAG = secrets.token_hex(3).upper()
OWNER = f"sahl.owner.{TAG.lower()}@example.com"
SETTINGS, RUN = "PARIS Settings", "PARIS Import Run"
RNG = random.Random(int(TAG, 16))
S = {}


def check(name, ok, detail=""):
    print(f"CHECK sahl_rehearsal {name}={'PASS' if ok else 'FAIL'} {str(detail)[:300]}".rstrip(), flush=True)


def info(msg):
    print(f"INFO sahl_rehearsal {msg}", flush=True)


def b64(rows):
    return base64.b64encode(L.write_xlsx(rows)).decode()


def party_total(party_type, names):
    if not names:
        return 0.0
    r = frappe.db.sql("select coalesce(sum(debit - credit), 0) from `tabGL Entry` where party_type = %s and party in %s and is_cancelled = 0",
                      (party_type, tuple(names)))
    return round(float(r[0][0]), 2)


def step(name, target, filename, rows, **setkw):
    """upload with the Sahl template, dry run (clean, leaves nothing), commit; the timings in INFO"""
    t0 = time.time()
    up = DI.upload(target, filename, b64(rows), "Sahl")
    if setkw:
        DI.set_mapping(up["run"], up["mapping"], **setkw)
    check(f"{name}_mapped_by_the_sahl_template", not up["problems"], up["problems"])
    t1 = time.time()
    d = DI.dry_run(up["run"])
    t2 = time.time()
    check(f"{name}_dry_run_clean", d["ok"], json.dumps(d["report"]["errors"][:3], ensure_ascii=False))
    c = DI.commit(up["run"])
    t3 = time.time()
    would = {k: v for k, v in (d.get("would_create") or {}).items() if v}
    check(f"{name}_commit_makes_what_the_dry_run_said", all((c.get("created") or {}).get(k) == v for k, v in would.items()),
          f"{c.get('created')} vs {would}")
    info(f"{name}: {len(rows) - 1} rows, upload {t1 - t0:.1f}s, dry run {t2 - t1:.1f}s, commit {t3 - t2:.1f}s")
    S[name] = up["run"]
    return up["run"], d


def section(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(f"{name}_crashed_{type(e).__name__}", False, str(e)[:300])
        info(traceback.format_exc()[-900:])


orig_owner = OW.owner_account
mode_before = frappe.db.get_single_value(SETTINGS, "setup_load_mode"), frappe.db.get_single_value(SETTINGS, "setup_load_mode_expires")
try:
    frappe.set_user("Administrator")
    if not frappe.db.exists("User", OWNER):
        u = frappe.get_doc({"doctype": "User", "email": OWNER, "first_name": "Sahl rehearsal owner", "send_welcome_email": 0,
                            "roles": [{"role": r} for r in ("System Manager", "Item Manager", "Stock Manager", "Accounts Manager", "Sales Manager",
                                                            "Purchase Manager") if frappe.db.exists("Role", r)]})
        u.flags.ignore_permissions = True
        u.insert()
    OW.owner_account = lambda: OWNER
    frappe.db.set_single_value(SETTINGS, "setup_load_mode", 1)
    frappe.db.set_single_value(SETTINGS, "setup_load_mode_expires", frappe.utils.add_days(frappe.utils.nowdate(), 5))
    frappe.db.commit()
    company = DI._company()
    abbr = frappe.db.get_value("Company", company, "abbr")
    BR = [f"SAHL {TAG} Branch {n}" for n in (1, 2, 3)]
    for b in BR:
        if not frappe.db.exists("Warehouse", f"{b} - {abbr}"):
            frappe.get_doc({"doctype": "Warehouse", "warehouse_name": b, "company": company}).insert(ignore_permissions=True)
    frappe.db.commit()
    frappe.set_user(OWNER)

    # ---------------------------------------------------------------- the invented Sahl export
    SIZES, COLOURS = ("S", "M", "L"), ("أحمر", "أسود", "بيج")
    KINDS = ("بلوزة", "فستان", "جيبة", "بنطلون", "جاكيت", "طرحة")
    code = lambda s: f"SH{TAG}-{s}"  # noqa: E731
    seq = iter(range(1, 100000))
    ITEMS = [["كود الصنف", "اسم الصنف", "الباركود", "سعر البيع", "الموسم", "المقاس", "اللون", "كود الموديل", "المجموعة"]]
    PIECES, PRICE = [], {}
    for m in range(1, 31):
        kind = KINDS[m % len(KINDS)]
        price = RNG.choice((150, 199, 249, 299, 349, 450, 600))
        for si, s in enumerate(SIZES):
            for ci, c in enumerate(COLOURS):
                c_ = code(f"M{m:02d}-{s}-{ci}")
                ITEMS.append([c_, f"{kind} موديل {m} مقاس {s} {c}", f"62{int(TAG, 16) % 10 ** 6:06d}{next(seq):05d}", price,
                              "شتاء 2026", s, c, code(f"M{m:02d}"), "ملابس"])
                PIECES.append(c_)
                PRICE[c_] = price
    for p in range(1, 11):
        c_ = code(f"P{p:02d}")
        ITEMS.append([c_, f"إكسسوار {p}", f"62{int(TAG, 16) % 10 ** 6:06d}{next(seq):05d}", 50 + p, "", "", "", "", "إكسسوارات"])
        PIECES.append(c_)
        PRICE[c_] = 50 + p
    CUSTOMERS = [["اسم العميل", "الموبايل", "الرصيد الافتتاحي", "حد الائتمان"]]
    for n in range(1, 81):
        CUSTOMERS.append([f"عميلة تجربة {TAG} {n}", f"010{int(TAG, 16) % 10 ** 4:04d}{n:04d}", RNG.choice((0, 0, 150, 300, 1250.5)), RNG.choice((0, 1000, 3000))])
    # CI run 52569676256: a customer who already owes more than his credit limit (normal in a real move) comes in as he is
    CUSTOMERS[1][2], CUSTOMERS[1][3] = 1250.5, 1000
    SUPPLIERS = [["اسم المورد", "الموبايل", "الرصيد الافتتاحي"]]
    for n in range(1, 16):
        SUPPLIERS.append([f"مورد تجربة {TAG} {n}", f"011{int(TAG, 16) % 10 ** 4:04d}{n:04d}", RNG.choice((2500, 10000, 42000.75))])
    LINES = [["كود الصنف", "المورد", "رقم الفاتورة", "تاريخ الفاتورة", "الكمية", "سعر الشراء", "الموسم"]]
    STOCK = [["كود الصنف", "الفرع", "الكمية", "التكلفة"]]
    COUNTS, LINES_OF = {b: 0 for b in BR}, {}
    for i, c_ in enumerate(PIECES):
        sup = SUPPLIERS[1 + i % 15][0]
        cost = round(PRICE[c_] * RNG.choice((0.4, 0.5, 0.55)), 2)
        total = 0
        for k, day in enumerate(("2026-09-10", "2026-10-15")):
            q = RNG.randint(4, 12)
            LINES.append([c_, sup, f"INV-{TAG}-{i}-{k}", day, q, round(cost + 5 * k, 2), "شتاء 2026"])
            total += q
        LINES_OF[c_] = total
        left = RNG.randint(1, total)              # what is still in the shops: never more than was bought
        split = [left // 3 + (1 if j < left % 3 else 0) for j in range(3)]
        for b, q in zip(BR, split):
            if q:
                STOCK.append([c_, b, q, cost])
                COUNTS[b] += q
    info(f"invented export: {len(ITEMS) - 1} item rows, {len(CUSTOMERS) - 1} customers, {len(SUPPLIERS) - 1} suppliers, {len(LINES) - 1} invoice lines, "
         f"{len(STOCK) - 1} stock rows ({sum(COUNTS.values())} pieces)")

    # ---------------------------------------------------------------- the move, in order
    def t_items():
        run, d = step("items", "item", "sahl_items.xlsx", ITEMS)
        models = {r[7] for r in ITEMS[1:] if r[7]}
        check("every_code_is_there", all(frappe.db.exists("Item", c_) for c_ in PIECES) and all(frappe.db.exists("Item", m) for m in models))
        check("every_variant_points_at_its_model", all(frappe.db.get_value("Item", r[0], "variant_of") == r[7] for r in ITEMS[1:] if r[7]))
        bcs = [r[2] for r in ITEMS[1:]]
        found = set(frappe.get_all("Item Barcode", filters={"barcode": ["in", bcs]}, pluck="barcode"))
        check("every_barcode_is_there", found == set(bcs), f"{len(found)}/{len(bcs)}")
        prices = dict(frappe.get_all("Item Price", filters={"item_code": ["in", PIECES], "selling": 1}, fields=["item_code", "price_list_rate"], as_list=True))
        check("every_price_is_the_files", all(float(prices.get(c_, -1)) == float(PRICE[c_]) for c_ in PIECES))
        check("the_arabic_names_are_kept", frappe.db.get_value("Item", PIECES[0], "item_name") == ITEMS[1][1])

    def t_parties():
        step("customers", "customer", "sahl_customers.xlsx", CUSTOMERS)
        names = frappe.get_all("Customer", filters={"customer_name": ["like", f"عميلة تجربة {TAG} %"]}, pluck="name")
        S["cust_names"] = names
        want = round(sum(float(r[2]) for r in CUSTOMERS[1:]), 2)
        got = party_total("Customer", names)
        check("all_customers_are_there", len(names) == len(CUSTOMERS) - 1, len(names))
        check("the_customers_opening_balances_add_up_to_the_file", got == want, f"{got} vs {want}")
        over = frappe.db.get_value("Customer", {"customer_name": CUSTOMERS[1][0]}, "name")
        lim = frappe.db.get_value("Customer Credit Limit", {"parent": over, "parenttype": "Customer"}, "credit_limit")
        check("a_customer_over_his_limit_comes_in_with_his_balance_and_his_limit", party_total("Customer", [over]) == 1250.5 and float(lim or 0) == 1000,
              f"{party_total('Customer', [over])} {lim}")
        check("his_limit_is_logged", bool(frappe.get_all("PARIS Audit Log", filters={"event": "credit_limit_change", "reference_name": over}, limit=1)))
        mob = CUSTOMERS[1][1]
        check("a_mobile_keeps_its_leading_zero", bool(frappe.db.exists("Contact Phone", {"phone": mob})), mob)
        step("suppliers", "supplier", "sahl_suppliers.xlsx", SUPPLIERS)
        snames = frappe.get_all("Supplier", filters={"supplier_name": ["like", f"مورد تجربة {TAG} %"]}, pluck="name")
        S["supp_names"] = snames
        want = round(-sum(float(r[2]) for r in SUPPLIERS[1:]), 2)
        got = party_total("Supplier", snames)
        check("what_we_owe_the_suppliers_adds_up_to_the_file", got == want, f"{got} vs {want}")
        runs = [S["customers"], S["suppliers"]]
        r = frappe.db.sql("""select coalesce(sum(gle.debit), 0), coalesce(sum(gle.credit), 0) from `tabGL Entry` gle join `tabJournal Entry` je
                             on je.name = gle.voucher_no where gle.is_cancelled = 0 and je.docstatus = 1 and (je.user_remark like %s or je.user_remark like %s)""",
                          tuple(f"%{x}%" for x in runs))
        check("the_opening_entries_balance", abs(float(r[0][0]) - float(r[0][1])) < 0.01 and float(r[0][0]) > 0, r)

    def t_stock():
        lines_run, _d = step("invoice_lines", "purchase_lines", "sahl_invoice_lines.xlsx", LINES)
        run, d = step("opening_stock", "opening_stock", "sahl_stock.xlsx", STOCK, cutover_date=frappe.utils.nowdate(), lines_run=lines_run)
        wh = {b: f"{b} - {abbr}" for b in BR}
        held = {b: float(frappe.db.sql("select coalesce(sum(actual_qty), 0) from `tabBin` where warehouse = %s and item_code in %s",
                                       (wh[b], tuple(PIECES)))[0][0]) for b in BR}
        check("each_branch_holds_exactly_its_counted_pieces", all(held[b] == COUNTS[b] for b in BR), f"{held} vs {COUNTS}")
        lots = json.loads(frappe.db.get_value(RUN, run, "lots") or "[]")
        lot_value = round(sum(float(x["qty"]) * float(x["rate"]) for x in lots), 2)
        value = round(sum(float(frappe.db.sql("select coalesce(sum(stock_value), 0) from `tabBin` where warehouse = %s and item_code in %s",
                                              (wh[b], tuple(PIECES)))[0][0]) for b in BR), 2)
        check("the_stock_value_is_the_fifo_lots_cost", abs(value - lot_value) < 0.05 and value > 0, f"{value} vs {lot_value}")
        check("every_lot_is_one_of_the_suppliers_invoices", {x["invoice_no"] for x in lots} <= {r[2] for r in LINES[1:]})

    def t_undo():
        t0 = time.time()
        for key, why in (("opening_stock", "stock"), ("invoice_lines", "invoice lines"), ("suppliers", "suppliers"), ("customers", "customers"),
                         ("items", "items")):
            if key in S:
                try:
                    DI.reverse(S[key], f"Undoing the Sahl rehearsal {why} {TAG}")
                    check(f"undo_{key}", frappe.db.get_value(RUN, S[key], "status") == "Reversed")
                except Exception as e:  # noqa: BLE001
                    check(f"undo_{key}", False, str(e)[:200])
        info(f"undo of the whole move: {time.time() - t0:.1f}s")
        wh = [f"{b} - {abbr}" for b in BR]
        left = float(frappe.db.sql("select coalesce(sum(actual_qty), 0) from `tabBin` where warehouse in %s", (tuple(wh),))[0][0])
        check("after_the_undo_the_branches_hold_nothing", left == 0, left)
        check("after_the_undo_the_customers_owe_nothing", party_total("Customer", S.get("cust_names") or []) == 0)
        check("after_the_undo_we_owe_the_suppliers_nothing", party_total("Supplier", S.get("supp_names") or []) == 0)
        alive = [c_ for c_ in PIECES if frappe.db.exists("Item", c_) and not frappe.db.get_value("Item", c_, "disabled")]
        check("after_the_undo_the_items_are_gone_or_disabled", not alive, len(alive))

    for name, fn in (("items", t_items), ("parties", t_parties), ("stock", t_stock), ("undo", t_undo)):
        section(name, fn)
        frappe.db.commit()
finally:
    OW.owner_account = orig_owner
    frappe.set_user("Administrator")
    frappe.db.set_single_value(SETTINGS, "setup_load_mode", mode_before[0] or 0)
    frappe.db.set_single_value(SETTINGS, "setup_load_mode_expires", mode_before[1])
    frappe.db.commit()
print("INFO sahl_rehearsal end of script", flush=True)
