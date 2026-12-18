"""F22 AUTOMATIC PURCHASE ORDER SUGGESTIONS (owner decision D-085; Michael 11 Dec: "automatically WHEN NEEDED, not only on Wednesdays").
The rules are in auto_po_logic.py; this is the Frappe side.

- get_suggestions (اقتراحات أوامر الشراء): per item / size / colour, chain-wide: net sales of the last N weeks (sales invoices, delivery notes,
  consolidated POS, returns subtracted, plus the submitted POS invoices not yet consolidated), stock in every warehouse (less those pending POS
  pieces), stock in transit (Transit warehouses), open purchase orders, the item's min / max (its reorder rows), the supplier's lead time and the
  season; dead stock (no sale for N days, or F19's list when it is on the site) and items whose season is over are not suggested. Read only.
- Drafts: ERPNext Purchase Orders per supplier, left as DRAFTS, marked paris_auto_po ("weekly:<day>", "daily:<day>", "manual:<day>"); the owner
  edits them and approves (submits) them; nothing is sent to a supplier here or by the submit. An open PARIS draft of a supplier is never
  duplicated. Every morning (07:00) scheduled_daily makes the WEEKLY drafts on the owner's day (default Wednesday) and, on the other days, the
  DAILY "when needed" drafts of the items that reached their reorder point (owner setting, on by default); the owner gets one desk alert and one
  WhatsApp message queued Pending (never sent here), with no figure. make_drafts does the same on demand.
- download_excel: one sheet per supplier like Michael's weekly order (Arabic, right to left), from the live suggestions or from one PARIS order
  (draft or approved, with the owner's edits); price and value columns only for a reader allowed to see cost.
- The approval of a PARIS draft (its submit) is the owner's (D-097 APO-APPROVE, default: the owner only); the mark is set only by the server and is
  never added, changed or removed by hand (validate_purchase_order), so an order cannot leave the owner's approval by losing its mark. After the
  approval ERPNext's own rules keep the order unchanged.

Who may do what is the owner's per-person choice (D-097, permission_rules): ACTIONS below; defaults: the owner always; a branch manager APO-VIEW for
his own branches (his branch's own sales, stock and need; never a chain figure, supplier, order, price or another branch); everybody else Block
until the owner grants it (a person with no branch then sees the chain); APO-COST defaults to the cost readers (cost_guard.COST_READERS).
Fixed (not configurable): a cashier without a manager role, Guest, Administrator and (once an owner is designated, D-036) a non-owner System
Manager who is no accountant see nothing; a branch-scoped person never makes the chain drafts or the Excel and never sees cost, even with a Grant.
The settings are the owner's alone (PARIS Settings permission level 1, fresh reason, logged before / after, his own session and step-up)."""
import io

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, getdate, nowdate

from paris_erp import auto_po_logic as L
from paris_erp import branch as B
from paris_erp import permission_rules as PR
from paris_erp import settings_read

CASHIER_ROLE = "PARIS Cashier"
# D-097: the actions and their DEFAULT roles. For a person who is not branch-scoped: none (the owner grants them); for a branch-scoped person:
# BRANCH_DEFAULTS, per branch. CHAIN_ONLY actions are never open to a branch-scoped person (branch isolation, fixed).
ACTIONS = {"APO-VIEW": (), "APO-DRAFT": (), "APO-EXCEL": ()}
BRANCH_DEFAULTS = {"APO-VIEW": (B.MANAGER_ROLE,)}
CHAIN_ONLY = ("APO-DRAFT", "APO-EXCEL")
COST_ACTION = "APO-COST"
APPROVE_ACTION = "APO-APPROVE"
APPROVE_DEFAULTS = ()
RUN_EVENT = "auto_po_run"
APPROVED_EVENT = "auto_po_approved"
EXCEL_EVENT = "auto_po_excel"
MARK_FIELD = "paris_auto_po"
_SANCTIONED = set()       # id() of the Purchase Orders _draft is inserting right now (server code only; nothing in a request can name one)


def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(is_owner(user))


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


def _branch_scoped(user):
    """A person bound to branches: restricted (branch.py) with a branch, or holding a PARIS staff role. A restricted person with no branch and no
    staff role (a buyer in the office) is not: the owner's general rule decides for him."""
    from paris_erp.cost_guard import STAFF_ROLES

    if not B.is_restricted(user):
        return False
    return bool(B.user_branches(user)) or bool(set(frappe.get_roles(user)) & set(STAFF_ROLES))


def _cost(user):
    """Price and value: the owner; else D-097 APO-COST (default: the cost readers). Fixed: PARIS branch staff never, whatever their rule."""
    from paris_erp.cost_guard import COST_READERS, STAFF_ROLES

    if _is_owner(user):
        return True
    if _fixed_out(user) or set(frappe.get_roles(user)) & set(STAFF_ROLES) or _branch_scoped(user):
        return False
    return PR.decide(user, COST_ACTION, COST_READERS) == "Grant"


def viewer(user=None, action="APO-VIEW"):
    """{"user", "owner", "chain", "branches", "decision", "fixed", "per_branch", "cost", "defaults"}."""
    user = user or frappe.session.user
    if _is_owner(user):
        return {"user": user, "owner": True, "chain": True, "branches": set(), "decision": "Grant", "fixed": None, "per_branch": {}, "cost": True,
                "defaults": ()}
    fixed = _fixed_out(user)
    scoped = not fixed and _branch_scoped(user)
    if not fixed and scoped and action in CHAIN_ONLY:
        fixed = "NOT_ALLOWED"
    if fixed:
        return {"user": user, "owner": False, "chain": False, "branches": set(), "decision": "Block", "fixed": fixed, "per_branch": {}, "cost": False,
                "defaults": ()}
    if not scoped:
        d = PR.decide(user, action, ACTIONS[action])
        return {"user": user, "owner": False, "chain": d == "Grant", "branches": set(), "decision": d, "fixed": None, "per_branch": {},
                "cost": _cost(user), "defaults": ACTIONS[action]}
    defaults = BRANCH_DEFAULTS.get(action, ())
    per = {b: PR.decide(user, action, defaults, branch=b) for b in sorted(set(B.user_branches(user)))}
    allowed = {b for b, d in per.items() if d == "Grant"}
    d = "Grant" if allowed else ("Ask" if "Ask" in per.values() else "Block")
    return {"user": user, "owner": False, "chain": False, "branches": allowed, "decision": d, "fixed": None, "per_branch": per, "cost": False,
            "defaults": defaults}


def has_permission(action, what, branch=None):
    """The permission gate of every whitelisted call here (D-097 + the fixed rules). Refuses with PermissionError: [COMPANY_FIGURES] (D-036),
    [NOT_ALLOWED] (fixed, Block, a branch that is not his), [ASK_OWNER] (Ask: the request is logged and the owner alerted)."""
    v = viewer(frappe.session.user, action)
    if v["fixed"] == "COMPANY_FIGURES":
        frappe.throw(_("[COMPANY_FIGURES] {0}: the chain's purchase figures are the owner's (D-036).").format(what), frappe.PermissionError, title=_("PARIS"))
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
        frappe.throw(_("[APO_SETUP] The purchase suggestion settings are not valid ({0}); the owner corrects them in PARIS Settings.").format(cstr(e)),
                     frappe.ValidationError, title=_("PARIS"))


def validate_settings(doc, method=None):
    """PARIS Settings validate: the APO fields are the owner's alone (fresh reason, logged before and after through limits.py), with his own
    session and step-up once an owner is designated and the access guard enforces."""
    from paris_erp import limits

    if limits._skip():
        return
    stored = _raw_settings()
    for f, dflt in dict(L.DEFAULTS, apo_weekday=L.DEFAULT_WEEKDAY).items():
        if doc.get(f) in (None, ""):
            doc.set(f, dflt)
    changed = {}
    for f in L.NUMERIC_FIELDS:
        a = L.DEFAULTS[f] if stored.get(f) in (None, "") else stored.get(f)
        if abs(flt(a) - flt(doc.get(f))) > 1e-9:
            changed[f] = [flt(a), flt(doc.get(f))]
    for f in L.TEXT_FIELDS:
        a = cstr(stored.get(f) or (L.DEFAULT_WEEKDAY if f == "apo_weekday" else "")).strip()
        b = cstr(doc.get(f) or "").strip()
        if a != b:
            changed[f] = [a or None, b or None]
    if not changed:
        return
    what = ", ".join(sorted(changed))
    if not _is_owner(frappe.session.user):
        from paris_erp import audit_log

        audit_log.defer("control_change_refused", "PARIS Settings", "PARIS Settings", reason="purchase suggestion settings",
                        details={"control": "purchase suggestion settings", "fields": what, "user": frappe.session.user})
        frappe.throw(_("[OWNER_ONLY] Only the owner changes the purchase suggestion settings ({0}).").format(what), frappe.PermissionError,
                     title=_("PARIS"))
    from paris_erp import access_control as AC
    from paris_erp import audit_log, stepup
    from paris_erp.owner import owner_account

    if owner_account() and AC.mode() == "enforce":
        if not AC._owner_himself():
            AC._refuse_direct("AC-STEPUP", "change of the purchase suggestion settings", why="owner session required")
        if audit_log.auth_method() != "bench" and stepup.needed():
            AC._refuse_direct("AC-STEPUP", "change of the purchase suggestion settings", why="step-up required")
    try:
        cfg = L.norm_settings({f: doc.get(f) for f in L.NUMERIC_FIELDS + L.TEXT_FIELDS})
    except ValueError as e:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)), frappe.ValidationError, title=_("PARIS"))
    for s in cfg["apo_supplier_lead_days"]:
        if not frappe.db.exists("Supplier", s):
            frappe.throw(_("[BAD_PAYLOAD] {0} is not a supplier.").format(s), frappe.ValidationError, title=_("PARIS"))
    wh = cfg["apo_receive_warehouse"]
    if wh and not frappe.db.exists("Warehouse", {"name": wh, "is_group": 0}):
        frappe.throw(_("[BAD_PAYLOAD] {0} is not a warehouse that can receive goods.").format(wh), frappe.ValidationError, title=_("PARIS"))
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


def _transit_warehouses():
    return set(frappe.get_all("Warehouse", filters={"warehouse_type": "Transit", "is_group": 0}, pluck="name"))


def _sales_moves(since, end, warehouses=None):
    return frappe.db.sql(
        """select sle.item_code, sle.warehouse as branch, sle.posting_date as date, sle.actual_qty, sle.voucher_type
           from `tabStock Ledger Entry` sle
           where sle.is_cancelled = 0 and sle.voucher_type in %(v)s and sle.posting_date > %(since)s and sle.posting_date <= %(end)s
             and (%(any_w)s = 1 or sle.warehouse in %(w)s)""",
        {"v": L.SALES, "since": since, "end": end, "any_w": 1 if warehouses is None else 0, "w": tuple(warehouses or [""])}, as_dict=True)


def _pending_pos(codes, since, end, warehouses=None):
    """Submitted POS invoices not yet consolidated (no stock ledger yet): their lines are sales until the closing merges them; once consolidated
    they drop out here and the Sales Invoice's ledger rows count, never twice. A return line (negative) is not counted. codes None = every item."""
    rows = frappe.db.sql(
        """select pii.item_code, pii.warehouse as branch, pi.posting_date as date, pii.stock_qty, pii.qty, pii.conversion_factor
           from `tabPOS Invoice Item` pii
           join `tabPOS Invoice` pi on pi.name = pii.parent and pii.parenttype = 'POS Invoice'
           where pi.docstatus = 1 and ifnull(pi.consolidated_invoice, '') = '' and pi.posting_date <= %(end)s
             and (%(any_i)s = 1 or pii.item_code in %(items)s) and (%(any_w)s = 1 or pii.warehouse in %(w)s)
             and (%(any_s)s = 1 or pi.posting_date > %(since)s)""",
        {"items": tuple(codes or [""]), "end": end, "since": since or end, "w": tuple(warehouses or [""]), "any_i": 1 if codes is None else 0,
         "any_w": 1 if warehouses is None else 0, "any_s": 0 if since else 1}, as_dict=True)
    out = []
    for r in rows:
        q = flt(r.stock_qty) or flt(r.qty) * (flt(r.conversion_factor) or 1)
        if q > 0 and r.branch:
            out.append({"item_code": r.item_code, "branch": r.branch, "date": r.date, "qty": q})
    return out


def _items(codes):
    """{item: {model, item_name, size, colour, season, lead, last_rate}} of the enabled stock items (variants and plain items, not templates)."""
    out = {}
    for part in _chunks(sorted(codes)):
        rows = frappe.get_all("Item", filters={"name": ["in", part], "is_stock_item": 1, "has_variants": 0, "disabled": 0},
                              fields=["name", "item_name", "variant_of", "paris_season", "lead_time_days", "last_purchase_rate", "stock_uom"],
                              limit_page_length=0)
        attrs = {}
        for a in frappe.get_all("Item Variant Attribute", filters={"parent": ["in", [r.name for r in rows] or [""]], "parenttype": "Item"},
                                fields=["parent", "attribute", "attribute_value", "idx"], order_by="parent asc, idx asc", limit_page_length=0):
            attrs.setdefault(a.parent, []).append((a.attribute, a.attribute_value))
        for r in rows:
            size, colour = L.size_colour(attrs.get(r.name, []))
            out[r.name] = {"model": r.variant_of or r.name, "item_name": r.item_name, "size": size, "colour": colour, "season": r.paris_season,
                           "lead": cint(r.lead_time_days), "last_rate": flt(r.last_purchase_rate), "uom": r.stock_uom}
    return out


def _seasons(items):
    names = sorted({i["season"] for i in items.values() if i["season"]})
    return {s.name: (s.start_date, s.end_date) for s in frappe.get_all("PARIS Season", filters={"name": ["in", names or [""]]},
                                                                       fields=["name", "start_date", "end_date"])}


def _reorder(codes=None):
    """{item: (min, max or None)} from the items' reorder rows: min = the sum of the reorder levels, max = min + the sum of the reorder quantities."""
    filters = {"parenttype": "Item"}
    if codes is not None:
        filters["parent"] = ["in", list(codes) or [""]]
    acc = {}
    for r in frappe.get_all("Item Reorder", filters=filters, fields=["parent", "warehouse_reorder_level", "warehouse_reorder_qty"], limit_page_length=0):
        lv, rq = acc.get(r.parent, (0.0, 0.0))
        acc[r.parent] = (lv + flt(r.warehouse_reorder_level), rq + flt(r.warehouse_reorder_qty))
    return {k: (lv, (lv + rq) if rq > 0 else None) for k, (lv, rq) in acc.items()}


def _stock(codes, transit):
    """({item: on hand outside transit}, {item: in transit}) over every warehouse."""
    on_hand, in_transit = {}, {}
    for part in _chunks(codes):
        for b in frappe.get_all("Bin", filters={"item_code": ["in", part], "actual_qty": ["!=", 0]}, fields=["item_code", "warehouse", "actual_qty"],
                                limit_page_length=0):
            tgt = in_transit if b.warehouse in transit else on_hand
            tgt[b.item_code] = tgt.get(b.item_code, 0.0) + flt(b.actual_qty)
    return on_hand, in_transit


def _open_orders(codes):
    """{item: pieces still to receive} on submitted purchase orders that are not closed or completed."""
    out = {}
    for part in _chunks(codes):
        for r in frappe.db.sql(
                """select poi.item_code, sum((poi.qty - ifnull(poi.received_qty, 0)) * ifnull(nullif(poi.conversion_factor, 0), 1)) as q
                   from `tabPurchase Order Item` poi join `tabPurchase Order` po on po.name = poi.parent
                   where po.docstatus = 1 and po.status not in ('Closed', 'Completed', 'Delivered') and poi.qty > ifnull(poi.received_qty, 0)
                     and poi.item_code in %(items)s
                   group by poi.item_code""", {"items": tuple(part)}, as_dict=True):
            out[r.item_code] = max(0.0, flt(r.q))
    return out


def _purchases(codes):
    """The submitted purchases (receipts and invoices, not returns) of these items, newest first: (item, supplier, rate per stock unit)."""
    rows = []
    for part in _chunks(codes):
        rows += frappe.db.sql(
            """select c.item_code, p.supplier, c.rate, c.conversion_factor, p.posting_date, p.posting_time, p.creation
               from `tabPurchase Receipt Item` c join `tabPurchase Receipt` p on p.name = c.parent
               where p.docstatus = 1 and p.is_return = 0 and c.item_code in %(items)s""", {"items": tuple(part)}, as_dict=True)
        rows += frappe.db.sql(
            """select c.item_code, p.supplier, c.rate, c.conversion_factor, p.posting_date, p.posting_time, p.creation
               from `tabPurchase Invoice Item` c join `tabPurchase Invoice` p on p.name = c.parent
               where p.docstatus = 1 and p.is_return = 0 and c.item_code in %(items)s""", {"items": tuple(part)}, as_dict=True)
    rows.sort(key=lambda r: (str(r.posting_date), str(r.posting_time), str(r.creation)), reverse=True)
    return [(r.item_code, r.supplier, flt(r.rate) / (flt(r.conversion_factor) or 1)) for r in rows]


def _suppliers(codes, items):
    """({item: supplier or None}, {item: rate per stock unit}). The supplier: the item's default supplier, else its model's, else the supplier of
    its last purchase; a disabled supplier counts as none. The rate: the last purchase from that supplier, else the item's last purchase rate."""
    models = sorted({items[c]["model"] for c in codes})
    dflt = {}
    for d in frappe.get_all("Item Default", filters={"parenttype": "Item", "parent": ["in", sorted(set(codes) | set(models)) or [""]]},
                            fields=["parent", "default_supplier"], order_by="idx asc", limit_page_length=0):
        if d.default_supplier:
            dflt.setdefault(d.parent, d.default_supplier)
    purchases = _purchases(codes)
    last, rates = {}, {}
    for item, sup, rate in purchases:
        last.setdefault(item, sup)
        rates.setdefault((item, sup), rate)
    named = sorted({s for s in list(dflt.values()) + [p[1] for p in purchases] if s})
    enabled = set(frappe.get_all("Supplier", filters={"name": ["in", named or [""]], "disabled": 0}, pluck="name"))
    sup_of, rate_of = {}, {}
    for c in codes:
        s = dflt.get(c) or dflt.get(items[c]["model"]) or last.get(c)
        s = s if s in enabled else None
        sup_of[c] = s
        rate_of[c] = rates.get((c, s)) or items[c]["last_rate"]
    return sup_of, rate_of


def _f19_dead():
    """The items F19 (dead stock alert) lists as not sold chain-wide, when F19 is on this site; else none (the own rule still applies)."""
    try:
        from paris_erp import dead_stock as DS
    except ImportError:
        return set(), None
    try:
        rows, _notes = DS.compute(DS.branches(), DS.settings(), chain=True)
        return {r["item_code"] for r in rows if r.get("chain") and r.get("reason") == "NO_SALE"}, None
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp purchase suggestions F19", message=cstr(exc)[:300])
        return set(), "APO_F19_UNAVAILABLE"


def compute(cfg, supplier=None):
    """(lines, notes): one line per item (see auto_po_logic), chain-wide."""
    today = _today()
    weeks = cfg["apo_velocity_weeks"]
    since = add_days(today, -max(7 * weeks, cfg["apo_dead_days"]))
    moves = _sales_moves(since, today)
    pending = _pending_pos(None, None, today)
    reorder = _reorder()
    items = _items({m.item_code for m in moves} | {p["item_code"] for p in pending} | set(reorder))
    if not items:
        return [], []
    codes = sorted(items)
    s = L.sales([m for m in moves if m.item_code in items], [p for p in pending if p["item_code"] in items], today, weeks)
    on_hand, in_transit = _stock(codes, _transit_warehouses())
    for p in pending:
        if p["item_code"] in items:
            on_hand[p["item_code"]] = on_hand.get(p["item_code"], 0.0) - p["qty"]
    orders = _open_orders(codes)
    sup_of, rate_of = _suppliers(codes, items)
    seasons = _seasons(items)
    dead, note = _f19_dead()
    lines = []
    for c in codes:
        it = items[c]
        if supplier and sup_of[c] != supplier:
            continue
        win = seasons.get(it["season"]) or (None, None)
        mn, mx = reorder.get(c, (0, None))
        lines.append(L.suggest({"item_code": c, "model": it["model"], "item_name": it["item_name"], "size": it["size"], "colour": it["colour"],
                                "supplier": sup_of[c], "item_lead_days": it["lead"], "season": it["season"], "season_start": win[0],
                                "season_end": win[1], "min_qty": mn, "max_qty": mx, "sold": s["chain"].get(c, 0), "last_sale": s["last_sale"].get(c),
                                "on_hand": on_hand.get(c, 0), "in_transit": in_transit.get(c, 0), "on_order": orders.get(c, 0), "rate": rate_of[c],
                                "uom": it["uom"]}, cfg, today, dead_items=dead))
        lines[-1]["uom"] = it["uom"]
    lines.sort(key=L._key)
    return lines, [note] if note else []


def branch_data(scope, cfg):
    """A branch-scoped person's rows: his branches' own sales and stock (pending POS pieces counted as sold and taken off the stock)."""
    today = _today()
    weeks = cfg["apo_velocity_weeks"]
    since = add_days(today, -7 * weeks)
    moves = _sales_moves(since, today, warehouses=scope)
    pending = _pending_pos(None, since, today, warehouses=scope)
    s = L.sales(moves, pending, today, weeks)
    items = _items({k[0] for k in s["by_branch"]})
    stock = {}
    for part in _chunks(sorted(items)):
        for b in frappe.get_all("Bin", filters={"item_code": ["in", part], "warehouse": ["in", list(scope)]}, fields=["item_code", "warehouse", "actual_qty"],
                                limit_page_length=0):
            stock[(b.item_code, b.warehouse)] = flt(b.actual_qty)
    for p in pending:
        k = (p["item_code"], p["branch"])
        stock[k] = stock.get(k, 0.0) - p["qty"]
    rows = []
    for (c, br), sold in s["by_branch"].items():
        if c in items and br in scope:
            it = items[c]
            rows.append({"item_code": c, "model": it["model"], "size": it["size"], "colour": it["colour"], "branch": br, "sold": sold,
                         "on_hand": max(0.0, stock.get((c, br), 0.0))})
    return L.branch_rows(rows, cfg)


def open_drafts(suppliers=None):
    """{supplier: [names]} of the PARIS drafts not yet approved (docstatus 0), oldest first."""
    filters = {"docstatus": 0, MARK_FIELD: ["is", "set"]}
    if suppliers is not None:
        filters["supplier"] = ["in", list(suppliers) or [""]]
    out = {}
    for r in frappe.get_all("Purchase Order", filters=filters, fields=["name", "supplier"], order_by="creation asc", limit_page_length=0):
        out.setdefault(r.supplier, []).append(r.name)
    return out


def _scalars(**args):
    out = []
    for name, v in args.items():
        try:
            out.append(L.scalar_arg(v))
        except ValueError:
            frappe.throw(_("[BAD_PAYLOAD] {0} must be plain text.").format(name), frappe.ValidationError, title=_("PARIS"))
    return out


def kind_for(day=None):
    """The automatic run of that day (weekly / daily / None) under the owner's settings."""
    return L.run_kind(getdate(day) if day else _today(), settings())


def _labels(cost):
    return dict(L.LABELS_AR, **(L.COST_LABELS_AR if cost else {}))


# ---------------------------------------------------------------- the screen (API)
@frappe.whitelist()
def get_suggestions(supplier=None, branch=None):
    """The purchase suggestions (اقتراحات أوامر الشراء): the chain lines for a chain reader, his branch's rows for a branch-scoped person."""
    v = has_permission("APO-VIEW", _("Seeing the purchase suggestions"))
    supplier, branch = _scalars(supplier=supplier, branch=branch)
    cfg = settings()
    today = _today()
    if not v["chain"] or branch:
        scope = sorted(set(branches()) & set(v["branches"])) if not v["chain"] else branches()
        if branch:
            if branch not in scope:
                frappe.throw(_("[NOT_ALLOWED] Seeing the purchase suggestions: branch {0} is not one of yours.").format(branch), frappe.PermissionError,
                             title=_("PARIS"))
            scope = [branch]
        return {"branch_rows": branch_data(scope, cfg), "scope": scope, "day": str(today), "labels": L.LABELS_AR,
                "settings": {k: cfg[k] for k in ("apo_velocity_weeks", "apo_cover_weeks")}}
    lines, notes = compute(cfg, supplier=supplier)
    summary = {}
    for x in lines:
        if x["suggested"] > 0 and x["supplier"]:
            s = summary.setdefault(x["supplier"], {"supplier": x["supplier"], "lines": 0, "qty": 0, "at_reorder_point": 0, "amount": 0.0})
            s["lines"] += 1
            s["qty"] += x["suggested"]
            s["at_reorder_point"] += 1 if x["at_reorder_point"] else 0
            s["amount"] = round(s["amount"] + flt(x["amount"]), 2)
    sums = [s if v["cost"] else {k: s[k] for k in s if k != "amount"} for s in summary.values()]
    return {"lines": L.view_lines(lines, v["cost"]), "suppliers": sums, "drafts": open_drafts(),
            "unassigned": [x["item_code"] for x in lines if x["no_supplier"] and x["suggested"] > 0], "scope": "chain", "day": str(today),
            "next_run": kind_for(today), "notes": notes, "labels": _labels(v["cost"]),
            "settings": {k: cfg[k] for k in L.NUMERIC_FIELDS + ("apo_weekday",)}}


def _receive_warehouse(cfg):
    wh = cfg["apo_receive_warehouse"] or frappe.db.get_single_value("Stock Settings", "default_warehouse")
    if not wh or not frappe.db.exists("Warehouse", {"name": wh, "is_group": 0}):
        whs = branches()
        wh = whs[0] if whs else None
    if not wh:
        frappe.throw(_("[APO_SETUP] No warehouse receives the purchase orders: the owner sets one in PARIS Settings."), frappe.ValidationError,
                     title=_("PARIS"))
    return wh, frappe.db.get_value("Warehouse", wh, "company")


def _draft(supplier, lines, mark, cfg):
    """One DRAFT Purchase Order for this supplier (the PARIS rules decided who may ask for it; ERPNext's own rights are not the gate here)."""
    wh, company = _receive_warehouse(cfg)
    today = _today()
    due = add_days(today, max([x["lead_days"] for x in lines] + [0]))
    po = frappe.get_doc({"doctype": "Purchase Order", "supplier": supplier, "company": company, "transaction_date": str(today),
                         "schedule_date": str(due), "set_warehouse": wh, MARK_FIELD: mark,
                         "items": [{"item_code": x["item_code"], "qty": x["suggested"], "uom": x.get("uom"), "stock_uom": x.get("uom"),
                                    "conversion_factor": 1, "rate": x["rate"], "price_list_rate": x["rate"], "warehouse": wh,
                                    "schedule_date": str(due)} for x in lines]})
    po.flags.ignore_permissions = True
    _SANCTIONED.add(id(po))
    try:
        po.insert()
    finally:
        _SANCTIONED.discard(id(po))
    return po.name


def _make(kind, day, cfg, supplier=None):
    """Drafts of this run: {"drafts": [{supplier, purchase_order, lines}], "skipped": [{supplier, why}], "unassigned": [items]}."""
    lines, notes = compute(cfg, supplier=supplier)
    plan = L.draft_plan(lines, kind)
    mark = f"{kind}:{day}"
    drafts, skipped = [], []
    for sup, sel in plan.items():
        frappe.db.sql("select name from `tabSupplier` where name = %s for update", (sup,))      # one draft at a time per supplier
        if open_drafts([sup]).get(sup):
            skipped.append({"supplier": sup, "why": "DRAFT_EXISTS"})
            continue
        try:
            frappe.db.savepoint("paris_auto_po_draft")
            name = _draft(sup, sel, mark, cfg)
            drafts.append({"supplier": sup, "purchase_order": name, "lines": len(sel)})
        except Exception as exc:  # noqa: BLE001
            frappe.db.rollback(save_point="paris_auto_po_draft")
            frappe.log_error(title="paris_erp purchase suggestion draft", message=f"{sup}: {cstr(exc)[:300]}")
            skipped.append({"supplier": sup, "why": "FAILED"})
    unassigned = [x["item_code"] for x in lines if x["no_supplier"] and x["suggested"] > 0 and (kind != "daily" or x["at_reorder_point"])]
    return {"drafts": drafts, "skipped": skipped, "unassigned": unassigned, "notes": notes}


@frappe.whitelist(methods=["POST"])
def make_drafts(supplier=None):
    """Drafts now (the same as the weekly run), per supplier with a suggestion; an open PARIS draft of a supplier is never duplicated."""
    has_permission("APO-DRAFT", _("Making purchase order drafts from the suggestions"))
    (supplier,) = _scalars(supplier=supplier)
    from paris_erp import audit_log

    day = _today()
    out = _make("manual", day, settings(), supplier=supplier)
    audit_log.log(RUN_EVENT, None, None, reason=f"manual:{day}", details={"kind": "manual", "by": frappe.session.user, "supplier": supplier,
                                                                          "drafts": [d["purchase_order"] for d in out["drafts"]],
                                                                          "skipped": out["skipped"]})
    return out


def _alert_owner(kind, day):
    from paris_erp.owner import owner_account

    owner = owner_account() or "Administrator"
    msg = L.owner_message(kind, day)
    try:
        frappe.db.savepoint("paris_auto_po_alert")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "subject": frappe.utils.escape_html(msg)[:140]})
        n.flags.ignore_permissions = True
        n.insert()
        phone = frappe.db.get_value("User", owner, "mobile_no") or "(no phone on file)"
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": owner, "message": msg[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
        return m.name
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_auto_po_alert")
        frappe.log_error(title="paris_erp purchase suggestion owner alert", message=cstr(exc)[:300])
        return None


def run_auto(kind, day=None):
    """The automatic run (weekly / daily) of that day, once: the drafts, then (when any) the owner's alert. None when it already ran."""
    from paris_erp import audit_log

    if kind not in ("weekly", "daily"):
        raise ValueError("unknown run")
    day = getdate(day) if day else _today()
    key = f"{kind}:{day}"
    if frappe.db.exists("PARIS Audit Log", {"event": RUN_EVENT, "reason": key}):
        return None
    out = _make(kind, day, settings())
    out["whatsapp"] = _alert_owner(kind, day) if out["drafts"] else None
    audit_log.log(RUN_EVENT, None, None, reason=key, details={"kind": kind, "drafts": [d["purchase_order"] for d in out["drafts"]],
                                                              "skipped": out["skipped"], "whatsapp": out["whatsapp"]})
    return out


def scheduled_daily():
    try:
        kind = kind_for()
        if kind:
            run_auto(kind)
        frappe.db.commit()  # nosemgrep: the scheduler's own transaction
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="paris_erp purchase suggestions daily", message=cstr(exc)[:300])


# ---------------------------------------------------------------- the Excel
def _sheet_title(name, used):
    t = "".join(ch for ch in cstr(name) if ch not in "[]:*?/\\")[:28] or "-"
    base, n = t, 2
    while t in used:
        t = f"{base[:25]} {n}"
        n += 1
    used.add(t)
    return t


def _po_lines(po_name, cfg):
    po = frappe.get_doc("Purchase Order", po_name)
    live = {x["item_code"]: x for x in compute(cfg, supplier=po.supplier)[0]}
    items = _items({r.item_code for r in po.items})
    out = []
    for r in po.items:
        base = dict(live.get(r.item_code) or {"item_code": r.item_code, **{k: (items.get(r.item_code) or {}).get(k) for k in ("model", "item_name", "size", "colour")}})
        q = flt(r.stock_qty) or flt(r.qty) * (flt(r.conversion_factor) or 1)
        rate = flt(r.rate) / (flt(r.conversion_factor) or 1)
        base.update({"suggested": int(q) if q == int(q) else q, "rate": rate, "amount": round(rate * q, 2)})
        out.append(base)
    return po.supplier, out


@frappe.whitelist()
def download_excel(supplier=None, purchase_order=None):
    """The order per supplier as Excel (Arabic, right to left): from the live suggestions (one sheet per supplier), or from one PARIS order (its
    lines as the owner edited them). Price and value only for a reader allowed to see cost."""
    v = has_permission("APO-EXCEL", _("Downloading the purchase order Excel"))
    supplier, purchase_order = _scalars(supplier=supplier, purchase_order=purchase_order)
    from openpyxl import Workbook
    from openpyxl.styles import Font

    from paris_erp import audit_log

    cfg = settings()
    today = _today()
    sheets = []
    if purchase_order:
        if not frappe.db.get_value("Purchase Order", purchase_order, MARK_FIELD):
            frappe.throw(_("[BAD_PAYLOAD] {0} is not a PARIS suggested purchase order.").format(purchase_order), frappe.ValidationError, title=_("PARIS"))
        sup, lines = _po_lines(purchase_order, cfg)
        sheets.append((sup, lines, _("أمر الشراء {0}").format(purchase_order)))
    else:
        lines, _notes = compute(cfg, supplier=supplier)
        by = {}
        for x in lines:
            if x["suggested"] > 0 and x["supplier"]:
                by.setdefault(x["supplier"], []).append(x)
        sups = [supplier] if supplier else sorted(by)
        sheets = [(s, by.get(s, []), None) for s in sups] or [("-", [], None)]
    wb = Workbook()
    wb.remove(wb.active)
    used = set()
    for sup, lines, source in sheets:
        title, header, rows, total = L.excel_table(sup, lines, v["cost"], today, cfg, source=source)
        ws = wb.create_sheet(_sheet_title(sup, used))
        ws.sheet_view.rightToLeft = True
        for t in title:
            ws.append([t])
        ws["A1"].font = Font(bold=True, size=14)
        ws.append(header)
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
        for r in rows:
            ws.append(r)
        ws.append(total)
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
        for i, h in enumerate(header, 1):
            ws.column_dimensions[ws.cell(row=len(title) + 1, column=i).column_letter].width = max(10, len(h) + 4)
    buf = io.BytesIO()
    wb.save(buf)
    audit_log.log(EXCEL_EVENT, "Purchase Order" if purchase_order else None, purchase_order, reason=None,
                  details={"suppliers": [s for s, _l, _x in sheets], "cost": bool(v["cost"])})
    safe = "".join(ch if ch.isalnum() else "-" for ch in cstr(sheets[0][0] if len(sheets) == 1 else "all"))[:40]
    frappe.response["filename"] = f"PARIS-PO-{safe}-{today}.xlsx"
    frappe.response["filecontent"] = buf.getvalue()
    frappe.response["type"] = "binary"


# ---------------------------------------------------------------- the PARIS draft: its mark and its approval
def validate_purchase_order(doc, method=None):
    """The mark is set only by the server when it drafts (and kept by the amendment of a marked order); never added, changed or removed by hand,
    so an order never leaves the owner's approval by losing it, and nobody makes an order look like a PARIS suggestion."""
    mark = doc.get(MARK_FIELD) or None
    is_new = doc.is_new()
    db_mark = None if is_new else frappe.db.get_value("Purchase Order", doc.name, MARK_FIELD)
    amended = frappe.db.get_value("Purchase Order", doc.amended_from, MARK_FIELD) if is_new and doc.get("amended_from") else None
    if not (mark or db_mark or amended):
        return
    problem = L.mark_problem(is_new=is_new, sanctioned=id(doc) in _SANCTIONED, mark=mark, db_mark=db_mark, amended_mark=amended)
    if problem:
        from paris_erp import audit_log

        audit_log.defer("control_change_refused", "Purchase Order", doc.name, reason="PARIS purchase suggestion mark",
                        details={"control": MARK_FIELD, "before": db_mark, "after": mark, "user": frappe.session.user})
        frappe.throw(_("[APO_MARK] The PARIS suggestion mark of a purchase order is set by the server only; it cannot be added, changed or removed."),
                     frappe.ValidationError, title=_("PARIS"))


def before_submit_purchase_order(doc, method=None):
    """Approving (submitting) a PARIS draft is the owner's (D-097 APO-APPROVE; default: the owner only). Logged."""
    mark = frappe.db.get_value("Purchase Order", doc.name, MARK_FIELD) if not doc.is_new() else None
    mark = mark or doc.get(MARK_FIELD)
    if not mark:
        return
    PR.require(APPROVE_ACTION, APPROVE_DEFAULTS, _("Approving a PARIS suggested purchase order"), reference=("Purchase Order", doc.name))
    # T29b (RF29 t1, D-032 (4)): four eyes. The person who made the draft (its owner, the approvals inbox's "who asked") does not approve it,
    # even with the owner's APO-APPROVE grant; the owner approves every draft, his own included (as expenses.approve). The scheduler's drafts
    # are made by Administrator, so any granted person may approve them. Kept stricter until Michael decides otherwise (open question in T29b).
    from paris_erp.owner import is_owner, owner_account, same_user

    user = frappe.session.user
    owner_view = bool(is_owner(user)) or (user == "Administrator" and not owner_account())
    creator = frappe.db.get_value("Purchase Order", doc.name, "owner") if not doc.is_new() else None      # the stored creator, not the form's
    if not owner_view and (same_user(doc.owner, user) or same_user(creator, user)):
        from paris_erp import audit_log

        audit_log.defer("permission_refused", "Purchase Order", doc.name, reason="FOUR_EYES",
                        details={"action": APPROVE_ACTION, "user": user, "rule": "the creator of a PARIS draft does not approve it"})
        frappe.throw(_("[FOUR_EYES] The person who made a PARIS purchase order draft does not approve it: another person or the owner must."),
                     frappe.PermissionError, title=_("PARIS permissions"))
    from paris_erp import audit_log

    audit_log.log(APPROVED_EVENT, "Purchase Order", doc.name, reason=mark, details={"supplier": doc.supplier, "mark": mark,
                                                                                    "lines": [[r.item_code, flt(r.qty)] for r in doc.items]})
