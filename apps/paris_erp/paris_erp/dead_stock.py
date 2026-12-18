"""F19 DEAD / SLOW STOCK ALERT (owner decision D-084). The rules are in dead_stock_logic.py; this is the Frappe side.

- get_alerts: the list (تنبيه البضاعة الراكدة والبطيئة): per branch (and, for the owner, chain-wide) the items (sizes / colours) with no sale for
  N days or a season sell-through below X %, with qty, FIFO cost value (cost readers only), days since the last sale, season, supplier and a
  suggested action (transfer to a branch where it sells, markdown %, return to supplier if the owner allows that supplier, bundle), and the
  owner's mark of this week. Read only. Sales are the stock ledger (sales invoices, delivery notes, consolidated POS) plus the submitted POS
  invoices not yet consolidated (ERPNext writes their ledger only at the POS closing); the FIFO value is the lot ledger replay (lot_ledger,
  oldest lots first), never Item.valuation_rate.
- mark_action / close_action: the owner (or a person he allows, D-097 DSA-MARK) records the decision for one item in one branch for this week;
  Done / Dropped closes it and nothing changes it after that (a new week starts a new list). A mark NEVER changes a price, moves stock or makes
  a document: a markdown goes through the normal price change path (Item Price, logged in PARIS Price Change). Marks are PARIS Audit Log rows
  (append-only, sealed by the audit chain), so there is no new doctype to share, export or version.
- scheduled_weekly: every Saturday morning the chain list is computed and, when it has rows, the owner gets one desk alert and one WhatsApp
  message queued Pending (never sent here), once per week; both carry no figure (the queue table is readable by other roles, D-036).

Who may do what is the owner's per-person choice (D-097, permission_rules): ACTIONS below. Defaults: the owner always; a branch manager
DSA-VIEW for his own branches; everybody else Block; DSA-COST (the FIFO value) defaults to the cost readers (cost_guard.COST_READERS).
Fixed (not configurable): a cashier without a manager role, Guest, Administrator and (once an owner is designated, D-036) a non-owner System
Manager who is no accountant see nothing; a branch-scoped person sees only his branches, never the chain rows and never which other branch a
transfer would go to; a PARIS cashier or branch manager never sees cost, even with a Grant. The settings are the owner's alone."""
import json

import frappe
from frappe import _
from frappe.utils import add_days, cstr, flt, getdate, nowdate

from paris_erp import branch as B
from paris_erp import dead_stock_logic as L
from paris_erp import permission_rules as PR
from paris_erp import settings_read

CASHIER_ROLE = "PARIS Cashier"
# D-097: the actions of this feature and their DEFAULT roles for a branch-scoped person (per branch). A person who is not branch-scoped has no
# default (Block) unless the owner gives him a rule; the owner is always Grant. The settings are the owner's alone and are not listed.
ACTIONS = {"DSA-VIEW": (B.MANAGER_ROLE,), "DSA-MARK": ()}
COST_ACTION = "DSA-COST"
MARK_EVENT = "dead_stock_action"
WEEKLY_EVENT = "dead_stock_weekly"
ITEM_PAGE = 5000


def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(is_owner(user))


# ---------------------------------------------------------------- who
def _holder(user):
    """A holder of the chain-wide stock grant (D-075 part 2), when that is on the site; on this base nobody is."""
    reader = getattr(B, "chain_stock_reader", None)
    return bool(reader and reader(user))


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


def _cost(user):
    """The FIFO value: the owner; else D-097 DSA-COST (default: the cost readers). Fixed: PARIS branch staff never, whatever their rule."""
    from paris_erp.cost_guard import COST_READERS, STAFF_ROLES

    if _is_owner(user):
        return True
    if _fixed_out(user) or set(frappe.get_roles(user)) & set(STAFF_ROLES):
        return False
    return PR.decide(user, COST_ACTION, COST_READERS) == "Grant"


def viewer(user=None, action="DSA-VIEW"):
    """{"user", "owner", "chain", "branches", "decision", "fixed", "per_branch", "cost"}."""
    user = user or frappe.session.user
    if _is_owner(user):
        return {"user": user, "owner": True, "chain": True, "branches": set(), "decision": "Grant", "fixed": None, "per_branch": {}, "cost": True,
                "defaults": ()}
    fixed = _fixed_out(user)
    if fixed:
        return {"user": user, "owner": False, "chain": False, "branches": set(), "decision": "Block", "fixed": fixed, "per_branch": {}, "cost": False,
                "defaults": ()}
    restricted = B.is_restricted(user) and not _holder(user)
    defaults = tuple(frappe.get_roles(user)) if _holder(user) else (ACTIONS[action] if restricted else ())
    if not restricted:
        d = PR.decide(user, action, defaults)
        return {"user": user, "owner": False, "chain": d == "Grant", "branches": set(), "decision": d, "fixed": None, "per_branch": {},
                "cost": _cost(user), "defaults": defaults}
    per = {b: PR.decide(user, action, defaults, branch=b) for b in sorted(set(B.user_branches(user)))}
    allowed = {b for b, d in per.items() if d == "Grant"}
    d = "Grant" if allowed else ("Ask" if "Ask" in per.values() else "Block")
    return {"user": user, "owner": False, "chain": False, "branches": allowed, "decision": d, "fixed": None, "per_branch": per,
            "cost": _cost(user), "defaults": defaults}


def has_permission(action, what, branch=None):
    """The permission gate of every whitelisted call here (D-097 + the fixed rules). Refuses with PermissionError: [COMPANY_FIGURES] (D-036),
    [NOT_ALLOWED] (fixed, Block, a branch that is not his), [ASK_OWNER] (Ask: the request is logged and the owner alerted)."""
    v = viewer(frappe.session.user, action)
    if v["fixed"] == "COMPANY_FIGURES":
        frappe.throw(_("[COMPANY_FIGURES] {0}: the chain's stock figures are the owner's (D-036).").format(what), frappe.PermissionError, title=_("PARIS"))
    if v["fixed"]:
        frappe.throw(_("[NOT_ALLOWED] {0}: you do not have this permission.").format(what), frappe.PermissionError, title=_("PARIS"))
    if v["chain"]:
        return v
    if v["branches"] and (branch is None or branch in v["branches"]):
        return v
    if not v["per_branch"]:
        d, at = v["decision"], None
    elif branch:
        d, at = v["per_branch"].get(branch), branch
    else:
        at = next((b for b, x in sorted(v["per_branch"].items()) if x == "Ask"), None)
        d = "Ask" if at else "Block"
    if d in ("Ask", "Block"):
        PR.require(action, v.get("defaults", ()), what, branch=at)       # Ask: [ASK_OWNER], logged, the owner alerted; Block: [NOT_ALLOWED]
    frappe.throw(_("[NOT_ALLOWED] {0}: branch {1} is not one of yours.").format(what, branch or "-"), frappe.PermissionError, title=_("PARIS"))


# ---------------------------------------------------------------- the owner's settings
def _raw_settings():
    return {f: settings_read.raw(f) for f in L.NUMERIC_FIELDS + L.TEXT_FIELDS}


def settings():
    try:
        return L.norm_settings(_raw_settings())
    except ValueError as e:
        frappe.throw(_("[DSA_SETUP] The dead stock settings are not valid ({0}); the owner corrects them in PARIS Settings.").format(cstr(e)),
                     frappe.ValidationError, title=_("PARIS"))


def validate_settings(doc, method=None):
    """PARIS Settings validate: the DSA fields are the owner's alone (fresh reason, logged before and after through limits.py), with his own
    session and step-up once an owner is designated and the access guard enforces."""
    from paris_erp import limits

    if limits._skip():
        return
    stored = _raw_settings()
    for f, dflt in L.DEFAULTS.items():
        if doc.get(f) in (None, ""):
            doc.set(f, dflt)
    changed = {}
    for f in L.NUMERIC_FIELDS:
        a = L.DEFAULTS[f] if stored.get(f) in (None, "") else stored.get(f)
        if abs(flt(a) - flt(doc.get(f))) > 1e-9:
            changed[f] = [flt(a), flt(doc.get(f))]
    for f in L.TEXT_FIELDS:
        a, b = cstr(stored.get(f) or "").strip(), cstr(doc.get(f) or "").strip()
        if a != b:
            changed[f] = [a or None, b or None]
    if not changed:
        return
    what = ", ".join(sorted(changed))
    if not _is_owner(frappe.session.user):
        from paris_erp import audit_log

        audit_log.defer("control_change_refused", "PARIS Settings", "PARIS Settings", reason="dead stock settings",
                        details={"control": "dead stock settings", "fields": what, "user": frappe.session.user})
        frappe.throw(_("[OWNER_ONLY] Only the owner changes the dead stock settings ({0}).").format(what), frappe.PermissionError, title=_("PARIS"))
    from paris_erp import access_control as AC
    from paris_erp import audit_log, stepup
    from paris_erp.owner import owner_account

    if owner_account() and AC.mode() == "enforce":
        if not AC._owner_himself():
            AC._refuse_direct("AC-STEPUP", "change of the dead stock settings", why="owner session required")
        if audit_log.auth_method() != "bench" and stepup.needed():
            AC._refuse_direct("AC-STEPUP", "change of the dead stock settings", why="step-up required")
    try:
        cfg = L.norm_settings({f: doc.get(f) for f in L.NUMERIC_FIELDS + L.TEXT_FIELDS})
    except ValueError as e:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)), frappe.ValidationError, title=_("PARIS"))
    for s in cfg["dsa_return_suppliers"]:
        if not frappe.db.exists("Supplier", s):
            frappe.throw(_("[BAD_PAYLOAD] {0} is not a supplier.").format(s), frappe.ValidationError, title=_("PARIS"))
    info = doc.flags.get("paris_limit_change")
    if info:
        info["changes"].update(changed)
    else:
        before = doc.get_doc_before_save() or frappe._dict({limits.SETTINGS_REASON: settings_read.raw(limits.SETTINGS_REASON)})
        limits._require(doc, limits.SETTINGS_REASON, changed, before, False, "PARIS Settings")


# ---------------------------------------------------------------- the data (read only)
def branches():
    """The branches: the warehouses of the enabled POS Profiles (branch.py's definition), stock warehouses only."""
    whs = sorted({w for w in frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="warehouse") if w})
    if not whs:
        return []
    return sorted(frappe.get_all("Warehouse", filters={"name": ["in", whs], "is_group": 0, "disabled": 0}, pluck="name"))


def _chunks(seq, n=500):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _today():
    return getdate(nowdate())


def _bins(scope, item_code=None):
    filters = {"warehouse": ["in", list(scope) or [""]], "actual_qty": [">", 0]}
    if item_code:
        filters["item_code"] = item_code
    return frappe.get_all("Bin", filters=filters, fields=["item_code", "warehouse", "actual_qty"], limit_page_length=0)


def _items(codes, item_group=None, season=None):
    """{item: {model, size, colour, item_group, season}} of the stock items (variants and plain items, not templates) among `codes`."""
    out = {}
    for part in _chunks(sorted(codes)):
        filters = {"name": ["in", part], "is_stock_item": 1, "has_variants": 0}
        if item_group:
            filters["item_group"] = item_group
        if season:
            filters["paris_season"] = season
        rows = frappe.get_all("Item", filters=filters, fields=["name", "item_group", "variant_of", "paris_season"], limit_page_length=0)
        attrs = {}
        for a in frappe.get_all("Item Variant Attribute", filters={"parent": ["in", [r.name for r in rows] or [""]], "parenttype": "Item"},
                                fields=["parent", "attribute", "attribute_value", "idx"], order_by="parent asc, idx asc", limit_page_length=0):
            attrs.setdefault(a.parent, []).append((a.attribute, a.attribute_value))
        for r in rows:
            size, colour = L.size_colour(attrs.get(r.name, []))
            out[r.name] = {"model": r.variant_of or r.name, "size": size, "colour": colour, "item_group": r.item_group, "season": r.paris_season}
    return out


def _windows(items):
    names = sorted({i["season"] for i in items.values() if i["season"]})
    seasons = {s.name: (s.start_date, s.end_date) for s in frappe.get_all("PARIS Season", filters={"name": ["in", names or [""]]},
                                                                         fields=["name", "start_date", "end_date"])}
    return {code: seasons.get(i["season"]) for code, i in items.items()}


def _movements(codes, end):
    """Every branch's (and every other warehouse's) stock ledger rows of these items: the other branches' sales show where an item sells."""
    out = []
    for part in _chunks(sorted(codes)):
        out += frappe.db.sql(
            """select sle.item_code, sle.warehouse as branch, sle.posting_date as date, sle.actual_qty, sle.voucher_type, se.purpose
               from `tabStock Ledger Entry` sle
               left join `tabStock Entry` se on sle.voucher_type = 'Stock Entry' and se.name = sle.voucher_no
               where sle.is_cancelled = 0 and sle.item_code in %(items)s and sle.posting_date <= %(end)s""",
            {"items": tuple(part), "end": end}, as_dict=True)
    return out


def _pending_pos(codes, end):
    """Submitted POS invoices not yet consolidated (no stock ledger yet): their lines are sales until the closing merges them; once consolidated
    they drop out here and the Sales Invoice's ledger rows count, never twice. A return line (negative) is not a sale."""
    rows = []
    for part in _chunks(sorted(codes)):
        rows += frappe.db.sql(
            """select pii.item_code, pii.warehouse as branch, pi.posting_date as date, pii.stock_qty, pii.qty, pii.conversion_factor
               from `tabPOS Invoice Item` pii
               join `tabPOS Invoice` pi on pi.name = pii.parent and pii.parenttype = 'POS Invoice'
               where pi.docstatus = 1 and ifnull(pi.consolidated_invoice, '') = '' and pii.item_code in %(items)s and pi.posting_date <= %(end)s""",
            {"items": tuple(part), "end": end}, as_dict=True)
    out = []
    for r in rows:
        q = flt(r.stock_qty) or flt(r.qty) * (flt(r.conversion_factor) or 1)
        if q > 0 and r.branch:
            out.append({"item_code": r.item_code, "branch": r.branch, "date": r.date, "qty": q})
    return out


def _lots(codes, keys, pending, on_hand, want_value):
    """Supplier of the oldest pieces and FIFO value per (item, branch), from the lot ledger replay (purchase cost per piece, oldest lots first).
    Returns (suppliers, values or None, note). A replay that fails leaves the supplier unknown and the value missing (never a guess)."""
    from paris_erp import lot_ledger as LL
    from paris_erp import supplier_claim

    try:
        led = LL.Ledger().apply(LL.events_from_ledger(supplier_claim.load_rows(item_codes=codes)))
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp dead stock lot replay", message=cstr(exc)[:300])
        return {}, ({} if want_value else None), "DSA_COST_UNAVAILABLE"
    pend = {}
    for p in pending:
        k = (p["item_code"], p["branch"])
        pend[k] = pend.get(k, 0) + p["qty"]
    suppliers, values = {}, ({} if want_value else None)
    for k in keys:
        slots = [(n, led.lots[lot]) for lot, n in led._q(k[0], k[1])]
        firsts = [m["supplier"] for _n, m in slots if m.get("supplier") not in (None, LL.UNKNOWN, LL.SURPLUS, LL.INTERNAL_SUPPLIER)]
        if firsts:
            suppliers[k] = firsts[0]
        if want_value:
            values[k] = L.fifo_value([(n, m["price"]) for n, m in slots], pend.get(k, 0), on_hand[k])
    return suppliers, values, None


def compute(scope, cfg, chain=False, want_value=False, item_code=None, item_group=None, season=None):
    """(rows, notes) for the branches in `scope` (and the chain rows when chain)."""
    today = _today()
    bins = _bins(scope, item_code=item_code)
    items = _items({b.item_code for b in bins}, item_group=item_group, season=season)
    if not items:
        return [], []
    codes = sorted(items)
    pending = _pending_pos(codes, today)
    on_hand = {}
    for b in bins:
        if b.item_code in items:
            on_hand[(b.item_code, b.warehouse)] = flt(b.actual_qty)
    for p in pending:
        k = (p["item_code"], p["branch"])
        if k in on_hand:
            on_hand[k] = max(0.0, on_hand[k] - p["qty"])
    st = L.stats(_movements(codes, today), today, _windows(items), recent_days=cfg["dsa_no_sale_days"], pending=pending)
    suppliers, values, note = _lots(codes, list(on_hand), pending, on_hand, want_value)
    rows = L.analyse(st, on_hand, items, cfg, today, suppliers=suppliers, values=values)
    if not chain:
        rows = [r for r in rows if not r["chain"]]
    return rows, [note] if note else []


def _marks(week, scope=None):
    """This week's marks (PARIS Audit Log rows of MARK_EVENT), oldest first, for the branches in scope (None = every branch)."""
    rows = frappe.get_all("PARIS Audit Log", filters={"event": MARK_EVENT, "logged_at": [">=", add_days(_today(), -8)]},
                          fields=["name", "branch", "reference_name", "details", "user", "logged_at", "reason"], order_by="logged_at asc, creation asc",
                          limit_page_length=0)
    out = []
    for n, r in enumerate(rows, 1):
        try:
            d = json.loads(r.details or "{}")
        except ValueError:
            continue
        if d.get("week") != week or (scope is not None and r.branch not in scope):
            continue
        out.append({"seq": n, "branch": r.branch, "item_code": r.reference_name, "status": d.get("status"), "action": d.get("action"),
                    "markdown_pct": d.get("markdown_pct"), "target": d.get("target"), "by": r.user, "at": str(r.logged_at), "note": r.reason})
    return out


def _scalars(**args):
    out = []
    for name, v in args.items():
        try:
            out.append(L.scalar_arg(v))
        except ValueError:
            frappe.throw(_("[BAD_PAYLOAD] {0} must be plain text.").format(name), frappe.ValidationError, title=_("PARIS"))
    return out


# ---------------------------------------------------------------- the screen (API)
@frappe.whitelist()
def get_alerts(branch=None, chain=0, item_group=None, season=None):
    """The dead / slow stock list (تنبيه البضاعة الراكدة والبطيئة) of this week, with the suggested action and the owner's mark."""
    v = has_permission("DSA-VIEW", _("Seeing the dead stock alert"))
    branch, item_group, season, chain = _scalars(branch=branch, item_group=item_group, season=season, chain=chain)
    chain = chain not in (None, "0", "false", "False")
    whs = branches()
    scope = whs if v["chain"] else sorted(set(whs) & set(v["branches"]))
    if branch:
        if branch not in scope:
            frappe.throw(_("[NOT_ALLOWED] Seeing the dead stock alert: branch {0} is not one of yours.").format(branch), frappe.PermissionError, title=_("PARIS"))
        scope = [branch]
    if chain and (not v["chain"] or branch):
        frappe.throw(_("[NOT_ALLOWED] Seeing the dead stock alert: the chain rows need every branch."), frappe.PermissionError, title=_("PARIS"))
    cfg = settings()
    rows, notes = compute(scope, cfg, chain=chain, want_value=v["cost"], item_group=item_group, season=season)
    week = L.week_key(_today())
    states = L.mark_states(_marks(week, set(scope)))
    out = L.view_rows(rows, v)
    for r in out:
        m = states.get((r["branch"], r["item_code"]))
        r["mark"] = ({k: m[k] for k in ("status", "action", "markdown_pct", "target", "by", "at", "note")} if m else None)
        if r["mark"] and not v["chain"]:
            r["mark"]["target"] = None
    return {"rows": out, "week": week, "scope": "chain" if v["chain"] else sorted(v["branches"]), "notes": notes, "labels": L.LABELS_AR,
            "settings": {k: cfg[k] for k in L.NUMERIC_FIELDS}}


def _state(week, branch, item_code):
    m = L.mark_states(_marks(week, {branch})).get((branch, item_code))
    return m["status"] if m else None


@frappe.whitelist(methods=["POST"])
def mark_action(branch, item_code, action, markdown_pct=None, target_branch=None, note=None):
    """The owner's decision for one item in one branch this week (Transfer / Markdown / Return / Bundle / Keep). Records it only: no price,
    stock or document changes here; a markdown is then made through the normal price change path."""
    branch, item_code, action, target_branch, markdown_pct = _scalars(branch=branch, item_code=item_code, action=action,
                                                                       target_branch=target_branch, markdown_pct=markdown_pct)
    has_permission("DSA-MARK", _("Marking an action on dead stock"), branch=branch)
    whs = branches()
    if branch not in whs:
        frappe.throw(_("[BAD_PAYLOAD] {0} is not a branch.").format(branch), frappe.ValidationError, title=_("PARIS"))
    frappe.db.sql("select name from `tabItem` where name = %s for update", (item_code,))      # one mark at a time per item
    week = L.week_key(_today())
    state = _state(week, branch, item_code)
    rows, _notes = compute([branch], settings(), item_code=item_code) if item_code else ([], [])
    in_list = any(r["branch"] == branch and r["item_code"] == item_code for r in rows)
    problem = L.mark_problem(action, markdown_pct, target_branch, branch, set(whs), in_list, state)
    if problem:
        frappe.throw(_("[{0}] {1} / {2}: this mark cannot be recorded ({3}).").format(problem, branch, item_code, {
            "DSA_CLOSED": _("this week's decision is closed"), "DSA_NOT_IN_LIST": _("the item is not on this week's list for that branch"),
            "BAD_PAYLOAD": _("the action, markdown % or target branch is not valid")}.get(problem, problem)),
            frappe.ValidationError, title=_("PARIS"))
    from paris_erp import audit_log

    pct = flt(markdown_pct) if action == "Markdown" else None
    name = audit_log.log(MARK_EVENT, "Item", item_code, branch=branch, reason=cstr(note or "")[:500] or None,
                         details={"week": week, "status": "Marked", "action": action, "markdown_pct": pct,
                                  "target": target_branch if action == "Transfer" else None})
    return {"marked": name, "week": week, "status": "Marked", "action": action, "markdown_pct": pct,
            "next": _("A markdown is made through the normal price change (Item Price); nothing was changed here.") if action == "Markdown" else None}


@frappe.whitelist(methods=["POST"])
def close_action(branch, item_code, outcome="Done", note=None):
    """Closes this week's decision (Done / Dropped). After that nobody changes it this week."""
    branch, item_code, outcome = _scalars(branch=branch, item_code=item_code, outcome=outcome)
    has_permission("DSA-MARK", _("Closing a dead stock decision"), branch=branch)
    frappe.db.sql("select name from `tabItem` where name = %s for update", (item_code,))
    week = L.week_key(_today())
    state = _state(week, branch, item_code)
    problem = L.close_problem(outcome, state)
    if problem:
        frappe.throw(_("[{0}] {1} / {2}: nothing to close ({3}).").format(problem, branch, item_code, {
            "DSA_CLOSED": _("already closed"), "DSA_NO_MARK": _("no decision was marked this week"), "BAD_PAYLOAD": _("outcome is Done or Dropped")}
            .get(problem, problem)), frappe.ValidationError, title=_("PARIS"))
    from paris_erp import audit_log

    name = audit_log.log(MARK_EVENT, "Item", item_code, branch=branch, reason=cstr(note or "")[:500] or None,
                         details={"week": week, "status": outcome})
    return {"closed": name, "week": week, "status": outcome}


# ---------------------------------------------------------------- the weekly alert
def weekly_alert(day=None):
    """The chain list of the week; when it has rows, one desk alert and one WhatsApp message (Pending) to the owner, once per week."""
    from paris_erp import audit_log
    from paris_erp.owner import owner_account

    week = L.week_key(getdate(day) if day else _today())
    if frappe.db.exists("PARIS Audit Log", {"event": WEEKLY_EVENT, "reason": week}):
        return None
    rows, _notes = compute(branches(), settings(), chain=True)
    if not rows:
        return None
    owner = owner_account() or "Administrator"
    msg = L.owner_message(week)
    wa = None
    try:
        frappe.db.savepoint("paris_dead_stock_alert")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "subject": frappe.utils.escape_html(msg)[:140]})
        n.flags.ignore_permissions = True
        n.insert()
        phone = frappe.db.get_value("User", owner, "mobile_no") or "(no phone on file)"
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": owner, "message": msg[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
        wa = m.name
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_dead_stock_alert")
        frappe.log_error(title="paris_erp dead stock owner alert", message=cstr(exc)[:300])
    audit_log.log(WEEKLY_EVENT, None, None, reason=week, details={"week": week, "whatsapp": wa})
    return wa


def scheduled_weekly():
    try:
        weekly_alert()
        frappe.db.commit()  # nosemgrep: the scheduler's own transaction
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp dead stock weekly", message=cstr(exc)[:300])
