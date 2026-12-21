"""Money that enters or leaves a POS drawer outside the sales invoices of the shift (docs/PARIS_POS_API.md, V9):
approved PARIS Cash Moves and gift cards sold, topped up or cancelled during the shift. ERPNext's closing only knows
the invoices, so:
- cash_difference._server_numbers adds drawer_extras() to the expected amount of each mode;
- closing_before_submit (runs first) brings the closing in line with that figure:
  * the native desk closing screen sends expected = opening + invoice payments (it does not know the extras): the
    server overwrites it with its own figure instead of refusing (review finding 3);
  * any other gap is left as sent, so the PARIS check still refuses a tampered expected amount;
  * a shift with a cash move still waiting for approval cannot be closed;
  * every cash move and gift-card sale of the shift is written onto the closing (paris_cash_moves)."""
import frappe
from frappe import _
from frappe.utils import flt

TOL = 0.01
DEFAULT_SHIFT_CASH_OUT_LIMIT = 1500.0     # owner decision D-025 #5; a PROPOSED default (PARIS Settings, System Manager)


def trusted_payments(invoices):
    """Review 8 R8-1: ERPNext's get_payments (the shift's payments by mode, change given back netted out) reads EVERY
    Sales Invoice Payment row whose parent is in the list, whatever the row's own history. A row POSTed on its own into a
    submitted sale (review 8 X01) moved the expected drawer amount. Here only rows that were saved WITH their parent
    count: the parent is submitted and the row carries the parent's own creation stamp (Frappe gives every child the
    parent's creation when the parent saves it; a row inserted on its own gets the time of that insert). Same result as
    get_payments for every legitimate row. Returns [{mode_of_payment, amount}]."""
    from erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry import get_change_payment_row
    from frappe.query_builder import DocType

    rows_by_invoice = {}
    pay = DocType("Sales Invoice Payment")
    for doctype in ("Sales Invoice", "POS Invoice"):
        names = [i.name for i in invoices if i.doctype == doctype]
        if not names:
            continue
        parent = DocType(doctype)
        rows = (frappe.qb.from_(pay).join(parent).on(parent.name == pay.parent)
                .select(pay.parenttype, pay.parent, pay.mode_of_payment, pay.account, pay.type, pay.amount)
                .where((pay.parenttype == doctype) & pay.parent.isin(names) & (parent.docstatus == 1) & (pay.creation == parent.creation))
                .orderby(pay.idx).run(as_dict=True))
        for row in rows:
            rows_by_invoice.setdefault((row.parenttype, row.parent), []).append(row)
    for invoice in invoices:
        if not flt(invoice.change_amount):
            continue
        rows = rows_by_invoice.get((invoice.doctype, invoice.name), [])
        row = get_change_payment_row(rows, invoice.account_for_change_amount)
        if row:
            row.amount = flt(row.amount) - flt(invoice.change_amount)
    amount_by_mode = {}
    for rows in rows_by_invoice.values():
        for row in rows:
            amount_by_mode[row.mode_of_payment] = amount_by_mode.get(row.mode_of_payment, 0) + flt(row.amount)
    return [frappe._dict(mode_of_payment=mode, amount=amount) for mode, amount in amount_by_mode.items()]


def trusted_opening(opening_name):
    """Review 8 R8-1: {mode_of_payment: opening amount} of a SUBMITTED POS Opening Entry, from the detail rows saved with it
    (the row carries the opening's own creation stamp; see trusted_payments). A POS Opening Entry Detail row inserted on
    its own into a submitted opening (review 8 X01) is not counted."""
    from frappe.query_builder import DocType

    det, parent = DocType("POS Opening Entry Detail"), DocType("POS Opening Entry")
    rows = (frappe.qb.from_(det).join(parent).on(parent.name == det.parent)
            .select(det.mode_of_payment, det.opening_amount)
            .where((det.parent == opening_name) & (det.parenttype == "POS Opening Entry") & (parent.docstatus == 1) & (det.creation == parent.creation))
            .orderby(det.idx).run(as_dict=True))
    out = {}
    for r in rows:
        out[r.mode_of_payment] = flt(out.get(r.mode_of_payment)) + flt(r.opening_amount)
    return out


def shift_cash_out_limit(pos_profile):
    """Total cash out of one shift without a manager's approval: POS Profile.paris_cash_out_shift_cap, else PARIS
    Settings.cash_out_shift_limit, else 1,500 (0 or empty means "not set")."""
    own = flt(frappe.db.get_value("POS Profile", pos_profile, "paris_cash_out_shift_cap")) if pos_profile else 0.0
    if own > 0:
        return own
    s = flt(frappe.db.get_single_value("PARIS Settings", "cash_out_shift_limit"))
    return s if s > 0 else DEFAULT_SHIFT_CASH_OUT_LIMIT


def shift_cash_out(pos_opening_entry, exclude=None):
    """Cash already taken out of the shift's drawer by posted cash moves. A locking read (FOR UPDATE on the indexed
    pos_opening_entry rows): it sees what another request committed while this one waited for the shift lock, so two
    moves at the same time cannot both stay under the limit (D-025 #5)."""
    moves = flt(frappe.db.sql("""select coalesce(sum(amount), 0) from `tabPARIS Cash Move`
                                 where pos_opening_entry=%s and direction='Out' and docstatus=1 and name!=%s for update""",
                              (pos_opening_entry, exclude or ""))[0][0], 2)
    # PILOT-GATE (D-134 (2), D-026 #1): a cancelled deposit's refund paid from this drawer is cash out of the shift too (locking read as above)
    refunds = flt(frappe.db.sql("""select coalesce(sum(refund_amount), 0) from `tabPARIS Deposit`
                                   where refund_opening_entry=%s and ifnull(refund_entry, '') != '' and name!=%s for update""",
                                (pos_opening_entry, exclude or ""))[0][0], 2) if frappe.db.table_exists("PARIS Deposit") else 0.0
    return flt(moves + refunds, 2)


def lock_open_shift(pos_opening_entry):
    """Lock the opening row (the same row PR #1's _lock_session locks at closing), so a cash move or gift-card sale and
    a closing of the same shift are serialised: either the move is committed before the closing reads the extras, or
    it sees the shift closed. Returns the state after the lock: "Open" while the shift has no submitted closing (review 9 R9-1: the status
    field alone is not trusted)."""
    from paris_erp import shift_guard

    row = frappe.db.get_value("POS Opening Entry", pos_opening_entry, ["status", "docstatus"], as_dict=True, for_update=True)
    if not row or row.docstatus != 1:
        return row.status if row else None
    return shift_guard.derived_state(pos_opening_entry)[0]


def drawer_extras(pos_opening_entry):
    """{mode_of_payment: amount} for the shift: approved cash moves (In +, Out -) and gift card issues / top-ups /
    issue cancellations paid in that mode."""
    out = {}
    if not pos_opening_entry:
        return out
    if frappe.db.table_exists("PARIS Cash Move"):
        for m in frappe.get_all("PARIS Cash Move", filters={"pos_opening_entry": pos_opening_entry, "docstatus": 1},
                                fields=["mode_of_payment", "direction", "amount"]):
            out[m.mode_of_payment] = flt(out.get(m.mode_of_payment)) + (flt(m.amount) if m.direction == "In" else -flt(m.amount))
    if frappe.db.table_exists("PARIS Gift Card Entry"):
        for e in frappe.get_all("PARIS Gift Card Entry", filters={"pos_opening_entry": pos_opening_entry,
                                                                  "entry_type": ["in", ["Issue", "Top Up", "Issue Cancelled"]]},
                                fields=["mode_of_payment", "amount"]):
            if e.mode_of_payment:
                out[e.mode_of_payment] = flt(out.get(e.mode_of_payment)) + flt(e.amount)
    for d in deposit_moves(pos_opening_entry):
        out[d["mode_of_payment"]] = flt(out.get(d["mode_of_payment"])) + d["signed"]
    return out


# F21 (D-084): a customer deposit taken, the rest paid at pickup and a refund on cancel move the drawer of the shift they were made in
# (the deposit's three (shift, mode, amount) triples; the entries behind them are never cancelled on their own: deposits.guard_ledger).
DEPOSIT_MOVES = (("deposit", "pos_opening_entry", "mode_of_payment", "deposit_amount", "payment_entry", 1),
                 ("pickup", "pickup_opening_entry", "pickup_mode", "pickup_amount", "pickup_payment_entry", 1),
                 ("refund", "refund_opening_entry", "refund_mode", "refund_amount", "refund_entry", -1))


def deposit_moves(pos_opening_entry):
    out = []
    if not pos_opening_entry or not frappe.db.table_exists("PARIS Deposit"):
        return out
    for kind, shift_f, mode_f, amount_f, entry_f, sign in DEPOSIT_MOVES:
        for d in frappe.get_all("PARIS Deposit", filters={shift_f: pos_opening_entry, entry_f: ["is", "set"]},
                                fields=["name", mode_f, amount_f, entry_f], order_by="creation asc"):
            if d.get(mode_f) and flt(d.get(amount_f)):
                out.append({"kind": "deposit", "name": d.name, "entry_type": kind, "mode_of_payment": d.get(mode_f), "amount": flt(d.get(amount_f)),
                            "signed": sign * flt(d.get(amount_f)), "payment_entry": d.get(entry_f), "posted": True})
    return out


def shift_moves(pos_opening_entry):
    """Every cash move (any status) and gift-card cash entry of the shift, for the closing and the close_shift preview."""
    moves = []
    if frappe.db.table_exists("PARIS Cash Move"):
        for m in frappe.get_all("PARIS Cash Move", filters={"pos_opening_entry": pos_opening_entry, "docstatus": ["<", 2]},
                                fields=["name", "direction", "amount", "reason", "note", "approval_status", "approved_by", "docstatus",
                                        "owner", "journal_entry"], order_by="creation asc"):
            moves.append({"kind": "cash_move", "name": m.name, "direction": m.direction, "amount": flt(m.amount), "reason": m.reason,
                          "note": m.note, "approval_status": m.approval_status, "approved_by": m.approved_by, "posted": m.docstatus == 1,
                          "cashier": m.owner, "journal_entry": m.journal_entry})
    if frappe.db.table_exists("PARIS Gift Card Entry"):
        for e in frappe.get_all("PARIS Gift Card Entry", filters={"pos_opening_entry": pos_opening_entry,
                                                                  "entry_type": ["in", ["Issue", "Top Up", "Issue Cancelled"]]},
                                fields=["name", "gift_card", "entry_type", "amount", "mode_of_payment", "journal_entry"], order_by="creation asc"):
            moves.append({"kind": "gift_card", "name": e.name, "card": e.gift_card, "entry_type": e.entry_type, "amount": flt(e.amount),
                          "mode_of_payment": e.mode_of_payment, "journal_entry": e.journal_entry, "posted": True})
    moves.extend(deposit_moves(pos_opening_entry))
    # PILOT-GATE (review finding F21): every pickup handed over in this shift is listed, also when nothing was left to pay (no cash moved);
    # its sale is a desk invoice (the deposit's advances), so the shift's POS invoice list alone does not show it
    if frappe.db.table_exists("PARIS Deposit"):
        for d in frappe.get_all("PARIS Deposit", filters={"pickup_opening_entry": pos_opening_entry, "sales_invoice": ["is", "set"]},
                                fields=["name", "sales_invoice", "total_amount", "pickup_amount"], order_by="creation asc"):
            moves.append({"kind": "deposit", "name": d.name, "entry_type": "pickup_sale", "sales_invoice": d.sales_invoice,
                          "amount": flt(d.total_amount), "signed": 0.0, "mode_of_payment": None, "payment_entry": None, "posted": True,
                          "rest_paid_now": flt(d.pickup_amount)})
    return moves


def pending_moves(pos_opening_entry):
    if not frappe.db.table_exists("PARIS Cash Move"):
        return []
    return frappe.get_all("PARIS Cash Move", filters={"pos_opening_entry": pos_opening_entry, "docstatus": 0,
                                                      "approval_status": "Pending"}, pluck="name")


def _summary(moves):
    lines = []
    for m in moves:
        if m["kind"] == "cash_move":
            lines.append(f"{m['name']} cash {m['direction'].lower()} {m['amount']:g} - {m['reason']}"
                         + (f" ({m['note']})" if m.get("note") else "")
                         + f" - {m['approval_status']}" + ("" if m["posted"] else " (not posted)"))
        elif m["kind"] == "deposit" and m["entry_type"] == "pickup_sale":
            lines.append(f"{m['name']} deposit pickup sale {m['sales_invoice']} {m['amount']:g} (paid now {m['rest_paid_now']:g})")
        elif m["kind"] == "deposit":
            lines.append(f"{m['name']} deposit {m['entry_type']} {m['signed']:g} {m['mode_of_payment']} ({m['payment_entry']})")
        else:
            lines.append(f"{m['name']} gift card {m['entry_type'].lower()} {m['card']} {m['amount']:g} {m['mode_of_payment']}")
    return "\n".join(lines) or _("No cash moves, gift card sales or deposits in this shift.")


def closing_before_submit(doc, method=None):
    from paris_erp import cash_difference as cd

    lock_open_shift(doc.pos_opening_entry)
    pending = pending_moves(doc.pos_opening_entry)
    if pending:
        frappe.throw(_("PARIS ERP: approve or reject the cash moves waiting for a manager before closing: {0}").format(", ".join(pending)),
                     title=_("Cash moves waiting for approval"))
    moves = shift_moves(doc.pos_opening_entry)
    doc.paris_cash_moves = _summary(moves)
    extras = drawer_extras(doc.pos_opening_entry)
    if not any(abs(flt(v)) > TOL for v in extras.values()):
        return
    precision = cd._precision(doc.company)
    _opening, expected = cd._server_numbers(doc, precision)       # includes the extras
    for row in doc.payment_reconciliation:
        m = row.mode_of_payment
        server = flt(expected.get(m))
        desk = flt(server - flt(extras.get(m)), precision)        # what the native closing screen computes
        if abs(flt(row.expected_amount) - desk) <= TOL and abs(flt(extras.get(m))) > TOL:
            row.expected_amount = server
            row.difference = flt(flt(row.closing_amount) - server, precision)
        elif not cd.feature_enabled() and abs(flt(row.expected_amount) - server) > TOL:
            # Feature off: cash_difference does not check the closing at all; keep ERPNext's behaviour but with the
            # server's expected amount, so the extras do not show as a false shortage or excess.
            row.expected_amount = server
            row.difference = flt(flt(row.closing_amount) - server, precision)
