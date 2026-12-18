"""F24 WEEKLY GROSS MARGIN / هامش الربح الأسبوعي (owner decision D-085). The rules are in margin_logic.py; this is the Frappe side.

- get_margin (read only): gross margin = sales net of returns and discounts minus FIFO cost, grouped per item, category, supplier, season,
  branch or salesperson, for this week / the last full week / the month to date, each against the same days of the period before; with the
  rows flagged LOSS / LOSS_SALES / BELOW_MIN (the owner's minimum margin %) and the list of flagged items. Sales are submitted Sales Invoices
  (the PARIS cashier makes Sales Invoices with update_stock); the cost of a line is its stock ledger value (FIFO under ERPNext's FIFO valuation),
  else the line's incoming rate, else unknown (kept out of the margin, shown as uncosted_sales). Branch = the line's warehouse (the POS
  Profile's warehouse, branch.py). Supplier = the item's default supplier, else the supplier of its latest submitted purchase. Season and
  salesperson come from other features (Item.paris_season on paris-f-seasons, Sales Invoice Item.paris_sales_person on F5): read only when
  the field exists on the site, else the dimension answers with the note DIMENSION_NOT_AVAILABLE.
  Nothing here writes a document, a price or a stock movement.
- scheduled_weekly: Saturday 07:00, the last full week; when it has flagged items the owner gets one desk alert and one WhatsApp message queued
  Pending (never sent here), once per week; both carry no figure (the queue table is readable by other roles, D-036).

Who (D-097, permission_rules): action MARGIN-VIEW, DEFAULT = nobody: the owner only. The owner may Grant / Ask / Block it per person, for
every branch or one branch (a branch rule shows that branch only; never the chain totals). Fixed (not configurable, RA-15 / D-036 / D-099):
Guest; Administrator and a non-owner System Manager who is no accountant once an owner is designated ([COMPANY_FIGURES]); a PARIS cashier or
branch manager even with a Grant (purchase cost is never shown to branch staff); anybody who is not a purchase-cost reader (cost_guard.sees_cost)
even with a Grant. A refusal carries no figure. The minimum margin is the owner's setting (PARIS Settings, permission level 1, fresh reason,
logged before / after, his own session and step-up once designated)."""
import frappe
from frappe import _
from frappe.utils import cstr, flt, getdate, nowdate

from paris_erp import branch as B
from paris_erp import margin_logic as L
from paris_erp import permission_rules as PR
from paris_erp import settings_read

ACTION = "MARGIN-VIEW"
DEFAULT_ROLES = ()                      # owner only by default (D-085)
CASHIER_ROLE = "PARIS Cashier"
WEEKLY_EVENT = "margin_weekly"


def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(is_owner(user))


# ---------------------------------------------------------------- who
def _fixed_out(user):
    from paris_erp import blind
    from paris_erp.cost_guard import STAFF_ROLES, sees_cost

    if not user or user == "Guest":
        return "NOT_ALLOWED"
    if blind.owner_only_figures(user):
        return "COMPANY_FIGURES"
    if user == "Administrator":
        return "NOT_ALLOWED"
    roles = set(frappe.get_roles(user))
    if roles & (set(STAFF_ROLES) | {CASHIER_ROLE}):
        return "NOT_ALLOWED"                 # RA-15 / D-099: branch staff never see purchase cost, whatever their rule
    if not sees_cost(user):
        return "NOT_ALLOWED"                 # RA-15: a margin shows the cost (sales - margin); only purchase-cost readers
    return None


def branches():
    """The branches: the warehouses of the enabled POS Profiles (branch.py's definition)."""
    return sorted({w for w in frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="warehouse") if w})


def viewer(user=None):
    """{"owner", "chain", "branches", "fixed", "per_branch", "decision"}."""
    user = user or frappe.session.user
    if _is_owner(user):
        return {"owner": True, "chain": True, "branches": set(), "fixed": None, "per_branch": {}, "decision": "Grant"}
    fixed = _fixed_out(user)
    if fixed:
        return {"owner": False, "chain": False, "branches": set(), "fixed": fixed, "per_branch": {}, "decision": "Block"}
    d = PR.decide(user, ACTION, DEFAULT_ROLES)
    if d == "Grant" and not B.is_restricted(user):
        return {"owner": False, "chain": True, "branches": set(), "fixed": None, "per_branch": {}, "decision": d}
    mine = set(B.user_branches(user)) if B.is_restricted(user) else None
    per = {b: PR.decide(user, ACTION, DEFAULT_ROLES, branch=b) for b in branches() if mine is None or b in mine}
    allowed = {b for b, x in per.items() if x == "Grant"}
    return {"owner": False, "chain": False, "branches": allowed, "fixed": None, "per_branch": per,
            "decision": "Grant" if allowed else ("Ask" if "Ask" in per.values() or d == "Ask" else "Block")}


def has_permission(what, branch=None):
    """The gate of every whitelisted call here. Refuses (PermissionError, no figure in the message) with [COMPANY_FIGURES] (D-036),
    [NOT_ALLOWED] (fixed rules, Block, a branch that is not his) or [ASK_OWNER] (Ask: logged, the owner alerted)."""
    v = viewer(frappe.session.user)
    if v["fixed"] == "COMPANY_FIGURES":
        frappe.throw(_("[COMPANY_FIGURES] {0}: the company's margin figures are the owner's (D-036).").format(what), frappe.PermissionError, title=_("PARIS"))
    if v["fixed"]:
        frappe.throw(_("[NOT_ALLOWED] {0}: you do not have this permission.").format(what), frappe.PermissionError, title=_("PARIS"))
    if v["chain"]:
        return v
    if v["branches"] and (branch is None or branch in v["branches"]):
        return v
    if branch and branch not in v["per_branch"]:
        frappe.throw(_("[NOT_ALLOWED] {0}: this branch is not one of yours.").format(what), frappe.PermissionError, title=_("PARIS"))
    at = branch or None             # a branch asked for: that branch's own rule decides (a Block for it beats a general Ask)
    if at is None and v["decision"] == "Ask":
        at = next((b for b, x in sorted(v["per_branch"].items()) if x == "Ask"), None)
    PR.require(ACTION, DEFAULT_ROLES, what, branch=at)        # Ask: [ASK_OWNER], logged, the owner alerted; Block: [NOT_ALLOWED]
    frappe.throw(_("[NOT_ALLOWED] {0}: this branch is not one of yours.").format(what), frappe.PermissionError, title=_("PARIS"))


# ---------------------------------------------------------------- the owner's setting
def threshold():
    try:
        return L.norm_threshold(settings_read.raw(L.THRESHOLD_FIELD))
    except ValueError:
        return 0.0


def validate_settings(doc, method=None):
    """PARIS Settings validate: the minimum margin is the owner's alone (fresh reason, logged before and after through limits.py), with his own
    session and step-up once an owner is designated and the access guard enforces."""
    from paris_erp import limits

    if limits._skip():
        return
    f = L.THRESHOLD_FIELD
    if doc.get(f) in (None, ""):
        doc.set(f, L.DEFAULTS[f])
    stored = settings_read.raw(f)
    a = flt(L.DEFAULTS[f] if stored in (None, "") else stored)
    if abs(a - flt(doc.get(f))) <= 1e-9:
        return
    if not _is_owner(frappe.session.user):
        from paris_erp import audit_log

        audit_log.defer("control_change_refused", "PARIS Settings", "PARIS Settings", reason="margin minimum",
                        details={"control": "minimum margin", "fields": f, "user": frappe.session.user})
        frappe.throw(_("[OWNER_ONLY] Only the owner changes the minimum margin."), frappe.PermissionError, title=_("PARIS"))
    from paris_erp import access_control as AC
    from paris_erp import audit_log, stepup
    from paris_erp.owner import owner_account

    if owner_account() and AC.mode() == "enforce":
        if not AC._owner_himself():
            AC._refuse_direct("AC-STEPUP", "change of the minimum margin", why="owner session required")
        if audit_log.auth_method() != "bench" and stepup.needed():
            AC._refuse_direct("AC-STEPUP", "change of the minimum margin", why="step-up required")
    try:
        L.norm_threshold(doc.get(f))
    except ValueError as e:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)), frappe.ValidationError, title=_("PARIS"))
    changed = {f: [a, flt(doc.get(f))]}
    info = doc.flags.get("paris_limit_change")
    if info:
        info["changes"].update(changed)
    else:
        before = doc.get_doc_before_save() or frappe._dict({limits.SETTINGS_REASON: settings_read.raw(limits.SETTINGS_REASON)})
        limits._require(doc, limits.SETTINGS_REASON, changed, before, False, "PARIS Settings")


# ---------------------------------------------------------------- the data (read only)
def _chunks(seq, n=500):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield tuple(seq[i:i + n])


def _has_field(doctype, field):
    try:
        return bool(frappe.get_meta(doctype).has_field(field))
    except Exception:  # noqa: BLE001
        return False


def _suppliers(codes):
    out = {}
    for part in _chunks(codes):
        for r in frappe.db.sql("""select parent, default_supplier from `tabItem Default`
                                  where parenttype = 'Item' and parent in %(c)s and ifnull(default_supplier, '') != ''
                                  order by idx""", {"c": part}, as_dict=True):
            out.setdefault(r.parent, r.default_supplier)
    left = [c for c in codes if c not in out]
    for part in _chunks(left):
        rows = frappe.db.sql("""select i.item_code, p.supplier, p.posting_date, p.posting_time from `tabPurchase Receipt Item` i
                                join `tabPurchase Receipt` p on p.name = i.parent where p.docstatus = 1 and i.item_code in %(c)s""", {"c": part}, as_dict=True)
        rows += frappe.db.sql("""select i.item_code, p.supplier, p.posting_date, p.posting_time from `tabPurchase Invoice Item` i
                                 join `tabPurchase Invoice` p on p.name = i.parent where p.docstatus = 1 and i.item_code in %(c)s""", {"c": part}, as_dict=True)
        latest = {}
        for r in rows:
            k = (cstr(r.posting_date), cstr(r.posting_time))
            if r.item_code not in latest or k > latest[r.item_code][0]:
                latest[r.item_code] = (k, r.supplier)
        out.update({c: v[1] for c, v in latest.items()})
    return out


def lines(start, end, scope=None):
    """The sold lines of [start, end] (submitted Sales Invoices, returns included) with their cost and dimensions. scope: a set of branches,
    or None for every line (the owner and chain-wide grantees only)."""
    rows = frappe.db.sql("""select sii.name, sii.parent, sii.item_code, sii.item_group, sii.warehouse, si.set_warehouse, pp.warehouse as profile_wh,
                                   sii.base_net_amount as net, sii.stock_qty as qty, sii.incoming_rate, si.is_return
                            from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent
                            left join `tabPOS Profile` pp on pp.name = si.pos_profile
                            where si.docstatus = 1 and si.posting_date between %(a)s and %(b)s""", {"a": start, "b": end}, as_dict=True)
    for r in rows:
        r.branch = r.warehouse or r.set_warehouse or r.profile_wh or ""
    if scope is not None:
        rows = [r for r in rows if r.branch in scope]
    if not rows:
        return []
    sle = {}
    for part in _chunks(sorted({r.parent for r in rows})):
        for s in frappe.db.sql("""select voucher_detail_no, sum(stock_value_difference) as v from `tabStock Ledger Entry`
                                  where voucher_type = 'Sales Invoice' and voucher_no in %(n)s and is_cancelled = 0
                                  group by voucher_detail_no""", {"n": part}, as_dict=True):
            sle[s.voucher_detail_no] = flt(s.v)
    codes = sorted({r.item_code for r in rows if r.item_code})
    groups, seasons, people = {}, {}, {}
    for part in _chunks(codes):
        fields = ["name", "item_group"] + (["paris_season"] if _has_field("Item", "paris_season") else [])
        for it in frappe.get_all("Item", filters={"name": ["in", list(part)]}, fields=fields):
            groups[it.name] = it.item_group
            seasons[it.name] = it.get("paris_season")
    if _has_field("Sales Invoice Item", "paris_sales_person"):
        for part in _chunks([r.name for r in rows]):
            for x in frappe.get_all("Sales Invoice Item", filters={"name": ["in", list(part)]}, fields=["name", "paris_sales_person"]):
                people[x.name] = x.paris_sales_person
    sup = _suppliers(codes)
    out = []
    for r in rows:
        out.append({"item_code": r.item_code, "item_group": r.item_group or groups.get(r.item_code) or "", "supplier": sup.get(r.item_code) or "",
                    "season": seasons.get(r.item_code) or "", "branch": r.branch, "sales_person": people.get(r.name) or "",
                    "net": flt(r.net), "qty": flt(r.qty), "is_return": bool(r.is_return),
                    "cost": L.line_cost({"sle_value": sle.get(r.name), "incoming_rate": r.incoming_rate, "qty": r.qty})})
    return out


def _args(**kw):
    out = {}
    for k, v in kw.items():
        try:
            out[k] = L.scalar_arg(v)
        except ValueError:
            frappe.throw(_("[BAD_PAYLOAD] {0} must be plain text.").format(k), frappe.ValidationError, title=_("PARIS"))
    return out


def build(scope, period, ref, dimension, sort="sales", limit=200):
    p = L.periods(period, ref)
    rep = L.report(lines(*p["current"], scope=scope), lines(*p["previous"], scope=scope), dimension, threshold(), sort=sort, limit=limit)
    notes = []
    if dimension == "season" and not _has_field("Item", "paris_season"):
        notes.append("DIMENSION_NOT_AVAILABLE")
    if dimension == "sales_person" and not _has_field("Sales Invoice Item", "paris_sales_person"):
        notes.append("DIMENSION_NOT_AVAILABLE")
    if rep["totals"]["uncosted_sales"]:
        notes.append("UNCOSTED_SALES")
    rep.update({"period": period, "current": [str(x) for x in p["current"]], "previous": [str(x) for x in p["previous"]], "dimension": dimension,
                "threshold": threshold(), "notes": notes})
    return rep


# ---------------------------------------------------------------- the screen (API)
@frappe.whitelist(methods=["GET", "POST"])
def get_margin(period=None, ref_date=None, dimension=None, branch=None, sort=None, limit=None):
    """هامش الربح الأسبوعي: the gross margin of the period per dimension, against the period before, with the flagged items. Read only."""
    a = _args(period=period, ref_date=ref_date, dimension=dimension, branch=branch, sort=sort, limit=limit)
    v = has_permission(_("Seeing the gross margin"), branch=a["branch"])
    try:
        dim = L.check_dimension(a["dimension"])
        srt = L.check_sort(a["sort"])
        per = a["period"] or "week"
        if per not in L.PERIODS:
            raise ValueError(f"period must be one of {', '.join(L.PERIODS)}")
        ref = getdate(a["ref_date"]) if a["ref_date"] else getdate(nowdate())
        lim = int(a["limit"] or 200)
        if lim < 1 or lim > 2000:
            raise ValueError("limit is 1 to 2000")
    except Exception as e:  # noqa: BLE001
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)[:200]), frappe.ValidationError, title=_("PARIS"))
    scope = None if v["chain"] else set(v["branches"])
    if a["branch"]:
        scope = {a["branch"]}
    rep = build(scope, per, ref, dim, sort=srt, limit=lim)
    rep["scope"] = "chain" if v["chain"] and not a["branch"] else sorted(scope)
    rep["labels"] = L.LABELS_AR
    return rep


# ---------------------------------------------------------------- the weekly alert
def weekly_alert(day=None):
    """The last full week (chain); when it has flagged items, one desk alert and one WhatsApp message (Pending) to the owner, once per week."""
    from paris_erp import audit_log
    from paris_erp.owner import owner_account

    ref = getdate(day) if day else getdate(nowdate())
    week = str(L.periods("last_week", ref)["current"][0])
    if frappe.db.exists("PARIS Audit Log", {"event": WEEKLY_EVENT, "reason": week}):
        return None
    rep = build(None, "last_week", ref, "item")
    if not rep["flagged"]:
        return None
    owner = owner_account() or "Administrator"
    msg = L.owner_message(week)
    wa = None
    try:
        frappe.db.savepoint("paris_margin_alert")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "subject": frappe.utils.escape_html(msg)[:140]})
        n.flags.ignore_permissions = True
        n.insert()
        phone = frappe.db.get_value("User", owner, "mobile_no") or "(no phone on file)"
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": owner, "message": msg[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
        wa = m.name
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_margin_alert")
        frappe.log_error(title="paris_erp margin owner alert", message=cstr(exc)[:300])
    audit_log.log(WEEKLY_EVENT, None, None, reason=week, details={"week": week, "whatsapp": wa})
    return wa


def scheduled_weekly():
    try:
        weekly_alert()
        frappe.db.commit()  # nosemgrep: the scheduler's own transaction
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp margin weekly", message=cstr(exc)[:300])
