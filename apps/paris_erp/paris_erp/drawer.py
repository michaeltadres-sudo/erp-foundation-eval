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
    return flt(frappe.db.sql("""select coalesce(sum(amount), 0) from `tabPARIS Cash Move`
                                where pos_opening_entry=%s and direction='Out' and docstatus=1 and name!=%s for update""",
                             (pos_opening_entry, exclude or ""))[0][0], 2)


def lock_open_shift(pos_opening_entry):
    """Lock the opening row (the same row PR #1's _lock_session locks at closing), so a cash move or gift-card sale and
    a closing of the same shift are serialised: either the move is committed before the closing reads the extras, or
    it sees the shift closed. Returns the status after the lock."""
    return frappe.db.get_value("POS Opening Entry", pos_opening_entry, "status", for_update=True)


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
        else:
            lines.append(f"{m['name']} gift card {m['entry_type'].lower()} {m['card']} {m['amount']:g} {m['mode_of_payment']}")
    return "\n".join(lines) or _("No cash moves or gift card sales in this shift.")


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
