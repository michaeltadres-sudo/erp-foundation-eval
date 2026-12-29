"""F37 (D-091) POS discounts: line or invoice discounts as a percentage or a fixed amount, owner caps per role (% and amount, per line and
per invoice), approval above the cap (a manager's PIN at the till, or a request the branch manager / owner decides from his phone), a reason
from the owner's list, a price floor (cost) that only the owner lifts, and the daily discount report (docs/features/F37.md).

The arithmetic is pure (paris_erp.discount_logic); api/pos.py prices the sale and calls evaluate() before anything is written, then record()
after the invoice is submitted. Every discount ends as ONE net price per piece on its own line (the invoice discount is spread over the
lines), so FIFO margin, the per-line salesperson's commission (F5) and returns stay right: a returned piece refunds its own net price.

D-097 actions (the owner's per-person Grant / Ask / Block; the owner always Grant):
  DISC-GIVE           give a discount at all (default every seller; Ask = every discount needs an approval; Block = none, even approved)
  DISC-APPROVE        approve a discount above the seller's cap for a branch he manages (default PARIS Branch Manager)
  DISC-FLOOR-APPROVE  approve a discount that goes below the owner's price floor (default nobody but the owner)
  DISC-REPORT         the daily discount report (default branch managers for their branches, accountants)
  DISC-BO-GIVE        F37b (D-120): a discount on a Sales Invoice made OUTSIDE the cashier API (desk, REST, back office, wholesale); default
                      everybody, within the caps the owner set for the person or his roles (PARIS Discount Cap; none = 0 %: every discount
                      needs an approval); Ask = every such discount needs an approval; Block = none, even approved
  DISC-BO-APPROVE     F37b: approve such a discount above the person's cap (default nobody but the owner; within the approver's own caps)
Fixed (never configurable): nobody approves his own discount; a manager approves only for his own branches and only within his own caps;
the floor's value (cost) is never shown to anyone but through the owner's own screens; the D-036 company figures; logging."""
import json
from contextlib import contextmanager
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, cstr, flt, get_datetime, getdate, now_datetime

from paris_erp import branch as B
from paris_erp import discount_logic as DL
from paris_erp import permission_rules as PR
from paris_erp.audit_log import defer, log

APPROVAL = "PARIS Discount Approval"
REASON = "PARIS Discount Reason"
PIN = "PARIS Approval PIN"
DTS = (APPROVAL, REASON, PIN)
CLOSED_DTS = (APPROVAL, PIN)            # amounts of sales / PIN hashes: never reached by a D-036-blind account
SETTINGS = "PARIS Settings"
FLOOR_FIELD = "discount_floor_cost_percent"
FLOOR_DEFAULT = 100.0                   # the floor is the cost itself unless the owner sets another percentage (0 = no floor)
APPROVAL_HOURS = 2                      # an approved request is used within this time, the same day
PIN_MAX_FAILS, PIN_WINDOW_MINUTES = 5, 15
ACTIONS = {
    "DISC-GIVE": ("All",),
    "DISC-APPROVE": (B.MANAGER_ROLE,),
    "DISC-FLOOR-APPROVE": (),
    "DISC-REPORT": (B.MANAGER_ROLE, "Accounts Manager", "Accounts User", "System Manager"),
    "DISC-BO-GIVE": ("All",),
    "DISC-BO-APPROVE": (),
}
WHAT = {"DISC-GIVE": "Giving a discount", "DISC-APPROVE": "Approving a discount above the cap", "DISC-FLOOR-APPROVE": "Approving a discount below the price floor",
        "DISC-REPORT": "The daily discount report", "DISC-BO-GIVE": "Giving a discount on a back-office invoice",
        "DISC-BO-APPROVE": "Approving a back-office discount above the cap"}
CAP_DT = "PARIS Discount Cap"
BACK_OFFICE = "BACK OFFICE"             # the report's branch of an invoice made outside the cashier API
# POS Profile caps: (cashier field, manager field); a manager field left empty means the cashier's cap
CAP_FIELDS = {"line_pct": ("paris_max_discount_percent", "paris_max_discount_percent_manager"),
              "inv_pct": ("paris_max_invoice_discount_percent", "paris_max_invoice_discount_percent_manager"),
              "line_amt": ("paris_max_discount_amount_line", "paris_max_discount_amount_line_manager"),
              "inv_amt": ("paris_max_discount_amount_invoice", "paris_max_discount_amount_invoice_manager")}
READ_TYPES = (None, "read", "select", "print", "email", "export", "report")


def _bad(code, msg):
    raise DL.DiscountError(code, msg)


def _throw(e, perm=True):
    frappe.local.message_log = []
    frappe.throw(_("[{0}] {1}").format(e.code, e.message), frappe.PermissionError if perm else frappe.ValidationError, title=_("PARIS discounts"))


@contextmanager
def _writing():
    prev = getattr(frappe.local, "paris_discount_writing", 0) or 0
    frappe.local.paris_discount_writing = prev + 1
    try:
        yield
    finally:
        frappe.local.paris_discount_writing = prev


def is_writing():
    return bool(getattr(frappe.local, "paris_discount_writing", 0))


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


# ---------------------------------------------------------------- who
def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(user) and user != "Guest" and bool(is_owner(user))


def _decide(action, user, branch=None):
    return PR.decide(user, action, ACTIONS[action], branch)


def has_permission(action, branch=None, ref=None):
    """The D-097 gate of the whitelisted methods (refuses unless Grant; Ask alerts the owner)."""
    return PR.require(action, ACTIONS[action], _(WHAT[action]), branch=branch, reference=ref)


def _d036_blind(user):
    from paris_erp import blind

    return bool(blind.owner_only_figures(user))


def _is_manager(user):
    roles = frappe.get_roles(user)
    return user == "Administrator" or B.MANAGER_ROLE in roles or "System Manager" in roles


def _cap_value(v):
    """An unset cap. Frappe stores an empty Percent / Currency field as 0, so 0 also means unset (the fallback rule applies)."""
    return None if v in (None, "") or flt(v) <= 0 else flt(v)


def caps(profile, user):
    """The caps that apply to `user` selling on `profile` (the manager caps for a PARIS Branch Manager, as before for the percentage)."""
    manager = _is_manager(user)
    out = {}
    for k, (cf, mf) in CAP_FIELDS.items():
        cv = _cap_value(profile.get(cf))
        mv = _cap_value(profile.get(mf)) if manager else None
        if k == "line_pct":
            out[k] = max(flt(cv), flt(mv)) if mv is not None else flt(cv)
        elif mv is not None:
            out[k] = mv if cv is None else max(cv, mv)
        else:
            out[k] = cv
    if out["inv_pct"] is None:
        out["inv_pct"] = out["line_pct"]
    return out


def cashier_caps(profile):
    return {k: (flt(profile.get(cf)) if k == "line_pct" else _cap_value(profile.get(cf))) for k, (cf, _mf) in CAP_FIELDS.items()}


def floor_percent():
    """The owner's floor as a percentage of cost (PARIS Settings). A site that never stored it (an upgrade without the patch) gets 100 %."""
    row = frappe.db.sql("select value from `tabSingles` where doctype=%s and field=%s", (SETTINGS, FLOOR_FIELD))
    if not row or row[0][0] in (None, ""):
        return FLOOR_DEFAULT
    return max(0.0, flt(row[0][0]))


def floors(profile, codes):
    """Per item: the lowest net price per piece without the owner's approval (cost x the owner's %). Never returned to a client."""
    return floors_at(profile.warehouse, codes)


def floors_at(warehouse, codes):
    """floors() for one warehouse (F37b: a back-office invoice row's own warehouse)."""
    pct = floor_percent()
    out = {}
    for c in codes:
        if not pct:
            out[c] = None
            continue
        cost = (flt(frappe.db.get_value("Bin", {"item_code": c, "warehouse": warehouse}, "valuation_rate")) if warehouse else 0) \
            or flt(frappe.db.get_value("Item", c, "valuation_rate"))
        out[c] = round(cost * pct / 100.0, 2) if cost > 0 else None
    return out


def reasons():
    return frappe.get_all(REASON, filters={"enabled": 1}, pluck="name", order_by="name asc")


def _reason_ok(code):
    return bool(code) and isinstance(code, str) and bool(frappe.db.get_value(REASON, {"name": code, "enabled": 1}, "name"))


# ---------------------------------------------------------------- the sale
def evaluate(profile, data, lines, offline=False, user=None, campaign_pct=0):
    """lines: [{"item_code", "price", "qty", "pct", "amt"}] priced by the server. Raises DiscountError before anything is written; returns
    {"plan", "cashier_errors", "approval"} where approval names who approved (or None when the discount needs none).
    campaign_pct: D-122, the percent of a valid F28 campaign code (checked by paris_erp.campaigns before this call); it is the sale's invoice
    discount and is NOT measured against any cap (the owner approved it with the campaign); the line discounts are, and the floor is checked
    on the whole sale."""
    user = user or frappe.session.user
    campaign_pct = flt(campaign_pct)
    if campaign_pct and (abs(flt(data.get("discount_percentage")) - campaign_pct) > 1e-9 or flt(data.get("discount_amount"))):
        _bad("BAD_PAYLOAD", "a campaign code is the only invoice discount of a sale")
    p = DL.plan(lines, data.get("discount_percentage"), data.get("discount_amount"))
    cp = DL.capped_part(lines, p, campaign_pct)          # D-122: what the caps measure (without the campaign's own percent)
    ev = {"plan": p, "cashier_errors": [], "approval": None, "floor_lines": [], "campaign_pct": campaign_pct}
    if not p["has_discount"]:
        return ev
    branch = B.branch_of_profile(profile.name)
    decision = _decide("DISC-GIVE", user, branch)
    if decision == "Block":
        _bad("DISCOUNT_NOT_ALLOWED", "you may not give discounts (the owner can allow it)")
    errs = DL.cap_errors(cp, caps(profile, user))
    fl = floors(profile, [x["item_code"] for x in p["lines"]])
    floor = DL.floor_lines(p, [fl.get(x["item_code"]) for x in p["lines"]])
    ev["floor_lines"] = floor
    ev["cashier_errors"] = DL.cap_errors(cp, cashier_caps(profile))
    if not (errs or floor or decision == "Ask"):
        return ev
    why = "; ".join(errs + ([DL.floor_message(floor)] if floor else []) + (["the owner asks to approve every discount of yours"] if decision == "Ask" else []))
    code = "DISCOUNT_OVER_LIMIT" if (errs or decision == "Ask") else "DISCOUNT_BELOW_FLOOR"
    ref, pin = data.get("discount_approval"), data.get("approval_pin")
    if offline or not (ref or pin):
        _bad(code, why + ("" if offline else ": a manager's approval is needed (his PIN at the till, or a request he approves)"))
    if ref and pin:
        _bad("BAD_PAYLOAD", "give a PIN or an approval request, not both")
    if ref:
        ev["approval"] = _use_request(ref, profile, data, p, floor, user, cp)
    else:
        ev["approval"] = _use_pin(pin, profile, data, p, floor, user, cp)
    return ev


def _approver_check(approver, profile, p, floor, user, cp=None):
    """The fixed rules of every approval and the approver's D-097 rights (checked when deciding AND again when the approval is used).
    cp: the part of the sale the caps measure (D-122: without a campaign code's own percent); None = the whole plan p."""
    from paris_erp.owner import same_user

    if not approver or same_user(approver, user):
        _bad("APPROVAL_SELF", "nobody approves his own discount: another manager or the owner must")
    branch = B.branch_of_profile(profile.name)
    owner = _is_owner(approver)
    if not owner:
        if _decide("DISC-APPROVE", approver, branch) != "Grant":
            _bad("NOT_ALLOWED", f"{approver} may not approve discounts (the owner can allow it)")
        if not B.manages_branch(branch, approver):
            _bad("NOT_YOUR_BRANCH", f"{approver} is not a branch manager of {branch}")
        over = DL.cap_errors(p if cp is None else cp, caps(profile, approver))
        if over:
            _bad("APPROVER_CAP", "above the approving manager's own cap too: the owner must approve (" + "; ".join(over) + ")")
    if floor and _decide("DISC-FLOOR-APPROVE", approver, branch) != "Grant":
        _bad("DISCOUNT_BELOW_FLOOR", DL.floor_message(floor))


def _summary(profile, data, p, floor, errs):
    """What the approver sees: the lines, the discounts and the net prices; which lines are below the floor (never the floor's value)."""
    return {"lines": [{"item_code": x["item_code"], "qty": x["qty"], "price": x["price"], "line_discount_per_piece": x["unit_line"],
                       "invoice_discount_per_piece": x["unit_inv"], "net_price": x["rate"], "below_floor": int(i in floor)}
                      for i, x in enumerate(p["lines"], start=1)],
            "gross": p["gross"], "total_discount": p["total_discount"], "net": p["net"], "invoice_discount": p["invoice_discount"],
            "over_cap": errs, "below_floor_lines": floor, "pos_profile": profile.name}


def _use_pin(pin, profile, data, p, floor, user, cp=None):
    if not isinstance(pin, dict) or not isinstance(pin.get("user"), str) or not isinstance(pin.get("pin"), (str, int)):
        _bad("BAD_PAYLOAD", "approval_pin must be {user, pin}")
    approver = frappe.db.get_value("User", {"name": pin["user"].strip(), "enabled": 1}, "name")
    code = data.get("discount_reason_code")
    if not _reason_ok(code):
        _bad("DISCOUNT_REASON_REQUIRED", "choose the reason of this discount from the owner's list")
    _approver_check(approver or pin["user"], profile, p, floor, user, cp)
    since = add_to_date(now_datetime(), minutes=-PIN_WINDOW_MINUTES)
    fails = frappe.db.count("PARIS Audit Log", {"event": "discount_pin_failed", "target_user": approver, "logged_at": [">", since]})
    if fails >= PIN_MAX_FAILS:
        defer("discount_pin_failed", APPROVAL, None, reason="PIN locked", pos_profile=profile.name,
              details={"approver": approver, "cashier": user, "locked": 1}, extra={"target_user": approver, "outcome": "refused"})
        _bad("PIN_LOCKED", f"too many wrong PINs for {approver}: wait {PIN_WINDOW_MINUTES} minutes or use a request")
    stored = frappe.db.get_value(PIN, approver, "pin_hash") if approver else None
    if not stored or not DL.pin_ok(str(pin["pin"]), stored):
        defer("discount_pin_failed", APPROVAL, None, reason="wrong approval PIN", pos_profile=profile.name,
              details={"approver": approver or pin["user"][:140], "cashier": user}, extra={"target_user": approver, "outcome": "refused"})
        _bad("PIN_INVALID", "the manager's PIN is not right")
    errs = DL.cap_errors(p if cp is None else cp, caps(profile, user))
    with _writing():
        a = frappe.get_doc({"doctype": APPROVAL, "status": "Approved", "method": "PIN", "pos_profile": profile.name, "branch": B.branch_of_profile(profile.name),
                            "company": profile.company, "requested_by": user, "requested_on": now_datetime(), "decided_by": approver,
                            "decided_on": now_datetime(), "reason_code": code, "reason": cstr(data.get("discount_reason")).strip()[:500] or None,
                            "fingerprint": DL.fingerprint(data), "needs_owner": int(bool(floor)), "discount_total": p["total_discount"],
                            "discount_percent": round(p["total_discount"] * 100.0 / p["gross"], 2) if p["gross"] else 0,
                            "summary": json.dumps(_summary(profile, data, p, floor, errs), ensure_ascii=False)})
        a.flags.ignore_permissions = True
        a.insert()
    return {"by": approver, "method": "PIN", "doc": a.name, "reason_code": code}


def _row(name, lock=False):
    if not name or not isinstance(name, str):
        return None
    rows = frappe.db.sql("""select name, status, method, pos_profile, branch, requested_by, decided_by, decided_on, reason_code, fingerprint,
                            sales_invoice from `tabPARIS Discount Approval` where name=%s""" + (" for update" if lock else ""), (name,), as_dict=True)
    return rows[0] if rows else None


def _use_request(ref, profile, data, p, floor, user, cp=None):
    from paris_erp.owner import same_user

    a = _row(ref, lock=True)
    if not a or a.method == "Invoice" or a.pos_profile != profile.name or not same_user(a.requested_by, user):
        _bad("APPROVAL_INVALID", f"{ref} is not a discount approval of yours on {profile.name}")
    if a.status == "Used":
        _bad("APPROVAL_USED", f"{a.name} was already used for {a.sales_invoice}")
    if a.status != "Approved":
        _bad("APPROVAL_REQUIRED", f"{a.name} is {a.status}, not approved")
    if a.fingerprint != DL.fingerprint(data):
        _bad("APPROVAL_MISMATCH", f"the sale differs from what {a.name} approved (items, quantities or discounts): ask again")
    decided = get_datetime(a.decided_on)
    if decided.date() != now_datetime().date() or now_datetime() > add_to_date(decided, hours=APPROVAL_HOURS):
        _bad("APPROVAL_EXPIRED", f"{a.name} was approved at {decided:%H:%M}; an approval is used within {APPROVAL_HOURS} hours the same day")
    _approver_check(a.decided_by, profile, p, floor, user, cp)
    return {"by": a.decided_by, "method": "Request", "doc": a.name, "reason_code": a.reason_code}


def record(ev, invoice, profile):
    """After the invoice is submitted: the approval is used up and the approved discount is in the owner's log."""
    ap = ev.get("approval")
    if not ap:
        return
    with _writing():
        frappe.db.set_value(APPROVAL, ap["doc"], {"status": "Used", "sales_invoice": invoice, "used_on": now_datetime()}, update_modified=False)
    p = ev["plan"]
    log("discount_approved", "Sales Invoice", invoice, reason=ap["reason_code"], pos_profile=profile.name, target_user=ap["by"],
        details={"approval": ap["doc"], "method": ap["method"], "approved_by": ap["by"], "seller": frappe.session.user,
                 "below_floor_lines": ev.get("floor_lines") or [], "before": {"gross": p["gross"]},
                 "after": {"net": p["net"], "discount": p["total_discount"], "invoice_discount": p["invoice_discount"]}})


def bootstrap_info(profile):
    """For the cashier screen (offline cache): the caps that apply to me, whether I may discount at all, the owner's reasons. The price floor is
    never sent (it is the cost): a sale below it is refused with a code only."""
    user = frappe.session.user
    decision = _decide("DISC-GIVE", user, B.branch_of_profile(profile.name))
    return {"caps_for_me": caps(profile, user), "allowed": int(decision != "Block"), "approval_for_every_discount": int(decision == "Ask"),
            "reasons": reasons(), "approval_methods": ["PIN", "Request"]}


# ---------------------------------------------------------------- whitelisted: reasons, PIN, requests, decisions
@frappe.whitelist(methods=["POST", "GET"])
def discount_reasons(pos_profile: str):
    from paris_erp.api.pos import _profile

    _profile(pos_profile)
    return reasons()


@frappe.whitelist(methods=["POST"])
def set_approval_pin(pin: str, password: str):
    """A manager (or the owner) sets his OWN approval PIN, with his password. The PIN is kept only as a salted hash."""
    from frappe.utils.password import check_password

    user = frappe.session.user
    if _decide("DISC-APPROVE", user) != "Grant" and _decide("DISC-FLOOR-APPROVE", user) != "Grant":
        has_permission("DISC-APPROVE")
    try:
        check_password(user, cstr(password))
    except frappe.AuthenticationError:
        defer("approval_pin_refused", PIN, user, reason="wrong password", details={"user": user})
        _throw(DL.DiscountError("PIN_PASSWORD", "your password is not right"))
    bad = DL.pin_problem(pin)
    if bad:
        _throw(DL.DiscountError("BAD_PAYLOAD", bad), perm=False)
    with _writing():
        if frappe.db.exists(PIN, user):
            d = frappe.get_doc(PIN, user)
            d.pin_hash, d.set_on = DL.pin_hash(pin), now_datetime()
            d.flags.ignore_permissions = True
            d.save()
        else:
            d = frappe.get_doc({"doctype": PIN, "user": user, "pin_hash": DL.pin_hash(pin), "set_on": now_datetime()})
            d.flags.ignore_permissions = True
            d.insert()
    log("approval_pin_set", PIN, user, reason="approval PIN set by its owner", target_user=user, details={"user": user})
    return {"ok": 1}


def _priced_lines(profile, data):
    from paris_erp.api.pos import _num, _prices, _rows

    lines = _rows(data.get("items"), "items")
    if not lines:
        _bad("BAD_PAYLOAD", "the invoice has no items")
    codes = [cstr(x.get("item_code")) for x in lines]
    prices = _prices(profile, codes)
    out = []
    for i, x in enumerate(lines, start=1):
        c = cstr(x.get("item_code"))
        if prices.get(c) is None:
            _bad("NO_PRICE", f"{c} has no price in {profile.selling_price_list}")
        qty = _num(x.get("qty"), f"line {i} qty")
        if qty <= 0:
            _bad("BAD_PAYLOAD", f"line {i}: qty must be > 0")
        out.append({"item_code": c, "price": prices[c], "qty": qty, "pct": _num(x.get("discount_percentage"), f"line {i} discount"),
                    "amt": _num(x.get("discount_amount"), f"line {i} discount amount")})
    return out


@frappe.whitelist(methods=["POST"])
def request_discount_approval(payload: str):
    """The cashier asks for a discount above his cap: the same payload as submit_invoice (items, discounts, discount_reason_code). The branch
    manager (or the owner) approves it from his phone; the cashier then submits the SAME sale with discount_approval=<name>."""
    from paris_erp.api.pos import _json, _profile

    data = _json(payload, kind=dict)
    profile = _profile(data.get("pos_profile"))
    user = frappe.session.user
    try:
        p = DL.plan(_priced_lines(profile, data), data.get("discount_percentage"), data.get("discount_amount"))
        branch = B.branch_of_profile(profile.name)
        decision = _decide("DISC-GIVE", user, branch)
        if decision == "Block":
            _bad("DISCOUNT_NOT_ALLOWED", "you may not give discounts (the owner can allow it)")
        errs = DL.cap_errors(p, caps(profile, user))
        fl = floors(profile, [x["item_code"] for x in p["lines"]])
        floor = DL.floor_lines(p, [fl.get(x["item_code"]) for x in p["lines"]])
        if not (errs or floor or decision == "Ask"):
            _bad("NO_APPROVAL_NEEDED", "this discount is within your limits: submit the sale")
        code = data.get("discount_reason_code")
        if not _reason_ok(code):
            _bad("DISCOUNT_REASON_REQUIRED", "choose the reason of this discount from the owner's list")
    except DL.DiscountError as e:
        _throw(e, perm=e.code in ("DISCOUNT_NOT_ALLOWED",))
    with _writing():
        a = frappe.get_doc({"doctype": APPROVAL, "status": "Pending", "method": "Request", "pos_profile": profile.name, "branch": branch,
                            "company": profile.company, "requested_by": user, "requested_on": now_datetime(), "reason_code": code,
                            "reason": cstr(data.get("discount_reason")).strip()[:500] or None, "fingerprint": DL.fingerprint(data),
                            "needs_owner": int(bool(floor)), "discount_total": p["total_discount"],
                            "discount_percent": round(p["total_discount"] * 100.0 / p["gross"], 2) if p["gross"] else 0,
                            "summary": json.dumps(_summary(profile, data, p, floor, errs), ensure_ascii=False)})
        a.flags.ignore_permissions = True
        a.insert()
    log("discount_approval_requested", APPROVAL, a.name, reason=code, pos_profile=profile.name,
        details={"discount": p["total_discount"], "over_cap": errs, "below_floor_lines": floor, "needs_owner": int(bool(floor))})
    return {"approval": a.name, "status": "Pending", "needs_owner": int(bool(floor))}


def _view(r):
    s = json.loads(r.summary or "{}")
    return {"approval": r.name, "status": r.status, "method": r.method, "pos_profile": r.pos_profile, "branch": r.branch, "requested_by": r.requested_by,
            "requested_on": str(r.requested_on), "decided_by": r.decided_by, "decided_on": str(r.decided_on or ""), "reason_code": r.reason_code,
            "reason": r.reason, "needs_owner": cint(r.needs_owner), "sales_invoice": r.sales_invoice, "summary": s}


@frappe.whitelist(methods=["POST", "GET"])
def discount_approvals(status: str | None = "Pending", pos_profile: str | None = None):
    """The approvals inbox. With pos_profile: the caller's own requests on that till. Without: the requests the caller may decide (the owner
    every branch; a manager his own branches)."""
    user = frappe.session.user
    fields = ["name", "status", "method", "pos_profile", "branch", "requested_by", "requested_on", "decided_by", "decided_on", "reason_code", "reason",
              "needs_owner", "sales_invoice", "summary"]
    filters = {"status": status} if status in ("Pending", "Approved", "Rejected", "Used") else {}
    if pos_profile:
        from paris_erp.api.pos import _profile

        _profile(pos_profile)
        filters.update({"pos_profile": pos_profile, "requested_by": user})
    elif not _is_owner(user):
        pos_ok = _decide("DISC-APPROVE", user) == "Grant"
        bo_ok = _decide("DISC-BO-APPROVE", user) == "Grant"         # F37b: back-office requests
        if not (pos_ok or bo_ok):
            has_permission("DISC-APPROVE")
        rows = []
        mine = B.user_branches(user) or ["-"]
        if pos_ok:
            rows += frappe.get_all(APPROVAL, filters=dict(filters, method=["!=", "Invoice"], branch=["in", mine]), fields=fields,
                                   order_by="creation desc", limit=100)
        if bo_ok:
            f = dict(filters, method="Invoice")
            if B.is_restricted(user):
                f["branch"] = ["in", mine]
            rows += frappe.get_all(APPROVAL, filters=f, fields=fields, order_by="creation desc", limit=100)
        rows.sort(key=lambda r: str(r.requested_on or ""), reverse=True)
        return [_view(r) for r in rows[:100]]
    rows = frappe.get_all(APPROVAL, filters=filters, fields=fields, order_by="creation desc", limit=100)
    return [_view(r) for r in rows]


@frappe.whitelist(methods=["POST"])
def decide_discount_approval(approval: str, approve: str | int = 1, note: str | None = None):
    user = frappe.session.user
    a = _row(approval, lock=True)
    if not a:
        _throw(DL.DiscountError("BAD_PAYLOAD", f"{approval} is not a discount approval"), perm=False)
    if a.method == "Invoice":
        return _decide_invoice(a, approve, note)            # F37b: a back-office invoice
    if not _is_owner(user):
        has_permission("DISC-APPROVE", branch=a.branch, ref=(APPROVAL, a.name))
    if a.status != "Pending":
        _throw(DL.DiscountError("APPROVAL_DECIDED", f"{a.name} is already {a.status}"), perm=False)
    doc = frappe.get_doc(APPROVAL, a.name)
    if getdate(doc.requested_on) != now_datetime().date():
        _throw(DL.DiscountError("APPROVAL_EXPIRED", f"{a.name} was asked on another day"), perm=False)
    profile = frappe.get_doc("POS Profile", a.pos_profile)
    s = json.loads(doc.summary or "{}")
    lines = [{"item_code": x["item_code"], "price": x["price"], "qty": x["qty"], "pct": 0, "amt": x["line_discount_per_piece"]} for x in s.get("lines", [])]
    p = DL.plan(lines, 0, s.get("invoice_discount") or 0)
    floor = list(s.get("below_floor_lines") or [])
    try:
        if cint(approve):
            _approver_check(user, profile, p, floor, a.requested_by)
        else:
            from paris_erp.owner import same_user

            if same_user(user, a.requested_by):
                _bad("APPROVAL_SELF", "nobody decides his own request")
            if not _is_owner(user) and not B.manages_branch(a.branch, user):
                _bad("NOT_YOUR_BRANCH", f"{user} is not a branch manager of {a.branch}")
    except DL.DiscountError as e:
        defer("discount_approval_refused", APPROVAL, a.name, reason=e.code, pos_profile=a.pos_profile, details={"approver": user, "code": e.code})
        _throw(e)
    with _writing():
        doc.status = "Approved" if cint(approve) else "Rejected"
        doc.decided_by, doc.decided_on, doc.decision_note = user, now_datetime(), cstr(note).strip()[:500] or None
        doc.flags.ignore_permissions = True
        doc.save()
    log("discount_approval_decided", APPROVAL, a.name, reason=doc.decision_note or doc.status, pos_profile=a.pos_profile, target_user=a.requested_by,
        details={"decision": doc.status, "approver": user, "needs_owner": cint(a.needs_owner)})
    return {"approval": a.name, "status": doc.status}


# ---------------------------------------------------------------- the daily report
def _money_visible(user):
    from paris_erp import blind

    if _is_owner(user):
        return True
    if not B.is_restricted(user):
        return not _d036_blind(user)
    return bool(blind.sees_branch_figures(user))


@frappe.whitelist(methods=["POST", "GET"])
def discount_report(date: str | None = None, branch: str | None = None):
    """Discounts of one day per branch / cashier / salesperson (net of nothing: what was given at the till; returns are listed apart)."""
    user = frappe.session.user
    has_permission("DISC-REPORT", branch=branch)
    if _d036_blind(user):
        _throw(DL.DiscountError("COMPANY_FIGURES", "the discount figures are for the owner account, the accountants and the branches (D-036)"))
    day = str(getdate(date)) if date else str(now_datetime().date())
    back_office = False
    if B.is_restricted(user) and not _is_owner(user):
        mine = set(B.user_branches(user))
        if branch and branch not in mine:
            _throw(DL.DiscountError("NOT_YOUR_BRANCH", f"{branch} is not one of your branches"))
        branches = [branch] if branch else sorted(mine)
    else:
        back_office = branch in (None, "", BACK_OFFICE)           # F37b: invoices made outside the cashier API (chain-wide readers only)
        branches = None if not branch else ([] if branch == BACK_OFFICE else [branch])
    profiles = B.profiles_of_branches(branches) if branches is not None else frappe.get_all("POS Profile", pluck="name")
    has_sp = frappe.get_meta("Sales Invoice Item").has_field("paris_sales_person")      # F5 (paris-f-salesteam) adds it
    rows = _backoffice_report_rows(day, has_sp) if back_office else []
    if not profiles:
        out = DL.summarize(rows, money=_money_visible(user))
        out.update({"date": day, "money": int(_money_visible(user))})
        return out
    data = frappe.db.sql("""select si.name as invoice, si.pos_profile, si.owner as cashier, si.paris_discount_approval as approval, sii.qty,
                            sii.price_list_rate, sii.rate, sii.paris_line_discount, sii.paris_invoice_discount_share"""
                         + (", sii.paris_sales_person as sales_person" if has_sp else ", null as sales_person") + """
                            from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent
                            where si.docstatus = 1 and si.is_return = 0 and si.is_pos = 1 and si.posting_date = %(day)s
                            and si.pos_profile in %(profiles)s and sii.price_list_rate - sii.rate > 0.004""",
                         {"day": day, "profiles": tuple(profiles)}, as_dict=True)
    for d in data:
        line, share = flt(d.paris_line_discount), flt(d.paris_invoice_discount_share)
        if not line and not share:
            line = flt(d.price_list_rate) - flt(d.rate)          # a sale made before F37
        rows.append({"branch": B.branch_of_profile(d.pos_profile), "cashier": d.cashier, "sales_person": d.sales_person, "invoice": d.invoice,
                     "qty": flt(d.qty), "gross": flt(d.price_list_rate) * flt(d.qty), "line_discount": line * flt(d.qty),
                     "invoice_discount": share * flt(d.qty), "approved": int(bool(d.approval))})
    out = DL.summarize(rows, money=_money_visible(user))
    out.update({"date": day, "money": int(_money_visible(user))})
    return out


# ---------------------------------------------------------------- document guards (every route)
def validate_reason(doc, method=None):
    """The reasons list is the owner's (D-091): only the designated owner account adds, changes or removes a reason."""
    if _skip():
        return
    if not _is_owner(frappe.session.user):
        defer("control_change_refused", REASON, doc.name, reason="discount reasons are the owner's", details={"control": REASON})
        _throw(DL.DiscountError("OWNER_ONLY", "only the owner account changes the list of discount reasons"))
    before = None if doc.is_new() else doc.get_doc_before_save()
    log("discount_reason_change", REASON, doc.name, reason="discount reasons list", details={"before": (before.enabled if before else None), "after": doc.enabled})


def trash_reason(doc, method=None):
    if _skip():
        return
    if not _is_owner(frappe.session.user):
        _throw(DL.DiscountError("OWNER_ONLY", "only the owner account changes the list of discount reasons"))


def guarded_write(doc, what):
    if _skip() or is_writing():
        return
    frappe.local.message_log = []
    frappe.throw(_("[DISCOUNT_LOCKED] {0}: written by the PARIS discount actions only.").format(what), frappe.PermissionError, title=_("PARIS discounts"))


def _cond(user):
    if _is_owner(user):
        return ""
    if not user or user == "Guest" or _d036_blind(user):
        return "1=0"
    if not B.is_restricted(user):
        return ""
    parts = ["`tabPARIS Discount Approval`.`requested_by` = {0}".format(frappe.db.escape(user))]
    mine = B.user_branches(user)
    if mine and B.MANAGER_ROLE in frappe.get_roles(user):
        parts.append(f"`tabPARIS Discount Approval`.`branch` in ({B._in_list(sorted(mine))})")
    return "(" + " or ".join(parts) + ")"


def q_approval(user=None, doctype=None):
    return _cond(user or frappe.session.user)


def q_pin(user=None, doctype=None):
    return "" if _is_owner(user or frappe.session.user) else "1=0"


def approval_permission(doc, ptype=None, user=None, **kwargs):
    user = user or frappe.session.user
    if ptype not in READ_TYPES:
        return False
    if _is_owner(user):
        return True
    if not user or user == "Guest" or _d036_blind(user):
        return False
    if doc is None or not hasattr(doc, "get") or not B.is_restricted(user):
        return True
    from paris_erp.owner import same_user

    return same_user(doc.get("requested_by"), user) or (B.MANAGER_ROLE in frappe.get_roles(user) and doc.get("branch") in set(B.user_branches(user)))


def pin_permission(doc, ptype=None, user=None, **kwargs):
    return _is_owner(user or frappe.session.user)


def guard_share(doc, method=None, *args, **kwargs):
    dt, name = doc.get("share_doctype"), cstr(doc.get("share_name"))
    if dt in CLOSED_DTS or (dt == "Version" and bool(name) and frappe.db.get_value("Version", name, "ref_doctype") in CLOSED_DTS):
        _throw(DL.DiscountError("DISCOUNT_NO_SHARE", "discount approvals and PINs are not shared"))


def q_version(user=None, doctype=None):
    if _is_owner(user or frappe.session.user):
        return ""
    return "ifnull(`tabVersion`.`ref_doctype`, '') not in ({0})".format(", ".join(frappe.db.escape(x) for x in CLOSED_DTS))


def version_permission(doc, ptype=None, user=None, **kwargs):
    if doc is None or not hasattr(doc, "get"):
        return True
    return not (doc.get("ref_doctype") in CLOSED_DTS and not _is_owner(user or frappe.session.user))


def _names_in_path(path, doctype):
    out = []
    for prefix in (f"/api/resource/{doctype}/", f"/api/v1/resource/{doctype}/", f"/api/v2/document/{doctype}/"):
        if path.startswith(prefix):
            out.append(path[len(prefix):].split("/")[0].split("?")[0])
    return [n for n in out if n]


def refuse_request(user, path, fd, method=None):
    """Every route (Administrator skips has_permission hooks): a D-036-blind account reaches no discount approval; the PIN hashes and the Version
    rows of both are the owner's alone."""
    from paris_erp import blind

    if not user or user == "Guest" or _is_owner(user):
        return
    fd = fd or {}
    path = unquote(cstr(path))
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    if fd.get("parent") in CLOSED_DTS:
        named.add(fd.get("parent"))
    texts = " ".join([path] + [v for v in fd.values() if isinstance(v, str)]).lower()
    mentioned = [m for m in CLOSED_DTS if m.lower() in texts]
    if PIN in named or PIN in mentioned:
        _throw(DL.DiscountError("PERMISSION", "approval PINs are not open to you"))
    if (APPROVAL in named or mentioned) and _d036_blind(user):
        _throw(DL.DiscountError("COMPANY_FIGURES", "the discount approvals are not open to you (D-036)"))
    if "Version" in named or path.startswith(("/api/resource/Version", "/api/v1/resource/Version", "/api/v2/document/Version")):
        if mentioned:
            _throw(DL.DiscountError("PERMISSION", "the history of discount approvals is not open to you"))
        for n in _names_in_path(path, "Version") + [v for k, v in fd.items() if k in ("name", "docname") and isinstance(v, str)]:
            if frappe.db.get_value("Version", n, "ref_doctype") in CLOSED_DTS:
                _throw(DL.DiscountError("PERMISSION", "the history of discount approvals is not open to you"))


def before_request():
    request = getattr(frappe.local, "request", None)
    if request is None:
        return
    try:
        user = frappe.session.user
    except AttributeError:
        return
    path = getattr(request, "path", "") or ""
    fd = frappe.local.form_dict or {}
    if path.startswith(("/api/", "/printview", "/app/", "/desk/")) or fd.get("cmd"):
        refuse_request(user, path, fd, method=getattr(request, "method", None))


def after_auth():
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()


# ====================================================================================================================================
# F37b (D-120): discounts on Sales Invoices made OUTSIDE the cashier API (desk, REST, back office, wholesale; also a POS document made through
# the logged exception route). The invoice is measured against the server's price (discount_logic.desk_plan), the caps are the owner's per
# person / role (PARIS Discount Cap; none = 0 %), D-097 DISC-BO-GIVE Grant / Ask / Block. Above the cap the invoice is submitted only with an
# approval (request -> the owner, or a person he allowed with DISC-BO-APPROVE, decides -> the SAME requester submits the SAME content).
def backoffice_caps_for(user):
    """The caps of `user` outside the cashier API; None = no limit (the designated owner)."""
    if _is_owner(user):
        return None
    created = str(frappe.db.get_value("User", user, "creation") or "")[:19]
    fields = ["line_pct", "inv_pct", "line_amt", "inv_amt"]
    person = [r for r in frappe.get_all(CAP_DT, filters={"applies_to": "Person", "user": user}, fields=fields + ["user_creation"])
              if created and str(r.user_creation or "")[:19] == created]
    # Administrator holds every role: role rows would hand him the most generous cap of all, so only a row for him counts (none = 0 %)
    roles = [] if user == "Administrator" else frappe.get_all(CAP_DT, filters={"applies_to": "Role", "role": ["in", frappe.get_roles(user) or ["-"]]},
                                                               fields=fields)
    return DL.backoffice_caps(person[0] if person else None, roles)


def _price_list(doc):
    return doc.get("selling_price_list") or frappe.db.get_single_value("Selling Settings", "selling_price_list")


def _server_ref(doc, row, plist, cache):
    """The server's price of one row in the invoice's currency and unit (Item Price on the invoice's price list), or 0 when it has none."""
    key = (row.item_code, plist)
    if key not in cache:
        cache[key] = frappe.get_all("Item Price", filters={"item_code": row.item_code, "price_list": plist},
                                    fields=["price_list_rate", "uom", "customer", "valid_from", "valid_upto"]) if plist and row.item_code else []
    day = getdate(doc.get("posting_date") or now_datetime().date())
    stock_uom = row.get("stock_uom") or frappe.db.get_value("Item", row.item_code, "stock_uom")
    cf = flt(row.get("conversion_factor")) or 1.0
    best = {}
    for ip in cache[key]:
        if ip.valid_from and getdate(ip.valid_from) > day or ip.valid_upto and getdate(ip.valid_upto) < day:
            continue
        if ip.customer and ip.customer != doc.get("customer"):
            continue
        if ip.uom and ip.uom == row.get("uom"):
            price = flt(ip.price_list_rate)
        elif not ip.uom or ip.uom == stock_uom:
            price = flt(ip.price_list_rate) * cf
        else:
            continue
        tier = 1 if ip.customer else 0                       # a price for this customer beats the general one
        best[tier] = max(best.get(tier, 0.0), price)
    if not best:
        return 0.0
    plc, conv = flt(doc.get("plc_conversion_rate")) or 1.0, flt(doc.get("conversion_rate")) or 1.0
    return round(best[max(best)] * plc / conv, 6)


def measure(doc):
    """{"p": desk_plan, "fp": the content fingerprint, "floor": indexes of the rows below the owner's floor, "rows": the measured rows}."""
    plist, cache, rows, floors_ = _price_list(doc), {}, [], []
    conv = flt(doc.get("conversion_rate")) or 1.0
    for row in doc.get("items") or []:
        rate = flt(row.get("rate"))
        ref = max(flt(row.get("price_list_rate")), _server_ref(doc, row, plist, cache))
        if row.get("paris_promotion"):
            # D-146: a line priced by a till promotion that lowered this item on the invoice's day in its branch is measured from the
            # promotion price (checked here on the server, never taken from the line)
            from paris_erp import promotions as PROMO

            pp = PROMO.price_on(row.get("paris_promotion"), row.get("item_code"), doc.get("posting_date"),
                                row.get("warehouse") or doc.get("set_warehouse"), _server_ref(doc, row, plist, cache))
            if pp is not None:
                ref = max(flt(row.get("price_list_rate")), pp)
        if ref <= 0:
            ref = rate                                       # no price anywhere: nothing to measure a line discount against
        net = flt(row.get("net_rate")) if row.get("net_rate") not in (None, "") else rate
        rows.append({"item_code": row.get("item_code"), "qty": flt(row.get("qty")), "uom": row.get("uom"),
                     "conversion_factor": flt(row.get("conversion_factor")) or 1.0, "rate": rate, "net_rate": net, "ref": ref})
        f = floors_at(row.get("warehouse") or doc.get("set_warehouse"), [row.get("item_code")]).get(row.get("item_code"))
        floors_.append(round(f * (flt(row.get("conversion_factor")) or 1.0) / conv, 2) if f else None)
    p = DL.desk_plan(rows, doc.get("write_off_amount") or 0)
    head = {k: doc.get(k) for k in DL._FP_HEAD}
    return {"p": p, "fp": DL.invoice_fingerprint(head, rows), "floor": DL.floor_lines(p, floors_), "rows": rows}


def _invoice_branch(doc):
    return B.branch_of_profile(doc.get("pos_profile")) if doc.get("pos_profile") else None


def _set_row_fields(doc, p):
    for row, x in zip(doc.get("items") or [], p["lines"]):
        row.paris_line_discount = x["unit_line"]
        row.paris_invoice_discount_share = x["unit_inv"]


def _bo_why(errs, floor, decision):
    return "; ".join(errs + ([DL.floor_message(floor)] if floor else []) + (["the owner asks to approve every discount of yours"] if decision == "Ask" else []))


def _bo_approver_check(approver, inv, p, floor, requester):
    """The fixed rules of a back-office approval (checked when deciding AND again when the invoice is submitted)."""
    from paris_erp.owner import same_user

    if not approver or same_user(approver, requester) or same_user(approver, inv.get("owner")):
        _bad("APPROVAL_SELF", "nobody approves his own discount: the owner (or a person he allowed) must")
    branch = _invoice_branch(inv)
    if not _is_owner(approver):
        if _decide("DISC-BO-APPROVE", approver, branch) != "Grant":
            _bad("NOT_ALLOWED", f"{approver} may not approve back-office discounts (the owner can allow it)")
        if B.is_restricted(approver) and (not branch or branch not in B.user_branches(approver)):
            _bad("NOT_YOUR_BRANCH", f"{approver} does not work in the branch of this invoice")
        over = DL.cap_errors(p, backoffice_caps_for(approver))
        if over:
            _bad("APPROVER_CAP", "above the approver's own cap too: the owner must approve (" + "; ".join(over) + ")")
    if floor and _decide("DISC-FLOOR-APPROVE", approver, branch) != "Grant":
        _bad("DISCOUNT_BELOW_FLOOR", DL.floor_message(floor))


def _invoice_approval(doc, m, user, code, why):
    from paris_erp.owner import same_user

    found = frappe.db.sql("""select name from `tabPARIS Discount Approval` where method = 'Invoice' and sales_invoice = %s
                             and status in ('Pending', 'Approved', 'Rejected') order by creation desc limit 1""", (doc.name,))
    if not found:
        _bad(code, why + ": ask for an approval with a reason (request_invoice_discount_approval), then submit this invoice once it is approved")
    a = _row(found[0][0], lock=True)
    if a.status != "Approved":
        _bad("APPROVAL_REQUIRED", f"{a.name} is {a.status}, not approved")
    if not same_user(a.requested_by, user):
        _bad("APPROVAL_INVALID", f"{a.name} was asked by {a.requested_by}: only he submits the approved invoice")
    if a.fingerprint != m["fp"]:
        _bad("APPROVAL_MISMATCH", f"the invoice differs from what {a.name} approved (customer, items, quantities, prices or discounts): ask again")
    decided = get_datetime(a.decided_on)
    if decided.date() != now_datetime().date() or now_datetime() > add_to_date(decided, hours=APPROVAL_HOURS):
        _bad("APPROVAL_EXPIRED", f"{a.name} was approved at {decided:%H:%M}; an approval is used within {APPROVAL_HOURS} hours the same day")
    _bo_approver_check(a.decided_by, doc, m["p"], m["floor"], user)
    return {"by": a.decided_by, "doc": a.name, "reason_code": a.reason_code}


def desk_before_submit(doc, method=None):
    """Sales Invoice before_submit (every route but the cashier API, which checks its own sales in evaluate()). Returns are not discounts."""
    from paris_erp.pos_guard import in_cashier_api

    if _skip() or in_cashier_api() or doc.doctype != "Sales Invoice" or cint(doc.get("is_return")):
        return
    user = frappe.session.user
    owner = _is_owner(user)
    code_asked = doc.get("paris_discount_reason_code")
    doc.paris_discount_approval, doc.paris_discount_approved_by = None, None        # set by the server only
    doc.paris_discount_reason_code = code_asked if _reason_ok(code_asked) else None
    try:
        m = measure(doc)
    except DL.DiscountError as e:
        if owner:
            return
        defer("backoffice_discount_refused", "Sales Invoice", doc.name, reason=e.code, pos_profile=doc.get("pos_profile") or None,
              details={"code": e.code, "seller": user, "before": {"discount asked": "yes"}, "after": {"refused": e.code}})      # complete row (review 5 N03)
        _throw(e)
    p = m["p"]
    _set_row_fields(doc, p)
    if not p["has_discount"]:
        return
    ap, errs, decision = None, [], "Grant"
    if not owner:
        try:
            decision = _decide("DISC-BO-GIVE", user, _invoice_branch(doc))
            if decision == "Block":
                _bad("DISCOUNT_NOT_ALLOWED", "you may not give discounts on invoices (the owner can allow it)")
            errs = DL.cap_errors(p, backoffice_caps_for(user))
            if errs or m["floor"] or decision == "Ask":
                code = "DISCOUNT_OVER_LIMIT" if (errs or decision == "Ask") else "DISCOUNT_BELOW_FLOOR"
                ap = _invoice_approval(doc, m, user, code, _bo_why(errs, m["floor"], decision))
        except DL.DiscountError as e:
            defer("backoffice_discount_refused", "Sales Invoice", doc.name, reason=e.code, pos_profile=doc.get("pos_profile") or None,
                  details={"code": e.code, "seller": user, "discount": p["total_discount"], "gross": p["gross"], "below_floor_lines": m["floor"],
                           "before": {"discount asked": p["total_discount"], "gross": p["gross"]}, "after": {"refused": e.code}})      # complete row (review 5 N03)
            _throw(e)
    if ap:
        with _writing():
            frappe.db.set_value(APPROVAL, ap["doc"], {"status": "Used", "used_on": now_datetime()}, update_modified=False)
        doc.paris_discount_approval, doc.paris_discount_approved_by = ap["doc"], ap["by"]
        doc.paris_discount_reason_code = ap["reason_code"]
        log("discount_approved", "Sales Invoice", doc.name, reason=ap["reason_code"], pos_profile=doc.get("pos_profile") or None, target_user=ap["by"],
            details={"approval": ap["doc"], "method": "Invoice", "approved_by": ap["by"], "seller": user, "below_floor_lines": m["floor"],
                     "before": {"gross": p["gross"]}, "after": {"net": p["net"], "discount": p["total_discount"], "invoice_discount": p["invoice_discount"]}})
    log("backoffice_discount", "Sales Invoice", doc.name, reason=doc.paris_discount_reason_code or ("owner" if owner else "within the caps"),
        pos_profile=doc.get("pos_profile") or None,
        details={"seller": user, "customer": doc.get("customer"), "gross": p["gross"], "discount": p["total_discount"], "net": p["net"],
                 "invoice_discount": p["invoice_discount"], "approval": ap["doc"] if ap else None, "by_owner": int(owner)})


def _summary_invoice(doc, m, errs):
    p = m["p"]
    return {"lines": [{"item_code": x["item_code"], "qty": x["qty"], "price": x["price"], "line_discount_per_piece": x["unit_line"],
                       "invoice_discount_per_piece": x["unit_inv"], "net_price": x["rate"], "below_floor": int(i in m["floor"])}
                      for i, x in enumerate(p["lines"], start=1)],
            "gross": p["gross"], "total_discount": p["total_discount"], "net": p["net"], "invoice_discount": p["invoice_discount"],
            "over_cap": errs, "below_floor_lines": m["floor"], "pos_profile": doc.get("pos_profile"), "invoice": doc.name,
            "customer": doc.get("customer"), "currency": doc.get("currency")}


@frappe.whitelist(methods=["POST"])
def request_invoice_discount_approval(invoice: str, reason_code: str | None = None, reason: str | None = None):
    """The person who will submit a draft Sales Invoice (outside the cashier screen) asks for its discount above his cap. The owner (or a person
    he allowed) decides from the approvals inbox; the same person then submits the SAME invoice (any change needs a new request)."""
    user = frappe.session.user
    if not isinstance(invoice, str) or not frappe.db.exists("Sales Invoice", invoice):
        _throw(DL.DiscountError("BAD_PAYLOAD", "no such invoice"), perm=False)
    doc = frappe.get_doc("Sales Invoice", invoice)
    if not frappe.has_permission("Sales Invoice", "submit", doc=doc, user=user):
        _throw(DL.DiscountError("NOT_ALLOWED", "you cannot submit this invoice"))
    try:
        if cint(doc.docstatus) != 0 or cint(doc.is_return):
            _bad("BAD_PAYLOAD", "only a draft sales invoice (not a return) needs a discount approval")
        m = measure(doc)
        p = m["p"]
        branch = _invoice_branch(doc)
        decision = _decide("DISC-BO-GIVE", user, branch)
        if decision == "Block":
            _bad("DISCOUNT_NOT_ALLOWED", "you may not give discounts on invoices (the owner can allow it)")
        errs = DL.cap_errors(p, backoffice_caps_for(user)) if p["has_discount"] else []
        if _is_owner(user) or not (p["has_discount"] and (errs or m["floor"] or decision == "Ask")):
            _bad("NO_APPROVAL_NEEDED", "this invoice is within your limits: submit it")
        if not _reason_ok(reason_code):
            _bad("DISCOUNT_REASON_REQUIRED", "choose the reason of this discount from the owner's list")
    except DL.DiscountError as e:
        defer("backoffice_discount_refused", "Sales Invoice", invoice, reason=e.code, details={"code": e.code, "seller": user, "step": "request"})
        _throw(e, perm=e.code in ("DISCOUNT_NOT_ALLOWED",))
    with _writing():
        for old in frappe.get_all(APPROVAL, filters={"method": "Invoice", "sales_invoice": doc.name, "status": ["in", ["Pending", "Approved"]]}, pluck="name"):
            frappe.db.set_value(APPROVAL, old, {"status": "Rejected", "decision_note": "replaced by a new request"}, update_modified=False)
        a = frappe.get_doc({"doctype": APPROVAL, "status": "Pending", "method": "Invoice", "pos_profile": doc.get("pos_profile") or None, "branch": branch,
                            "company": doc.company, "requested_by": user, "requested_on": now_datetime(), "reason_code": reason_code,
                            "reason": cstr(reason).strip()[:500] or None, "fingerprint": m["fp"], "sales_invoice": doc.name,
                            "needs_owner": int(bool(m["floor"])), "discount_total": p["total_discount"],
                            "discount_percent": round(p["total_discount"] * 100.0 / p["gross"], 2) if p["gross"] else 0,
                            "summary": json.dumps(_summary_invoice(doc, m, errs), ensure_ascii=False, default=str)})
        a.flags.ignore_permissions = True
        a.flags.ignore_links = True
        a.insert()
    log("discount_approval_requested", APPROVAL, a.name, reason=reason_code, pos_profile=doc.get("pos_profile") or None,
        details={"invoice": doc.name, "discount": p["total_discount"], "over_cap": errs, "below_floor_lines": m["floor"], "needs_owner": int(bool(m["floor"]))})
    return {"approval": a.name, "status": "Pending", "needs_owner": int(bool(m["floor"]))}


def _decide_invoice(a, approve, note):
    from paris_erp.owner import same_user

    user = frappe.session.user
    if not _is_owner(user):
        PR.require("DISC-BO-APPROVE", ACTIONS["DISC-BO-APPROVE"], _(WHAT["DISC-BO-APPROVE"]), branch=a.branch, reference=(APPROVAL, a.name))
        if _d036_blind(user):
            _throw(DL.DiscountError("COMPANY_FIGURES", "the discount approvals are not open to you (D-036)"))
    if a.status != "Pending":
        _throw(DL.DiscountError("APPROVAL_DECIDED", f"{a.name} is already {a.status}"), perm=False)
    doc = frappe.get_doc(APPROVAL, a.name)
    if getdate(doc.requested_on) != now_datetime().date():
        _throw(DL.DiscountError("APPROVAL_EXPIRED", f"{a.name} was asked on another day"), perm=False)
    try:
        if not a.sales_invoice or cint(frappe.db.get_value("Sales Invoice", a.sales_invoice, "docstatus")) != 0:
            _bad("APPROVAL_INVALID", f"{a.name}: its invoice is no longer a draft")
        inv = frappe.get_doc("Sales Invoice", a.sales_invoice)
        m = measure(inv)
        if m["fp"] != a.fingerprint:
            _bad("APPROVAL_MISMATCH", f"the invoice changed after {a.name} was asked: it needs a new request")
        if cint(approve):
            _bo_approver_check(user, inv, m["p"], m["floor"], a.requested_by)
        elif same_user(user, a.requested_by) or same_user(user, inv.owner):
            _bad("APPROVAL_SELF", "nobody decides his own request")
    except DL.DiscountError as e:
        defer("discount_approval_refused", APPROVAL, a.name, reason=e.code, details={"approver": user, "code": e.code, "invoice": a.sales_invoice})
        _throw(e)
    with _writing():
        doc.status = "Approved" if cint(approve) else "Rejected"
        doc.decided_by, doc.decided_on, doc.decision_note = user, now_datetime(), cstr(note).strip()[:500] or None
        doc.flags.ignore_permissions = True
        doc.flags.ignore_links = True
        doc.save()
    log("discount_approval_decided", APPROVAL, a.name, reason=doc.decision_note or doc.status, target_user=a.requested_by,
        details={"decision": doc.status, "approver": user, "invoice": a.sales_invoice, "needs_owner": cint(a.needs_owner)})
    return {"approval": a.name, "status": doc.status}


@frappe.whitelist(methods=["POST", "GET"])
def backoffice_caps():
    """My own caps outside the cashier screen (for the desk button): what I may give without asking."""
    user = frappe.session.user
    c = backoffice_caps_for(user)
    decision = _decide("DISC-BO-GIVE", user)
    return {"caps": c, "unlimited": int(c is None), "allowed": int(decision != "Block"), "approval_for_every_discount": int(decision == "Ask"),
            "reasons": reasons()}


def _backoffice_report_rows(day, has_sp):
    data = frappe.db.sql("""select si.name as invoice, si.owner as cashier, si.paris_discount_approval as approval, sii.qty, sii.rate,
                            sii.paris_line_discount, sii.paris_invoice_discount_share"""
                         + (", sii.paris_sales_person as sales_person" if has_sp else ", null as sales_person") + """
                            from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent
                            where si.docstatus = 1 and si.is_return = 0 and ifnull(si.pos_profile, '') = '' and si.posting_date = %(day)s
                            and (sii.paris_line_discount > 0.004 or sii.paris_invoice_discount_share > 0.004)""", {"day": day}, as_dict=True)
    return [{"branch": BACK_OFFICE, "cashier": d.cashier, "sales_person": d.sales_person, "invoice": d.invoice, "qty": flt(d.qty),
             "gross": (flt(d.rate) + flt(d.paris_line_discount)) * flt(d.qty), "line_discount": flt(d.paris_line_discount) * flt(d.qty),
             "invoice_discount": flt(d.paris_invoice_discount_share) * flt(d.qty), "approved": int(bool(d.approval))} for d in data]


def backoffice_feed(start, end):
    """F15 merge point (paris-f-anomaly reads only is_pos invoices): the discounted Sales Invoices made outside the cashier API between start and
    end, in the row shape the anomaly rules read (anomaly.collect: data["invoices"] += discounts.backoffice_feed(start, end))."""
    heads = frappe.db.sql("""select si.name, si.customer, si.owner, si.modified_by, si.docstatus, si.grand_total, si.creation as created,
                             si.additional_discount_percentage, si.write_off_amount
                             from `tabSales Invoice` si where si.docstatus = 1 and si.is_return = 0 and ifnull(si.pos_profile, '') = ''
                             and si.creation between %(start)s and %(end)s and exists (select 1 from `tabSales Invoice Item` sii where sii.parent = si.name
                             and (sii.paris_line_discount > 0.004 or sii.paris_invoice_discount_share > 0.004))""",
                          {"start": get_datetime(start), "end": get_datetime(end)}, as_dict=True)
    out = []
    for h in heads:
        items = frappe.get_all("Sales Invoice Item", filters={"parent": h.name, "parenttype": "Sales Invoice"},
                               fields=["item_code", "qty", "rate", "net_rate", "paris_line_discount", "paris_invoice_discount_share"], order_by="idx asc")
        rows = [{"item_code": x.item_code, "qty": flt(x.qty), "rate": flt(x.rate), "ref": flt(x.rate) + flt(x.paris_line_discount),
                 "net_rate": flt(x.rate) - flt(x.paris_invoice_discount_share)} for x in items]
        try:
            p = DL.desk_plan(rows, h.write_off_amount or 0)
        except DL.DiscountError:
            continue
        out.append(DL.anomaly_row(dict(h, branch=None, created=str(h.created)), p))
    return out
