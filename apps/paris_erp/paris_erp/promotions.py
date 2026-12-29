"""D-146 (owner, 26 Dec 2026, «حطهم»): AUTOMATIC PROMOTIONS AT THE TILL («عروض الكاشير», PARIS Promotion). The pure rules: promotion_logic.

- apply(profile, prices, day): the till's server prices of the profile's branch on that day with the promotions in them (the biggest one per
  item, never added together) -> (prices, {item_code: {"promotion", "regular_price"}}). An item whose promotion price would be under its price
  floor (discounts.floors: the owner's floor, never sent to a client) keeps its regular price. api/pos.py prices every sale, the bootstrap,
  the scan and the search with it, online today and at the offline day for a sale made offline.
- changed_codes(profile, since): the items whose promotion price may have changed since a bootstrap (a promotion changed, started or ended).
- validate / on_update / on_trash: owner only (OWNER_ONLY), a new reason each time (reason.check), the owner's own session; a started promotion is
  locked (PROMO_LOCKED) and never deleted (PROMO_STARTED), it ends by its last day, never before today (PROMO_PAST); logged before / after.
Why locked: an offline sale is charged the promotion of its own day; a promotion changed under it would charge it differently."""
import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, getdate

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
    doc.under_floor_note = _under_floor_note(doc)
    doc.flags.paris_promotion_change = {"before": _as_dict(before) if before else None, "reason": reason}


def _under_floor_note(doc):
    """For the owner only (the form is his): how many of the items it covers today would go under their price floor (they keep their price)."""
    from paris_erp import discounts as DS

    p = _as_dict(doc)
    if cint(p["all_items"]):
        return None
    codes = set(p["items"]) | set(frappe.get_all("Item", filters={"variant_of": ["in", p["items"] or [""]]}, pluck="name"))
    if p["groups"]:
        codes |= set(frappe.get_all("Item", filters={"item_group": ["in", _with_sub_groups(p["groups"])]}, pluck="name", limit=2000))
    profiles = frappe.get_all("POS Profile", filters={"disabled": 0, **({"warehouse": doc.branch} if doc.branch else {})},
                              fields=["warehouse", "selling_price_list"])
    under = set()
    for pr in profiles:
        prices = {r.item_code: flt(r.price_list_rate) for r in frappe.get_all("Item Price", filters={"price_list": pr.selling_price_list,
                  "item_code": ["in", list(codes) or [""]], "customer": ["is", "not set"]}, fields=["item_code", "price_list_rate"])}
        fl = DS.floors_at(pr.warehouse, list(prices))
        under |= {c for c, v in prices.items() if fl.get(c) and L.price(v, doc.percent) < flt(fl[c]) - 0.005}
    return _("{0} item(s) would go under their price floor and keep their regular price.").format(len(under)) if under else None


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


def _promotions(day, branch):
    rows = frappe.get_all(DT, filters={"enabled": 1, "valid_from": ["<=", day], "valid_until": [">=", day]},
                          fields=["name", "percent", "branch", "valid_from", "valid_until", "all_items", "enabled"])
    rows = [r for r in rows if not r.branch or r.branch == branch]
    if not rows:
        return []
    names = [r.name for r in rows]
    items, groups = {}, {}
    for r in frappe.get_all("PARIS Promotion Item", filters={"parent": ["in", names], "parenttype": DT}, fields=["parent", "item_code"]):
        items.setdefault(r.parent, []).append(r.item_code)
    for r in frappe.get_all("PARIS Promotion Group", filters={"parent": ["in", names], "parenttype": DT}, fields=["parent", "item_group"]):
        groups.setdefault(r.parent, []).append(r.item_group)
    return [dict(r, items=items.get(r.name, []), groups=_with_sub_groups(groups[r.name]) if r.name in groups else []) for r in rows]


def apply(profile, prices, day=None):
    """(prices with the promotions in them, {item_code: {"promotion", "regular_price"}}); prices: {item_code: regular price}."""
    from paris_erp import discounts as DS

    if not prices or not frappe.db.table_exists(DT):
        return dict(prices or {}), {}
    day = getdate(day or clock.today())
    promos = _promotions(day, profile.warehouse)
    if not promos:
        return dict(prices), {}
    info = {i.name: i for i in frappe.get_all("Item", filters={"name": ["in", list(prices)]}, fields=["name", "variant_of", "item_group"])}
    hit = {}
    for code in prices:
        it = info.get(code)
        if not it:
            continue
        p = L.best(promos, code, it.variant_of, {it.item_group}, day, profile.warehouse)
        if p:
            hit[code] = p
    if not hit:
        return dict(prices), {}
    floors = DS.floors(profile, list(hit))
    out, meta = dict(prices), {}
    for code, p in hit.items():
        new = L.price(prices[code], p["percent"])
        f = floors.get(code)
        if f and new < flt(f) - 0.005:
            continue                                   # under the floor: the regular price stays (the floor is never sent)
        out[code] = new
        meta[code] = {"promotion": p["name"], "regular_price": flt(prices[code])}
    return out, meta


def changed_codes(profile, since):
    """The items to send again to a till that last read at `since`: those of a promotion changed since then, or that started or ended on a day
    after it. Every item when such a promotion is for every item (None means: all)."""
    if not since or not frappe.db.table_exists(DT):
        return set()
    sday = getdate(since)
    rows = frappe.db.sql(f"""select name, all_items, branch from `tab{DT}` where modified > %(s)s or (valid_from between %(d)s and %(t)s)
                             or (valid_until between %(d0)s and %(t)s)""",
                         {"s": since, "d": sday, "t": clock.today(), "d0": add_days(sday, -1)}, as_dict=True)
    rows = [r for r in rows if not r.branch or r.branch == profile.warehouse]
    if any(cint(r.all_items) for r in rows):
        return None
    names = [r.name for r in rows]
    if not names:
        return set()
    codes = set(frappe.get_all("PARIS Promotion Item", filters={"parent": ["in", names], "parenttype": DT}, pluck="item_code"))
    codes |= set(frappe.get_all("Item", filters={"variant_of": ["in", list(codes) or [""]]}, pluck="name"))
    groups = frappe.get_all("PARIS Promotion Group", filters={"parent": ["in", names], "parenttype": DT}, pluck="item_group")
    if groups:
        codes |= set(frappe.get_all("Item", filters={"item_group": ["in", _with_sub_groups(groups)]}, pluck="name"))
    return codes
