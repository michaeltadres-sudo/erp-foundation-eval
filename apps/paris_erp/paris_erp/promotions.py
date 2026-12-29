"""D-146 (owner, 26 Dec 2026, «حطهم»): AUTOMATIC PROMOTIONS AT THE TILL («عروض الكاشير», PARIS Promotion). The pure rules: promotion_logic.

- apply(profile, prices, day, as_of): the till's server prices of the profile's branch on that day with the promotions in them (the biggest one
  per item, never added together) -> (prices, {item_code: {"promotion", "regular_price"}}, touched). The items a promotion lowers are fixed
  when the owner saves it before it starts (eligible, per branch; review 29 Dec, finding 4): an item then under its price floor (discounts:
  the owner's floor, never sent to a client) keeps its regular price all along, so the till and the sale always agree. as_of: an offline sale
  gets only a promotion that existed when it was made (finding 3). touched: the items of a promotion on that day or ended the day before (a
  till still showing yesterday's price on one of them is told to read its prices again). api/pos.py prices every sale, the bootstrap, the scan,
  the search and the review draft with it.
- changed_codes(profile, since): the items whose promotion price may have changed since a bootstrap (a promotion changed, started or ended).
- validate / on_update / on_trash: owner only (OWNER_ONLY), a new reason each time (reason.check), the owner's own session; a started promotion is
  locked (PROMO_LOCKED) and never deleted (PROMO_STARTED), it ends by its last day, never before today (PROMO_PAST); logged before / after.
Why locked: an offline sale is charged the promotion of its own day; a promotion changed under it would charge it differently."""
import json

import frappe
from frappe import _
from frappe.utils import add_days, cstr, flt, get_datetime, getdate

from paris_erp import clock
from paris_erp import promotion_logic as L

DT = "PARIS Promotion"
FIELDS = ("title", "enabled", "percent", "branch", "valid_from", "valid_until", "all_items")


def _refuse(code, msg, exc=frappe.ValidationError):
    frappe.throw(_("[{0}] {1}").format(code, msg), exc, title=_("PARIS promotions"))


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _as_dict(doc):
    d = {f: doc.get(f) for f in FIELDS}
    d["name"] = doc.name
    d["items"] = [r.item_code for r in doc.get("items") or [] if r.item_code]
    d["groups"] = [r.item_group for r in doc.get("item_groups") or [] if r.item_group]
    return d


def _owner_view(user):
    from paris_erp.owner import is_owner, owner_account

    return bool(is_owner(user)) or (user == "Administrator" and not owner_account())


# ---------------------------------------------------------------- the guards
def validate(doc, method=None):
    from paris_erp import expenses
    from paris_erp import limits
    from paris_erp import reason as RQ

    if _skip():
        return
    if not _owner_view(frappe.session.user):
        _refuse("OWNER_ONLY", _("The promotions at the till are the owner's."), frappe.PermissionError)
    expenses._owner_session("change of a promotion at the till", step_up=True)
    if doc.branch and not frappe.db.exists("Warehouse", {"name": doc.branch, "is_group": 0}):
        _refuse("BAD_PAYLOAD", _("A promotion is for one branch or all of them."))
    before = None if doc.is_new() else doc.get_doc_before_save()
    bad = L.problems(_as_dict(doc), _as_dict(before) if before else None, clock.today())
    if bad:
        _refuse(bad[0], {"PROMO_LOCKED": _("This promotion has started: only its last day can change (from today on)."),
                         "PROMO_PAST": _("A promotion never starts or ends before today."),
                         "PROMO_PERCENT": _("The promotion is from 1% to 90%."),
                         "PROMO_NOTHING": _("Choose items, models, groups or every item."),
                         "PROMO_DAYS": _("The last day is on or after the first day."),
                         "PROMO_TOO_LONG": _("A promotion lasts at most {0} days.").format(L.MAX_DAYS)}[bad[0]])
    reason = limits._fresh_reason(doc, "reason", before)
    if not reason:
        _refuse("LIMIT_REASON_REQUIRED", _("A change of a promotion is logged; write a new reason."))
    RQ.check(reason, 10, _("Promotion at the till"), DT, doc.name)
    doc.set_by = frappe.session.user
    if before is None or not L.started(_as_dict(before), clock.today()):
        eligible, under = _eligible(doc)                 # fixed now, before it starts (finding 4); a started one keeps its list
        doc.eligible = json.dumps(eligible, sort_keys=True)
        doc.under_floor_note = _("{0} item(s) are under their price floor and keep their regular price.").format(under) if under else None
        if under:
            frappe.msgprint(doc.under_floor_note, alert=True)      # to the owner only (only he saves a promotion)
    doc.flags.paris_promotion_change = {"before": _as_dict(before) if before else None, "reason": reason}


def _floor_map(warehouse, codes):
    """discounts.floors_at for many items at once (the same rule: the branch's cost, else the item's, x the owner's floor %)."""
    from paris_erp import discounts as DS

    pct = DS.floor_percent()
    if not pct or not codes:
        return {}
    bins = dict(frappe.db.sql("select item_code, valuation_rate from `tabBin` where warehouse = %s and item_code in %s", (warehouse, tuple(codes))))
    items = dict(frappe.db.sql("select name, valuation_rate from `tabItem` where name in %s", (tuple(codes),)))
    out = {}
    for c in codes:
        cost = flt(bins.get(c)) or flt(items.get(c))
        out[c] = round(cost * pct / 100.0, 2) if cost > 0 else None
    return out


def _eligible(doc):
    """({warehouse: [item codes this promotion lowers there]}, how many are left out for their floor): every enabled till of its branch (or of
    every branch), the items priced in that till's list that it covers, less those whose promotion price is under their floor now."""
    p = _as_dict(doc)
    p["groups"] = _with_sub_groups(p["groups"]) if p["groups"] else []
    profiles = frappe.get_all("POS Profile", filters={"disabled": 0, **({"warehouse": doc.branch} if doc.branch else {})},
                              fields=["warehouse", "selling_price_list"])
    out, under = {}, 0
    for pr in profiles:
        if not pr.warehouse or not pr.selling_price_list:
            continue
        prices, day = {}, clock.today()
        # the price valid today, as the till prices (api.pos._prices: no customer, in its dates, the latest valid_from); second review, finding 5
        for r in frappe.get_all("Item Price", filters={"price_list": pr.selling_price_list, "customer": ["is", "not set"]},
                                fields=["item_code", "price_list_rate", "valid_from", "valid_upto"], order_by="valid_from asc"):
            if (r.valid_from and getdate(r.valid_from) > getdate(day)) or (r.valid_upto and getdate(r.valid_upto) < getdate(day)):
                continue
            prices[r.item_code] = flt(r.price_list_rate)
        info = frappe.get_all("Item", filters={"name": ["in", list(prices) or [""]], "disabled": 0}, fields=["name", "variant_of", "item_group"])
        hit = [i.name for i in info if L.matches(p, i.name, i.variant_of, {i.item_group})]
        fl = _floor_map(pr.warehouse, hit)
        keep = []
        for c in hit:
            if fl.get(c) and L.price(prices[c], p["percent"]) < flt(fl[c]) - 0.005:
                under += 1
            else:
                keep.append(c)
        out.setdefault(pr.warehouse, set()).update(keep)
    return {w: sorted(v) for w, v in out.items()}, under


def on_update(doc, method=None):
    from paris_erp import audit_log

    ch = doc.flags.get("paris_promotion_change")
    if ch:
        after = _as_dict(doc)
        audit_log.log("promotion_change", DT, doc.name, branch=doc.branch, reason=ch["reason"],
                      details={"before": {k: cstr(v) for k, v in (ch["before"] or {}).items()}, "after": {k: cstr(v) for k, v in after.items()}})


def on_trash(doc, method=None):
    from paris_erp import audit_log

    if frappe.flags.in_uninstall:
        return
    if not _owner_view(frappe.session.user):
        _refuse("OWNER_ONLY", _("The promotions at the till are the owner's."), frappe.PermissionError)
    if L.started(_as_dict(doc), clock.today()):
        _refuse("PROMO_STARTED", _("A promotion that has started is never deleted: move its last day to end it."))
    audit_log.log("promotion_removed", DT, doc.name, branch=doc.branch, details={k: cstr(v) for k, v in _as_dict(doc).items()})


# ---------------------------------------------------------------- the till
def _with_sub_groups(groups):
    from frappe.utils.nestedset import get_descendants_of

    out = set(groups)
    for g in groups:
        if frappe.db.exists("Item Group", g):
            out.update(get_descendants_of("Item Group", g))
    return list(out)


def _promotions(day, branch, as_of=None, ended_too=False):
    """The promotions of a branch on a day (as_of: made at or before then); ended_too: also those that ended the day before."""
    first = add_days(day, -1) if ended_too else day
    rows = frappe.get_all(DT, filters={"enabled": 1, "valid_from": ["<=", day], "valid_until": [">=", first]},
                          fields=["name", "percent", "branch", "valid_from", "valid_until", "all_items", "enabled", "eligible", "creation"])
    out = []
    for r in rows:
        if r.branch and r.branch != branch:
            continue
        if as_of and get_datetime(r.creation) > get_datetime(as_of):
            continue
        try:
            codes = set(json.loads(r.eligible or "{}").get(branch) or [])
        except (TypeError, ValueError):
            codes = set()
        out.append(dict(r, all_items=0, items=sorted(codes), groups=[]))
    return out


def apply(profile, prices, day=None, as_of=None):
    """(prices with the promotions in them, {item_code: {"promotion", "regular_price"}}, touched item codes); prices: {item_code: regular price}."""
    if not prices or not frappe.db.table_exists(DT):
        return dict(prices or {}), {}, set()
    day = getdate(day or clock.today())
    promos = _promotions(day, profile.warehouse, as_of)
    touched = set()
    for p in _promotions(day, profile.warehouse, ended_too=True):
        touched |= set(p["items"]) & set(prices)
    out, meta = dict(prices), {}
    for code in prices:
        p = L.best(promos, code, None, (), day, profile.warehouse)        # eligible lists name every item itself (fixed at save)
        if p:
            out[code] = L.price(prices[code], p["percent"])
            meta[code] = {"promotion": p["name"], "regular_price": flt(prices[code])}
    return out, meta, touched


def price_on(promotion, item_code, day, warehouse, regular):
    """The promotion price of one item on a day in a branch, or None when that promotion did not lower it then (discounts.measure)."""
    if not promotion or not frappe.db.exists(DT, promotion):
        return None
    for p in _promotions(getdate(day), warehouse):
        if p["name"] == promotion and item_code in p["items"]:
            return L.price(regular, p["percent"])
    return None


def changed_codes(profile, since):
    """The items to send again to a till that last read at `since`: those of a promotion changed since then, or that started or ended on a day
    after it (its eligible list for this branch)."""
    if not since or not frappe.db.table_exists(DT):
        return set()
    sday = getdate(since)
    rows = frappe.db.sql(f"""select name, branch, eligible from `tab{DT}` where modified > %(s)s or (valid_from between %(d)s and %(t)s)
                             or (valid_until between %(d0)s and %(t)s)""",
                         {"s": since, "d": sday, "t": clock.today(), "d0": add_days(sday, -1)}, as_dict=True)
    codes = set()
    for r in rows:
        if r.branch and r.branch != profile.warehouse:
            continue
        try:
            codes |= set(json.loads(r.eligible or "{}").get(profile.warehouse) or [])
        except (TypeError, ValueError):
            continue
    return codes
