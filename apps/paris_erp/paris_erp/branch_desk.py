"""D-145 item 2 (owner, 26 Dec 2026): ONE BRANCH-MANAGER SCREEN, desk page /desk/paris-branch-desk («شغل الفرع»).

overview() gathers what waits for the branch manager in HIS branches (a PARIS Branch Manager listed on a POS Profile of the branch,
branch.manages_branch), and every branch for the owner:
  - returns waiting for approval (PARIS Return Approval, Pending, received in his branch);
  - cash moves waiting for approval (PARIS Cash Move, draft, Pending, of a POS Profile of his branch);
  - stocktakes counting or submitted (the stocktake's own scoped list, stocktake.list_stocktakes, called as him);
  - transfers sent to his branch whose receipt is not confirmed (Stock Entry, Material Transfer, submitted, receipt not Received).
It only reads: every action on the page is the document's own whitelisted method with its own rules (pos.decide_return_approval,
pos.approve_cash_move, stock_transfer.confirm_receipt, the stocktake's page). No cost or valuation figure is read. A cashier, a stock user
or anyone who is not a branch manager is refused (NOT_A_MANAGER)."""
import frappe
from frappe import _
from frappe.utils import cstr, flt

from paris_erp import branch as B

LIMIT = 100
OPEN_STOCKTAKES = ("Counting", "Recount", "Submitted")


def _scope(user):
    """None = every branch (the owner); else the branches he manages."""
    from paris_erp.owner import is_owner

    if is_owner(user):
        return None
    if B.MANAGER_ROLE not in frappe.get_roles(user):
        frappe.throw(_("[NOT_A_MANAGER] The branch manager's screen is for a branch manager."), frappe.PermissionError, title=_("PARIS"))
    return sorted(b for b in B.user_branches(user) if B.manages_branch(b, user))


def _in(values):
    return ["in", list(values) or ["-"]]


@frappe.whitelist(methods=["GET"])
def overview():
    user = frappe.session.user
    br = _scope(user)
    where_branch = (lambda f: {f: _in(br)}) if br is not None else (lambda f: {})
    returns = frappe.get_all("PARIS Return Approval", filters={"status": "Pending", **where_branch("receiving_branch")},
                             fields=["name", "original_invoice", "receiving_branch", "cross_branch", "qty", "amount", "reason", "requested_by", "requested_on"],
                             order_by="requested_on asc", limit_page_length=LIMIT)
    profiles = B.profiles_of_branches(br) if br is not None else frappe.get_all("POS Profile", pluck="name")
    moves = frappe.get_all("PARIS Cash Move", filters={"docstatus": 0, "approval_status": "Pending", "pos_profile": _in(profiles)},
                           fields=["name", "direction", "amount", "reason", "note", "pos_profile", "posting_date", "user", "owner"],
                           order_by="creation asc", limit_page_length=LIMIT)
    for m in moves:
        m["branch"] = B.branch_of_profile(m.pos_profile)
        m["mine"] = int(m.owner == user)          # his own request: the document refuses his approval; the page says so
        m.pop("owner", None)
    try:
        from paris_erp import stocktake

        st = []
        for status in OPEN_STOCKTAKES:          # one call per open status: the newest-100 list alone could hide an older open stocktake
            st += [s for s in (stocktake.list_stocktakes(status=status) or {}).get("stocktakes", []) if s.get("status") == status]
    except frappe.PermissionError:
        frappe.local.message_log = []
        st = []
    cond, args = "", {}
    if br is not None:
        cond = "and d.t_warehouse in %(br)s"
        args["br"] = tuple(br or ["-"])
    rows = frappe.db.sql(f"""select se.name, se.posting_date, se.paris_receipt_status as receipt_status,
                                    min(d.s_warehouse) as from_branch, min(d.t_warehouse) as to_branch, count(*) as line_count, sum(d.qty) as qty
                             from `tabStock Entry` se join `tabStock Entry Detail` d on d.parent = se.name and d.parenttype = 'Stock Entry'
                             where se.docstatus = 1 and se.purpose = 'Material Transfer'
                               and se.paris_receipt_status = 'Pending' {cond}
                             group by se.name, se.posting_date, se.paris_receipt_status order by se.posting_date asc limit {LIMIT}""", args, as_dict=True)
    transfers = [{"name": r.name, "posting_date": cstr(r.posting_date), "from_branch": r.from_branch, "to_branch": r.to_branch, "lines": r.line_count,
                  "qty": flt(r.qty)} for r in rows]
    return {"branches": br, "returns": returns, "cash_moves": moves, "stocktakes": st, "transfers": transfers}
