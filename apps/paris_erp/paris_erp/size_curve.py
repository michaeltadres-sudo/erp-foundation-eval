"""F23 SIZE CURVE PER BRANCH (owner decision D-085). The rules are in size_curve_logic.py; this is the Frappe side. Read-only: nothing here
writes a document, moves stock or changes a price.

- get_curve: per category (Item Group) / season (Item.paris_season), per branch and size (or colour, or size / colour), what the branch had
  (opening + received + transfers in - transfers out) and what it sold, the shares, the size that ran out early while the others kept selling,
  the size left over. Size and colour come from the variant's Item Variant Attributes (attribute names with the owner's size / colour words).
  The movements are the Stock Ledger (sales invoices, POS / delivery notes, returns, purchase receipts / invoices, stock entries, stock
  reconciliations) of the branches' warehouses (a branch = the warehouse of an enabled POS Profile, as in branch.py).
- get_split: the suggested split by branch of a new Purchase Receipt, from each branch's demand for the same category / season / size (sales
  plus the sales a stock-out probably cost). A proposal only.
- approve_split: the owner (or a person he allows for the whole chain) turns the split into ordinary D-075 DRAFT transfers, one per branch, made
  by D-075's own stock_transfer.make_draft_transfer. THIS BASE HAS NO D-075 make_draft_transfer: the call is refused with [NOT_AVAILABLE]
  and nothing is written. Even once D-075 (paris-f-transfer-suggest) is merged, make_draft_transfer drafts only from a BRANCH (the warehouse
  of an enabled POS Profile) to a branch, so a receipt into a central warehouse (the usual case) is refused here with [SZC_SOURCE] before any
  draft is made (Fable review finding 5; the split flags it: transfer source_is_branch false, plan note SZC_SOURCE_NOT_BRANCH). A merge note
  for D-075: such a split needs the receiving keeper's flow or a branch as the source. The D-075 rules (the sending keeper submits, the
  receiving branch confirms) are not touched. One approval per receipt (recorded in the PARIS Audit Log); a plan that changed since the
  owner looked at it (its hash) is refused.
- demand_for_purchase: the same demand as shares, for the purchase suggestions (F22, not on this base): a server-side read.

Who may do what is the owner's per-person choice (D-097, permission_rules): ACTIONS below. Defaults: the owner always; a branch manager SZC-VIEW
for his own branches; a holder of the chain-wide stock grant (D-075 part 2, when that is on the site) everything; everybody else Block. Fixed
(not configurable): a cashier without a manager role, Guest, and (once an owner is designated, D-036) Administrator and a non-owner System
Manager who is no accountant see nothing ([COMPANY_FIGURES]); a branch-scoped person sees only his branches (the other branches' movements are
not even read) and never the chain rows, the split or the approval. No cost, price, value or margin is read or shown (D-095 (2)).
The settings are the owner's alone (SZC-SETTINGS is not delegable): validate_settings."""
import re

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, getdate, nowdate

from paris_erp import branch as B
from paris_erp import permission_rules as PR
from paris_erp import settings_read
from paris_erp import size_curve_logic as L

CASHIER_ROLE = "PARIS Cashier"
# D-097: the actions of this feature and their DEFAULT roles for a branch-scoped person (per branch). A person who is not branch-scoped has no
# default (Block) unless he holds the chain-wide stock grant; the owner is always Grant. SZC-SETTINGS is the owner's alone and is not listed.
ACTIONS = {"SZC-VIEW": (B.MANAGER_ROLE,), "SZC-SPLIT": (), "SZC-APPROVE": ()}
CHAIN_ONLY = ("SZC-SPLIT", "SZC-APPROVE")
ITEM_PAGE = 5000            # items are read in pages of this size (Fable review finding 6: a big category is paged, not refused)
MAX_ITEMS = 200000          # a selection above this is refused ([SZC_TOO_BIG]): choose a category, a season or a model
MAX_DAYS = 731
APPROVED_EVENT = "size_split_approved"


def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(is_owner(user))


# ---------------------------------------------------------------- who
def _holder(user):
    """A holder of the chain-wide stock grant (D-075 part 2). That grant is not on this base: then nobody is a holder."""
    reader = getattr(B, "chain_stock_reader", None)
    return bool(reader and reader(user))


def _defaults(user, action, restricted):
    if _holder(user):
        return tuple(frappe.get_roles(user))       # a holder is Grant by default (the owner can still Ask / Block him)
    return ACTIONS[action] if restricted else ()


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


def viewer(user=None, action="SZC-VIEW"):
    """{"user", "owner", "chain", "branches", "decision", "fixed", "ask_branch"}: chain = every branch; branches = the branches a branch-scoped
    person may see for this action; decision = the D-097 decision (for a branch-scoped person: Grant when one of his branches is)."""
    user = user or frappe.session.user
    if _is_owner(user):
        return {"user": user, "owner": True, "chain": True, "branches": set(), "decision": "Grant", "fixed": None, "ask_branch": None}
    fixed = _fixed_out(user)
    if fixed:
        return {"user": user, "owner": False, "chain": False, "branches": set(), "decision": "Block", "fixed": fixed, "ask_branch": None}
    restricted = B.is_restricted(user) and not _holder(user)
    defaults = _defaults(user, action, restricted)
    if not restricted:
        d = PR.decide(user, action, defaults)
        return {"user": user, "owner": False, "chain": d == "Grant", "branches": set(), "decision": d, "fixed": None, "ask_branch": None,
                "defaults": defaults}
    mine = set(B.user_branches(user))
    decisions = {b: PR.decide(user, action, defaults, branch=b) for b in sorted(mine)}
    allowed = {b for b, d in decisions.items() if d == "Grant"}
    asks = sorted(b for b, d in decisions.items() if d == "Ask")
    d = "Grant" if allowed else ("Ask" if asks else "Block")
    return {"user": user, "owner": False, "chain": False, "branches": allowed, "decision": d, "fixed": None, "ask_branch": asks[0] if asks else None,
            "defaults": defaults}


def has_permission(action, what, chain_only=False):
    """The permission gate of every whitelisted call of this feature (D-097 + the fixed rules above). Refuses with PermissionError:
    [COMPANY_FIGURES] (D-036), [NOT_ALLOWED] (a fixed refusal, Block, or a branch-scoped person asking for the chain), [ASK_OWNER] (Ask: the owner
    is alerted). Returns the viewer."""
    v = viewer(frappe.session.user, action)
    if v["fixed"] == "COMPANY_FIGURES":
        frappe.throw(_("[COMPANY_FIGURES] {0}: the chain's stock and sales are the owner's (D-036).").format(what), frappe.PermissionError, title=_("PARIS"))
    if v["fixed"]:
        frappe.throw(_("[NOT_ALLOWED] {0}: you do not have this permission.").format(what), frappe.PermissionError, title=_("PARIS"))
    if v["chain"] or (v["branches"] and not chain_only):
        return v
    if v["decision"] != "Grant":
        # Ask: [ASK_OWNER], logged and the owner alerted; Block: [NOT_ALLOWED] (permission_rules)
        PR.require(action, v.get("defaults", ()), what, branch=v.get("ask_branch"))
    frappe.throw(_("[NOT_ALLOWED] {0}: this needs the whole chain (the owner, or a person he allows for every branch).").format(what) if chain_only else
                 _("[NOT_ALLOWED] {0}: you have no branch.").format(what), frappe.PermissionError, title=_("PARIS"))


# ---------------------------------------------------------------- the owner's settings
def _raw_settings():
    return {f: settings_read.raw(f) for f in L.NUMERIC_FIELDS + L.TEXT_FIELDS}


def settings():
    """The settings in force (a missing row is the default). A damaged value raises [SZC_SETUP]: nothing runs on nonsense."""
    try:
        return L.norm_settings(_raw_settings())
    except ValueError as e:
        frappe.throw(_("[SZC_SETUP] The size curve settings are not valid ({0}); the owner corrects them in PARIS Settings.").format(cstr(e)),
                     frappe.ValidationError, title=_("PARIS"))


def validate_settings(doc, method=None):
    """PARIS Settings validate: the SZC fields are the owner's alone (a fresh reason, logged before and after through limits.py), with his own
    session and step-up once an owner is designated and the access guard enforces (like the other owner settings)."""
    from paris_erp import limits

    if limits._skip():
        return
    stored = _raw_settings()
    for f, dflt in L.DEFAULTS.items():
        if doc.get(f) in (None, ""):
            doc.set(f, dflt)          # a blank number is the default, never a stored 0 (frappe reads a missing numeric row as 0)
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

        audit_log.defer("control_change_refused", "PARIS Settings", "PARIS Settings", reason="size curve settings",
                        details={"control": "size curve settings", "fields": what, "user": frappe.session.user})
        frappe.throw(_("[OWNER_ONLY] Only the owner changes the size curve settings ({0}).").format(what), frappe.PermissionError, title=_("PARIS"))
    from paris_erp import access_control as AC
    from paris_erp import audit_log, stepup
    from paris_erp.owner import owner_account

    if owner_account() and AC.mode() == "enforce":
        if not AC._owner_himself():
            AC._refuse_direct("AC-STEPUP", "change of the size curve settings", why="owner session required")
        if audit_log.auth_method() != "bench" and stepup.needed():
            AC._refuse_direct("AC-STEPUP", "change of the size curve settings", why="step-up required")
    try:
        cfg = L.norm_settings({f: doc.get(f) for f in L.NUMERIC_FIELDS + L.TEXT_FIELDS})
    except ValueError as e:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)), frappe.ValidationError, title=_("PARIS"))
    for wh in cfg["szc_excluded_branches"]:
        if not frappe.db.exists("Warehouse", wh):
            frappe.throw(_("[BAD_PAYLOAD] Excluded branch {0} is not a warehouse.").format(wh), frappe.ValidationError, title=_("PARIS"))
    info = doc.flags.get("paris_limit_change")
    if info:
        info["changes"].update(changed)            # one logged change with the other limits of this save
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


def _group_tree(name):
    """The Item Group and every group under it (the nested set lft / rgt), or [] for an unknown group."""
    g = frappe.db.get_value("Item Group", name, ["lft", "rgt"], as_dict=True)
    if not g:
        return []
    return sorted(frappe.get_all("Item Group", filters={"lft": [">=", g.lft], "rgt": ["<=", g.rgt]}, pluck="name", limit_page_length=0))


def _items(cfg, item_group=None, season=None, model=None, codes=None):
    """{item_code: {group, season, size, colour, model}} of the stock items asked for (variants; templates hold no stock), and the size order.
    Disabled items are included: an old season's disabled variants keep their history (Fable review finding 6). One category (text) means
    that Item Group and every group under it, shown under the category asked for; a list (the split's receipt lines) is matched exactly."""
    filters = {"is_stock_item": 1, "has_variants": 0}
    rollup = None
    if item_group:
        if isinstance(item_group, (list, tuple, set)):
            filters["item_group"] = ["in", sorted(item_group)]
        else:
            tree = _group_tree(item_group)
            if not tree:
                return {}, {}
            filters["item_group"] = ["in", tree]
            rollup = item_group
    if season:
        filters["paris_season"] = season
    if model:
        filters["variant_of"] = model
    if codes is not None:
        filters["name"] = ["in", sorted(codes) or [""]]
    rows, offset = [], 0
    while True:
        page = frappe.get_all("Item", filters=filters, fields=["name", "item_group", "variant_of", "paris_season"], order_by="name asc",
                              limit_start=offset, limit_page_length=ITEM_PAGE)
        rows += page
        if len(rows) > MAX_ITEMS:
            frappe.throw(_("[SZC_TOO_BIG] More than {0} items: choose a category, a season or a model.").format(MAX_ITEMS), frappe.ValidationError, title=_("PARIS"))
        if len(page) < ITEM_PAGE:
            break
        offset += ITEM_PAGE
    attrs = {}
    for part in _chunks([r.name for r in rows]):
        for a in frappe.get_all("Item Variant Attribute", filters={"parent": ["in", part], "parenttype": "Item"},
                                fields=["parent", "attribute", "attribute_value", "idx"], order_by="parent asc, idx asc", limit_page_length=0):
            attrs.setdefault(a.parent, []).append((a.attribute, a.attribute_value))
    items, size_attrs = {}, set()
    for r in rows:
        size, colour = L.size_colour(attrs.get(r.name, []), cfg["szc_size_attributes"], cfg["szc_colour_attributes"])
        for name, _value in attrs.get(r.name, []):
            if any(k in str(name).casefold() for k in cfg["szc_size_attributes"]):
                size_attrs.add(name)
        items[r.name] = {"group": rollup or r.item_group or "", "season": r.paris_season or "", "size": size, "colour": colour,
                         "model": r.variant_of or r.name}
    order = {}
    if size_attrs:
        for v in frappe.get_all("Item Attribute Value", filters={"parent": ["in", sorted(size_attrs)]}, fields=["parent", "attribute_value", "idx"],
                                order_by="parent asc, idx asc", limit_page_length=0):
            order.setdefault(v.attribute_value, v.idx)
    return items, order


def _movements(codes, whs, end):
    """The Stock Ledger of these items in these warehouses up to the end of the period (every row before it gives the opening balance)."""
    out = []
    if not codes or not whs:
        return out
    for part in _chunks(sorted(codes)):
        out += frappe.db.sql(
            """select sle.item_code, sle.warehouse as branch, sle.posting_date as date, sle.posting_time, sle.creation, sle.actual_qty,
                      sle.qty_after_transaction as qty_after, sle.voucher_type, se.purpose
               from `tabStock Ledger Entry` sle
               left join `tabStock Entry` se on sle.voucher_type = 'Stock Entry' and se.name = sle.voucher_no
               where sle.is_cancelled = 0 and sle.item_code in %(items)s and sle.warehouse in %(w)s and sle.posting_date <= %(end)s""",
            {"items": tuple(part), "w": tuple(whs), "end": end}, as_dict=True)
    for r in out:
        r["seq"] = _seq(r)
    return out + _pending_pos(codes, whs, end)


def _seq(r):
    t = r.posting_time
    secs = int(t.total_seconds()) if hasattr(t, "total_seconds") else 0
    return f"{secs:06d} {r.creation}"            # the time of day, zero-padded so that 9:00 sorts before 18:00


def _pending_pos(codes, whs, end):
    """Submitted POS Invoices not yet consolidated: ERPNext 16 writes their stock ledger only when the POS closing merges them into a Sales
    Invoice (Fable review finding 8). Their lines are sales until then; once consolidated they drop out here and the Sales Invoice's ledger
    rows count (size_curve_logic.pending_pos_movements): never twice."""
    rows = []
    if not codes or not whs:
        return rows
    for part in _chunks(sorted(codes)):
        rows += frappe.db.sql(
            """select pii.item_code, pii.warehouse as branch, pi.posting_date as date, pi.posting_time, pi.creation, pii.stock_qty, pii.qty,
                      pii.conversion_factor, pi.consolidated_invoice, pi.update_stock
               from `tabPOS Invoice Item` pii
               join `tabPOS Invoice` pi on pi.name = pii.parent and pii.parenttype = 'POS Invoice'
               where pi.docstatus = 1 and ifnull(pi.consolidated_invoice, '') = '' and pii.item_code in %(items)s and pii.warehouse in %(w)s
                 and pi.posting_date <= %(end)s""",
            {"items": tuple(part), "w": tuple(whs), "end": end}, as_dict=True)
    for r in rows:
        r["seq"] = _seq(r)
        if not flt(r.stock_qty):
            r["stock_qty"] = flt(r.qty) * (flt(r.conversion_factor) or 1)
    return L.pending_pos_movements(rows)


def _today():
    """The stock date: the site's date, the one the stock ledger is posted in (not the PARIS deadline clock)."""
    return getdate(nowdate())


def _period(cfg, season=None, from_date=None, to_date=None):
    today = _today()
    s_start = s_end = None
    if season:
        sd = frappe.db.get_value("PARIS Season", season, ["start_date", "end_date"], as_dict=True)
        if not sd:
            frappe.throw(_("[BAD_PAYLOAD] Unknown season {0}.").format(season), frappe.ValidationError, title=_("PARIS"))
        s_start, s_end = sd.start_date, sd.end_date
    try:
        start = getdate(from_date) if from_date else (getdate(s_start) if s_start else add_days(today, -7 * cfg["szc_weeks"]))
        end = getdate(to_date) if to_date else (min(getdate(s_end), today) if s_end else today)
    except Exception:  # noqa: BLE001
        frappe.throw(_("[BAD_PAYLOAD] A date is not valid."), frappe.ValidationError, title=_("PARIS"))
    if end < start or (end - start).days > MAX_DAYS:
        frappe.throw(_("[BAD_PAYLOAD] The period must end after it starts and be at most two years."), frappe.ValidationError, title=_("PARIS"))
    return getdate(start), getdate(end)


def compute_curve(scope, cfg, start, end, dim="size", chain=False, item_group=None, season=None, model=None):
    items, order = _items(cfg, item_group=item_group, season=season, model=model)
    rows = _movements(list(items), scope, end)
    out = L.curve(rows, items, start, end, dim=dim, leftover_ratio=cfg["szc_leftover_ratio"], size_order=order)
    if chain:
        out += L.curve(rows, items, start, end, dim=dim, leftover_ratio=cfg["szc_leftover_ratio"], chain=True, size_order=order)
    return out


# ---------------------------------------------------------------- the owner's screen (API)
@frappe.whitelist()
def get_curve(item_group=None, season=None, model=None, branch=None, from_date=None, to_date=None, dim="size", chain=0):
    """The size curve (منحنى المقاسات): rows per branch, category, season and size (dim "colour": per colour; "size_colour": both)."""
    v = has_permission("SZC-VIEW", _("Seeing the size curve"))
    item_group, season, model, branch = _scalars(item_group=item_group, season=season, model=model, branch=branch)
    if dim not in L.DIMS:
        frappe.throw(_("[BAD_PAYLOAD] dim is size, colour or size_colour."), frappe.ValidationError, title=_("PARIS"))
    chain = bool(cint(chain))
    whs = branches()
    scope = whs if v["chain"] else sorted(set(whs) & set(v["branches"]))
    if branch:
        if branch not in scope:
            frappe.throw(_("[NOT_ALLOWED] Seeing the size curve: branch {0} is not one of yours.").format(branch), frappe.PermissionError, title=_("PARIS"))
        scope = [branch]
    if chain and (not v["chain"] or branch):
        frappe.throw(_("[NOT_ALLOWED] Seeing the size curve: the chain rows need every branch."), frappe.PermissionError, title=_("PARIS"))
    cfg = settings()
    start, end = _period(cfg, season, from_date, to_date)
    out = compute_curve(scope, cfg, start, end, dim=dim, chain=chain, item_group=item_group, season=season, model=model)
    return {"rows": L.view_rows(out, v), "period": [str(start), str(end)], "dim": dim, "scope": "chain" if v["chain"] else sorted(v["branches"]),
            "labels": L.LABELS_AR}


def _scalars(**args):
    """Plain-text filter arguments only (Fable review finding 7): a JSON list or object becomes a filter operator; refused [BAD_PAYLOAD]."""
    out = []
    for name, v in args.items():
        try:
            out.append(L.scalar_arg(v))
        except ValueError:
            frappe.throw(_("[BAD_PAYLOAD] {0} must be plain text.").format(name), frappe.ValidationError, title=_("PARIS"))
    return out


def _receipt_lines(receipt, cfg):
    pr = frappe.db.get_value("Purchase Receipt", receipt, ["name", "docstatus", "is_return"], as_dict=True) if receipt else None
    if not pr:
        frappe.throw(_("[SZC_NOT_FOUND] {0}: no such purchase receipt.").format(receipt), frappe.ValidationError, title=_("PARIS"))
    if pr.docstatus == 2 or cint(pr.is_return):
        frappe.throw(_("[SZC_BAD_RECEIPT] {0}: a cancelled receipt or a return is not split.").format(receipt), frappe.ValidationError, title=_("PARIS"))
    rows = frappe.get_all("Purchase Receipt Item", filters={"parent": pr.name, "parenttype": "Purchase Receipt"},
                          fields=["item_code", "qty", "stock_qty", "conversion_factor", "warehouse", "paris_season"], order_by="idx asc", limit_page_length=0)
    items, _order = _items(cfg, codes={r.item_code for r in rows})
    lines = {}
    for r in rows:
        it = items.get(r.item_code)
        if not it or not r.warehouse:
            continue
        q = flt(r.stock_qty) or flt(r.qty) * (flt(r.conversion_factor) or 1)
        k = (r.item_code, r.warehouse)
        ln = lines.setdefault(k, {"item_code": r.item_code, "warehouse": r.warehouse, "qty": 0.0, "group": it["group"],
                                  "season": r.paris_season or it["season"], "size": it["size"]})
        ln["qty"] += q
    return pr, list(lines.values())


def _split(receipt):
    cfg = settings()
    pr, lines = _receipt_lines(receipt, cfg)
    whs = branches()
    end = _today()
    start = add_days(end, -7 * cfg["szc_weeks"])
    groups = sorted({ln["group"] for ln in lines if ln["group"]})
    rows = compute_curve(whs, cfg, start, end, item_group=groups) if groups else []
    plan = L.plan_split(pr.name, lines, rows, whs, excluded=cfg["szc_excluded_branches"], min_per_branch=cfg["szc_min_per_branch"])
    return pr, plan, [str(start), str(end)]


def _draft_maker():
    """D-075's stock_transfer.make_draft_transfer (F18 adds it), or None on a base without it. Never copied here."""
    try:
        from paris_erp import stock_transfer
    except ImportError:
        return None
    return getattr(stock_transfer, "make_draft_transfer", None)


@frappe.whitelist()
def get_split(purchase_receipt):
    """The suggested split by branch of a purchase receipt (توزيع الفاتورة على الفروع): whole pieces, never more than received."""
    has_permission("SZC-SPLIT", _("Seeing the split of a receipt"), chain_only=True)
    (purchase_receipt,) = _scalars(purchase_receipt=purchase_receipt)
    pr, plan, window = _split(purchase_receipt)
    return {"plan": plan, "plan_hash": L.plan_hash(plan), "window": window, "approval_available": _draft_maker() is not None,
            "labels": L.LABELS_AR}


def _approved_already(receipt):
    """Was this receipt's split approved already? A LOCKING read (T23): the receipt's row lock above makes a second approval wait, but under
    MariaDB's REPEATABLE READ a plain read would still answer from the snapshot this request took before it got the lock, and miss the
    approval the other request has just committed (proven on a real site: two approvals at the same moment made two sets of D-075 drafts,
    t23_two_approvals_at_once_make_one_set). A locking read sees the latest committed row. On MariaDB with snapshot isolation (11.6 and later)
    the same read fails as a conflict instead: that also means another approval was committed meanwhile, so it is refused the same way."""
    try:
        return bool(frappe.db.sql("""select name from `tabPARIS Audit Log` where reference_name = %s and reference_doctype = 'Purchase Receipt'
                                     and event = %s limit 1 for update""", (receipt, APPROVED_EVENT)))
    except frappe.QueryDeadlockError:
        frappe.throw(_("[SZC_DONE] {0}: this split was approved at the same moment by another request; open it again.").format(receipt),
                     frappe.ValidationError, title=_("PARIS"))


@frappe.whitelist(methods=["POST"])
def approve_split(purchase_receipt, plan_hash, note=None):
    """The owner approves the split he saw (plan_hash): one D-075 DRAFT transfer per branch. Nothing moves here. Refused with [NOT_AVAILABLE]
    while the site has no D-075 make_draft_transfer."""
    has_permission("SZC-APPROVE", _("Approving the split of a receipt"), chain_only=True)
    (purchase_receipt,) = _scalars(purchase_receipt=purchase_receipt)
    if not isinstance(plan_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", plan_hash):
        frappe.throw(_("[BAD_PAYLOAD] plan_hash is the hash get_split returned."), frappe.ValidationError, title=_("PARIS"))
    maker = _draft_maker()
    if maker is None:
        frappe.throw(_("[NOT_AVAILABLE] Approving a split makes D-075 draft transfers, and D-075 is not on this site yet: nothing was done."),
                     frappe.ValidationError, title=_("PARIS"))
    frappe.db.sql("select name from `tabPurchase Receipt` where name = %s for update", (purchase_receipt,))     # one approval at a time per receipt
    pr, plan, window = _split(purchase_receipt)
    if pr.docstatus != 1:
        frappe.throw(_("[SZC_BAD_RECEIPT] {0}: only a submitted receipt (its stock is in) is split.").format(pr.name), frappe.ValidationError, title=_("PARIS"))
    done = _approved_already(pr.name)
    free = {}
    for t in plan["transfers"]:
        for it in t["items"]:
            b = frappe.db.get_value("Bin", {"item_code": it["item_code"], "warehouse": t["from"]}, ["actual_qty", "reserved_qty"], as_dict=True) or {}
            free[(t["from"], it["item_code"])] = max(0.0, flt(b.get("actual_qty")) - flt(b.get("reserved_qty")))
    problem = L.approval_problem(plan, plan_hash, done, free, True, require_branch_source=True)
    if problem:
        frappe.throw(_("[{0}] {1}: this split cannot be approved ({2}).").format(problem, pr.name, {
            "SZC_DONE": _("it was approved already"),
            "SZC_SOURCE": _("D-075 drafts only from a branch: the receipt's warehouse is not a branch"), "SZC_STALE": _("the split changed since you looked at it; open it again"),
            "SZC_EMPTY": _("nothing goes to another branch"), "SZC_STOCK": _("the receiving warehouse no longer has these pieces")}.get(problem, problem)),
            frappe.ValidationError, title=_("PARIS"))
    user = frappe.session.user
    made = L.run_approval(plan, maker, remarks=f"PARIS size curve split (F23) of {pr.name} approved by {user}")
    from paris_erp import audit_log

    audit_log.log(APPROVED_EVENT, "Purchase Receipt", pr.name, reason=cstr(note or "")[:500] or None,
                  details={"plan_hash": plan_hash, "transfers": made, "window": window})
    return {"approved": pr.name, "transfers": made}


def demand_for_purchase(item_group, season=None, weeks=None, level="size"):
    """For the purchase suggestions (F22): {(group, season, size): share of the category's demand} over the last N weeks, every branch.
    Server-side only (not whitelisted); the person must see the whole chain's curve."""
    v = viewer(frappe.session.user, "SZC-VIEW")
    if not v["chain"]:
        frappe.throw(_("[NOT_ALLOWED] The chain's size curve is the owner's."), frappe.PermissionError, title=_("PARIS"))
    item_group, season = _scalars(item_group=item_group, season=season)
    cfg = settings()
    end = _today()
    start = add_days(end, -7 * (cint(weeks) or cfg["szc_weeks"]))
    rows = compute_curve(branches(), cfg, start, end, item_group=item_group, season=season)
    return L.demand_shares(rows, level=level)
