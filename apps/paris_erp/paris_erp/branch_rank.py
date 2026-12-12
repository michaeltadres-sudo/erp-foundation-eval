"""F33 MONTHLY BRANCH RANKING / ترتيب الفروع الشهري (owner decision D-086). The rules are in branch_rank_logic.py; this is the Frappe side.

- get_ranking (read only): per branch, for a month (default: the last full month; the current month counts to today against the same days):
  net sales and growth against last month and the same month last year, gross margin (FIFO cost from the stock ledger, as F24), average ticket
  and pieces per invoice, returns %, stocktake differences (F4, PARIS Stocktake, when present), cash differences (POS closings of the base, plus
  F25 PARIS Cash Handover differences when present), expenses % of sales (F12, PARIS Branch Expense, when present), dead stock (F19, today's
  list, when present), staff attendance (F32, when present); a ranking with each figure's points and a short Arabic summary of what improved
  or worsened against the month before. A source whose feature is not on the site is None (never 0) with the note <SOURCE>_NOT_AVAILABLE.
  Nothing here writes a document, a price or a stock movement.
- scheduled_monthly: the 1st of each month 08:00, the owner gets one desk alert and one WhatsApp message queued Pending (never sent here),
  once per month; both carry no figure and no branch (the queue table is readable by other roles, D-036).

Who (D-097, permission_rules; the owner always sees everything):
  RANK-VIEW-ALL  every branch's card and the whole ranking      default: nobody (owner only); Grant / Ask / Block per person
  RANK-VIEW-OWN  a branch-scoped person's own branch card        default: PARIS Branch Manager, per branch; Grant / Ask / Block per person
  MARGIN-VIEW    the margin and every cost-based figure          default: nobody (owner only); the same action as F24
Fixed (never configurable): a branch-scoped person (a branch manager, anybody on a POS Profile, any user without a chain-wide role) sees only
his own branches' cards and positions, never another branch's name or figure, the chain summary, the score or the per-figure points, whatever
his rules (branch isolation); a PARIS cashier without the manager role, Guest and (before D-036) Administrator see nothing; once an owner is
designated Administrator and a non-owner System Manager who is no accountant are refused with [COMPANY_FIGURES] (D-036), even with a Grant;
purchase cost and margin are never shown to branch staff (RA-15 / D-095 (2) / D-099; the per-manager opening of D-095 (2) is not built: see
docs/features/F33.md) nor to a person who reads no purchase cost (cost_guard.sees_cost), even with MARGIN-VIEW. A refusal carries no figure."""
import datetime as dt

import frappe
from frappe import _
from frappe.utils import cstr, flt, getdate, nowdate

from paris_erp import branch as B
from paris_erp import branch_rank_logic as L
from paris_erp import permission_rules as PR

ALL_ACTION = "RANK-VIEW-ALL"
OWN_ACTION = "RANK-VIEW-OWN"
COST_ACTION = "MARGIN-VIEW"            # F24's action: one per-person switch for margin across features
ACTIONS = {ALL_ACTION: (), OWN_ACTION: (B.MANAGER_ROLE,), COST_ACTION: ()}
CASHIER_ROLE = "PARIS Cashier"
MONTHLY_EVENT = "branch_rank_monthly"


def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(is_owner(user))


def _today():
    return getdate(nowdate())


# ---------------------------------------------------------------- who
def _fixed_out(user):
    from paris_erp import blind

    if not user or user == "Guest":
        return "NOT_ALLOWED"
    if blind.owner_only_figures(user):
        return "COMPANY_FIGURES"
    if user == "Administrator":
        return "NOT_ALLOWED"
    roles = set(frappe.get_roles(user))
    if CASHIER_ROLE in roles and B.MANAGER_ROLE not in roles:
        return "NOT_ALLOWED"
    return None


def branches():
    """The branches: the warehouses of the enabled POS Profiles (branch.py's definition)."""
    return sorted({w for w in frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="warehouse") if w})


def _sees_cost(user):
    from paris_erp.cost_guard import STAFF_ROLES, sees_cost

    if set(frappe.get_roles(user)) & (set(STAFF_ROLES) | {CASHIER_ROLE}):
        return False
    return bool(sees_cost(user)) and PR.decide(user, COST_ACTION, ACTIONS[COST_ACTION]) == "Grant"


def viewer(user=None):
    """{"owner", "chain", "branches", "per_branch", "decision", "cost", "fixed"}."""
    user = user or frappe.session.user
    if _is_owner(user):
        return {"owner": True, "chain": True, "branches": branches(), "per_branch": {}, "decision": "Grant", "cost": True, "fixed": None}
    fixed = _fixed_out(user)
    if fixed:
        return {"owner": False, "chain": False, "branches": [], "per_branch": {}, "decision": "Block", "cost": False, "fixed": fixed}
    if B.is_restricted(user):
        known = set(branches())
        per = {b: PR.decide(user, OWN_ACTION, ACTIONS[OWN_ACTION], branch=b) for b in B.user_branches(user) if b in known}
        allowed = sorted(b for b, d in per.items() if d == "Grant")
        dec = "Grant" if allowed else ("Ask" if "Ask" in per.values() else "Block")
        return {"owner": False, "chain": False, "branches": allowed, "per_branch": per, "decision": dec, "cost": False, "fixed": None}
    d = PR.decide(user, ALL_ACTION, ACTIONS[ALL_ACTION])
    return {"owner": False, "chain": d == "Grant", "branches": branches() if d == "Grant" else [], "per_branch": {}, "decision": d,
            "cost": d == "Grant" and _sees_cost(user), "fixed": None}


def _refuse(code, what, why):
    frappe.throw(_("[{0}] {1}: {2}").format(code, what, why), frappe.PermissionError, title=_("PARIS"))


def has_permission(what, branch=None):
    """The gate of every whitelisted call here. Refuses (PermissionError, no figure and no other branch in the message) with [COMPANY_FIGURES]
    (D-036), [NOT_ALLOWED] (fixed rules, Block, a branch that is not his) or [ASK_OWNER] (Ask: logged, the owner alerted)."""
    v = viewer(frappe.session.user)
    if v["fixed"] == "COMPANY_FIGURES":
        _refuse("COMPANY_FIGURES", what, _("the branches' figures are the owner's (D-036)."))
    if v["fixed"]:
        _refuse("NOT_ALLOWED", what, _("you do not have this permission."))
    if v["chain"]:
        if branch and branch not in v["branches"]:
            _refuse("NOT_ALLOWED", what, _("this is not a branch you can see."))
        return v
    if v["per_branch"] or B.is_restricted(frappe.session.user):
        if branch:
            if branch not in v["per_branch"]:
                _refuse("NOT_ALLOWED", what, _("this branch is not one of yours."))
            if v["per_branch"][branch] != "Grant":
                PR.require(OWN_ACTION, ACTIONS[OWN_ACTION], what, branch=branch)
            return dict(v, branches=[branch])
        if v["branches"]:
            return v
        ask = next((b for b, d in sorted(v["per_branch"].items()) if d == "Ask"), None)
        if ask:
            PR.require(OWN_ACTION, ACTIONS[OWN_ACTION], what, branch=ask)
        _refuse("NOT_ALLOWED", what, _("you do not have this permission."))
    PR.require(ALL_ACTION, ACTIONS[ALL_ACTION], what)          # Ask: [ASK_OWNER], logged, the owner alerted; Block: [NOT_ALLOWED]
    _refuse("NOT_ALLOWED", what, _("you do not have this permission."))


# ---------------------------------------------------------------- the data (read only)
def _has_doctype(doctype):
    return bool(frappe.db.exists("DocType", doctype))


def _has_field(doctype, field):
    try:
        return bool(frappe.get_meta(doctype).has_field(field))
    except Exception:  # noqa: BLE001
        return False


def _import(path):
    try:
        return frappe.get_module(path)
    except Exception:  # noqa: BLE001
        return None


def dead_stock_source():
    """F19 (paris-f-dead-stock): dead_stock.compute / settings, when that feature is on the site."""
    m = _import("paris_erp.dead_stock")
    return m if m is not None and hasattr(m, "compute") and hasattr(m, "settings") else None


def attendance_source():
    """F32 (staff attendance, not built yet): the merge point is a function paris_erp.attendance.branch_month_rates(branches, start, end) ->
    {branch: attendance % (0-100)}; used when it exists."""
    m = _import("paris_erp.attendance")
    return getattr(m, "branch_month_rates", None) if m is not None else None


def _sales_lines(start, end):
    return frappe.db.sql("""select coalesce(nullif(sii.warehouse, ''), nullif(si.set_warehouse, ''), pp.warehouse) as branch, sii.parent, si.is_return, sii.base_net_amount as net, sii.stock_qty as qty,
                                    sii.incoming_rate, sle.v as sle_value
                             from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent
                             left join `tabPOS Profile` pp on pp.name = si.pos_profile
                             left join (select voucher_detail_no, sum(stock_value_difference) as v from `tabStock Ledger Entry`
                                        where voucher_type = 'Sales Invoice' and is_cancelled = 0 and posting_date between %(a)s and %(b)s
                                        group by voucher_detail_no) sle on sle.voucher_detail_no = sii.name
                             where si.docstatus = 1 and si.posting_date between %(a)s and %(b)s""", {"a": start, "b": end}, as_dict=True)


def _net_sales(start, end):
    rows = frappe.db.sql("""select coalesce(nullif(sii.warehouse, ''), nullif(si.set_warehouse, ''), pp.warehouse) as branch, sum(sii.base_net_amount) as net
                             from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent
                             left join `tabPOS Profile` pp on pp.name = si.pos_profile
                             where si.docstatus = 1 and si.posting_date between %(a)s and %(b)s group by branch""", {"a": start, "b": end}, as_dict=True)
    return {r.branch: flt(r.net) for r in rows if r.branch}


def _sales(start, end, names):
    out = {b: {"sales": 0.0, "gross_sales": 0.0, "returns": 0.0, "invoices": 0, "pieces": 0.0, "costed_sales": 0.0, "cost": 0.0, "uncosted_sales": 0.0}
           for b in names}
    seen = {b: set() for b in names}
    for r in _sales_lines(start, end):
        a = out.get(r.branch)
        if a is None:
            continue
        net = flt(r.net)
        a["sales"] += net
        if r.is_return:
            a["returns"] -= net
        else:
            a["gross_sales"] += net
            a["pieces"] += flt(r.qty)
            seen[r.branch].add(r.parent)
        c = L.line_cost({"sle_value": r.sle_value, "incoming_rate": r.incoming_rate, "qty": r.qty})
        if c is None:
            a["uncosted_sales"] += net
        else:
            a["costed_sales"] += net
            a["cost"] += c
    for b in names:
        out[b]["invoices"] = len(seen[b])
    return out


def _stocktake(start, end, names):
    if not _has_doctype("PARIS Stocktake"):
        return None
    out = {b: {"short_pieces": 0.0, "over_pieces": 0.0, "short_value": 0.0, "over_value": 0.0} for b in names}
    for r in frappe.db.sql("""select branch, sum(short_pieces) as sp, sum(over_pieces) as op, sum(short_value) as sv, sum(over_value) as ov
                              from `tabPARIS Stocktake` where status = 'Posted' and posting_date between %(a)s and %(b)s group by branch""",
                           {"a": start, "b": end}, as_dict=True):
        if r.branch in out:
            out[r.branch] = {"short_pieces": flt(r.sp), "over_pieces": flt(r.op), "short_value": flt(r.sv), "over_value": flt(r.ov)}
    return out


def _cash(start, end, names, notes):
    out = {b: 0.0 for b in names}
    if _has_field("POS Closing Entry Detail", "difference"):
        for r in frappe.db.sql("""select pp.warehouse as branch, sum(abs(d.difference)) as v from `tabPOS Closing Entry Detail` d
                                  join `tabPOS Closing Entry` c on c.name = d.parent join `tabPOS Profile` pp on pp.name = c.pos_profile
                                  where c.docstatus = 1 and c.posting_date between %(a)s and %(b)s group by pp.warehouse""",
                               {"a": start, "b": end}, as_dict=True):
            if r.branch in out:
                out[r.branch] += flt(r.v)
    else:
        return None
    if _has_doctype("PARIS Cash Handover"):
        for r in frappe.db.sql("""select branch, sum(abs(difference)) as v from `tabPARIS Cash Handover`
                                  where status = 'Confirmed with Difference' and date(confirmed_on) between %(a)s and %(b)s group by branch""",
                               {"a": start, "b": end}, as_dict=True):
            if r.branch in out:
                out[r.branch] += flt(r.v)
    elif notes is not None:
        notes.append("CASH_HANDOVER_NOT_AVAILABLE")
    return out


def _expenses(start, end, names):
    if not _has_doctype("PARIS Branch Expense"):
        return None
    out = {b: 0.0 for b in names}
    for r in frappe.db.sql("""select branch, sum(amount) as v from `tabPARIS Branch Expense`
                              where status = 'Posted' and expense_date between %(a)s and %(b)s group by branch""", {"a": start, "b": end}, as_dict=True):
        if r.branch in out:
            out[r.branch] = flt(r.v)
    return out


def _dead(names, notes):
    ds = dead_stock_source()
    if ds is None:
        return None
    try:
        rows, _n = ds.compute(set(names), ds.settings(), chain=False, want_value=True)
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp branch rank dead stock", message=cstr(exc)[:300])
        notes.append("DEAD_STOCK_ERROR")
        return None
    out = {b: {"pieces": 0.0, "value": 0.0} for b in names}
    for r in rows:
        if r.get("branch") in out:
            out[r["branch"]]["pieces"] += flt(r.get("qty"))
            out[r["branch"]]["value"] += flt(r.get("fifo_value"))
    notes.append("DEAD_STOCK_IS_TODAY")
    return out


def _attendance(names, start, end, notes):
    fn = attendance_source()
    if fn is None:
        return None
    try:
        got = fn(list(names), start, end) or {}
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp branch rank attendance", message=cstr(exc)[:300])
        notes.append("ATTENDANCE_ERROR")
        return None
    return {b: got.get(b) for b in names}


def _shift_range(rng, k):
    """A date range moved k months, keeping 'to the end of the month' or 'the same days'."""
    a, b = rng
    y, m = L.shift(a.year, a.month, k)
    full = b == L.month_range(b.year, b.month)[1]
    return dt.date(y, m, 1), (L.month_range(y, m)[1] if full else L._clip(y, m, b.day))


def _cards(rng, names, notes, current):
    start, end = rng["current"]
    sales = _sales(start, end, names)
    prev = _net_sales(*rng["previous"])
    ly = _net_sales(*rng["last_year"])
    st = _stocktake(start, end, names)
    cash = _cash(start, end, names, notes if current else None)
    exp = _expenses(start, end, names)
    dead = _dead(names, notes) if current else None
    att = _attendance(names, start, end, notes) if current else None
    out = {}
    for b in names:
        raw = dict(sales[b], prev_sales=prev.get(b, 0.0), ly_sales=ly.get(b, 0.0),
                   stocktake=(st or {}).get(b) if st is not None else None, cash_diff=cash.get(b) if cash is not None else None,
                   expenses=exp.get(b) if exp is not None else None, dead=dead.get(b) if dead is not None else None,
                   attendance_pct=(att or {}).get(b))
        out[b] = L.figures(raw)
    if current:
        for key, src in (("STOCKTAKE", st), ("EXPENSES", exp), ("DEAD_STOCK", dead), ("ATTENDANCE", att), ("CASH", cash)):
            if src is None and f"{key}_ERROR" not in notes:
                notes.append(f"{key}_NOT_AVAILABLE")
    return out


def build(y, m, today=None):
    today = today or _today()
    rng = L.ranges(y, m, today)
    names = branches()
    notes = []
    cards = _cards(rng, names, notes, True)
    prng = {"current": rng["previous"], "previous": _shift_range(rng["previous"], -1), "last_year": _shift_range(rng["previous"], -12)}
    prev_cards = _cards(prng, names, notes, False)
    if any(c.get("uncosted_sales") for c in cards.values()):
        notes.append("UNCOSTED_SALES")
    return {"rng": rng, "names": names, "cards": cards, "prev_cards": prev_cards, "rank": L.rank(cards), "prev_rank": L.rank(prev_cards), "notes": notes}


def _args(**kw):
    out = {}
    for k, v in kw.items():
        try:
            out[k] = L.scalar_arg(v)
        except ValueError:
            frappe.throw(_("[BAD_PAYLOAD] {0} must be plain text.").format(k), frappe.ValidationError, title=_("PARIS"))
    return out


# ---------------------------------------------------------------- the screen (API)
@frappe.whitelist(methods=["GET", "POST"])
def get_ranking(month=None, branch=None):
    """ترتيب الفروع الشهري: the owner (and RANK-VIEW-ALL grantees) every branch; a branch manager his own card and position only. Read only."""
    a = _args(month=month, branch=branch)
    v = has_permission(_("Seeing the branch ranking"), branch=a["branch"])
    today = _today()
    try:
        y, m = L.parse_month(a["month"], today)
    except ValueError as e:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)[:200]), frappe.ValidationError, title=_("PARIS"))
    data = build(y, m, today)
    rk, prk, n = data["rank"], data["prev_rank"], len(data["names"])
    keys = L.COMPARE_KEYS if v["cost"] else L.MANAGER_KEYS
    shown = [b for b in data["names"] if b in set(v["branches"])]
    if a["branch"]:
        shown = [b for b in shown if b == a["branch"]]
    changes = {b: L.compare(data["cards"][b], data["prev_cards"][b], keys=keys) for b in data["names"]}
    rows = []
    for b in shown:
        row = dict(data["cards"][b])
        up, down = changes[b]
        row.update({"branch": b, "position": rk[b]["position"], "prev_position": prk[b]["position"] if any(c.get("invoices") for c in data["prev_cards"].values()) else None,
                    "n": n, "score": rk[b]["score"], "points": dict(rk[b]["points"]), "improved": up, "worsened": down})
        row["summary"] = L.summary_ar(row["position"], n, row["prev_position"], up, down)
        if not v["chain"]:
            row = L.for_manager(row)
        elif not v["cost"]:
            row = {k: x for k, x in row.items() if k not in L.COST_KEYS}
            row["points"] = {k: x for k, x in row["points"].items() if k not in L.COST_KEYS}
        rows.append(row)
    rows.sort(key=lambda r: (r["position"], r["branch"]))
    rng = data["rng"]
    out = {"month": f"{y:04d}-{m:02d}", "partial": rng["partial"], "current": [str(x) for x in rng["current"]],
           "previous": [str(x) for x in rng["previous"]], "n": n, "rows": rows, "show_cost": bool(v["cost"]),
           "scope": "chain" if v["chain"] else "own", "notes": list(dict.fromkeys(data["notes"])), "labels": L.LABELS_AR}
    if v["chain"]:
        out["chain_summary"] = L.chain_summary_ar({b: rk[b] for b in data["names"]}, {b: prk[b] for b in data["names"]}, changes)
    return out


# ---------------------------------------------------------------- the monthly alert
def monthly_alert(day=None):
    """The month before `day` (default: today): one desk alert and one WhatsApp message (Pending) to the owner, once per month, without figures."""
    from paris_erp import audit_log
    from paris_erp.owner import owner_account

    ref = getdate(day) if day else _today()
    y, m = L.shift(ref.year, ref.month, -1)
    label = f"{y:04d}-{m:02d}"
    if frappe.db.exists("PARIS Audit Log", {"event": MONTHLY_EVENT, "reason": label}):
        return None
    if not branches():
        return None
    owner = owner_account() or "Administrator"
    msg = L.owner_message(label)
    wa = None
    try:
        frappe.db.savepoint("paris_branch_rank_alert")
        nl = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "subject": frappe.utils.escape_html(msg)[:140]})
        nl.flags.ignore_permissions = True
        nl.insert()
        phone = frappe.db.get_value("User", owner, "mobile_no") or "(no phone on file)"
        wm = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": owner, "message": msg[:1000]})
        wm.flags.ignore_permissions = wm.flags.ignore_mandatory = wm.flags.ignore_links = True
        wm.insert()
        wa = wm.name
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_branch_rank_alert")
        frappe.log_error(title="paris_erp branch rank owner alert", message=cstr(exc)[:300])
    audit_log.log(MONTHLY_EVENT, None, None, reason=label, details={"month": label, "whatsapp": wa})
    return wa


def scheduled_monthly():
    try:
        monthly_alert()
        frappe.db.commit()  # nosemgrep: the scheduler's own transaction
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp branch rank monthly", message=cstr(exc)[:300])
