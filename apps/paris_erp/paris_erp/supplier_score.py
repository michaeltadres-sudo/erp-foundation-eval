"""F30 SUPPLIER SCORECARD (owner decision D-086). The rules and the score are in supplier_score_logic.py; this is the Frappe side. Read-only:
nothing here writes a document, posts, changes a price or sends a message (no PARIS WhatsApp Message either).

get_scorecard: per supplier and season of one company, sell-through, gross margin, return-to-supplier rate, defect rate (F31 when on the site,
else "غير متاح"), price changes (F13 when on the site, else "غير متاح"), on-time delivery against the PO line's date, open balance and claims,
the score and the ranking, with every numerator and denominator. Sources (read only): the F2 lot ledger (supplier_claim.build: the stock ledger,
not cancelled, matched to the supplier's lots oldest first); submitted Purchase Receipts (not returns) linked to a submitted Purchase Order
line of the same supplier and company (a cancelled document, or the cancelled original of an amendment, is left out); the supplier's GL
Entries (not cancelled) of the company; the F2 claim rows; PARIS Supplier Alert (F13) and PARIS Damaged Lot (F31) only when their doctypes exist.

Who may do what is the owner's per-person choice (D-097, permission_rules): ACTIONS below. Defaults: the owner always; SSC-VIEW nobody else;
SSC-MARGIN (margin, cost, open balance, claims) the cost readers of cost_guard (D-099: a per-person choice through D-097, not fixed roles).
Fixed (not configurable): Guest; once an owner is designated, Administrator and a non-owner System Manager who is no accountant (D-036,
[COMPANY_FIGURES]); a PARIS cashier or branch manager (cost_guard.STAFF_ROLES) and any branch-scoped person: the scorecard covers the whole
chain, so branch isolation refuses it whatever rule the owner made. The settings are the owner's alone (SSC-SETTINGS is not delegable):
validate_settings."""
import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

from paris_erp import branch as B
from paris_erp import cost_guard as CG
from paris_erp import permission_rules as PR
from paris_erp import settings_read
from paris_erp import supplier_score_logic as L

# D-097: the actions of this feature and their DEFAULT roles. SSC-SETTINGS is the owner's alone and is not listed (not delegable).
ACTIONS = {"SSC-VIEW": (), "SSC-MARGIN": tuple(CG.COST_READERS)}
F13_DOCTYPE = "PARIS Supplier Alert"
F31_DOCTYPE = "PARIS Damaged Lot"
F31_DEFECT_REASONS = ("Factory defect", "Customer return defect")


def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(is_owner(user))


def _fixed_out(user):
    from paris_erp import blind

    if not user or user == "Guest":
        return "NOT_ALLOWED"
    if blind.owner_only_figures(user):
        return "COMPANY_FIGURES"
    if user == "Administrator":
        return "NOT_ALLOWED"
    if set(frappe.get_roles(user)) & set(CG.STAFF_ROLES) or B.is_restricted(user):
        return "NOT_ALLOWED"
    return None


def viewer(user=None):
    """{"user", "owner", "fixed", "view", "cost"}: view / cost = the D-097 decisions of SSC-VIEW / SSC-MARGIN."""
    user = user or frappe.session.user
    if _is_owner(user):
        return {"user": user, "owner": True, "fixed": None, "view": "Grant", "cost": "Grant"}
    fixed = _fixed_out(user)
    if fixed:
        return {"user": user, "owner": False, "fixed": fixed, "view": "Block", "cost": "Block"}
    return {"user": user, "owner": False, "fixed": None, "view": PR.decide(user, "SSC-VIEW", ACTIONS["SSC-VIEW"]),
            "cost": PR.decide(user, "SSC-MARGIN", ACTIONS["SSC-MARGIN"])}


def has_permission(action, what):
    """The permission gate of the whitelisted call (D-097 + the fixed rules above). Refuses with PermissionError: [COMPANY_FIGURES] (D-036),
    [NOT_ALLOWED] (a fixed refusal or Block), [ASK_OWNER] (Ask: logged and the owner alerted). Returns the viewer."""
    v = viewer(frappe.session.user)
    if v["fixed"] == "COMPANY_FIGURES":
        frappe.throw(_("[COMPANY_FIGURES] {0}: the suppliers' figures are the owner's (D-036).").format(what), frappe.PermissionError, title=_("PARIS"))
    if v["fixed"]:
        frappe.throw(_("[NOT_ALLOWED] {0}: you do not have this permission.").format(what), frappe.PermissionError, title=_("PARIS"))
    key = "view" if action == "SSC-VIEW" else "cost"
    if v[key] != "Grant":
        PR.require(action, ACTIONS[action], what)          # Ask: [ASK_OWNER], logged, the owner alerted; Block: [NOT_ALLOWED]
    return v


# ---------------------------------------------------------------- the owner's settings
def _raw_settings():
    return {f: settings_read.raw(f) for f in L.NUMERIC_FIELDS}


def settings():
    """The settings in force (a missing row is the default). A damaged value raises [SSC_SETUP]: nothing is scored on nonsense."""
    try:
        return L.norm_settings(_raw_settings())
    except ValueError as e:
        frappe.throw(_("[SSC_SETUP] The supplier scorecard settings are not valid ({0}); the owner corrects them in PARIS Settings.").format(cstr(e)),
                     frappe.ValidationError, title=_("PARIS"))


def validate_settings(doc, method=None):
    """PARIS Settings validate: the SSC fields are the owner's alone (a fresh reason, logged before and after through limits.py), with his own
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
    if not changed:
        return
    what = ", ".join(sorted(changed))
    if not _is_owner(frappe.session.user):
        from paris_erp import audit_log

        audit_log.defer("control_change_refused", "PARIS Settings", "PARIS Settings", reason="supplier scorecard settings",
                        details={"control": "supplier scorecard settings", "fields": what, "user": frappe.session.user})
        frappe.throw(_("[OWNER_ONLY] Only the owner changes the supplier scorecard settings ({0}).").format(what), frappe.PermissionError, title=_("PARIS"))
    from paris_erp import access_control as AC
    from paris_erp import audit_log, stepup
    from paris_erp.owner import owner_account

    if owner_account() and AC.mode() == "enforce":
        if not AC._owner_himself():
            AC._refuse_direct("AC-STEPUP", "change of the supplier scorecard settings", why="owner session required")
        if audit_log.auth_method() != "bench" and stepup.needed():
            AC._refuse_direct("AC-STEPUP", "change of the supplier scorecard settings", why="step-up required")
    try:
        L.norm_settings({f: doc.get(f) for f in L.NUMERIC_FIELDS})
    except ValueError as e:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)), frappe.ValidationError, title=_("PARIS"))
    info = doc.flags.get("paris_limit_change")
    if info:
        info["changes"].update(changed)            # one logged change with the other limits of this save
    else:
        before = doc.get_doc_before_save() or frappe._dict({limits.SETTINGS_REASON: settings_read.raw(limits.SETTINGS_REASON)})
        limits._require(doc, limits.SETTINGS_REASON, changed, before, False, "PARIS Settings")


# ---------------------------------------------------------------- the data (read only)
def _scalar(name, v):
    if v is None or v == "":
        return None
    if not isinstance(v, str) or v.lstrip().startswith(("[", "{")):
        frappe.throw(_("[BAD_PAYLOAD] {0} must be plain text.").format(name), frappe.ValidationError, title=_("PARIS"))
    return v.strip() or None


def _company(company):
    company = company or frappe.defaults.get_global_default("company") or (frappe.get_all("Company", pluck="name", order_by="name asc", limit=1) or [None])[0]
    if not company or not frappe.db.exists("Company", company):
        frappe.throw(_("[BAD_PAYLOAD] Unknown company {0}.").format(company), frappe.ValidationError, title=_("PARIS"))
    return company


def _item_seasons(codes):
    out = {}
    codes = sorted({c for c in codes if c})
    for i in range(0, len(codes), 500):
        for r in frappe.get_all("Item", filters={"name": ["in", codes[i:i + 500]]}, fields=["name", "paris_season"], limit_page_length=0):
            out[r.name] = r.paris_season or L.NO_SEASON
    return out


def _receipt_lines(company):
    """Receipt lines with the PO line's date: submitted receipts (no returns) against a submitted PO of the same supplier and company."""
    return frappe.db.sql(
        """select pr.supplier, coalesce(nullif(pri.paris_season, ''), nullif(it.paris_season, ''), %(none)s) as season,
                  pr.posting_date, coalesce(poi.schedule_date, po.schedule_date) as schedule_date
           from `tabPurchase Receipt Item` pri
           join `tabPurchase Receipt` pr on pr.name = pri.parent and pri.parenttype = 'Purchase Receipt'
           join `tabPurchase Order Item` poi on poi.name = pri.purchase_order_item
           join `tabPurchase Order` po on po.name = poi.parent
           left join `tabItem` it on it.name = pri.item_code
           where pr.docstatus = 1 and ifnull(pr.is_return, 0) = 0 and pr.company = %(c)s
             and po.docstatus = 1 and po.supplier = pr.supplier and po.company = pr.company""",
        {"c": company, "none": L.NO_SEASON}, as_dict=True)


def _balances(company):
    rows = frappe.db.sql(
        """select party, sum(credit - debit) as bal from `tabGL Entry`
           where party_type = 'Supplier' and company = %(c)s and is_cancelled = 0 group by party""", {"c": company}, as_dict=True)
    return {r.party: flt(r.bal, 2) for r in rows}


def _claims(led, whs):
    out = {}
    for r in led.claim_rows("owner"):
        if r.get("branch") in whs:
            k = (r["supplier"], r["season"])
            out[k] = out.get(k, 0) + flt(r["claim"])
    return out


def _price_changes(company):
    """F13 (paris-f-supplier-watch): its price change alerts, or None while F13 is not on the site."""
    if not frappe.db.exists("DocType", F13_DOCTYPE):
        return None
    rows = frappe.get_all(F13_DOCTYPE, filters={"kind": "Price Change", "status": ["not in", ["Cancelled", "Superseded"]]},
                          fields=["supplier", "item_code", "branch"], limit_page_length=0)
    whs = set(frappe.get_all("Warehouse", filters={"company": company}, pluck="name"))
    seasons = _item_seasons(r.item_code for r in rows)
    out = {}
    for r in rows:
        if r.branch and r.branch not in whs:
            continue
        k = (r.supplier, seasons.get(r.item_code, L.NO_SEASON))
        out[k] = out.get(k, 0) + 1
    return out


def _defects(company):
    """F31 (paris-f-damaged): defective pieces recorded against a supplier, or None while F31 is not on the site."""
    if not frappe.db.exists("DocType", F31_DOCTYPE):
        return None
    filters = {"reason": ["in", list(F31_DEFECT_REASONS)], "supplier": ["is", "set"], "company": company}
    if frappe.get_meta(F31_DOCTYPE).is_submittable:
        filters["docstatus"] = 1
    rows = frappe.get_all(F31_DOCTYPE, filters=filters, fields=["supplier", "item_code", "qty"], limit_page_length=0)
    seasons = _item_seasons(r.item_code for r in rows)
    out = {}
    for r in rows:
        k = (r.supplier, seasons.get(r.item_code, L.NO_SEASON))
        out[k] = out.get(k, 0) + cint(r.qty)
    return out


def compute(company, cfg, with_cost, season=None, supplier=None):
    from paris_erp import supplier_claim as SC

    whs = set(frappe.get_all("Warehouse", filters={"company": company}, pluck="name"))
    led = SC.build()
    agg = L.aggregate(led.lots, led.cons, led.returned_to_supplier, whs=whs)
    ontime = L.on_time(_receipt_lines(company), grace_days=cfg["ssc_grace_days"])
    rows = L.scorecard(agg, ontime, cfg, with_cost, price_changes=_price_changes(company), defects=_defects(company),
                       balances=_balances(company) if with_cost else None, claims=_claims(led, whs) if with_cost else None,
                       season=season, supplier=supplier)
    return rows, bool(SC.pending_reposts())


# ---------------------------------------------------------------- the owner's screen (API)
@frappe.whitelist()
def get_scorecard(season=None, supplier=None, company=None, with_cost=None):
    """The supplier scorecard (تقييم الموردين). with_cost: empty = the margin and money columns when you may see them; 1 = ask for them
    (refused without the SSC-MARGIN permission); 0 = never."""
    v = has_permission("SSC-VIEW", _("Seeing the supplier scorecard"))
    season, supplier, company = _scalar("season", season), _scalar("supplier", supplier), _scalar("company", company)
    want = _scalar("with_cost", None if with_cost is None else cstr(with_cost))
    if want not in (None, "0", "1"):
        frappe.throw(_("[BAD_PAYLOAD] with_cost is 0 or 1."), frappe.ValidationError, title=_("PARIS"))
    if want == "1":
        has_permission("SSC-MARGIN", _("Seeing the suppliers' margin, cost, balance and claims"))
        cost = True
    else:
        cost = want is None and v["cost"] == "Grant"
    company = _company(company)
    cfg = settings()
    rows, provisional = compute(company, cfg, cost, season=season, supplier=supplier)
    return {"rows": rows, "company": company, "season": season, "with_cost": cost, "basis": "with_margin" if cost else "without_margin",
            "provisional": provisional, "f13": bool(frappe.db.exists("DocType", F13_DOCTYPE)),
            "f31": bool(frappe.db.exists("DocType", F31_DOCTYPE)), "weights": {k: cfg[f] for k, f in L.WEIGHTS.items()}, "labels": L.LABELS_AR}
