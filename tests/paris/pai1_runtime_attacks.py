"""PAI-1 (D-123) "اسأل باريس" stage 1 on a real site: piped into `bench --site frontend console` by paris-features.yml (fake data only, TEST users
with random passwords, TEST items; only CHECK / INFO lines are printed; an unexpected error prints a FAIL line, never a traceback).
One sale in branch A through the cashier API, then the nine fixed questions answered for the owner: each answer has its title, as-of time and
link, every number in its sentence is one of its figures, today's sales of branch A equal an independent read, and nothing is written.
Scope attacks (ASK-VIEW, default nobody): a user with no role, an accountant with no rule, a branch manager with no rule, a cashier, a
manager selling in his own open shift (blind) even with a Grant rule, Administrator and a non-owner System Manager once an owner is designated
(D-036), an impersonation session of the owner and Guest are refused on the three methods and on the page, the refusal is logged and carries no
figure; an Ask rule refuses with ASK_OWNER; a branch manager granted ASK-VIEW for branch A only sees branch A only (branch B refused, "every
branch" narrowed to A), and the features' own gates still hold for him (margin, cash forecast); an accountant granted ASK-VIEW still meets the
daily report's own gate. Bad input: an unknown question, a list or dict as question or branch, a branch that does not exist.
PAI-3 (D-072: Michael 18-19 Dec adds avg_invoice and cash_today): the average invoice and pieces per invoice of branch A equal an independent read
of its invoices and their item rows; the branch cash equals an independent GL sum of its own cash accounts and today's expenses an independent
read of PARIS Branch Expense (one auto-posted and one waiting expense made here); the cash figure is the owner's alone (a granted branch manager
and a granted accountant get the expenses only, never branch B); an EXP-VIEW Block on branch A refuses the question; a cashier, Guest,
Administrator and a non-owner System Manager (D-036) are refused; these answers write nothing.
PAI-4 (D-072: Michael 18-19 Dec adds supplier_dues, transfer_suggest, top_sellers): three unpaid purchase invoices (overdue, due this week, due
later), TEST transfer suggestion lines (A to B, B to A, and two other branches) and a sale of a variant (size and colour) in branch A are made here;
the owner's supplier dues equal an independent read of the Payment Schedule outstanding, the transfer suggestions an independent read of the Open
lines, the best and slowest sellers an independent read of this week's invoice rows; supplier_dues is the owner's alone (a granted branch
manager and accountant are refused); a branch manager granted ASK-VIEW for branch A only (and TRS-VIEW for A) never sees branch B nor the two
other branches (the other side of a line is "فرع تاني"); without TRS-VIEW the transfer feature refuses him; the accountant meets the daily
report's gate for top_sellers; a cashier, Guest, Administrator and a non-owner System Manager (D-036) are refused; these answers write nothing.
PBT (D-072: Michael 18-19 Dec adds branch_target, "هدف الفرع قصاد المحقق"): the owner's TEST targets made here (branch A running, branch B
ended 3 days ago and one ended long ago): what was achieved equals an independent read of the Sales Invoices of the period (drawer amount,
returns off), the pieces an independent read of the item rows of non-return invoices; percent, what remains, days left (today counted) and
what is needed per day follow from them; the target that ended 3 days ago is shown as ended, the older one not; a branch with no target gets a
sentence with no figure; every number in the text is a figure; the owner alone: a plain user, a cashier (even granted), a non-owner System
Manager (even granted, D-036), a branch manager and an accountant (even granted ASK-VIEW), Administrator and Guest are refused; the answers
write nothing.
Script shape: one raw string run by exec() in a fresh namespace (bench console is an embedded IPython shell)."""
SRC = r'''
import json
import re
import secrets
import struct
import uuid
import zlib

import frappe
from frappe.utils import flt

SYS = "paris_pai1"
COMPANY = "TEST PARIS GROUP"
TAG = secrets.token_hex(3)
PW = {}
COUNTED = ("Sales Invoice", "Purchase Order", "Material Request", "Stock Entry", "Journal Entry", "Payment Entry", "PARIS Permission Rule",
           "PARIS WhatsApp Message", "Notification Log", "PARIS Anomaly", "PARIS Overdue Alert", "Comment", "ToDo")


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


def invalid(fn):
    try:
        fn()
    except frappe.PermissionError as e:
        return False, "a PermissionError: " + _err(e)
    except frappe.ValidationError as e:
        return True, _err(e)
    except Exception as e:  # noqa: BLE001
        return False, "not a ValidationError: " + _err(e)
    return False, "accepted"


def as_user(user, fn):
    from paris_erp import branch as B
    frappe.set_user(user)
    B.clear_cache()
    frappe.local.message_log = []
    try:
        return fn()
    finally:
        frappe.set_user("Administrator")
        B.clear_cache()


def make_user(key, roles):
    email = f"pai1.{key}.{TAG}@example.com"
    PW[email] = "T-" + secrets.token_hex(10) + "-Aa9!"
    u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"PAI1 {key}", "send_welcome_email": 0, "new_password": PW[email]})
    for r in roles:
        u.append("roles", {"role": r})
    u.insert(ignore_permissions=True)
    return email


def make_profile(key, warehouse, users, customer):
    comp = frappe.get_doc("Company", COMPANY)
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
    cash = get_bank_cash_account("Cash", COMPANY).get("account")
    p = frappe.get_doc({"doctype": "POS Profile", "__newname": f"TEST PAI1 {key} {TAG}", "company": COMPANY, "customer": customer, "warehouse": warehouse,
                        "currency": comp.default_currency or "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp.write_off_account,
                        "write_off_cost_center": comp.cost_center, "cost_center": comp.cost_center, "allow_partial_payment": 0,
                        "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "default": 1}],
                        "applicable_for_users": [{"user": u, "default": 1 if i == 0 else 0} for i, u in enumerate(users)],
                        "paris_max_discount_percent": 15, "paris_max_discount_percent_manager": 25, "paris_cash_move_cap": 503,
                        "paris_limit_change_reason": f"TEST PAI1 ask paris profile {key} made for the runtime run {TAG}"})
    p.insert(ignore_permissions=True)
    return p.name


def make_item(key, rate, warehouse, qty, cost):
    base = frappe.get_all("Item", filters={"is_stock_item": 1, "has_variants": 0, "disabled": 0}, fields=["item_group", "stock_uom"], limit=1)[0]
    code = f"TEST-PAI1-{key}-{TAG}"
    frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": f"TEST PAI1 {key} {TAG}", "item_group": base.item_group,
                    "stock_uom": base.stock_uom, "is_stock_item": 1, "include_item_in_manufacturing": 0}).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Item Price", "price_list": "TEST RETAIL", "item_code": code, "price_list_rate": rate}).insert(ignore_permissions=True)
    cc = frappe.get_cached_value("Company", COMPANY, "cost_center")
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": COMPANY,
                         "items": [{"item_code": code, "qty": qty, "t_warehouse": warehouse, "basic_rate": cost, "cost_center": cc}]})
    se.insert(ignore_permissions=True)
    se.submit()
    return code


def rule(owner_user, user, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": "ASK-VIEW", "decision": decision, "branch": branch,
                            "reason": f"TEST PAI1 rule for run {TAG} ({decision})"})
        r.insert(ignore_permissions=True)      # the role check aside: the rule's own owner-only check still runs
        return r.name
    name = as_user(owner_user, mk)
    frappe.db.commit()
    return name


def drop_rule(owner_user, name):
    as_user(owner_user, lambda: frappe.delete_doc("PARIS Permission Rule", name, ignore_permissions=True))
    frappe.db.commit()


def counts():
    out = []
    for dt in COUNTED:
        try:
            out.append(frappe.db.count(dt))
        except Exception:  # noqa: BLE001
            out.append(None)
    return tuple(out)


def sales_of(profiles, day):
    """An independent read of the day's invoices of these profiles, summed by the daily report's own rule (drawer amount, returns off)."""
    from paris_erp import daily_report_logic as DL
    if not profiles:
        return 0.0
    inv = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "posting_date": day, "pos_profile": ["in", profiles]},
                         fields=["name", "is_return", "grand_total", "rounded_total", "discount_amount", "change_amount", "account_for_change_amount"])
    return DL.sales_block(inv)["net_total"]


def avg_of(profiles, day):
    """PAI-3: an independent read of the day's submitted non-return invoices of these profiles and of their item rows: (count, total, pieces)."""
    from paris_erp import daily_report_logic as DL
    if not profiles:
        return 0, 0.0, 0.0
    inv = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "posting_date": day, "pos_profile": ["in", profiles]},
                         fields=["name", "is_return", "grand_total", "rounded_total"])
    s = DL.sales_block(inv)
    names = [i.name for i in inv if not i.is_return]
    pieces = flt(frappe.db.sql("""select coalesce(sum(qty), 0) from `tabSales Invoice Item` where parenttype = 'Sales Invoice' and parent in %s""",
                               (tuple(names),))[0][0]) if names else 0.0
    return s["count"], s["total"], pieces


def cash_gl(accounts, day):
    """PAI-3: an independent GL sum (debit - credit, not cancelled, up to the day) of these accounts."""
    if not accounts:
        return 0.0
    return flt(frappe.db.sql("""select coalesce(sum(debit - credit), 0) from `tabGL Entry` where is_cancelled = 0 and posting_date <= %s
                                and account in %s""", (day, tuple(accounts)))[0][0])


def branch_cash_accounts(branch):
    return sorted({a for a in frappe.db.sql_list("""select account_for_change_amount from `tabPOS Profile` where warehouse = %s and disabled = 0""",
                                                  (branch,)) if a})


def expenses_of(branch, day):
    """PAI-3: an independent read of PARIS Branch Expense: (posted amount, posted count, waiting count) of the branch dated that day."""
    r = frappe.db.sql("""select coalesce(sum(case when status = 'Posted' then amount else 0 end), 0), coalesce(sum(status = 'Posted'), 0),
                         coalesce(sum(status = 'Pending Approval'), 0) from `tabPARIS Branch Expense` where branch = %s and expense_date = %s""",
                      (branch, day))[0]
    return flt(r[0]), int(r[1] or 0), int(r[2] or 0)


def png(extra):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
            + chunk(b"tEXt", b"t\x00" + extra) + chunk(b"IEND", b""))


def action_rule(owner_user, user, action, decision, branch=None):
    def mk():
        r = frappe.get_doc({"doctype": "PARIS Permission Rule", "user": user, "action": action, "decision": decision, "branch": branch,
                            "reason": f"TEST PAI3 rule for run {TAG} ({action} {decision})"})
        r.insert(ignore_permissions=True)
        return r.name
    name = as_user(owner_user, mk)
    frappe.db.commit()
    return name


def make_expenses(OWNER, user, branch, profile):
    """PAI-3: one expense under the owner's limit (posted at once) and one above it (waiting), recorded by the branch manager with his receipt."""
    from paris_erp import expenses as X
    exp_parent = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1, "root_type": "Expense"}, pluck="name", order_by="lft desc", limit=1)[0]
    acc = frappe.get_doc({"doctype": "Account", "account_name": f"TEST PAI3 Exp {TAG}", "parent_account": exp_parent, "company": COMPANY, "is_group": 0})
    acc.insert(ignore_permissions=True)

    def cat():
        c = frappe.get_doc({"doctype": "PARIS Expense Category", "category_name": f"TEST PAI3 {TAG}", "enabled": 1, "expense_account": acc.name,
                            "auto_approve_limit": 500, "monthly_auto_cap": 0, "change_reason": f"TEST PAI3 category for the run {TAG}"})
        c.insert()
        return c.name
    category = as_user(OWNER, cat)
    frappe.db.commit()
    cash = frappe.db.get_value("POS Profile", profile, "account_for_change_amount")

    def rec(amount):
        def go():
            f = frappe.get_doc({"doctype": "File", "file_name": f"pai3-{TAG}-{secrets.token_hex(4)}.png", "is_private": 1, "content": png(secrets.token_hex(12).encode())})
            f.insert(ignore_permissions=True)
            return X.record(branch=branch, category=category, amount=amount, receipt=f.file_url, cash_account=cash, note=f"TEST PAI3 {TAG}")
        out = as_user(user, go)
        frappe.db.commit()
        return out
    return rec(120), rec(900)


# ---------------------------------------------------------------- PAI-4 helpers (D-072: Michael 18-19 Dec adds supplier_dues, transfer_suggest, top_sellers)
COUNTED_PAI4 = COUNTED + ("Purchase Invoice", "Payment Schedule", "PARIS Transfer Suggestion", "Sales Invoice Item", "GL Entry")


def counts_pai4():
    out = []
    for dt in COUNTED_PAI4:
        try:
            out.append(frappe.db.count(dt))
        except Exception:  # noqa: BLE001
            out.append(None)
    return tuple(out)


def make_purchase_invoice(supplier, item, amount, posting, due):
    cc = frappe.get_cached_value("Company", COMPANY, "cost_center")
    exp = frappe.get_cached_value("Company", COMPANY, "default_expense_account")
    season = (frappe.get_all("PARIS Season", filters={"enabled": 1}, pluck="name", order_by="name asc", limit=1) or [None])[0]
    for _i in range(40):          # a purchase line needs a season (D-079): a TEST one when the site has none
        if season:
            break
        y = 2050 + secrets.randbelow(49)
        if not frappe.db.exists("PARIS Season", f"Summer {y}"):
            season = frappe.get_doc({"doctype": "PARIS Season", "season_type": "Summer", "year": y, "season_name": f"Summer {y}",
                                     "start_date": str(frappe.utils.add_days(posting, -60)), "end_date": str(frappe.utils.add_days(posting, 60)),
                                     "enabled": 1}).insert(ignore_permissions=True).name
    pi = frappe.get_doc({"doctype": "Purchase Invoice", "supplier": supplier, "company": COMPANY, "set_posting_time": 1, "posting_date": posting,
                         "due_date": due, "bill_no": f"TEST-PAI4-{TAG}-{secrets.token_hex(3)}", "update_stock": 0,
                         "items": [{"item_code": item, "qty": 1, "rate": amount, "expense_account": exp, "cost_center": cc, "paris_season": season}]})
    pi.flags.ignore_permissions = True
    pi.insert()
    pi.submit()
    return pi.name


def dues_independent(day, days=7):
    """PAI-4: an independent read of what is owed to suppliers, by the cash forecast's documented rule (F26, cashflow_logic.allocate), written
    out here from the raw tables: each submitted unpaid purchase invoice's Payment Schedule rows (due date, amount) in date order; what is already
    paid (rounded or grand total minus outstanding) consumes the earliest rows; the rest is scaled to the outstanding; an invoice with no
    schedule row: its outstanding on its due date. {supplier: [overdue, due within the week]}.
    (CI 50474137898: Payment Schedule.outstanding is not reduced by a payment made without a payment term, so it is not the rule.)"""
    end = frappe.utils.getdate(frappe.utils.add_days(day, days))
    out = {}
    invs = frappe.db.sql("""select name, supplier, due_date, posting_date, outstanding_amount, grand_total, rounded_total from `tabPurchase Invoice`
                            where docstatus = 1 and outstanding_amount > 0.005""", as_dict=True)
    for i in invs:
        rows = frappe.db.sql("""select due_date, payment_amount from `tabPayment Schedule` where parenttype = 'Purchase Invoice' and parent = %s
                                and due_date is not null""", (i.name,), as_dict=True)
        owed = flt(i.outstanding_amount)
        if rows:
            rows = sorted(((frappe.utils.getdate(r.due_date), flt(r.payment_amount)) for r in rows), key=lambda x: x[0])
            paid = max(0.0, (flt(i.rounded_total) or flt(i.grand_total)) - owed)
            left = []
            for d, a in rows:
                take = min(a, paid)
                paid -= take
                if a - take > 0.005:
                    left.append((d, a - take))
            s = sum(a for _, a in left)
            parts = [(d, round(a * owed / s, 2)) for d, a in left] if s > 0.005 else [(rows[-1][0], owed)]
        else:
            parts = [(frappe.utils.getdate(i.due_date or i.posting_date), owed)]
        o = out.setdefault(i.supplier, [0.0, 0.0])
        for d, a in parts:
            if d < day:
                o[0] += a
            elif d <= end:
                o[1] += a
    return {k: v for k, v in out.items() if v[0] + v[1] > 0.005}


def make_transfer_lines(lines):
    """PAI-4: TEST transfer suggestion lines written the way the weekly analysis writes them (server flag, sealed)."""
    from paris_erp import transfer_suggest as TS
    key = TS.seal_key()
    names = []
    for item, src, dst, qty, benefit in lines:
        doc = frappe.get_doc({"doctype": TS.DT, "run_id": f"TEST-PAI4-{TAG}", "status": "Open", "item_code": item,
                              "item_name": frappe.db.get_value("Item", item, "item_name"), "from_branch": src, "to_branch": dst, "qty": qty,
                              "expected_extra_units": benefit, "reason_code": "TEST", "reason": f"TEST PAI4 {TAG}", "src_free": 50, "tgt_free": 0,
                              "run_on": frappe.utils.now_datetime(), "run_by": "Administrator"})
        doc.flags.paris_trs = True
        doc.flags.ignore_permissions = True
        doc.flags.ignore_links = True
        doc.insert()
        TS._reseal(doc.name, key)
        names.append(doc.name)
    return names


def open_lines(branches=None):
    """PAI-4: an independent read of the Open transfer suggestion lines (touching these branches when given), in the feature's own order."""
    rows = frappe.db.sql("""select item_code, item_name, from_branch, to_branch, qty from `tabPARIS Transfer Suggestion` where status = 'Open'
                            order by expected_extra_units desc, item_code asc, name asc""", as_dict=True)
    return [r for r in rows if flt(r.qty) > 0 and (branches is None or r.from_branch in branches or r.to_branch in branches)]


def week_sales(profiles, start, end):
    """PAI-4: an independent read of the week's pieces per item on submitted sales (not return) invoices of these profiles."""
    if not profiles:
        return {}
    rows = frappe.db.sql("""select sii.item_code, sum(sii.qty) from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent
                            where sii.parenttype = 'Sales Invoice' and si.docstatus = 1 and si.is_return = 0 and si.pos_profile in %s
                            and si.posting_date between %s and %s group by sii.item_code""", (tuple(profiles), start, end))
    return {r[0]: flt(r[1]) for r in rows if flt(r[1]) > 0}


def sell_variant(cashier, profile, warehouse, qty):
    """PAI-4: a variant with a size and a colour (TEST Size / TEST Color) stocked in the branch and sold there through the cashier API, in a
    shift of its own. Returns (item_code, size, colour)."""
    from paris_erp.api import pos as POS
    v = frappe.db.sql("""select i.name from tabItem i join `tabItem Price` p on p.item_code = i.name and p.price_list = 'TEST RETAIL'
                         where ifnull(i.variant_of, '') != '' and i.disabled = 0 and i.is_stock_item = 1
                         and exists (select 1 from `tabItem Variant Attribute` a where a.parent = i.name and a.attribute like '%%Size%%' and ifnull(a.attribute_value, '') != '')
                         and exists (select 1 from `tabItem Variant Attribute` a where a.parent = i.name and a.attribute like '%%Colo%%' and ifnull(a.attribute_value, '') != '')
                         order by i.name limit 1""")
    if not v:
        return None
    code = v[0][0]
    attrs = {a.attribute: a.attribute_value for a in frappe.get_all("Item Variant Attribute", filters={"parent": code}, fields=["attribute", "attribute_value"])}
    size = next(val for k, val in attrs.items() if "size" in k.lower())
    colour = next(val for k, val in attrs.items() if "colo" in k.lower())
    cc = frappe.get_cached_value("Company", COMPANY, "cost_center")
    se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": COMPANY,
                         "items": [{"item_code": code, "qty": qty + 5, "t_warehouse": warehouse, "basic_rate": 10, "cost_center": cc}]})
    se.insert(ignore_permissions=True)
    se.submit()
    op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": frappe.utils.getdate(frappe.utils.nowdate()),
                         "company": COMPANY, "pos_profile": profile, "user": cashier, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
    op.insert(ignore_permissions=True)
    op.submit()
    frappe.db.commit()
    rate = flt(frappe.db.get_value("Item Price", {"price_list": "TEST RETAIL", "item_code": code}, "price_list_rate"))
    payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": profile, "items": [{"item_code": code, "qty": qty, "discount_percentage": 0}],
               "payments": [{"mode_of_payment": "Cash", "amount": flt(rate * qty, 2)}]}
    inv = as_user(cashier, lambda: POS.submit_invoice(json.dumps(payload)))["invoice"]
    frappe.db.commit()
    total = flt(frappe.db.get_value("Sales Invoice", inv, "rounded_total")) or flt(frappe.db.get_value("Sales Invoice", inv, "grand_total"))
    as_user(cashier, lambda: POS.close_shift(profile, counted=json.dumps({"Cash": flt(500 + total, 2)})))
    frappe.db.commit()
    return code, size, colour


# ---------------------------------------------------------------- PBT helpers (D-072: Michael 18-19 Dec adds branch_target)
PBT = "PARIS Branch Target"
COUNTED_PBT = COUNTED_PAI4 + (PBT, "Deleted Document", "DocShare")


def counts_pbt():
    out = []
    for dt in COUNTED_PBT:
        try:
            out.append(frappe.db.count(dt))
        except Exception:  # noqa: BLE001
            out.append(None)
    return tuple(out)


def make_target(owner_user, branch, start, end, value, pieces=0):
    def mk():
        return frappe.get_doc({"doctype": PBT, "branch": branch, "occasion": f"TEST PAI5 عيد {TAG}", "from_date": str(start), "to_date": str(end),
                               "target_value": value, "target_pieces": pieces}).insert().name
    name = as_user(owner_user, mk)
    frappe.db.commit()
    return name


def drop_test_targets(owner_user, branches):
    """The TEST targets of earlier runs on these branches (they would overlap this run's)."""
    for n in frappe.get_all(PBT, filters={"branch": ["in", list(branches)], "occasion": ["like", "TEST PAI5%"]}, pluck="name"):
        as_user(owner_user, lambda n=n: frappe.delete_doc(PBT, n))
    frappe.db.commit()


def target_sales(profiles, start, end):
    """PBT: an independent read of the net sales of these profiles from start to end (the drawer amount: rounded total, else grand total;
    returns are negative)."""
    if not profiles:
        return 0.0
    return flt(frappe.db.sql("""select coalesce(sum(case when rounded_total != 0 then rounded_total else grand_total end), 0) from `tabSales Invoice`
                                where docstatus = 1 and pos_profile in %s and posting_date between %s and %s""", (tuple(profiles), start, end))[0][0])


def target_pieces(profiles, start, end):
    """PBT: an independent read of the pieces sold: the item rows of submitted non-return invoices of these profiles from start to end."""
    if not profiles:
        return 0.0
    return flt(frappe.db.sql("""select coalesce(sum(sii.qty), 0) from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent
                                where sii.parenttype = 'Sales Invoice' and si.docstatus = 1 and si.is_return = 0 and si.pos_profile in %s
                                and si.posting_date between %s and %s""", (tuple(profiles), start, end))[0][0])


def run():
    from paris_erp import ask as A
    from paris_erp import ask_logic as L
    from paris_erp import branch as B
    from paris_erp import clock
    from paris_erp import owner as OW
    from paris_erp.api import pos as POS
    TODAY = clock.today()
    frappe.set_user("Administrator")
    # ---------------------------------------------------------------- setup
    whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0, "name": ["like", "TEST-WH-BR%"]}, pluck="name", order_by="name asc")
    if len(whs) < 2:
        whs = frappe.get_all("Warehouse", filters={"company": COMPANY, "is_group": 0}, pluck="name", order_by="name asc")
    wa, wb = whs[-2], whs[-1]
    base = frappe.get_all("Customer", fields=["customer_group", "territory"], filters={"customer_group": ["is", "set"], "territory": ["is", "set"]}, limit=1)[0]
    cust = frappe.get_doc({"doctype": "Customer", "customer_name": f"TEST PAI1 C {TAG}", "customer_type": "Individual", "customer_group": base.customer_group,
                           "territory": base.territory}).insert(ignore_permissions=True).name
    U = {"acc": make_user("acc", ["Accounts Manager"]), "mgr_a": make_user("mgra", ["PARIS Branch Manager"]), "cashier": make_user("cash", ["PARIS Cashier"]),
         "plain": make_user("plain", []), "sysmgr": make_user("sys", ["System Manager"]), "mgr_s": make_user("mgrs", ["PARIS Branch Manager"]),
         "owner_t": make_user("ownr", ["System Manager"]), "acc_g": make_user("accg", ["Accounts Manager"])}
    PA = make_profile("A", wa, [U["cashier"], U["mgr_a"]], cust)
    PB = make_profile("B", wb, [U["mgr_a"]], cust)
    PS = make_profile("S", wa, [U["mgr_s"]], cust)
    I1 = make_item("A", 100, wa, 5, 40)
    had_type = frappe.db.get_single_value("POS Settings", "invoice_type")
    if had_type and had_type != "Sales Invoice":
        frappe.db.set_single_value("POS Settings", "invoice_type", "Sales Invoice")
    frappe.db.commit()
    _info(f"branches A={wa} B={wb} profiles={PA},{PB},{PS} owner={'designated' if OW.owner_account() else 'Administrator'} today={TODAY}")

    # ---------------------------------------------------------------- three gated GET methods, nothing else reachable by URL
    def get_only(name):
        fn = frappe.get_attr(f"paris_erp.ask.{name}")
        frappe.is_whitelisted(fn)
        m = frappe.allowed_http_methods_for_whitelisted_func.get(fn) or []
        return (list(m) == ["GET"], str(m))
    for name in ("questions", "branches", "answer"):
        check(f"{name}_is_whitelisted_get_only", lambda name=name: get_only(name))
    for name in ("viewer", "gate", "_require_reader", "refusal", "all_branches", "_sales", "_margin", "_refuse"):
        check(f"not_callable_by_url_{name.strip('_')}", lambda name=name: refused(lambda: frappe.is_whitelisted(frappe.get_attr(f"paris_erp.ask.{name}"))))

    # ---------------------------------------------------------------- one sale in branch A (cashier API), shift opened and closed
    try:
        op = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": TODAY, "company": COMPANY,
                             "pos_profile": PA, "user": U["cashier"], "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 500}]})
        op.insert(ignore_permissions=True)
        op.submit()
        frappe.db.commit()
        payload = {"client_uuid": str(uuid.uuid4()), "pos_profile": PA, "items": [{"item_code": I1, "qty": 1, "discount_percentage": 0}],
                   "payments": [{"mode_of_payment": "Cash", "amount": 100}]}
        inv = as_user(U["cashier"], lambda: POS.submit_invoice(json.dumps(payload)))["invoice"]
        frappe.db.commit()
        total = flt(frappe.db.get_value("Sales Invoice", inv, "rounded_total")) or flt(frappe.db.get_value("Sales Invoice", inv, "grand_total"))
        as_user(U["cashier"], lambda: POS.close_shift(PA, counted=json.dumps({"Cash": flt(500 + total, 2)})))
        frappe.db.commit()
        _info(f"sale {inv} closed")
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        _out("setup_sale_in_branch_a", False, _err(e))

    # a manager selling in his own open shift (blind, D-032 (3))
    try:
        ops = frappe.get_doc({"doctype": "POS Opening Entry", "period_start_date": frappe.utils.now(), "posting_date": TODAY, "company": COMPANY,
                              "pos_profile": PS, "user": U["mgr_s"], "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 100}]})
        ops.insert(ignore_permissions=True)
        ops.submit()
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        ops = None
        _out("setup_manager_open_shift", False, _err(e))

    had_owner = OW.owner_account()
    rules = []
    P4 = {"pis": [], "lines": []}         # PAI-4 TEST data, cancelled / superseded at the end
    try:
        if not had_owner:
            check("d033_administrator_is_owner_before_designation", lambda: (A.viewer("Administrator")["chain"], ""))
            frappe.db.set_single_value("PARIS Settings", "owner_account", U["owner_t"], update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
            frappe.db.commit()
        OWNER = OW.owner_account()
        check("owner_designated_for_this_block", lambda: (bool(OWNER), ""))
        try:
            e1, e2 = make_expenses(OWNER, U["mgr_a"], wa, PA)
            check("pai3_setup_expenses_posted_and_waiting", lambda: ((e1["status"], e2["status"]) == ("Posted", "Pending Approval"), f"{e1['status']} {e2['status']}"))
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _out("pai3_setup_expenses_posted_and_waiting", False, _err(e))
        # ---------------------------------------------------------------- PAI-4 setup (D-072: Michael 18-19 Dec adds supplier_dues, transfer_suggest, top_sellers)
        add = frappe.utils.add_days
        try:
            sup = frappe.get_all("Supplier", filters={"disabled": 0}, pluck="name", order_by="name asc", limit=1)[0]
            base_it = frappe.get_all("Item", filters={"is_stock_item": 1, "has_variants": 0, "disabled": 0}, fields=["item_group", "stock_uom"], limit=1)[0]
            svc = f"TEST-PAI4-SVC-{TAG}"
            frappe.get_doc({"doctype": "Item", "item_code": svc, "item_name": f"TEST PAI4 service {TAG}", "item_group": base_it.item_group,
                            "stock_uom": base_it.stock_uom, "is_stock_item": 0, "include_item_in_manufacturing": 0}).insert(ignore_permissions=True)

            def pis():
                return [make_purchase_invoice(sup, svc, 700, add(TODAY, -10), add(TODAY, -3)), make_purchase_invoice(sup, svc, 450, TODAY, add(TODAY, 3)),
                        make_purchase_invoice(sup, svc, 999, TODAY, add(TODAY, 20))]
            P4["pis"] = pis()           # as Administrator (the TEST owner has no Accounts role to read the accounts of the invoice)
            frappe.db.commit()
            check("pai4_setup_purchase_invoices_overdue_week_later", lambda: (len(P4["pis"]) == 3, ""))
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _out("pai4_setup_purchase_invoices_overdue_week_later", False, _err(e))
        others = [b for b in A.all_branches() if b not in (wa, wb)]
        P4["c"], P4["d"] = (others[0], others[1]) if len(others) >= 2 else (None, None)
        try:
            lines = [(I1, wa, wb, 3, 9003), (I1, wb, wa, 2, 9002)] + ([(I1, P4["c"], P4["d"], 5, 9001)] if P4["c"] else [])
            P4["lines"] = make_transfer_lines(lines)
            frappe.db.commit()
            check("pai4_setup_transfer_lines", lambda: (len(P4["lines"]) == len(lines), f"{len(P4['lines'])} lines, other branches {bool(P4['c'])}"))
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _out("pai4_setup_transfer_lines", False, _err(e))
        try:
            # in a TEST branch of its own (CI 50474137898: 40 pieces sold in the shared branch A pushed t3's sold item out of the daily top five)
            P4["wv"] = frappe.get_doc({"doctype": "Warehouse", "warehouse_name": f"TEST PAI4 V {TAG}", "company": COMPANY}).insert(ignore_permissions=True).name
            U["cashier_v"] = make_user("cashv", ["PARIS Cashier"])
            P4["pv"] = make_profile("V", P4["wv"], [U["cashier_v"]], cust)
            frappe.db.commit()
            P4["variant"] = sell_variant(U["cashier_v"], P4["pv"], P4["wv"], 40)
            check("pai4_setup_variant_sold_in_its_own_branch", lambda: (bool(P4["variant"]), str(P4["variant"])))
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            P4["variant"] = None
            _out("pai4_setup_variant_sold_in_its_own_branch", False, _err(e))

        # ---------------------------------------------------------------- the owner: every question answered, read only
        qs = as_user(OWNER, A.questions)
        check("owner_questions_fixed_list", lambda: ([q["id"] for q in qs] == list(L.IDS) and all(set(q) == {"id", "title", "needs_branch"} for q in qs),
                                                     str([q["id"] for q in qs])))
        brs = as_user(OWNER, A.branches)
        check("owner_branches_every_branch_first", lambda: (brs[0] == {"name": "", "label": "كل الفروع"} and {wa, wb} <= {b["name"] for b in brs}, str(brs[:3])))
        c0 = counts()
        answers = {}
        for q in L.IDS:
            def one(q=q):
                a = as_user(OWNER, lambda: A.answer(q))
                answers[q] = a
                meta = L.question(q)
                ok = (set(a) == {"title", "as_of", "text", "figures", "link"} and a["title"] == meta["title"] and a["link"] == meta["link"]
                      and re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", a["as_of"]) and isinstance(a["text"], str) and a["text"]
                      and all(set(f) == {"label", "value"} for f in a["figures"]) and L.text_matches_figures(a))
                return ok, a["text"][:120]
            check(f"owner_answer_{q}", one)
        check("answers_write_nothing", lambda: (counts() == c0, f"{c0} -> {counts()}"))

        def sales_a():
            a = as_user(OWNER, lambda: A.answer("sales_today", wa))
            label = frappe.db.get_value("Warehouse", wa, "warehouse_name") or wa
            want = L.format_money(sales_of(B.profiles_of_branches([wa]), TODAY))
            return {"label": label, "value": want} in a["figures"] and want in a["text"], f"want {want} got {a['figures']}"
        check("owner_sales_branch_a_equals_independent_read", sales_a)

        def compare_a():
            a = as_user(OWNER, lambda: A.answer("sales_compare", wa))
            want = L.format_money(sales_of(B.profiles_of_branches([wa]), TODAY))
            return {"label": "النهارده", "value": want} in a["figures"] and L.text_matches_figures(a), f"want {want} got {a['figures'][:3]}"
        check("owner_sales_compare_today_branch_a_equals_independent_read", compare_a)

        def where_owner():
            a = as_user(OWNER, lambda: A.answer("where_now"))
            figs = {f["label"]: f["value"] for f in a["figures"]}
            cash_gl = frappe.db.sql("""select coalesce(sum(ge.debit - ge.credit), 0) from `tabGL Entry` ge join `tabAccount` acc on acc.name = ge.account
                                       where ge.is_cancelled = 0 and acc.account_type in ('Cash', 'Bank') and ge.posting_date <= %s""", (TODAY,))[0][0]
            want = L.format_money(cash_gl)
            return figs.get("الفلوس اللي معانا (خزن وبنوك)") == want and L.text_matches_figures(a), f"want {want} got {figs.get('الفلوس اللي معانا (خزن وبنوك)')}"
        check("owner_where_now_cash_equals_independent_gl_read", where_owner)

        # ---------------------------------------------------------------- PAI-3 (D-072: Michael 18-19 Dec adds avg_invoice and cash_today)
        c3 = counts()

        def avg_a():
            a = as_user(OWNER, lambda: A.answer("avg_invoice", wa))
            figs = {f["label"]: f["value"] for f in a["figures"]}
            n, total, pieces = avg_of(B.profiles_of_branches([wa]), TODAY)
            want = {"متوسط الفاتورة": L.format_money(total / n if n else 0), "قطع في الفاتورة": L.format_ratio(pieces / n if n else 0),
                    "عدد الفواتير": L.format_count(n), "عدد القطع": L.format_count(pieces)}
            ok = n > 0 and all(figs.get(k) == v for k, v in want.items()) and L.text_matches_figures(a)
            return ok, f"want {want} got {figs}"
        check("pai3_owner_avg_invoice_branch_a_equals_independent_read", avg_a)

        def avg_chain():
            a = as_user(OWNER, lambda: A.answer("avg_invoice"))
            figs = {f["label"]: f["value"] for f in a["figures"]}
            n = total = pieces = 0
            for b in A.all_branches():
                x = avg_of(B.profiles_of_branches([b]), TODAY)
                n, total, pieces = n + x[0], total + x[1], pieces + x[2]
            if len(A.all_branches()) < 2 or not n:
                return n > 0, f"branches {len(A.all_branches())} invoices {n}"
            want = L.format_money(total / n)
            return figs.get("متوسط الفاتورة (كل الفروع)") == want and L.text_matches_figures(a), f"want {want} got {figs.get('متوسط الفاتورة (كل الفروع)')}"
        check("pai3_owner_avg_invoice_chain_is_total_over_count", avg_chain)

        def cash_a():
            a = as_user(OWNER, lambda: A.answer("cash_today", wa))
            figs = {f["label"]: f["value"] for f in a["figures"]}
            accs = branch_cash_accounts(wa)
            spent, n, waiting = expenses_of(wa, TODAY)
            want = {"الخزنة دلوقتي": L.format_money(cash_gl(accs, TODAY)), "مصروفات النهارده": L.format_money(spent), "عدد المصروفات": L.format_count(n),
                    "مصروفات مستنية موافقة": L.format_count(waiting)}
            ok = bool(accs) and all(figs.get(k) == v for k, v in want.items()) and L.text_matches_figures(a)
            return ok, f"want {want} got {figs}"
        check("pai3_owner_cash_today_branch_a_equals_independent_gl_and_expense_read", cash_a)
        check("pai3_owner_cash_today_counts_the_expenses_made_here", lambda: (lambda x: (x[1] >= 1 and x[2] >= 1, str(x)))(expenses_of(wa, TODAY)))

        def cash_chain():
            a = as_user(OWNER, lambda: A.answer("cash_today"))
            figs = {f["label"]: f["value"] for f in a["figures"]}
            accs = sorted({x for b in A.all_branches() for x in branch_cash_accounts(b)})
            want = L.format_money(cash_gl(accs, TODAY))
            got = figs.get("إجمالي الخزنة دلوقتي") or figs.get("الخزنة دلوقتي")
            return got == want and L.text_matches_figures(a), f"want {want} got {got}"
        check("pai3_owner_cash_today_chain_counts_each_account_once", cash_chain)
        check("pai3_owner_answers_write_nothing", lambda: (counts() == c3, f"{c3} -> {counts()}"))

        # ---------------------------------------------------------------- PAI-4 owner (D-072: Michael 18-19 Dec adds supplier_dues, transfer_suggest, top_sellers)
        c5 = counts_pai4()

        def figs_of(a):
            return {f["label"]: f["value"] for f in a["figures"]}

        def dues_owner():
            a = as_user(OWNER, lambda: A.answer("supplier_dues"))
            f = figs_of(a)
            ind = dues_independent(TODAY)
            over, week = sum(v[0] for v in ind.values()), sum(v[1] for v in ind.values())
            want = {"متأخر عن ميعاده": L.format_money(over), "مستحق خلال أسبوع": L.format_money(week), "إجمالي المستحق": L.format_money(over + week),
                    "عدد الموردين": L.format_count(len(ind))}
            ok = over >= 700 and week >= 450 and all(f.get(k) == v for k, v in want.items()) and L.text_matches_figures(a)
            return ok, f"want {want} got {f}"[:300]
        check("pai4_owner_supplier_dues_equal_independent_payment_schedule_read", dues_owner)

        def dues_top():
            a = as_user(OWNER, lambda: A.answer("supplier_dues"))
            ind = dues_independent(TODAY)
            big = max(v[0] + v[1] for v in ind.values())
            vals = [f["value"] for f in a["figures"] if f["label"] not in ("متأخر عن ميعاده", "مستحق خلال أسبوع", "إجمالي المستحق", "عدد الموردين", "موردين تانيين")]
            return bool(vals) and vals[0].startswith(L.format_money(big)) and len(vals) <= 3, f"want {L.format_money(big)} got {vals[:3]}"
        check("pai4_owner_supplier_dues_largest_first", dues_top)
        check("pai4_owner_supplier_dues_ignores_branch_choice", lambda: (lambda a: (L.question("supplier_dues")["needs_branch"] is False
                                                                                   and a["title"] == L.question("supplier_dues")["title"], ""))(
            as_user(OWNER, lambda: A.answer("supplier_dues", wa))))

        def trs_owner(branches):
            def inner():
                a = as_user(OWNER, lambda: A.answer("transfer_suggest", branches[0] if branches else None))
                f = figs_of(a)
                ind = open_lines(set(branches) if branches else None)
                tops = [x for x in a["figures"] if ": من " in x["label"]]
                ok = (f.get("عدد الاقتراحات") == L.format_count(len(ind)) and f.get("إجمالي القطع") == L.format_count(sum(flt(r.qty) for r in ind))
                      and bool(tops) and tops[0]["value"] == f"{L.format_count(ind[0].qty)} قطعة" and (ind[0].item_name or ind[0].item_code) in tops[0]["label"]
                      and "فرع تاني" not in a["text"] and L.text_matches_figures(a))
                return ok, f"{len(ind)} lines; {f}"[:300]
            return inner
        check("pai4_owner_transfer_suggest_chain_equals_independent_read", trs_owner(None))
        check("pai4_owner_transfer_suggest_branch_a_equals_independent_read", trs_owner([wa]))

        wk = [p for p in L.compare_periods(TODAY) if p["key"] == "week"][0]["cur"]

        def top_owner():
            a = as_user(OWNER, lambda: A.answer("top_sellers", wa))
            f = figs_of(a)
            ind = week_sales(B.profiles_of_branches([wa]), wk[0], wk[1])
            best = sorted(ind.items(), key=lambda kv: (-kv[1], kv[0]))[0]
            bests = [x for x in a["figures"] if x["label"].startswith("الأكتر مبيعًا: ")]
            ok = (f.get("إجمالي القطع") == L.format_count(sum(ind.values())) and f.get("عدد الأصناف اللي اتباعت") == L.format_count(len(ind))
                  and bool(bests) and bests[0]["value"] == f"{L.format_count(best[1])} قطعة" and L.text_matches_figures(a)
                  and "ج.م" not in a["text"] + json.dumps(a["figures"], ensure_ascii=False))
            return ok, f"want {best} total {sum(ind.values())} got {bests[:1]} {f.get('إجمالي القطع')}"
        check("pai4_owner_top_sellers_branch_a_equals_independent_read_no_money", top_owner)

        def top_variant():
            if not P4.get("variant"):
                return False, "no variant sold"
            code, size, colour = P4["variant"]
            name = frappe.db.get_value("Item", code, "item_name") or code
            a = as_user(OWNER, lambda: A.answer("top_sellers", P4["wv"]))
            hit = [x for x in a["figures"] if name in x["label"] and f"مقاس {size}" in x["label"] and f"لون {colour}" in x["label"]]
            return bool(hit) and f"مقاس {size}" in a["text"], str(hit)[:160]
        check("pai4_owner_top_sellers_shows_size_and_colour", top_variant)

        def top_chain():
            a = as_user(OWNER, lambda: A.answer("top_sellers"))
            ind = {}
            for b in A.all_branches():
                for k, q in week_sales(B.profiles_of_branches([b]), wk[0], wk[1]).items():
                    ind[k] = ind.get(k, 0) + q
            f = figs_of(a)
            return f.get("إجمالي القطع") == L.format_count(sum(ind.values())) and L.text_matches_figures(a), f"want {sum(ind.values())} got {f.get('إجمالي القطع')}"
        check("pai4_owner_top_sellers_chain_equals_independent_read", top_chain)
        check("pai4_owner_answers_write_nothing", lambda: (counts_pai4() == c5, f"{c5} -> {counts_pai4()}"))

        # ---------------------------------------------------------------- PBT owner (D-072: Michael 18-19 Dec adds branch_target)
        P5 = {}
        try:
            drop_test_targets(OWNER, [wa, wb])
            check("pai5_owner_branch_target_branch_b_without_target_no_figure", lambda: (lambda a: (a["figures"] == [] and not L.numbers_in(a["text"])
                                                                                                    and bool(a["text"]), a["text"]))(
                as_user(OWNER, lambda: A.answer("branch_target", wb))))
            P5["a"] = (add(TODAY, -3), add(TODAY, 10))
            P5["ta"] = make_target(OWNER, wa, P5["a"][0], P5["a"][1], 10000000, 100000)
            P5["tb_old"] = make_target(OWNER, wb, add(TODAY, -40), add(TODAY, -21), 2000)
            P5["tb"] = make_target(OWNER, wb, add(TODAY, -20), add(TODAY, -3), 1000)
            check("pai5_setup_targets", lambda: (all(P5.get(k) for k in ("ta", "tb_old", "tb")), str(P5)[:200]))
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _out("pai5_setup_targets", False, _err(e))
        c7 = counts_pbt()

        def pbt_a():
            a = as_user(OWNER, lambda: A.answer("branch_target", wa))
            f = figs_of(a)
            start, end = P5["a"]
            got = target_sales(B.profiles_of_branches([wa]), start, TODAY)
            h = [k[:-len(": المحقق")] for k in f if k.endswith(": المحقق")]
            if len(h) != 1:
                return False, str(f)[:200]
            h = h[0]
            left = round(10000000 - got, 2)
            days = (frappe.utils.getdate(end) - TODAY).days + 1
            want = {f"{h}: الهدف": L.format_money(10000000), f"{h}: المحقق": L.format_money(got), f"{h}: نسبة التحقيق": L.format_pct(got / 10000000 * 100),
                    f"{h}: الباقي": L.format_money(left), f"{h}: الأيام الباقية": L.format_count(days), f"{h}: المطلوب في اليوم": L.format_money(left / days),
                    f"{h}: الفترة": f"{start} لـ {end}"}
            ok = all(f.get(k) == v for k, v in want.items()) and L.text_matches_figures(a) and a["title"] == "هدف الفرع قصاد المحقق" and got > 0
            return ok, f"want {want} got {f}"[:400]
        check("pai5_owner_branch_target_branch_a_equals_independent_sales_read", pbt_a)

        def pbt_pieces():
            a = as_user(OWNER, lambda: A.answer("branch_target", wa))
            f = figs_of(a)
            sold = target_pieces(B.profiles_of_branches([wa]), P5["a"][0], TODAY)
            got = [v for k, v in f.items() if k.endswith(": القطع المتباعة")]
            tgt = [v for k, v in f.items() if k.endswith(": هدف القطع")]
            return got == [L.format_count(sold)] and tgt == [L.format_count(100000)] and sold > 0, f"want {sold} got {got} {tgt}"
        check("pai5_owner_branch_target_pieces_equal_independent_read", pbt_pieces)

        def pbt_b():
            a = as_user(OWNER, lambda: A.answer("branch_target", wb))
            f = figs_of(a)
            got = target_sales(B.profiles_of_branches([wb]), add(TODAY, -20), add(TODAY, -3))
            periods = [v for k, v in f.items() if k.endswith(": الفترة")]
            ok = (periods == [f"{add(TODAY, -20)} لـ {add(TODAY, -3)}"] and not [k for k in f if k.endswith(": الأيام الباقية")]
                  and [v for k, v in f.items() if k.endswith(": المحقق")] == [L.format_money(got)] and L.text_matches_figures(a))
            return ok, f"{periods} {a['text'][:160]}"
        check("pai5_owner_branch_target_ended_3_days_ago_shown_older_not", pbt_b)

        def pbt_chain():
            a = as_user(OWNER, lambda: A.answer("branch_target"))
            f = figs_of(a)
            heads = [k for k in f if k.endswith(": المحقق")]
            others = len(A.all_branches()) - 2
            ok = len(heads) == 2 and L.text_matches_figures(a) and (f.get("فروع من غير هدف") == L.format_count(others) if others else "فروع من غير هدف" not in f)
            return ok, f"{heads} {f.get('فروع من غير هدف')} of {others}"
        check("pai5_owner_branch_target_chain_both_targets_others_counted", pbt_chain)
        check("pai5_owner_branch_target_answers_write_nothing", lambda: (counts_pbt() == c7, f"{c7} -> {counts_pbt()}"))
        check("cashflow_ignores_branch", lambda: (as_user(OWNER, lambda: A.answer("cashflow", wa))["title"] == L.question("cashflow")["title"], ""))

        # ---------------------------------------------------------------- bad input
        check("unknown_question_417", lambda: invalid(lambda: as_user(OWNER, lambda: A.answer("drop_table"))))
        check("question_as_list_417", lambda: invalid(lambda: as_user(OWNER, lambda: A.answer(["sales_today"]))))
        check("question_as_dict_417", lambda: invalid(lambda: as_user(OWNER, lambda: A.answer({"id": "sales_today"}))))
        check("missing_question_417", lambda: invalid(lambda: as_user(OWNER, lambda: A.answer())))
        check("branch_that_does_not_exist_refused", lambda: refused(lambda: as_user(OWNER, lambda: A.answer("sales_today", "NO-SUCH-WH")), "NOT_YOUR_BRANCH"))
        check("branch_as_list_refused", lambda: refused(lambda: as_user(OWNER, lambda: A.answer("sales_today", [wa])), "NOT_YOUR_BRANCH"))
        check("branch_with_other_case_refused", lambda: refused(lambda: as_user(OWNER, lambda: A.answer("sales_today", wa.upper() if wa.upper() != wa else wa.lower())),
                                                                "NOT_YOUR_BRANCH"))

        # ---------------------------------------------------------------- refused: fixed and by default
        attackers = (("plain", None), ("acc", "NOT_ALLOWED"), ("mgr_a", "NOT_ALLOWED"), ("cashier", None), ("sysmgr", "COMPANY_FIGURES"))
        for key, code in attackers:
            for m, call in (("questions", lambda: A.questions()), ("branches", lambda: A.branches()), ("answer", lambda: A.answer("sales_today"))):
                check(f"{m}_refused_{key}", lambda key=key, code=code, call=call: refused(lambda: as_user(U[key], call), code))
        check("answer_refused_administrator_d036", lambda: refused(lambda: as_user("Administrator", lambda: A.answer("sales_today"))))
        for q3 in ("avg_invoice", "cash_today"):          # PAI-3
            for key, code in (("plain", None), ("cashier", None), ("sysmgr", "COMPANY_FIGURES"), ("mgr_a", "NOT_ALLOWED")):
                check(f"pai3_{q3}_refused_{key}", lambda key=key, code=code, q3=q3: refused(lambda: as_user(U[key], lambda: A.answer(q3)), code))
            check(f"pai3_{q3}_refused_administrator_d036", lambda q3=q3: refused(lambda: as_user("Administrator", lambda: A.answer(q3))))
            check(f"pai3_{q3}_refused_guest", lambda q3=q3: refused(lambda: as_user("Guest", lambda: A.answer(q3))))
        for q4 in ("supplier_dues", "transfer_suggest", "top_sellers"):          # PAI-4
            for key, code in (("plain", None), ("cashier", None), ("sysmgr", "COMPANY_FIGURES"), ("mgr_a", "NOT_ALLOWED"), ("acc", "NOT_ALLOWED")):
                check(f"pai4_{q4}_refused_{key}", lambda key=key, code=code, q4=q4: refused(lambda: as_user(U[key], lambda: A.answer(q4)), code))
            check(f"pai4_{q4}_refused_administrator_d036", lambda q4=q4: refused(lambda: as_user("Administrator", lambda: A.answer(q4))))
            check(f"pai4_{q4}_refused_guest", lambda q4=q4: refused(lambda: as_user("Guest", lambda: A.answer(q4))))
        # PBT (D-072: Michael 18-19 Dec adds branch_target): the owner's alone
        for key, code in (("plain", None), ("cashier", None), ("sysmgr", "COMPANY_FIGURES"), ("mgr_a", "NOT_ALLOWED"), ("acc", "NOT_ALLOWED")):
            check(f"pai5_branch_target_refused_{key}", lambda key=key, code=code: refused(lambda: as_user(U[key], lambda: A.answer("branch_target")), code))
        check("pai5_branch_target_refused_administrator_d036", lambda: refused(lambda: as_user("Administrator", lambda: A.answer("branch_target"))))
        check("pai5_branch_target_refused_guest", lambda: refused(lambda: as_user("Guest", lambda: A.answer("branch_target"))))
        check("answer_refused_guest", lambda: refused(lambda: as_user("Guest", lambda: A.answer("sales_today"))))

        def impersonated():
            def inner():
                frappe.session.data = frappe._dict(dict(frappe.session.data or {}, impersonated_by="Administrator"))
                return refused(lambda: A.answer("sales_today"))
            return as_user(OWNER, inner)
        check("answer_refused_impersonation_of_the_owner", impersonated)

        def logged():
            n0 = frappe.db.count("PARIS Audit Log", {"event": "access_refused", "rule": "ASK-VIEW", "user": U["acc"]})
            refused(lambda: as_user(U["acc"], lambda: A.answer("overdue")))
            n1 = frappe.db.count("PARIS Audit Log", {"event": "access_refused", "rule": "ASK-VIEW", "user": U["acc"]})
            return n1 == n0 + 1, f"{n0} -> {n1}"
        check("refusal_is_logged", logged)

        def no_figure():
            try:
                as_user(U["sysmgr"], lambda: A.answer("sales_today"))
            except frappe.PermissionError as e:
                msgs = " ".join(str(m) for m in (frappe.local.message_log or []))
                return "ج.م" not in str(e) + msgs and not re.search(r"\d{2,}", str(e)), str(e)[:120]
            return False, "not refused"
        check("refusal_carries_no_figure", no_figure)

        # ---------------------------------------------------------------- the owner's rules
        rules.append(rule(OWNER, U["mgr_s"], "Grant"))
        check("blind_manager_refused_even_with_grant", lambda: refused(lambda: as_user(U["mgr_s"], lambda: A.answer("sales_today")), "BLIND_COUNT"))
        rules.append(rule(OWNER, U["cashier"], "Grant"))
        check("cashier_refused_even_with_grant", lambda: refused(lambda: as_user(U["cashier"], lambda: A.answer("sales_today"))))
        check("pai3_cashier_cash_today_refused_even_with_grant", lambda: refused(lambda: as_user(U["cashier"], lambda: A.answer("cash_today"))))
        for q4 in ("supplier_dues", "transfer_suggest", "top_sellers"):          # PAI-4
            check(f"pai4_cashier_{q4}_refused_even_with_grant", lambda q4=q4: refused(lambda: as_user(U["cashier"], lambda: A.answer(q4))))
        check("pai5_cashier_branch_target_refused_even_with_grant", lambda: refused(lambda: as_user(U["cashier"], lambda: A.answer("branch_target"))))
        rules.append(rule(OWNER, U["sysmgr"], "Grant"))
        check("system_manager_refused_even_with_grant_d036", lambda: refused(lambda: as_user(U["sysmgr"], lambda: A.answer("sales_today")), "COMPANY_FIGURES"))
        check("pai3_system_manager_cash_today_refused_even_with_grant_d036", lambda: refused(lambda: as_user(U["sysmgr"], lambda: A.answer("cash_today")),
                                                                                              "COMPANY_FIGURES"))
        for q4 in ("supplier_dues", "transfer_suggest", "top_sellers"):          # PAI-4
            check(f"pai4_system_manager_{q4}_refused_even_with_grant_d036", lambda q4=q4: refused(lambda: as_user(U["sysmgr"], lambda: A.answer(q4)),
                                                                                                   "COMPANY_FIGURES"))
        check("pai5_system_manager_branch_target_refused_even_with_grant_d036", lambda: refused(lambda: as_user(U["sysmgr"], lambda: A.answer("branch_target")),
                                                                                                "COMPANY_FIGURES"))
        rules.append(rule(OWNER, U["acc"], "Ask"))
        check("ask_rule_refused_ask_owner", lambda: refused(lambda: as_user(U["acc"], lambda: A.answer("sales_today")), "ASK_OWNER"))

        rules.append(rule(OWNER, U["mgr_a"], "Grant", branch=wa))
        check("granted_manager_questions", lambda: (len(as_user(U["mgr_a"], A.questions)) == len(L.IDS), ""))
        mb = as_user(U["mgr_a"], A.branches)
        check("granted_manager_sees_only_branch_a", lambda: ([b["name"] for b in mb] == [wa], str(mb)))
        check("granted_manager_branch_b_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("sales_today", wb)), "NOT_YOUR_BRANCH"))
        check("granted_manager_compare_branch_b_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("sales_compare", wb)), "NOT_YOUR_BRANCH"))
        lab_b = frappe.db.get_value("Warehouse", wb, "warehouse_name") or wb
        lab_a = frappe.db.get_value("Warehouse", wa, "warehouse_name") or wa

        def scoped(q):
            def inner():
                try:
                    a = as_user(U["mgr_a"], lambda: A.answer(q))
                except frappe.PermissionError as e:
                    return True, "refused by the feature: " + _err(e)[:80]
                blob = a["text"] + json.dumps(a["figures"], ensure_ascii=False)
                return (lab_b not in blob or lab_b == lab_a), a["text"][:100]
            return inner
        for q in ("sales_today", "overdue", "branch_rank", "dead_stock", "anomalies", "approvals", "reorder", "sales_compare", "where_now",
                  "avg_invoice", "cash_today",        # D-072: Michael 18-19 Dec adds avg_invoice and cash_today
                  "supplier_dues", "transfer_suggest", "top_sellers"):       # D-072: Michael 18-19 Dec adds supplier_dues, transfer_suggest, top_sellers
            check(f"granted_manager_{q}_never_shows_branch_b", scoped(q))

        def sales_own():
            a = as_user(U["mgr_a"], lambda: A.answer("sales_today"))
            want = L.format_money(sales_of(B.profiles_of_branches([wa]), TODAY))
            return {"label": lab_a, "value": want} in a["figures"], str(a["figures"])
        check("granted_manager_sales_is_branch_a", sales_own)
        check("granted_manager_where_now_has_no_money_figure", lambda: (lambda a: (not [f for f in a["figures"] if "ج.م" in f["value"]], str(a["figures"])[:160]))(
            as_user(U["mgr_a"], lambda: A.answer("where_now"))))
        check("granted_manager_margin_still_refused_by_feature", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("margin"))))
        check("granted_manager_cashflow_still_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("cashflow"))))
        # PAI-3: the branch manager granted for branch A only. The [ASK_OWNER] alert of ask_rule_refused_ask_owner above is written by the
        # background worker (permission_rules._queue_ask, no request in the console): wait for it (up to 30 s) so it does not land in this window.
        import time
        for _i in range(30):
            frappe.db.commit()
            if frappe.db.exists("Notification Log", {"subject": ["like", f"PARIS permission request: {U['acc']}%"]}):
                break
            time.sleep(1)
        c4 = counts()
        check("pai3_granted_manager_cash_today_branch_b_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("cash_today", wb)), "NOT_YOUR_BRANCH"))
        check("pai3_granted_manager_avg_invoice_branch_b_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("avg_invoice", wb)), "NOT_YOUR_BRANCH"))

        def mgr_cash():
            a = as_user(U["mgr_a"], lambda: A.answer("cash_today"))
            figs = {f["label"]: f["value"] for f in a["figures"]}
            spent, n, waiting = expenses_of(wa, TODAY)
            no_cash = not [k for k in figs if "الخزنة" in k] and "الخزنة فيها" not in a["text"]
            ok = no_cash and figs.get("مصروفات النهارده") == L.format_money(spent) and figs.get("مصروفات مستنية موافقة") == L.format_count(waiting)
            return ok and L.text_matches_figures(a), str(figs)[:200]
        check("pai3_granted_manager_cash_today_expenses_only_never_the_cash", mgr_cash)

        def mgr_avg():
            a = as_user(U["mgr_a"], lambda: A.answer("avg_invoice"))
            figs = {f["label"]: f["value"] for f in a["figures"]}
            n, total, pieces = avg_of(B.profiles_of_branches([wa]), TODAY)
            return figs.get("متوسط الفاتورة") == L.format_money(total / n if n else 0) and L.text_matches_figures(a), str(figs)[:200]
        check("pai3_granted_manager_avg_invoice_is_branch_a", mgr_avg)
        check("pai3_granted_manager_answers_write_nothing", lambda: (counts() == c4, f"{c4} -> {counts()}"))
        exp_block = action_rule(OWNER, U["mgr_a"], "EXP-VIEW", "Block", branch=wa)
        rules.append(exp_block)
        check("pai3_granted_manager_cash_today_refused_when_exp_view_blocked", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("cash_today"))))
        check("pai3_blocked_expenses_leave_avg_invoice_open", lambda: (bool(as_user(U["mgr_a"], lambda: A.answer("avg_invoice"))["text"]), ""))
        drop_rule(OWNER, exp_block)

        # PAI-4: the branch manager granted ASK-VIEW for branch A only
        check("pai4_granted_manager_supplier_dues_refused_owner_only", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("supplier_dues")), "NOT_ALLOWED"))
        check("pai4_granted_manager_transfer_refused_without_trs_view", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("transfer_suggest")),
                                                                                      "NOT_ALLOWED"))
        check("pai4_granted_manager_top_sellers_branch_b_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("top_sellers", wb)), "NOT_YOUR_BRANCH"))
        check("pai4_granted_manager_transfer_branch_b_refused", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("transfer_suggest", wb)),
                                                                                "NOT_YOUR_BRANCH"))
        rules.append(action_rule(OWNER, U["mgr_a"], "TRS-VIEW", "Grant", branch=wa))
        c6 = counts_pai4()
        lab_c = (frappe.db.get_value("Warehouse", P4["c"], "warehouse_name") or P4["c"]) if P4.get("c") else None
        lab_d = (frappe.db.get_value("Warehouse", P4["d"], "warehouse_name") or P4["d"]) if P4.get("d") else None

        def mgr_trs():
            a = as_user(U["mgr_a"], lambda: A.answer("transfer_suggest"))
            f = figs_of(a)
            blob = a["text"] + json.dumps(a["figures"], ensure_ascii=False)
            ind = open_lines({wa})
            leak = [x for x in (lab_b, lab_c, lab_d, wb, P4.get("c"), P4.get("d")) if x and x != lab_a and x != wa and x in blob]
            ok = (not leak and f.get("عدد الاقتراحات") == L.format_count(len(ind)) and f.get("إجمالي القطع") == L.format_count(sum(flt(r.qty) for r in ind))
                  and "فرع تاني" in blob and L.text_matches_figures(a))
            return ok, f"leak {leak}; {len(ind)} lines; {a['text'][:120]}"
        check("pai4_granted_manager_transfer_only_branch_a_other_side_hidden", mgr_trs)

        def mgr_top():
            a = as_user(U["mgr_a"], lambda: A.answer("top_sellers"))
            f = figs_of(a)
            ind = week_sales(B.profiles_of_branches([wa]), wk[0], wk[1])
            blob = a["text"] + json.dumps(a["figures"], ensure_ascii=False)
            ok = (f.get("إجمالي القطع") == L.format_count(sum(ind.values())) and (lab_b not in blob or lab_b == lab_a) and "ج.م" not in blob
                  and L.text_matches_figures(a))
            return ok, f"want {sum(ind.values())} got {f.get('إجمالي القطع')}"
        check("pai4_granted_manager_top_sellers_is_branch_a_no_money", mgr_top)
        check("pai4_granted_manager_answers_write_nothing", lambda: (counts_pai4() == c6, f"{c6} -> {counts_pai4()}"))
        # PBT: the branch manager granted ASK-VIEW for branch A still never reads the owner's target, nor writes anything
        c8 = counts_pbt()
        check("pai5_granted_manager_branch_target_refused_owner_only", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("branch_target")), "NOT_ALLOWED"))
        check("pai5_granted_manager_branch_target_branch_a_refused_owner_only", lambda: refused(lambda: as_user(U["mgr_a"], lambda: A.answer("branch_target", wa)),
                                                                                               "NOT_ALLOWED"))
        check("pai5_granted_manager_branch_target_writes_nothing", lambda: (counts_pbt() == c8, f"{c8} -> {counts_pbt()}"))

        rules.append(rule(OWNER, U["acc_g"], "Grant"))
        check("granted_accountant_questions", lambda: (len(as_user(U["acc_g"], A.questions)) == len(L.IDS), ""))
        check("granted_accountant_branches_chain", lambda: (as_user(U["acc_g"], A.branches)[0]["name"] == "", ""))
        check("granted_accountant_daily_report_gate_still_holds", lambda: refused(lambda: as_user(U["acc_g"], lambda: A.answer("sales_today"))))
        check("granted_accountant_compare_daily_report_gate_still_holds", lambda: refused(lambda: as_user(U["acc_g"], lambda: A.answer("sales_compare"))))
        check("granted_accountant_margin_gate_still_holds", lambda: refused(lambda: as_user(U["acc_g"], lambda: A.answer("margin"))))
        check("pai3_granted_accountant_avg_invoice_daily_report_gate_still_holds", lambda: refused(lambda: as_user(U["acc_g"], lambda: A.answer("avg_invoice"))))

        def acc_cash():
            try:
                a = as_user(U["acc_g"], lambda: A.answer("cash_today"))
            except frappe.PermissionError as e:
                return True, "refused by the expenses gate: " + _err(e)[:80]
            return not [f for f in a["figures"] if "الخزنة" in f["label"]] and "الخزنة فيها" not in a["text"], str(a["figures"])[:160]
        check("pai3_granted_accountant_cash_today_never_the_cash", acc_cash)
        # PAI-4: the accountant granted ASK-VIEW still meets each feature's own gate
        check("pai4_granted_accountant_supplier_dues_refused_owner_only", lambda: refused(lambda: as_user(U["acc_g"], lambda: A.answer("supplier_dues")), "NOT_ALLOWED"))
        check("pai5_granted_accountant_branch_target_refused_owner_only", lambda: refused(lambda: as_user(U["acc_g"], lambda: A.answer("branch_target")), "NOT_ALLOWED"))
        check("pai4_granted_accountant_top_sellers_daily_report_gate_still_holds", lambda: refused(lambda: as_user(U["acc_g"], lambda: A.answer("top_sellers"))))

        def acc_trs():
            from paris_erp import transfer_suggest as TS
            try:
                own = as_user(U["acc_g"], lambda: TS.list_suggestions())
            except frappe.PermissionError:
                own = None
            if own is None:
                return refused(lambda: as_user(U["acc_g"], lambda: A.answer("transfer_suggest")))
            a = as_user(U["acc_g"], lambda: A.answer("transfer_suggest"))
            n = len([r for r in own["rows"] if flt(r.get("qty")) > 0])
            return figs_of(a).get("عدد الاقتراحات", "0") == L.format_count(n) or (n == 0 and not a["figures"]), f"feature {n} rows; {a['text'][:80]}"
        check("pai4_granted_accountant_transfer_follows_the_feature_gate", acc_trs)

        # ---------------------------------------------------------------- the page by URL (renderer)
        def page(user, path="ask"):
            return as_user(user, lambda: A.AskPage(path).render())

        def page_ok(r):
            body = r.get_data(as_text=True)
            return (r.status_code == 200 and "/api/method/paris_erp.ask." in body and 'dir="rtl"' in body and "{{NONCE}}" not in body
                    and "ج.م" not in body and "nonce-" in r.headers.get("Content-Security-Policy", "")
                    and "frame-ancestors 'none'" in r.headers.get("Content-Security-Policy", "")
                    and "no-store" in r.headers.get("Cache-Control", "") and r.headers.get("X-Frame-Options") == "DENY"), r.status_code
        check("page_owner_200_no_data_in_html", lambda: page_ok(page(OWNER)))
        check("page_granted_manager_200", lambda: page_ok(page(U["mgr_a"])))
        for key in ("plain", "sysmgr", "cashier", "mgr_s", "acc"):
            check(f"page_refused_{key}", lambda key=key: (lambda r: (r.status_code == 403 and "paris_erp.ask" not in r.get_data(as_text=True), r.status_code))(page(U[key])))
        check("page_refused_administrator_d036", lambda: (lambda r: (r.status_code == 403, r.status_code))(page("Administrator")))
        check("page_guest_sent_to_login", lambda: (lambda r: (r.status_code == 302 and r.headers.get("Location") == "/login?redirect-to=/ask",
                                                              r.headers.get("Location")))(page("Guest")))
        check("page_trailing_slash_same_rule", lambda: (A.AskPage("/ask/").can_render() and page(U["plain"], "/ask/").status_code == 403, ""))
        check("page_other_paths_not_handled", lambda: (not A.AskPage("ask-x").can_render() and not A.AskPage("ask/answer").can_render(), ""))

        frappe.db.commit()
        http_checks(OWNER, U, wa)
    finally:
        try:
            if OW.owner_account():
                drop_test_targets(OW.owner_account(), [wa, wb])         # PBT TEST targets of this run, while the owner is still designated
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"PBT TEST targets not removed: {_err(e)}")
        try:
            from paris_erp import transfer_suggest as TS
            for n in P4.get("lines") or []:
                TS._set_line(n, {"status": "Superseded"})        # PAI-4 TEST lines leave the Open list

            def cancel_pis():
                for n in P4.get("pis") or []:
                    d = frappe.get_doc("Purchase Invoice", n)
                    d.flags.ignore_permissions = True
                    d.cancel()
            if P4.get("pis"):
                cancel_pis()
            frappe.db.commit()
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            _info(f"PAI-4 TEST data not cleaned: {_err(e)}")
        for n in rules:
            try:
                if frappe.db.exists("PARIS Permission Rule", n):
                    drop_rule(OW.owner_account() or "Administrator", n)
            except Exception as e:  # noqa: BLE001
                _info(f"rule {n} not removed: {_err(e)}")
        if ops is not None:
            try:
                frappe.db.set_value("POS Opening Entry", ops.name, "status", "Closed", update_modified=False)
            except Exception:  # noqa: BLE001
                pass
        if not had_owner:
            frappe.db.set_single_value("PARIS Settings", "owner_account", None, update_modified=False)
            frappe.clear_document_cache("PARIS Settings", "PARIS Settings")
        if had_type and had_type != "Sales Invoice":
            frappe.db.set_single_value("POS Settings", "invoice_type", had_type)
        frappe.db.commit()


def http_checks(OWNER, U, wa):
    try:
        import requests
    except ImportError:
        _info("NOT TESTED over HTTP: requests missing")
        return
    url = None
    for u in ("http://frontend:8080", "http://localhost:8000", "http://backend:8000"):
        try:
            if "pong" in requests.get(u + "/api/method/ping", timeout=10).text:
                url = u
                break
        except Exception:  # noqa: BLE001
            continue
    if not url:
        _info("NOT TESTED over HTTP: no web server reachable from the console")
        return
    _info(f"web server {url}")
    api = url + "/api/method/paris_erp.ask.answer"

    def login(user):
        s = requests.Session()
        r = s.post(url + "/api/method/login", data={"usr": user, "pwd": PW[user]}, timeout=60)
        return s, r

    g = requests.get(url + "/ask", allow_redirects=False, timeout=30)
    check("http_guest_page_redirected_to_login", lambda: (g.status_code in (301, 302) and "/login" in g.headers.get("Location", ""), f"{g.status_code} {g.headers.get('Location')}"))
    ga = requests.get(api, params={"question_id": "sales_today"}, timeout=30)
    check("http_guest_answer_refused", lambda: (ga.status_code in (401, 403) and "ج.م" not in ga.text, ga.status_code))
    if OWNER in PW:
        so, lo = login(OWNER)
        po = so.get(url + "/ask", allow_redirects=False, timeout=30)
        check("http_owner_page_200", lambda: (po.status_code == 200 and "paris_erp.ask." in po.text, po.status_code))
        do = so.get(api, params={"question_id": "sales_today", "branch": wa}, timeout=120)
        check("http_owner_answer_200", lambda: (do.status_code == 200 and "ج.م" in do.json()["message"]["text"], f"{do.status_code} {do.text[:160]}"))
        dq = so.get(url + "/api/method/paris_erp.ask.questions", timeout=60)
        # D-072 reason (18 Dec 2026): Michael added the tenth question (sales comparison); the count is now 10; 19 Dec "إحنا فين دلوقتي؟" makes it 11
        # D-072: Michael 18-19 Dec adds avg_invoice and cash_today: 13
        # D-072: Michael 18-19 Dec adds supplier_dues, transfer_suggest, top_sellers: 16
        # D-072: Michael 18-19 Dec adds branch_target (PBT): 17
        # D-072: D-136 (Michael 21 Dec) queues PAI-3: customer_statement, supplier_statement, no_sales, salesperson_target: 21
        check("http_owner_questions_200", lambda: (dq.status_code == 200 and len(dq.json()["message"]) == 21, dq.status_code))
        dp = so.post(api, data={"question_id": "sales_today"}, timeout=60)
        check("http_post_refused_get_only", lambda: (dp.status_code >= 400 and "ج.م" not in dp.text, dp.status_code))
        dx = so.get(api, params={"question_id": "nope"}, timeout=60)
        check("http_unknown_question_417", lambda: (dx.status_code == 417, dx.status_code))
    else:
        _info("NOT TESTED over HTTP for the owner: the designated owner is not a TEST user of this run")
    ss, ls = login(U["sysmgr"])
    ps = ss.get(url + "/ask", allow_redirects=False, timeout=30)
    check("http_system_manager_page_403", lambda: (ps.status_code == 403 and "paris_erp.ask" not in ps.text, ps.status_code))
    ds = ss.get(api, params={"question_id": "sales_today"}, timeout=60)
    check("http_system_manager_answer_403", lambda: (ds.status_code == 403 and "ج.م" not in ds.text, f"{ds.status_code} {ds.text[:120]}"))
    sp, lp = login(U["plain"])
    dpl = sp.get(url + "/api/method/paris_erp.ask.questions", timeout=60)
    check("http_plain_user_questions_403", lambda: (dpl.status_code == 403, dpl.status_code))


try:
    run()
except Exception as _e:  # noqa: BLE001
    frappe.db.rollback()
    _out("script_completed", False, _err(_e))
finally:
    frappe.set_user("Administrator")
'''
exec(compile(SRC, "paris_pai1_runtime", "exec"), {"__name__": "__paris_pai1__"})

print("INFO paris_pai1 end of script", flush=True)
