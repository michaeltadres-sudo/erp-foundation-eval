"""EXCH-1 (D-130 / D-131, Michael 20 Dec 2026): the exchange ("استبدال") on the cashier screen, online and offline. The rules are in
exchange_logic.py; this is the Frappe side. Contract: docs/features/EXCH1.md.

One exchange = a RETURN of old lines of one original sale + a SALE of new lines, both ordinary Sales Invoices of the cashier's open shift,
linked by one exchange id (the exchange's client id; the return carries "<id>:XR", the sale "<id>:XS" in paris_client_uuid, which is unique).
The returned pieces are worth what the customer paid for them on the original line (its net amount per piece, discounts counted).

Money: the value R of the returned pieces goes onto the customer's store-credit card (a PARIS Gift Card "SC-...", one per customer, the
existing gift card ledger: Dr receivable / Cr the Gift Card liability), the new sale takes min(N, R) back from it as a Gift Card payment, and
  N >= R   the difference is paid in cash / card (never any money out)                         online and offline (D-130)
  N <  R   store credit: R - N stays on the customer's card (default), usable on a later sale   online only (D-131)
           cash: the return puts only N on the card and pays R - N in cash, under the return rules: a cash-paid sale only, inside the
           window, branch-manager approval (PARIS Return Approval, four eyes) above the owner's limit PARIS Settings.exchange_cash_limit
Stock: the return brings the old pieces into this branch's warehouse, the sale takes the new ones out (both ERPNext stock ledger entries).

Refused at once online, flagged at sync offline (a PARIS Sync Issue "Exchange" + a review draft of the new sale + an audit row
exchange_sync_flagged, on the branch manager's daily report and the owner's exceptions; never dropped): unknown invoice, another branch's sale,
an item not on the invoice, a piece already returned or exchanged (in any branch: a locking read of every posted return), past the window,
the shift's offline limit reached, offline lower or any cash-out key, every rule of a normal sale on the new lines (discount caps, the owner's
price floor, stock, prices at the offline time). The original invoice row is locked (SELECT ... FOR UPDATE) for the whole exchange, so two
devices exchanging the same piece, or one batch synced twice, are serialised and the second sees the first (idempotent on the exchange id).
Permissions (D-097): EXC-EXCHANGE and EXC-CASH-BACK, by default every cashier of the till (the same as a return); the owner can set Ask or
Block per person. Nothing here gives the cashier a role; ignore_permissions is used only for the store-credit card row and the review rows."""
import json

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, now_datetime, today

from paris_erp import branch as B
from paris_erp import exchange_logic as X
from paris_erp import permission_rules as PR
from paris_erp import pos_logic as L
from paris_erp.audit_log import log
from paris_erp.gift_card import GIFT_CARD_MODE, add_entry
from paris_erp.pos_guard import cashier_api

SI = "Sales Invoice"
CARD = "PARIS Gift Card"
APPROVAL = "PARIS Return Approval"
UUID_FIELD = "paris_client_uuid"
STORE_CREDIT_PREFIX = "SC-"
ACTIONS = {"EXC-EXCHANGE": "Exchanging pieces at the till (EXCH-1)", "EXC-CASH-BACK": "Cash back on an exchange for a cheaper piece (D-131)"}
SALE_KEYS = ("items", "payments", "discount_percentage", "discount_amount", "discount_reason", "discount_reason_code", "discount_approval",
             "approval_pin", "sales_person", "note")
TOL = 0.01


def _pos():
    from paris_erp.api import pos

    return pos


def _fail(code, message):
    _pos().fail(code, message)


def _x(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except X.ExchangeError as e:
        _fail(e.code, e.message)


def _setting(field):
    rows = frappe.db.sql("select value from `tabSingles` where doctype='PARIS Settings' and field=%s", (field,))
    return rows[0][0] if rows else None


def settings():
    """The owner's exchange settings (PARIS Settings, owner only, logged): window days, offline exchanges per shift, cash-back limit."""
    return {"window_days": int(X.setting(_setting("exchange_window_days"), X.DEFAULT_WINDOW_DAYS)),
            "offline_limit": int(X.setting(_setting("exchange_offline_limit"), X.DEFAULT_OFFLINE_LIMIT)),
            "cash_limit": flt(X.setting(_setting("exchange_cash_limit"), X.DEFAULT_CASH_LIMIT))}


def _require(action, branch):
    """D-097: the owner's per-person rule; by default every cashier of the till may (the caller passed the till's cashier check)."""
    PR.require(action, tuple(frappe.get_roles(frappe.session.user)), _(ACTIONS[action]), branch=branch, code="PERMISSION")


def _sold_lines(inv_name):
    rows = frappe.get_all("Sales Invoice Item", filters={"parent": inv_name, "parenttype": SI},
                          fields=["name", "item_code", "item_name", "qty", "rate", "net_rate", "amount", "net_amount"], order_by="idx asc")
    return [{"row": r.name, "item_code": r.item_code, "item_name": r.item_name, "qty": flt(r.qty), "rate": flt(r.rate), "net_rate": flt(r.net_rate),
             "amount": flt(r.amount), "net_amount": flt(r.net_amount)} for r in rows]


def _original(name, profile, lock):
    """The original sale (locked for the rest of the transaction when lock), or the refusal."""
    if not name or not isinstance(name, str) or len(name) > 140:
        _fail("EXCHANGE_UNKNOWN_INVOICE", f"{name!r} is not an invoice number")
    if lock:        # the row lock serialises two exchanges / returns of the same sale (two devices, one batch synced twice)
        found = frappe.db.sql("select name from `tabSales Invoice` where name=%s for update", (name,))
    else:
        found = frappe.db.sql("select name from `tabSales Invoice` where name=%s", (name,))
    if not found:
        _fail("EXCHANGE_UNKNOWN_INVOICE", f"invoice {name} is unknown")
    orig = frappe.get_doc(SI, name)
    if orig.docstatus != 1 or cint(orig.is_return) or orig.company != profile.company or not cint(orig.is_pos):
        _fail("EXCHANGE_UNKNOWN_INVOICE", f"{name} is not a posted cashier sale of {profile.company}")
    if B.branch_of_profile(orig.pos_profile) != B.branch_of_profile(profile.name):
        # branch isolation (D-025 #2): another branch's sale is not opened here; a cross-branch return needs the manager's approval
        _fail("EXCHANGE_OTHER_BRANCH", f"{name} was sold in another branch: no exchange here (a return there, or a cross-branch return with approval)")
    return orig


def _store_card(customer, company):
    """The customer's store-credit card (one per customer, made on first use), locked. The customer row is locked first, so two exchanges of
    the same customer at the same moment use one card."""
    frappe.db.sql("select name from `tabCustomer` where name=%s for update", (customer,))
    rows = frappe.db.sql("select name from `tabPARIS Gift Card` where customer=%s and company=%s and name like %s and status='Active' "
                         "order by creation asc limit 1 for update", (customer, company, STORE_CREDIT_PREFIX + "%"))
    if rows:
        return rows[0][0]
    from paris_erp.gift_card import new_card_code

    code = STORE_CREDIT_PREFIX + new_card_code()[3:]
    card = frappe.get_doc({"doctype": CARD, "card_code": code, "company": company, "status": "Active", "balance": 0, "customer": customer,
                           "issued_on": today()})
    card.flags.ignore_permissions = True        # the card is written only here and by the gift card ledger; the cashier reads no card
    card.insert()
    return code


def _paid_by(orig):
    """(cash-only, open debt, points redeemed, gift card share) of the original sale."""
    pos = _pos()
    types = {p.mode_of_payment: frappe.get_cached_value("Mode of Payment", p.mode_of_payment, "type") for p in orig.payments}
    paid = [p for p in orig.payments if flt(p.amount) > TOL]
    cash_only = bool(paid) and all(types.get(p.mode_of_payment) == "Cash" for p in paid)
    unpaid = flt(orig.rounded_total or orig.grand_total) - (flt(orig.paid_amount) - flt(orig.change_amount))
    return cash_only, (unpaid > TOL and flt(orig.outstanding_amount) > TOL), bool(cint(orig.redeem_loyalty_points) and cint(orig.loyalty_points)), \
        sum(flt(p.amount) for p in paid if p.mode_of_payment == pos.GIFT_CARD_MODE)


def _offline_count(profile, shift):
    """Offline exchanges already posted in this shift (the shift row is locked by _open_shift, so two syncs count one after the other)."""
    return cint(frappe.db.sql("""select count(*) from `tabSales Invoice` where docstatus=1 and is_return=1 and pos_profile=%s
                                 and paris_client_uuid like %s and paris_offline_created_at is not null and creation >= %s""",
                              (profile.name, "%" + X.SUFFIX_RETURN, shift.period_start_date))[0][0])


def _approval(name, orig, branch, bound, cash_back):
    """D-131 cash back above the owner's limit: an Approved PARIS Return Approval of this sale for this branch, for exchange lines, covering
    the cash amount, decided by somebody else (four eyes). Locked; marked Used by the caller."""
    pos = _pos()
    a = pos._approval_row(name, lock=True) if name else None
    if not a:
        _fail("EXCHANGE_APPROVAL_REQUIRED", f"cash back of {cash_back:g} is above the limit: the branch manager approves it first")
    if a.original_invoice != orig.name or a.receiving_branch != branch:
        _fail("APPROVAL_INVALID", f"{a.name} is not an approval of {orig.name} for this branch")
    if a.status == "Used":
        _fail("APPROVAL_USED", f"{a.name} was already used for {a.return_invoice}")
    if a.status != "Approved":
        _fail("APPROVAL_REQUIRED", f"{a.name} is {a.status}, not approved")
    if a.decided_by == frappe.session.user:
        _fail("PERMISSION", f"{a.name} was approved by you: another user executes the exchange")
    try:
        lines = json.loads(a.lines or "[]")
    except ValueError:
        lines = []
    if not lines or not all(cint(x.get("exchange")) for x in lines):
        _fail("APPROVAL_INVALID", f"{a.name} is not an exchange approval")
    bad = L.approval_violation({x["row"]: flt(x["qty"]) for x in lines}, {b["row"]: b["qty"] for b in bound}, cash_back, flt(a.amount))
    if bad:
        _fail(*bad)
    return a


def _do(data, profile, offline):
    """The whole exchange in the caller's transaction (savepoint in sync). Returns the response dict."""
    pos = _pos()
    ex_id = cstr(data.get("client_uuid")).strip()
    ret_uuid, sale_uuid = _x(X.ids, ex_id)
    pos._check_invoice_type()
    branch = B.branch_of_profile(profile.name)
    _require("EXC-EXCHANGE", branch)
    payments = pos._rows(data.get("payments"), "payments")
    _x(X.no_cash_out, payments, bool(offline), data)
    when = None
    if offline:
        when = cstr(data.get("offline_created_at")).strip()
        shift = pos._open_shift(profile, required=False)
        problem = L.offline_time_problem(when, str(now_datetime())[:19], str(shift.period_start_date)[:19] if shift else None)
        if problem in ("missing", "future"):
            _fail("OFFLINE_TIME", f"offline_created_at {when!r} is {problem}")
        if not shift:
            _fail("NO_OPEN_SHIFT", f"no open shift on {profile.name} to post the offline exchange of {when}")
        if problem == "other_day":
            _fail("OTHER_DAY", f"exchanged offline on {when[:10]}, not in today's shift")
        if problem == "before_shift":
            _fail("BEFORE_SHIFT", f"exchanged offline at {when}, before shift {shift.name} opened")
    shift = pos._open_shift(profile)                 # the shift row locked until the end (closing and the offline count serialised)
    orig = _original(data.get("original_invoice"), profile, lock=True)
    done = frappe.db.sql("select name, pos_profile, docstatus from `tabSales Invoice` where paris_client_uuid=%s for update", (ret_uuid,), as_dict=True)
    if done:            # the same exchange again (a retried request, a batch synced twice): its invoices, nothing new
        if done[0].pos_profile != profile.name:
            _fail("BAD_PAYLOAD", "this client_uuid belongs to another POS Profile")
        return response(ex_id, "duplicate")
    s = settings()
    w = X.window_problem(orig.posting_date, (when or today())[:10], s["window_days"])
    if w:
        _fail("EXCHANGE_WINDOW", w)
    sold = _sold_lines(orig.name)
    back = pos._returned_qty([x["row"] for x in sold], lock=True)       # every posted return / exchange of these lines, any branch, locking read
    bound = _x(X.bind_lines, sold, back, data.get("return_lines"))
    value = X.returned_value(bound)
    if offline:
        prob = X.offline_limit_problem(_offline_count(profile, shift), s["offline_limit"])
        if prob:
            _fail("EXCHANGE_OFFLINE_LIMIT", prob)
    settle = cstr(data.get("settle")).strip() or None if not offline else None
    if settle and settle not in X.SETTLES:
        _fail("BAD_PAYLOAD", f"settle is {' or '.join(X.SETTLES)}")
    types = pos._mode_types(profile)
    if GIFT_CARD_MODE not in types:
        _fail("EXCHANGE_SETUP", f"POS Profile {profile.name} has no {GIFT_CARD_MODE} payment method (the exchange's store-credit card)")
    customer = orig.customer
    phone, cname = L.normalize_phone(data.get("customer_phone")), cstr(data.get("customer_name")).strip()
    if phone and not L.valid_phone(phone):
        _fail("BAD_PHONE", f"{data.get('customer_phone')!r} is not an Egyptian mobile number")
    if customer == profile.customer and phone:
        customer = pos._resolve_customer(profile, {}, phone, cname)
    card = _store_card(customer, profile.company)

    # 1. the return (draft): the old pieces come back into this branch at the price paid on the original line
    from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

    wanted = {b["row"]: b["qty"] for b in bound}
    by_row = {i.name: i for i in orig.items}
    ret = make_sales_return(orig.name)
    ret.items = [i for i in ret.items if i.sales_invoice_item in wanted]
    for i in ret.items:
        i.qty = -wanted[i.sales_invoice_item]
        i.warehouse = profile.warehouse
        i.paris_sales_person = by_row[i.sales_invoice_item].get("paris_sales_person")      # F5: deducted from the original line's salesperson
    ret.set_warehouse = profile.warehouse
    ret.pos_profile = profile.name
    ret.is_pos, ret.is_created_using_pos, ret.update_stock = 1, 1, 1
    ret.posting_date = today()
    ret.set(UUID_FIELD, ret_uuid)
    ret.paris_invoice_note = f"استبدال {ex_id}"[:140]
    ret.paris_offline_created_at = when if offline else None
    ret.payments = []
    ret.redeem_loyalty_points, ret.loyalty_points, ret.loyalty_amount = 0, 0, 0
    ret.write_off_amount = ret.base_write_off_amount = 0
    try:
        ret.insert()
    except frappe.UniqueValidationError:
        _fail("DUPLICATE_IN_PROGRESS", f"another request is saving exchange {ex_id}; retry to get its invoices")
    r_total = abs(flt(ret.rounded_total or ret.grand_total))       # what the drawer counts (ERPNext rounds a POS total to the pound)
    if abs(abs(flt(ret.grand_total)) - value) > 0.05:
        _fail("EXCHANGE_VALUE", f"the return is {abs(flt(ret.grand_total)):g}, the pieces were paid {value:g}")

    # 2. the sale of the new pieces, by the ordinary sale path (prices, discounts and their caps, the owner's floor, stock, salespeople)
    sale_data = {k: data[k] for k in SALE_KEYS if k in data}
    sale_data.update({"client_uuid": sale_uuid, "pos_profile": profile.name, "customer": customer, "offline": 1 if offline else 0,
                      "offline_created_at": when, "note": (cstr(data.get("note")).strip() + f" (استبدال {ex_id})").strip()[:140]})
    if cname:
        sale_data["customer_name"] = cname
    if phone:
        sale_data["customer_phone"] = phone
    sale_name = pos._build_and_submit(sale_data, profile, offline=bool(offline), exchange={"card": card, "cap": r_total})
    sale = frappe.get_doc(SI, sale_name)
    n_total = flt(sale.rounded_total or sale.grand_total)
    if flt(sale.outstanding_amount) > TOL:
        _fail("EXCHANGE_UNPAID", f"the difference {flt(sale.outstanding_amount):g} must be paid now (no credit on an exchange)")
    card_out = sum(flt(p.amount) for p in sale.payments if p.mode_of_payment == GIFT_CARD_MODE)
    plan = _x(X.plan, r_total, n_total, bool(offline), settle, s["cash_limit"])
    if abs(card_out - plan["card_out"]) > TOL:
        _fail("EXCHANGE_VALUE", f"the new sale took {card_out:g} of the exchange value, {plan['card_out']:g} expected")
    approval = None
    if plan["direction"] == "lower":
        cash_only, debt, points, _gift = _paid_by(orig)
        bad = X.lower_refusal(debt, points, cash_only, settle or X.SETTLE_CREDIT)
        if bad:
            _fail(*bad)
        if plan["credit"] > TOL and customer == profile.customer:
            _fail("STORE_CREDIT_PHONE_REQUIRED", "store credit is kept on the customer's mobile number: type the customer's mobile and name")
        if plan["cash_back"] > TOL:
            _require("EXC-CASH-BACK", branch)
            if plan["needs_approval"]:
                approval = _approval(data.get("approval"), orig, branch, bound, plan["cash_back"])

    # 3. the return's payments: the value onto the store-credit card (and the cash back of D-131), then posted
    ret.set("payments", [])
    ret.append("payments", {"mode_of_payment": GIFT_CARD_MODE, "amount": -plan["card_in"], "account": pos._payment_account(GIFT_CARD_MODE, profile.company)})
    if plan["cash_back"] > TOL:
        cash = pos._cash_mode(profile, types)
        ret.append("payments", {"mode_of_payment": cash, "amount": -plan["cash_back"], "account": pos._payment_account(cash, profile.company)})
    ret.paris_loyalty_refund_points = 0
    ret.flags.paris_gift_card_checked = True
    ret.save()
    ret.flags.paris_gift_card_checked = True
    ret.flags.paris_return = True                   # returns.before_submit / apply: PARIS adjusts the earned points of the original
    ret.submit()
    from paris_erp import returns

    prev = frappe.get_all(SI, filters={"return_against": orig.name, "docstatus": 1}, fields=["grand_total", "rounded_total", "paris_loyalty_refund_points"])
    returns.apply(orig, ret.name, sum(abs(flt(p.rounded_total or p.grand_total)) for p in prev), sum(cint(p.paris_loyalty_refund_points) for p in prev))
    # the card's ledger: first the value in, then what the new sale took (never below zero)
    add_entry(card, "Return", X.money(plan["card_in"]), sales_invoice=ret.name, pos_profile=profile.name, pos_opening_entry=shift.name,
              mode_of_payment=GIFT_CARD_MODE)
    if card_out > TOL:
        add_entry(card, "Redeem", -X.money(card_out), sales_invoice=sale.name, pos_profile=profile.name, pos_opening_entry=shift.name,
                  mode_of_payment=GIFT_CARD_MODE)
    if approval:
        doc = frappe.get_doc(APPROVAL, approval.name)
        doc.status, doc.return_invoice, doc.used_by, doc.used_on = "Used", ret.name, frappe.session.user, now_datetime()
        doc.return_qty, doc.return_amount = flt(sum(wanted.values()), 6), plan["cash_back"]
        doc.flags.ignore_permissions = True
        doc.save()
    details = {"exchange_id": ex_id, "original_invoice": orig.name, "return_invoice": ret.name, "sale_invoice": sale.name, "returned_value": r_total,
               "new_total": n_total, "direction": plan["direction"], "paid_in": plan["pay_in"], "store_credit": plan["credit"],
               "cash_back": plan["cash_back"], "store_credit_card": card if plan["credit"] > TOL else None, "offline": cint(offline),
               "offline_created_at": when, "lines": [{"row": b["row"], "item_code": b["item_code"], "qty": b["qty"], "piece": b["piece"]} for b in bound],
               "new_lines": [{"item_code": i.item_code, "qty": flt(i.qty), "rate": flt(i.rate)} for i in sale.items],
               "before": {"returned_value": r_total}, "after": {"new_total": n_total, "difference": X.money(n_total - r_total)}}
    # every row of the owner's exceptions report carries a reason and before / after (N03 / H02): an exchange without a note says what it was
    log("exchange", SI, sale.name, reason=X.log_reason(data.get("note"), ex_id, orig.name, plan["direction"]), pos_profile=profile.name, details=details)
    if plan["cash_back"] > TOL:
        log("exchange_cash_back", SI, ret.name, pos_profile=profile.name,
            reason=X.log_reason(data.get("note"), ex_id, orig.name, plan["direction"], plan["cash_back"], s["cash_limit"],
                                approval.reason if approval else None),
            details=dict(details, approval=approval.name if approval else None, approved_by=approval.decided_by if approval else None,
                         limit=s["cash_limit"]))
    return response(ex_id, "created")


def response(ex_id, status):
    """What the cashier sees: the two invoices, the values and the customer's store-credit balance; never stock or drawer figures."""
    ret_uuid, sale_uuid = X.ids(ex_id)
    # locking reads: a duplicate found under the lock was committed by another request after this one's snapshot (a plain read would miss it)
    r = frappe.db.sql("select name, grand_total, rounded_total, return_against from `tabSales Invoice` where paris_client_uuid=%s for update",
                      (ret_uuid,), as_dict=True)
    s = frappe.db.sql("select name, grand_total, rounded_total, change_amount from `tabSales Invoice` where paris_client_uuid=%s for update",
                      (sale_uuid,), as_dict=True)
    if not r or not s:
        return {"status": "retry", "exchange_id": ex_id}
    r, s = r[0], s[0]
    pay = frappe.db.sql("select parent, mode_of_payment, amount from `tabSales Invoice Payment` where parent in %s and parenttype=%s for update",
                        ((r.name, s.name), SI), as_dict=True)
    cash_back = -sum(flt(p.amount) for p in pay if p.parent == r.name and p.mode_of_payment != GIFT_CARD_MODE)
    paid_in = sum(flt(p.amount) for p in pay if p.parent == s.name and p.mode_of_payment != GIFT_CARD_MODE)
    change = flt(s.change_amount)
    rv, nv = abs(flt(r.rounded_total or r.grand_total)), flt(s.rounded_total or s.grand_total)
    card = frappe.db.sql("select gift_card from `tabPARIS Gift Card Entry` where sales_invoice=%s and entry_type='Return' for update", (r.name,))
    card = card[0][0] if card else None
    balance = flt(frappe.db.sql("select balance from `tabPARIS Gift Card` where name=%s for update", (card,))[0][0]) if card else 0.0
    credit = X.money(max(0.0, rv - nv - cash_back))
    return {"status": status, "exchange_id": ex_id, "original_invoice": r.return_against, "return_invoice": r.name, "sale_invoice": s.name,
            "returned_value": rv, "new_total": nv, "paid_in": X.money(paid_in - change), "change_amount": change, "cash_back": X.money(cash_back),
            "store_credit": credit, "store_credit_card": card if (credit > TOL or balance > TOL) else None,
            "store_credit_balance": X.money(balance) if (credit > TOL or balance > TOL) else 0.0}


# ---------------------------------------------------------------- the cashier API
@frappe.whitelist(methods=["POST"])
def submit_exchange(payload: str):
    """An exchange made ONLINE (an "offline" key in the payload is ignored here: offline exchanges are posted only by sync_offline)."""
    pos = _pos()
    data = pos._json(payload, kind=dict)
    profile = pos._profile(data.get("pos_profile"))
    data = dict(data)
    data.pop("offline", None)
    with cashier_api():        # D-025 #1: the only code path allowed to write the two POS invoices
        return _do(data, profile, offline=False)


@frappe.whitelist(methods=["POST", "GET"])
def exchange_lookup(pos_profile: str, invoice: str):
    """The lines of one sale of this branch that can still be exchanged, each at the price paid per piece (no customer data, no stock)."""
    pos = _pos()
    profile = pos._profile(pos_profile)
    orig = _original(invoice, profile, lock=False)
    s = settings()
    sold = _sold_lines(orig.name)
    back = pos._returned_qty([x["row"] for x in sold])
    return {"invoice": orig.name, "posting_date": str(orig.posting_date), "window_days": s["window_days"],
            "within_window": X.window_problem(orig.posting_date, today(), s["window_days"]) is None,
            "lines": [{"row": x["row"], "item_code": x["item_code"], "item_name": x["item_name"], "qty": x["qty"],
                       "returnable_qty": L.returnable_qty(x["qty"], back.get(x["row"], 0.0)), "piece": X.money(X.piece_paid(x))} for x in sold]}


MAX_BASIS_LINES = 20000


@frappe.whitelist(methods=["GET"])
def exchange_basis(pos_profile: str):
    """PILOT-GATE (D-134 (1)): the paid price per piece of every returnable line of this branch's cashier sales of the return window, for the
    till's offline exchanges (offline the paid price is otherwise unknown; the cached list price is not the price paid). Only the caller's own
    branch (D-025 #2). Today's sales are left out: their total is the open shift's (D-035 blind count), so they are exchanged online only.
    No customer data, no payments, no stock."""
    pos = _pos()
    profile = pos._profile(pos_profile)
    branch = B.branch_of_profile(profile.name)
    profiles = tuple(p for p in frappe.get_all("POS Profile", filters={"company": profile.company}, pluck="name")
                     if B.branch_of_profile(p) == branch) or (profile.name,)
    s = settings()
    rows = frappe.db.sql(
        """select si.name as invoice, si.posting_date, sii.name as `row`, sii.item_code, sii.qty, sii.rate, sii.net_rate, sii.amount, sii.net_amount
           from `tabSales Invoice` si join `tabSales Invoice Item` sii on sii.parent = si.name and sii.parenttype = 'Sales Invoice'
           where si.docstatus = 1 and si.is_return = 0 and si.is_pos = 1 and si.company = %(company)s and si.pos_profile in %(profiles)s
             and si.posting_date >= %(since)s and si.posting_date < %(today)s
           order by si.posting_date desc, si.name asc, sii.idx asc limit %(limit)s""",
        {"company": profile.company, "profiles": profiles, "since": add_days(today(), -int(s["window_days"])), "today": today(),
         "limit": MAX_BASIS_LINES}, as_dict=True)
    by_inv = {}
    for r in rows:
        by_inv.setdefault(r.invoice, {"invoice": r.invoice, "posting_date": r.posting_date, "lines": []})["lines"].append(
            {"row": r.row, "item_code": r.item_code, "qty": flt(r.qty), "rate": flt(r.rate), "net_rate": flt(r.net_rate), "amount": flt(r.amount),
             "net_amount": flt(r.net_amount)})
    back = pos._returned_qty([r.row for r in rows]) if rows else {}
    return {"pos_profile": profile.name, "as_of": str(today()), "window_days": s["window_days"], "today_excluded": 1,
            "truncated": int(len(rows) >= MAX_BASIS_LINES), "invoices": X.offline_basis(list(by_inv.values()), back)}


@frappe.whitelist(methods=["POST", "GET"])
def store_credit_balance(pos_profile: str, phone: str):
    """The store-credit balance of the customer with this exact mobile number (D-131: shown at the till and on the receipt)."""
    pos = _pos()
    profile = pos._profile(pos_profile)
    p = L.normalize_phone(phone)
    if not L.valid_phone(p):
        _fail("BAD_PHONE", f"{phone!r} is not an Egyptian mobile number")
    customer = frappe.db.get_value("Customer", {"paris_mobile": p}, "name")
    rows = frappe.db.sql("select name, balance from `tabPARIS Gift Card` where customer=%s and company=%s and name like %s and status='Active' "
                         "order by creation asc limit 1", (customer, profile.company, STORE_CREDIT_PREFIX + "%"), as_dict=True) if customer else []
    if not rows:
        return {"card_code": None, "balance": 0.0}
    return {"card_code": rows[0].name, "balance": X.money(rows[0].balance)}


@frappe.whitelist(methods=["POST"])
def request_exchange_cash_approval(pos_profile: str, original_invoice: str, lines: str, cash_amount: str | float, reason: str):
    """D-131: cash back above the owner's limit waits for the branch manager of this branch (or the owner): a PARIS Return Approval for these
    exchange lines and this cash amount, decided with the cashier API's decide_return_approval (never by the cashier who asked)."""
    from paris_erp import reason as RQ

    pos = _pos()
    profile = pos._profile(pos_profile)
    branch = B.branch_of_profile(profile.name)
    _require("EXC-CASH-BACK", branch)
    reason = cstr(reason).strip()
    bad = RQ.problem(reason, 5) if len(reason) >= 5 else ("REASON_REQUIRED", "write the reason (at least 5 characters)")
    if bad:
        _fail(bad[0], f"exchange cash approval: {bad[1]}")
    orig = _original(original_invoice, profile, lock=False)
    amount = pos._num(cash_amount, "cash amount")
    if amount <= 0:
        _fail("BAD_PAYLOAD", "the cash amount must be more than 0")
    sold = _sold_lines(orig.name)
    bound = _x(X.bind_lines, sold, pos._returned_qty([x["row"] for x in sold]), pos._json(lines, "lines", kind=list))
    if amount > X.returned_value(bound) + TOL:
        _fail("BAD_PAYLOAD", "the cash back cannot be more than the returned pieces are worth")
    cash = pos._cash_mode(profile, pos._mode_types(profile))
    with cashier_api():
        doc = frappe.get_doc({"doctype": APPROVAL, "status": "Pending", "company": profile.company, "original_invoice": orig.name,
                              "original_pos_profile": orig.pos_profile, "original_branch": branch, "receiving_pos_profile": profile.name,
                              "receiving_branch": branch, "cross_branch": 0, "refund_mode": cash, "reason": f"استبدال: {reason}"[:1000],
                              "lines": json.dumps([{"row": b["row"], "item_code": b["item_code"], "qty": b["qty"], "rate": b["piece"], "exchange": 1} for b in bound]),
                              "qty": flt(sum(b["qty"] for b in bound), 6), "amount": X.money(amount),
                              "requested_by": frappe.session.user, "requested_on": now_datetime()})
        doc.flags.ignore_permissions = True
        doc.insert()
    return {"status": "pending_approval", "approval": doc.name, "amount": X.money(amount)}


# ---------------------------------------------------------------- offline sync (called by api.pos._sync_one for kind == "exchange")
def sync_one(entry):
    pos = _pos()
    ex_id = cstr(entry.get("client_uuid")).strip()
    if not ex_id:
        return {"client_uuid": None, "status": "refused", "code": "BAD_PAYLOAD", "invoice": None, "issue": None}
    try:
        profile = pos._profile(entry.get("pos_profile"))
    except pos.PARISPOSError as e:
        frappe.local.message_log = []
        return {"client_uuid": ex_id, "status": "refused", "code": pos._code_of(e), "invoice": None, "issue": None}
    if not cint(entry.get("offline")):
        return {"client_uuid": ex_id, "status": "refused", "code": "NOT_OFFLINE", "invoice": None, "issue": None,
                "message": "sync_offline takes only exchanges made offline; send online exchanges to submit_exchange"}
    sp = "paris_exch_" + frappe.generate_hash(length=8)
    frappe.db.savepoint(sp)
    try:
        out = _do(entry, profile, offline=True)
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback(save_point=sp)
        frappe.local.message_log = []
        code = pos._code_of(e)
        if code == "DUPLICATE_IN_PROGRESS":
            return {"client_uuid": ex_id, "status": "retry", "invoice": None, "code": code, "issue": None}
        return _flag(entry, profile, ex_id, code, str(e))
    if out["status"] not in ("created", "duplicate"):
        return {"client_uuid": ex_id, "status": "retry", "invoice": None, "code": "DUPLICATE_IN_PROGRESS", "issue": None}
    return {"client_uuid": ex_id, "status": out["status"], "invoice": out.get("sale_invoice"),
            "return_invoice": out.get("return_invoice"), "code": None, "issue": None, "exchange": out}


def _flag(entry, profile, ex_id, code, message):
    """A failing offline exchange is never dropped (D-130): a review draft of the new sale (not posted), a PARIS Sync Issue "Exchange" with the
    whole payload (the branch manager's review list) and an audit row exchange_sync_flagged (his daily report and the owner's exceptions).
    A retried batch finds the same issue and adds nothing."""
    pos = _pos()
    existing = frappe.db.get_value("PARIS Sync Issue", {"client_uuid": ex_id, "issue_type": "Exchange"}, ["name", "sales_invoice"], as_dict=True)
    if existing:
        return {"client_uuid": ex_id, "status": "review", "invoice": existing.sales_invoice, "code": code, "issue": existing.name}
    try:
        sale_uuid = X.ids(ex_id)[1]
    except X.ExchangeError:
        sale_uuid = None
    draft = None
    if sale_uuid:
        draft = pos._review_draft(dict({k: entry[k] for k in SALE_KEYS + ("offline_created_at", "customer_phone", "customer_name") if k in entry},
                                       client_uuid=sale_uuid), profile)
    issue = pos._issue(ex_id, "Exchange", f"offline exchange not posted: {message}"[:1000], entry, invoice=draft,
                       details={"code": code, "original_invoice": cstr(entry.get("original_invoice"))[:140], "kind": "exchange"})
    before, after, reason = X.flag_states(code, message, draft)
    log("exchange_sync_flagged", "PARIS Sync Issue", issue, reason=reason, pos_profile=profile.name,
        details={"before": before, "after": after, "exchange_id": ex_id, "code": code, "original_invoice": cstr(entry.get("original_invoice"))[:140],
                 "review_draft": draft,
                 "offline_created_at": cstr(entry.get("offline_created_at"))[:19], "return_lines": entry.get("return_lines"),
                 "new_lines": entry.get("items"), "payments": entry.get("payments")})
    return {"client_uuid": ex_id, "status": "review", "invoice": draft, "code": code, "issue": issue}
