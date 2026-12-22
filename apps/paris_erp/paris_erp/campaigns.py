"""F28 SEASONAL CUSTOMER CAMPAIGNS (owner decision D-085): prepared, approved by the owner, messages QUEUED, never sent.
The pure rules are in campaign_logic.py; this is the Frappe side (docs/features/F28.md).

- A campaign (PARIS Campaign) is a Draft while it is prepared: occasion, Arabic message, the customers it is for (segment) and an optional
  discount code with limits. The owner approves exactly what he previewed (content fingerprint) with his step-up code; an approved campaign
  is not edited (the owner sends it back to Draft before queueing, never after). Queueing writes ONE PARIS Campaign Recipient per customer
  (a unique key: at most once per customer per campaign, whatever is re-run) and ONE PARIS WhatsApp Message per recipient, status Pending.
  Nothing is sent here: sending waits for the official WhatsApp decision.
- Opt-out (Customer.paris_marketing_opt_out) is respected at every step: the segment leaves out an opted-out customer and every customer with
  the same mobile; ticking it later withdraws the customer's pending campaign messages (status Failed, "OPTED_OUT"); a campaign message of an
  opted-out customer can never be set back to Pending; anybody may tick it, only the owner (or whom he allows: CAMP-OPTIN) clears it.
- D-134 (3) (Michael, 21 Dec: opt-in, replacing the opt-out basis of D-110): a campaign reaches ONLY customers with a recorded consent
  (Customer.paris_marketing_consent, when: paris_consent_on), read at the segment and again at the moment of queueing; recording it is
  CAMP-CONSENT (default: the branch staff who may tick an opt-out), withdrawing it is anybody's and withdraws the pending messages. An opt-out
  always wins over a consent. Invoices and alerts are not campaigns and are unchanged.
- The discount code is used at the till (api/pos.py, campaign_code): only by a customer the campaign reached, within its dates, within the
  per-customer and total limits (counted with locking reads, a cancelled invoice frees its use), never together with another invoice discount,
  and never taking a line below the price floor (cost x the floor %, F37's setting when present, else 100 % of cost).
- Who may do what (D-097, the owner's per-person choice through PARIS Permission Rule; ACTIONS below are the defaults):
    CAMP-PREPARE      prepare / edit draft campaigns and preview counts                 default: nobody but the owner
    CAMP-VIEW-BRANCH  see a campaign's customers and report for one's OWN branches       default: nobody but the owner
    CAMP-OPTIN        clear a customer's opt-out                                         default: nobody but the owner
    CAMP-OPTOUT       tick a customer's opt-out                                          default: cashiers, branch managers, sales and accounts staff
  Fixed (never configurable): approving, sending back to draft, queueing and closing are the owner's own acts with his step-up code; branch
  isolation (a branch viewer sees his branches' customers only, never another branch's, never the whole chain); D-036 (a non-owner System Manager
  who is no accountant and Administrator see nothing of the campaigns once an owner is designated: the counts and sales are company figures);
  no export, print, e-mail or share of campaigns, their customers, their uses or their messages; logging (PARIS Audit Log)."""
import contextlib
import json

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, getdate, now_datetime

from paris_erp import branch as B
from paris_erp import campaign_logic as L
from paris_erp import clock
from paris_erp import permission_rules as PR

DT = "PARIS Campaign"
RECIPIENT = "PARIS Campaign Recipient"
REDEMPTION = "PARIS Campaign Redemption"
PWA = "PARIS WhatsApp Message"
OWN = (DT, RECIPIENT, REDEMPTION)
OPT = "paris_marketing_opt_out"
CONSENT = "paris_marketing_consent"            # D-134 (3): opt-in
OPTOUT_ROLES = ("PARIS Cashier", B.MANAGER_ROLE, "Sales User", "Sales Manager", "Accounts User", "Accounts Manager", "System Manager")
ACTIONS = {"CAMP-PREPARE": (), "CAMP-VIEW-BRANCH": (), "CAMP-OPTIN": (), "CAMP-OPTOUT": OPTOUT_ROLES,
           "CAMP-CONSENT": OPTOUT_ROLES,          # D-134 (3): who records a customer's consent (the owner may change it per person, D-097)
           "CAMP-INBOUND": ("PARIS WhatsApp Gateway",)}      # D-138 (2): who reports an incoming WhatsApp stop message (the provider's account)
CONTROLLED = ("status", "prepared_by", "approved_by", "approved_on", "approved_fingerprint", "queued_on", "queued_count", "skipped_count", "closed_on")
SIZE_ATTRIBUTES = ("Size", "size", "المقاس", "مقاس")
FLOOR_SETTING = "discount_floor_cost_percent"          # F37's owner setting (read only here); absent = the floor is the cost itself
LOCKED_MESSAGE = ("phone", "customer_name", "message", "sales_invoice", "paris_campaign", "paris_campaign_customer")


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _writing():
    return cint(frappe.flags.get("paris_campaign_writer")) > 0


class _Writer:
    def __enter__(self):
        frappe.flags.paris_campaign_writer = cint(frappe.flags.get("paris_campaign_writer")) + 1

    def __exit__(self, *a):
        frappe.flags.paris_campaign_writer = cint(frappe.flags.get("paris_campaign_writer")) - 1


def _locked(what):
    frappe.throw(_("[CAMPAIGN_LOCKED] {0}").format(what), frappe.PermissionError, title=_("PARIS campaigns"))


def _bad(code, what):
    frappe.throw(_("[{0}] {1}").format(code, what), frappe.ValidationError, title=_("PARIS campaigns"))


# ---------------------------------------------------------------- who sees what
def _owner_view(user):
    from paris_erp.owner import is_owner, owner_account

    return is_owner(user) or (user == "Administrator" and not owner_account())


def _strictest(user, action):
    """The strictest of the owner's rules for this person: the general one and one per branch of his."""
    order = ("Grant", "Ask", "Block")
    best = PR.decide(user, action, ACTIONS[action])
    for b in sorted(B.user_branches(user) or []) if B.is_restricted(user) else []:
        d = PR.decide(user, action, ACTIONS[action], b)
        if order.index(d) > order.index(best):
            best = d
    return best


def viewer(user=None):
    from paris_erp import blind

    user = user or frappe.session.user
    if _owner_view(user):
        return {"user": user, "owner": True, "prepare": True, "branches": None, "fixed_out": False}
    fixed_out = user in ("Guest", "Administrator") or blind.owner_only_figures(user)
    prepare = not fixed_out and _strictest(user, "CAMP-PREPARE") == "Grant"
    branches = set()
    if not fixed_out and B.is_restricted(user):
        branches = {b for b in B.user_branches(user) if PR.decide(user, "CAMP-VIEW-BRANCH", ACTIONS["CAMP-VIEW-BRANCH"], b) == "Grant"}
    return {"user": user, "owner": False, "prepare": prepare, "branches": branches, "fixed_out": fixed_out}


def _sees_campaigns(v):
    return v["owner"] or v["prepare"] or bool(v["branches"])


def q_campaign(user=None, doctype=None):
    v = viewer(user)
    return "" if _sees_campaigns(v) else "1=0"


def _q_rows(table, user):
    v = viewer(user)
    if v["owner"]:
        return ""
    if not v["branches"]:
        return "1=0"
    return f"{table}.`branch` in ({B._in_list(sorted(v['branches']))})"


def q_recipient(user=None, doctype=None):
    return _q_rows("`tabPARIS Campaign Recipient`", user)


def q_redemption(user=None, doctype=None):
    return _q_rows("`tabPARIS Campaign Redemption`", user)


def q_whatsapp(user=None, doctype=None):
    """A campaign's messages are the owner's alone (the branch viewer sees the customers through the recipients)."""
    return "" if viewer(user)["owner"] else "ifnull(`tabPARIS WhatsApp Message`.`paris_campaign`, '') = ''"


def has_permission(doc, ptype=None, user=None, **kwargs):
    user = user or frappe.session.user
    v = viewer(user)
    if ptype in ("export", "print", "email", "share", "import"):
        return False                     # personal data: never exported, printed, mailed or shared (Administrator: the route guard)
    if isinstance(doc, str):
        return _sees_campaigns(v)
    if v["owner"]:
        return True
    if doc.doctype == DT:
        if ptype in (None, "read", "select", "report"):
            return _sees_campaigns(v)
        return v["prepare"] and ptype in ("write", "create", "delete")
    if ptype not in (None, "read", "select", "report"):
        return False
    return bool(doc.get("branch")) and doc.get("branch") in (v["branches"] or set())


def whatsapp_permission(doc, ptype=None, user=None, **kwargs):
    """The one has_permission hook of PARIS WhatsApp Message: the branch rule first, then the campaign rule (the owner's alone)."""
    user = user or frappe.session.user
    if not B.has_permission(doc, ptype=ptype, user=user):
        return False
    if not isinstance(doc, str) and doc.get("paris_campaign") and not viewer(user)["owner"]:
        return False
    return True


# ---------------------------------------------------------------- every route (Administrator skips has_permission hooks)
def refuse_request(user, path, fd):
    from paris_erp import blind

    if not user or user == "Guest" or not blind.owner_only_figures(user):
        return
    fd = fd or {}
    named = blind._doctypes_named(fd) | {blind._doctype_of(cstr(path), fd)}
    if fd.get("parent") in OWN:
        named.add(fd.get("parent"))
    if named & set(OWN) or blind.method_of(cstr(path), fd) in ("paris_erp.campaigns.campaign_report", "paris_erp.campaigns.recipients"):
        frappe.throw(_("[COMPANY_FIGURES] The campaigns and their customers are the owner's (D-036)."), frappe.PermissionError)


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
    if path.startswith(("/api/", "/printview", "/app/", "/desk")) or fd.get("cmd"):
        refuse_request(user, path, fd)


def after_auth():
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()


def guard_share(doc, method=None, *args, **kwargs):
    """A DocShare opens a document past every has_permission hook: never a campaign, a recipient, a use or a campaign message."""
    if _skip():
        return
    dt, name = doc.get("share_doctype"), cstr(doc.get("share_name"))
    if dt in OWN or (dt == PWA and name and frappe.db.get_value(PWA, name, "paris_campaign")):
        _locked(_("A campaign, its customers, its uses and its messages are never shared ({0} {1}).").format(dt, name))


def guard_version(doc, method=None, *args, **kwargs):
    if not _skip() and doc.get("ref_doctype") in OWN:
        _locked(_("No change history is kept for the campaigns (the audit log records every act)."))


# ---------------------------------------------------------------- the campaign document
def _stored(name):
    return frappe.db.get_value(DT, name, list(L.CONTENT_FIELDS) + list(CONTROLLED), as_dict=True) or frappe._dict()


def _norm(f, v):
    if v in (None, ""):
        return ""
    if f in ("seg_min_spend", "discount_percent"):
        return f"{flt(v):.4f}"
    if f in ("seg_spend_days", "seg_lapsed_weeks", "seg_birthday_days", "max_uses_per_customer", "max_uses_total", "queued_count", "skipped_count"):
        return str(cint(v))
    if f in ("valid_from", "valid_until", "starts_on", "ends_on"):
        return str(getdate(v))
    return cstr(v)


def validate(doc, method=None):
    if _skip():
        return
    user = frappe.session.user
    v = viewer(user)
    if doc.discount_code:
        doc.discount_code = L.normalize_code(doc.discount_code)
    if doc.is_new():
        if not v["owner"]:
            if v["fixed_out"]:
                _locked(_("Preparing a campaign is the owner's (D-036)."))
            PR.require("CAMP-PREPARE", ACTIONS["CAMP-PREPARE"], _("Preparing a customer campaign"))
        for f in CONTROLLED:
            doc.set(f, None)
        doc.status, doc.prepared_by = "Draft", user
        for f, val in L.defaults_for(doc.occasion).items():
            if doc.get(f) in (None, "", 0):
                doc.set(f, val)
    else:
        old = _stored(doc.name)
        changed = [f for f in L.CONTENT_FIELDS + CONTROLLED if _norm(f, doc.get(f)) != _norm(f, old.get(f))]
        controlled = [f for f in changed if f in CONTROLLED]
        content = [f for f in changed if f in L.CONTENT_FIELDS]
        if controlled and not _writing():
            _log("campaign_change_refused", doc.name, reason=", ".join(changed), details={"fields": changed})
            _locked(_("The status and the approval of a campaign change only through its actions ({0}).").format(", ".join(controlled)))
        if content and not _writing():
            if old.status != "Draft":
                _log("campaign_change_refused", doc.name, reason=", ".join(content), details={"fields": content, "status": old.status})
                _locked(_("An approved or queued campaign is not edited ({0}); the owner sends an approved one back to draft before queueing.").format(
                    ", ".join(content)))
            if not v["owner"]:
                if v["fixed_out"]:
                    _locked(_("Editing a campaign is the owner's (D-036)."))
                PR.require("CAMP-PREPARE", ACTIONS["CAMP-PREPARE"], _("Editing a customer campaign"), reference=(DT, doc.name))
    if doc.occasion not in L.OCCASIONS:
        _bad("BAD_PAYLOAD", _("Unknown occasion."))
    if doc.discount_code:
        try:
            L.check_code_format(doc.discount_code)
        except L.CampaignError as e:
            _bad(e.code, e.message)
        frappe.db.sql("select `name` from `tabPARIS Campaign` where `discount_code` = %(c)s for update", {"c": doc.discount_code})
        dup = frappe.db.get_value(DT, {"discount_code": doc.discount_code, "name": ["!=", doc.name or ""]}, "name")
        if dup:
            _bad("DUPLICATE", _("The code {0} already belongs to campaign {1}: a code is used by one campaign only.").format(doc.discount_code, dup))
    probs = L.template_problems(doc.template, bool(doc.discount_code))
    unknown = [p for p in probs if p.startswith(("unknown placeholder", "unbalanced"))]
    if unknown:
        _bad("BAD_PAYLOAD", "; ".join(unknown))


def on_update(doc, method=None):
    if not _skip() and not _writing():
        _log("campaign_saved", doc.name, details={"status": doc.status, "occasion": doc.occasion, "fingerprint": L.fingerprint(doc.as_dict())})


def on_trash(doc, method=None):
    if frappe.flags.in_uninstall:
        return
    v = viewer()
    if doc.status != "Draft" or frappe.db.exists(RECIPIENT, {"campaign": doc.name}) or not (v["owner"] or v["prepare"]):
        _locked(_("Only a draft campaign is deleted, by the owner or whom he allows to prepare campaigns."))
    _log("campaign_deleted", doc.name, details={"title": doc.title})


def refuse_rename(doc, *a):
    _locked(_("A campaign is not renamed."))


def validate_row(doc, method=None):
    if _skip():
        return
    if not doc.is_new() and doc.doctype == RECIPIENT and _writing():
        old = frappe.db.get_value(RECIPIENT, doc.name, ["campaign", "customer", "phone", "unique_key", "whatsapp_message"], as_dict=True) or {}
        if any(cstr(doc.get(f)) != cstr(old.get(f)) for f in old):
            _locked(_("A campaign recipient's customer, phone and message are never changed."))
        return
    if not doc.is_new() or not _writing():
        _locked(_("{0} rows are written by the campaign actions only and never changed by hand.").format(doc.doctype))


def refuse_row_change(doc, *a, **kw):
    if frappe.flags.in_uninstall:
        return
    _locked(_("{0} rows are never deleted or renamed.").format(doc.doctype))


# ---------------------------------------------------------------- the messages: queued Pending, never re-pointed
def guard_whatsapp(doc, method=None, *args, **kwargs):
    if _skip():
        return
    if method == "on_trash" or method == "before_rename":
        if doc.get("paris_campaign") or (doc.name and frappe.db.get_value(PWA, doc.name, "paris_campaign")):
            _locked(_("A campaign message is never deleted or renamed."))
        return
    if doc.is_new():
        if (doc.get("paris_campaign") or doc.get("paris_campaign_customer")) and not _writing():
            _locked(_("A campaign message is queued by the owner's approval only."))
        return
    old = frappe.db.get_value(PWA, doc.name, list(LOCKED_MESSAGE) + ["status"], as_dict=True) or frappe._dict()
    if old.get("paris_campaign"):
        if any(cstr(doc.get(f)) != cstr(old.get(f)) for f in LOCKED_MESSAGE):
            _locked(_("Campaign message {0}: its phone, customer and text are never changed.").format(doc.name))
        if doc.status in ("Pending", "Sent") and doc.status != old.status and _opted_out(doc.get("paris_campaign_customer"), doc.get("phone")):
            _locked(_("Campaign message {0}: the customer opted out; it can never be set back to {1}.").format(doc.name, doc.status))
        cust = doc.get("paris_campaign_customer")
        if (doc.status in ("Pending", "Sent") and doc.status != old.status and cust and frappe.get_meta("Customer").has_field(CONSENT)
                and _consent_required()
                and not cint(frappe.db.get_value("Customer", cust, CONSENT))):
            _locked(_("Campaign message {0}: the customer has no recorded consent (D-134); it can never be set to {1}.").format(doc.name, doc.status))
    elif doc.get("paris_campaign") or doc.get("paris_campaign_customer"):
        _locked(_("Message {0}: a campaign cannot be attached to it.").format(doc.name))


def _opted_out_phones():
    rows = frappe.db.sql("select `paris_mobile`, `mobile_no` from `tabCustomer` where `paris_marketing_opt_out` = 1")
    return {L.canonical_phone(p) for r in rows for p in r if p}


def _opted_out(customer, phone=None):
    if customer and cint(frappe.db.get_value("Customer", customer, OPT)):
        return True
    return bool(phone) and L.canonical_phone(phone) in _opted_out_phones()


# ---------------------------------------------------------------- opt-out on the customer
def _consent_change(doc):
    """D-134 (3): recording a consent is CAMP-CONSENT's (with its time); withdrawing it is anybody's (and withdraws the pending messages)."""
    if _skip() or not frappe.get_meta("Customer").has_field(CONSENT):
        return
    new = cint(doc.get(CONSENT))
    old = 0 if doc.is_new() else cint(frappe.db.get_value("Customer", doc.name, CONSENT))
    if new == old:
        return
    if new:
        if not _writing():
            PR.require("CAMP-CONSENT", ACTIONS["CAMP-CONSENT"], _("Recording a customer's consent to offers (D-134)"), reference=("Customer", doc.name))
        doc.paris_consent_on = now_datetime()
        doc.flags.paris_consented = True
    else:
        doc.paris_consent_on = None
        doc.flags.paris_consent_withdrawn = True


def validate_customer(doc, method=None):
    _consent_change(doc)
    if _skip() or doc.is_new():
        if doc.get(OPT):
            doc.paris_opt_out_on = doc.paris_opt_out_on or now_datetime()
        return
    old = cint(frappe.db.get_value("Customer", doc.name, OPT))
    new = cint(doc.get(OPT))
    if old == new:
        return
    if new:
        doc.paris_opt_out_on = now_datetime()
        doc.flags.paris_opted_out = True
        return
    if not _writing():
        PR.require("CAMP-OPTIN", ACTIONS["CAMP-OPTIN"], _("Clearing a customer's opt-out (he asked not to get offers)"), reference=("Customer", doc.name))
    doc.paris_opt_out_on = None
    doc.flags.paris_opted_in = True


def on_update_customer(doc, method=None):
    if _skip():
        return
    if doc.flags.get("paris_consented"):
        _log("customer_consent_recorded", doc.name, ref_dt="Customer", details={"by": frappe.session.user})
    elif doc.flags.get("paris_consent_withdrawn") and not doc.flags.get("paris_opted_out"):
        _log("customer_consent_withdrawn", doc.name, ref_dt="Customer", details={"withdrawn_messages": withdraw(doc.name)})
    if doc.flags.get("paris_opted_out"):
        n = withdraw(doc.name)
        _log("customer_opted_out", doc.name, ref_dt="Customer", details={"withdrawn_messages": n})
    elif doc.flags.get("paris_opted_in"):
        _log("customer_opted_in", doc.name, ref_dt="Customer", details={"by": frappe.session.user})


def withdraw(customer):
    """The pending campaign messages of this customer and of every customer with the same mobile: Failed (OPTED_OUT), recipient Opted Out."""
    phones = {L.canonical_phone(p) for p in frappe.db.get_value("Customer", customer, ["paris_mobile", "mobile_no"]) or () if p}
    rows = frappe.db.sql("""select r.`name`, r.`whatsapp_message`, r.`phone`, r.`customer` from `tabPARIS Campaign Recipient` r
                            where r.`status` = 'Queued'""", as_dict=True)
    hit = [r for r in rows if r.customer == customer or (r.phone and L.canonical_phone(r.phone) in phones)]
    with _Writer():
        for r in hit:
            frappe.db.set_value(RECIPIENT, r.name, "status", "Opted Out", update_modified=False)
            if r.whatsapp_message and frappe.db.get_value(PWA, r.whatsapp_message, "status") == "Pending":
                frappe.db.set_value(PWA, r.whatsapp_message, {"status": "Failed", "error": "OPTED_OUT: the customer asked not to get offers"},
                                    update_modified=False)
    return len(hit)


@frappe.whitelist(methods=["POST"])
def set_opt_out(customer: str, opt_out: int = 1, reason: str | None = None):
    """The branch staff tick a customer's opt-out (his wish: never refused to whom holds CAMP-OPTOUT); clearing it needs CAMP-OPTIN (the owner)."""
    frappe.has_permission("Customer", "read", doc=customer, throw=True)
    if not frappe.db.exists("Customer", customer):
        _bad("BAD_PAYLOAD", _("Unknown customer."))
    if cint(opt_out):
        PR.require("CAMP-OPTOUT", ACTIONS["CAMP-OPTOUT"], _("Marking a customer as not wanting offers"), reference=("Customer", customer))
    else:
        PR.require("CAMP-OPTIN", ACTIONS["CAMP-OPTIN"], _("Clearing a customer's opt-out (he asked not to get offers)"), reference=("Customer", customer))
        if len(cstr(reason).strip()) < 10:
            _bad("BAD_PAYLOAD", _("Clearing an opt-out needs the reason (at least 10 characters), e.g. the customer asked again in the shop."))
    doc = frappe.get_doc("Customer", customer)
    doc.set(OPT, 1 if cint(opt_out) else 0)
    doc.flags.ignore_permissions = True          # the PARIS rule above decided; the person may hold no Customer write right
    with _Writer() if not cint(opt_out) else contextlib.nullcontext():
        doc.save()
    if reason:
        _log("customer_opt_reason", customer, ref_dt="Customer", reason=cstr(reason)[:300])
    return {"customer": customer, "opted_out": cint(frappe.db.get_value("Customer", customer, OPT))}


@frappe.whitelist(methods=["POST"])
def set_consent(customer: str, consent: int = 1, reason: str | None = None):
    """D-134 (3): record (CAMP-CONSENT, with how the customer agreed) or withdraw (CAMP-OPTOUT: anybody who may tick an opt-out) a customer's
    consent to offers."""
    frappe.has_permission("Customer", "read", doc=customer, throw=True)
    if not frappe.db.exists("Customer", customer):
        _bad("BAD_PAYLOAD", _("Unknown customer."))
    if cint(consent):
        PR.require("CAMP-CONSENT", ACTIONS["CAMP-CONSENT"], _("Recording a customer's consent to offers (D-134)"), reference=("Customer", customer))
        if len(cstr(reason).strip()) < 10:
            _bad("BAD_PAYLOAD", _("Write how the customer agreed (at least 10 characters), e.g. he agreed at the counter."))
    else:
        PR.require("CAMP-OPTOUT", ACTIONS["CAMP-OPTOUT"], _("Withdrawing a customer's consent to offers"), reference=("Customer", customer))
    doc = frappe.get_doc("Customer", customer)
    doc.set(CONSENT, 1 if cint(consent) else 0)
    doc.flags.ignore_permissions = True          # the PARIS rule above decided; the person may hold no Customer write right
    with _Writer():
        doc.save()
    if reason:
        _log("customer_consent_reason", customer, ref_dt="Customer", reason=cstr(reason)[:300])
    return {"customer": customer, "consented": cint(frappe.db.get_value("Customer", customer, CONSENT))}


# ---------------------------------------------------------------- D-138 (2): an incoming WhatsApp stop message / leaving the group
def _customers_with(phone):
    p = L.canonical_phone(phone)
    if not L.valid_mobile(p):
        return []
    rows = frappe.db.sql("""select `name`, `paris_mobile`, `mobile_no`, `paris_marketing_opt_out` from `tabCustomer`
                            where `paris_mobile` like %(t)s or `mobile_no` like %(t)s""", {"t": "%" + p[-8:]}, as_dict=True)
    return [r for r in rows if p in {L.canonical_phone(r.paris_mobile), L.canonical_phone(r.mobile_no)}]


@frappe.whitelist(methods=["POST"])
def receive_whatsapp(phone: str, text: str | None = None, event: str = "message", provider_id: str | None = None):
    """The WhatsApp provider's account (role PARIS WhatsApp Gateway; never Guest) reports an incoming message or a member leaving the offers
    group. A stop message (campaign_logic.is_stop_request) or leaving the group marks EVERY customer with that mobile as not wanting offers
    (his pending campaign messages are withdrawn, as with the staff tick). Anything else changes nothing. The answer names nobody; the log
    keeps the masked mobile, never the text. Clearing an opt-out stays the owner's (CAMP-OPTIN)."""
    if frappe.session.user == "Guest":
        frappe.throw(_("[NOT_ALLOWED] Reporting a WhatsApp message: not open to you."), frappe.PermissionError)
    PR.require("CAMP-INBOUND", ACTIONS["CAMP-INBOUND"], _("Reporting an incoming WhatsApp stop message (D-138)"))
    if event not in L.INBOUND_EVENTS:
        _bad("BAD_PAYLOAD", _("Unknown WhatsApp event."))
    if len(cstr(text)) > 4000 or len(cstr(phone)) > 40 or len(cstr(provider_id)) > 140:
        _bad("BAD_PAYLOAD", _("WhatsApp message too long."))
    if not L.inbound_stops(event, text):
        return {"stopped": 0}
    stopped = 0
    for r in _customers_with(phone):
        if cint(r.paris_marketing_opt_out):
            continue
        # The PARIS rule above decided. The gateway is a website account with no Customer right, so the opt-out is written directly (only the
        # flag and its time) and the campaign side of validate_customer / on_update_customer is done here: the pending messages withdrawn, logged.
        # A full Customer save would run ERPNext's own customer hooks (contact and address) as that account and be refused (CI 51153840595).
        frappe.db.set_value("Customer", r.name, {OPT: 1, "paris_opt_out_on": now_datetime()})
        _log("customer_opted_out", r.name, ref_dt="Customer", details={"withdrawn_messages": withdraw(r.name), "by": "whatsapp stop"})
        stopped += 1
    _log("whatsapp_stop_received", "PARIS Settings", ref_dt="PARIS Settings",
         details={"event": event, "phone": L.mask_phone(phone), "stopped": stopped, "provider_id": cstr(provider_id)[:140]})
    return {"stopped": stopped}


# ---------------------------------------------------------------- the segment
def _walk_ins():
    return set(frappe.get_all("POS Profile", pluck="customer", filters={"customer": ["is", "set"]}))


def customers_data(spend_days, today=None):
    """Every enabled customer with what the segment reads: mobile, opt-out, birthday, the branch of his latest purchase, his spend and the
    categories and sizes he bought within the window, his last purchase. Parameterised SQL only."""
    today = getdate(today or clock.today())
    start = add_days(today, -max(cint(spend_days) or 365, 1))
    walk = _walk_ins()
    base = frappe.db.sql("""select `name`, `customer_name`, `paris_mobile`, `mobile_no`, `paris_marketing_opt_out`, `paris_birthday`,
                            `paris_marketing_consent` as `consented` from `tabCustomer` where `disabled` = 0"""         # D-134 (3)
                         if frappe.get_meta("Customer").has_field(CONSENT) else
                         """select `name`, `customer_name`, `paris_mobile`, `mobile_no`, `paris_marketing_opt_out`, `paris_birthday`,
                            0 as `consented` from `tabCustomer` where `disabled` = 0""", as_dict=True)
    last = dict(frappe.db.sql("""select `customer`, max(`posting_date`) from `tabSales Invoice` where `docstatus` = 1 and `is_return` = 0
                                 group by `customer`"""))
    spend = dict(frappe.db.sql("""select `customer`, sum(`base_net_total`) from `tabSales Invoice` where `docstatus` = 1 and `is_return` = 0
                                  and `posting_date` >= %(s)s group by `customer`""", {"s": start}))
    branch = {}
    for cust, wh in frappe.db.sql("""select si.`customer`, sii.`warehouse` from `tabSales Invoice` si
                                     join `tabSales Invoice Item` sii on sii.`parent` = si.`name` and sii.`parenttype` = 'Sales Invoice'
                                     where si.`docstatus` = 1 and si.`is_return` = 0 and ifnull(sii.`warehouse`, '') != ''
                                     order by si.`posting_date` desc, si.`creation` desc, sii.`idx` asc"""):
        branch.setdefault(cust, wh)
    cats, sizes = {}, {}
    for cust, grp in frappe.db.sql("""select distinct si.`customer`, it.`item_group` from `tabSales Invoice` si
                                      join `tabSales Invoice Item` sii on sii.`parent` = si.`name` and sii.`parenttype` = 'Sales Invoice'
                                      join `tabItem` it on it.`name` = sii.`item_code`
                                      where si.`docstatus` = 1 and si.`is_return` = 0 and si.`posting_date` >= %(s)s""", {"s": start}):
        cats.setdefault(cust, set()).add(grp)
    for cust, val in frappe.db.sql("""select distinct si.`customer`, iva.`attribute_value` from `tabSales Invoice` si
                                      join `tabSales Invoice Item` sii on sii.`parent` = si.`name` and sii.`parenttype` = 'Sales Invoice'
                                      join `tabItem Variant Attribute` iva on iva.`parent` = sii.`item_code` and iva.`parenttype` = 'Item'
                                      where si.`docstatus` = 1 and si.`is_return` = 0 and si.`posting_date` >= %(s)s
                                      and iva.`attribute` in %(a)s""", {"s": start, "a": SIZE_ATTRIBUTES}):
        sizes.setdefault(cust, set()).add(val)
    out = []
    for c in base:
        if c.name in walk:
            continue
        out.append({"customer": c.name, "name": c.customer_name, "phone": c.paris_mobile or c.mobile_no, "opted_out": cint(c.paris_marketing_opt_out), "consented": cint(c.consented),
                    "branch": branch.get(c.name), "spend": flt(spend.get(c.name)), "last_purchase": last.get(c.name),
                    "categories": cats.get(c.name, set()), "sizes": sizes.get(c.name, set()), "birthday": c.paris_birthday})
    return out


def _rules(doc):
    return {"branch": doc.seg_branch, "item_group": doc.seg_item_group, "size": doc.seg_size, "min_spend": doc.seg_min_spend,
            "lapsed_weeks": doc.seg_lapsed_weeks, "birthday_days": doc.seg_birthday_days}


def _consent_required():
    """D-138 (2): by default a customer who left his number agrees to offers (PARIS Settings.campaign_consent_by_number on); with the owner's
    setting off, only a recorded consent counts (D-134 (3)). A missing setting reads as the stricter basis."""
    if not frappe.get_meta("PARIS Settings").has_field("campaign_consent_by_number"):
        return True
    return not cint(frappe.db.get_single_value("PARIS Settings", "campaign_consent_by_number"))


def _segment(doc):
    return L.segment(customers_data(doc.seg_spend_days), _rules(doc), clock.today(), opted_out_phones=_opted_out_phones(),
                     require_consent=_consent_required())       # D-138 (2) / D-134 (3): the owner's basis


def _branch_label(wh):
    if not wh:
        return ""
    return cstr(frappe.db.get_value("Warehouse", wh, "warehouse_name") or wh)


def _ctx(doc, c):
    until = getdate(doc.valid_until).strftime("%d/%m/%Y") if doc.valid_until else ""
    return {"name": c.get("name") or "", "code": doc.discount_code or "", "percent": f"{flt(doc.discount_percent):g}" if doc.discount_code else "",
            "until": until, "branch": _branch_label(c.get("branch"))}


# ---------------------------------------------------------------- whitelisted: the owner's phone screen
def _get(name, lock=False):
    frappe.has_permission(DT, "read", doc=name, throw=True)
    if lock:
        frappe.db.sql("select `name` from `tabPARIS Campaign` where `name` = %(n)s for update", {"n": name})
    return frappe.get_doc(DT, name)


def _gate_view():
    v = viewer()
    if v["fixed_out"] or not _sees_campaigns(v):
        frappe.throw(_("[NOT_ALLOWED] The campaigns are not open to you (the owner can open them per person)."), frappe.PermissionError)
    return v


@frappe.whitelist(methods=["GET", "POST"])
def screen():
    """What the phone screen needs: the occasions (Arabic), their default messages, the campaigns I may see, what I may do."""
    frappe.has_permission(DT, "read", throw=True)
    v = _gate_view()
    rows = frappe.get_list(DT, fields=["name", "title", "occasion", "status", "starts_on", "ends_on", "discount_code", "queued_count"],
                           order_by="creation desc", limit_page_length=100)
    return {"owner": int(v["owner"]), "prepare": int(v["owner"] or v["prepare"]), "occasions": [{"value": k, "ar": a} for k, a in L.OCCASIONS.items()],
            "templates": L.DEFAULT_TEMPLATES, "placeholders": list(L.PLACEHOLDERS), "win_back_weeks": L.WIN_BACK_WEEKS, "campaigns": rows}


@frappe.whitelist(methods=["POST"])
def save_campaign(values: str):
    """Creates or changes a DRAFT campaign (owner, or CAMP-PREPARE)."""
    frappe.has_permission(DT, "read", throw=True)
    data = json.loads(values) if isinstance(values, str) else dict(values or {})
    if not isinstance(data, dict):
        _bad("BAD_PAYLOAD", _("values must be an object"))
    allowed = {f: data.get(f) for f in L.CONTENT_FIELDS if f in data}
    if data.get("name"):
        doc = _get(data["name"])
        doc.update(allowed)
        doc.flags.ignore_permissions = True          # validate() applies the PARIS rules (owner / CAMP-PREPARE / D-036)
        doc.save()
    else:
        doc = frappe.get_doc(dict(allowed, doctype=DT))
        doc.flags.ignore_permissions = True
        doc.insert()
    return {"name": doc.name, "status": doc.status, "fingerprint": L.fingerprint(doc.as_dict())}


@frappe.whitelist(methods=["GET", "POST"])
def preview(name: str):
    """The counts the campaign would reach now, by branch and by reason left out, and one sample message. Names only for the owner."""
    frappe.has_permission(DT, "read", doc=name, throw=True)
    v = _gate_view()
    doc = _get(name)
    if not (v["owner"] or v["prepare"]):
        _locked(_("Previewing a campaign is for the owner and whom he allows to prepare campaigns."))
    inc, exc = _segment(doc)
    by_branch, why = {}, {}
    for c in inc:
        b = c.get("branch") or ""
        by_branch[b] = by_branch.get(b, 0) + 1
    for _c, r in exc:
        why[r] = why.get(r, 0) + 1
    sample = L.message_text(doc.template, _ctx(doc, inc[0] if (inc and v["owner"]) else {"name": "(اسم العميل)", "branch": doc.seg_branch}))
    return {"name": doc.name, "status": doc.status, "count": len(inc), "by_branch": [{"branch": b, "count": n} for b, n in sorted(by_branch.items())],
            "left_out": why, "sample": sample, "problems": L.campaign_problems(doc.as_dict()), "fingerprint": L.fingerprint(doc.as_dict())}


def _owner_gate(what):
    """The fixed guard: the owner himself, signed in as himself, with a fresh step-up code (no permission rule can hand this over)."""
    from paris_erp import access_control as AC
    from paris_erp.owner import is_owner, owner_account

    user = frappe.session.user
    if not is_owner(user):
        from paris_erp import audit_log

        audit_log.defer("permission_refused", DT, None, reason=what, details={"user": user, "fixed": "owner step-up"})
        frappe.throw(_("[OWNER_STEPUP] {0}: the owner does this himself, with his step-up code (a permission rule cannot hand it over).").format(what),
                     frappe.PermissionError, title=_("PARIS campaigns"))
    if owner_account() and AC.mode() == "enforce":
        if not AC._owner_himself():
            frappe.throw(_("[OWNER_ONLY] {0}: the owner signed in as himself only (no API key, token or other session).").format(what),
                         frappe.PermissionError, title=_("PARIS campaigns"))
        if AC._stepup_needed():
            AC._refuse_direct("AC-STEPUP", what, why="step-up required")


def _state(doc, *allowed):
    if doc.status not in allowed:
        _bad("CAMPAIGN_STATE", _("Campaign {0} is {1}; this needs {2}.").format(doc.name, doc.status, " / ".join(allowed)))


def _set(doc, values):
    with _Writer():
        doc.update(values)
        doc.flags.ignore_permissions = True
        doc.save()


@frappe.whitelist(methods=["POST"])
def approve(name: str, fingerprint: str):
    """The owner approves exactly what he previewed (the fingerprint the preview showed him)."""
    frappe.has_permission(DT, "read", doc=name, throw=True)
    _owner_gate(_("Approving a customer campaign"))
    doc = _get(name, lock=True)
    _state(doc, "Draft")
    probs = L.campaign_problems(doc.as_dict())
    if probs:
        _bad("BAD_PAYLOAD", "; ".join(probs))
    fp = L.fingerprint(doc.as_dict())
    if cstr(fingerprint) != fp:
        _bad("CAMPAIGN_CHANGED", _("The campaign changed after your preview: preview it again before approving."))
    _set(doc, {"status": "Approved", "approved_by": frappe.session.user, "approved_on": now_datetime(), "approved_fingerprint": fp})
    _log("campaign_approved", doc.name, details={"fingerprint": fp, "code": doc.discount_code, "percent": flt(doc.discount_percent)})
    return {"name": doc.name, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def reopen(name: str, reason: str):
    """Back to Draft (before queueing only): the approval is dropped; a new approval is needed."""
    frappe.has_permission(DT, "read", doc=name, throw=True)
    _owner_gate(_("Sending a campaign back to draft"))
    if len(cstr(reason).strip()) < 10:
        _bad("BAD_PAYLOAD", _("Give the reason (at least 10 characters)."))
    doc = _get(name, lock=True)
    _state(doc, "Approved")
    _set(doc, {"status": "Draft", "approved_by": None, "approved_on": None, "approved_fingerprint": None})
    _log("campaign_reopened", doc.name, reason=reason)
    return {"name": doc.name, "status": doc.status}


@frappe.whitelist(methods=["POST"])
def queue_messages(name: str):
    """Queues one Pending WhatsApp message per customer of the approved campaign (nothing is sent). Opt-out is read again now."""
    frappe.has_permission(DT, "read", doc=name, throw=True)
    _owner_gate(_("Queueing a campaign's messages"))
    doc = _get(name, lock=True)
    _state(doc, "Approved")
    if L.fingerprint(doc.as_dict()) != doc.approved_fingerprint:
        _bad("CAMPAIGN_CHANGED", _("The campaign is not what was approved: send it back to draft and approve it again."))
    inc, exc = _segment(doc)
    queued, skipped = _queue(doc, inc)
    _set(doc, {"status": "Queued", "queued_on": now_datetime(), "queued_count": cint(doc.queued_count) + queued, "skipped_count": len(exc) + skipped})
    _log("campaign_queued", doc.name, details={"queued": queued, "left_out": len(exc), "already_there": skipped})
    return {"name": doc.name, "status": doc.status, "queued": queued, "left_out": len(exc) + skipped}


def _queue(doc, customers):
    consent_required = _consent_required()      # D-138 (2) / D-134 (3): the owner's basis, read once for the whole queueing
    queued = skipped = 0
    blocked = _opted_out_phones()
    with _Writer():
        for c in customers:
            if c.get("opted_out") or L.canonical_phone(c["phone"]) in blocked or cint(frappe.db.get_value("Customer", c["customer"], OPT)):
                skipped += 1                    # read again at this moment: an opt-out always wins
                continue
            if consent_required and not cint(frappe.db.get_value("Customer", c["customer"], CONSENT)):
                skipped += 1                    # D-134 (3): read again at this moment: no recorded consent, no message
                continue
            key = f"{doc.name}::{c['customer']}"
            if frappe.db.exists(RECIPIENT, {"unique_key": key}) or frappe.db.exists(RECIPIENT, {"campaign": doc.name, "phone": c["phone"]}):
                skipped += 1
                continue
            frappe.db.savepoint("paris_campaign_row")
            try:
                r = frappe.get_doc({"doctype": RECIPIENT, "campaign": doc.name, "customer": c["customer"], "customer_name": c.get("name"),
                                    "phone": c["phone"], "branch": c.get("branch"), "status": "Queued", "unique_key": key})
                r.flags.ignore_permissions = True
                r.insert()
            except frappe.UniqueValidationError:
                frappe.db.rollback(save_point="paris_campaign_row")       # a parallel run queued him first: once per customer per campaign
                skipped += 1
                continue
            m = frappe.get_doc({"doctype": PWA, "status": "Pending", "phone": c["phone"], "customer_name": c.get("name"),
                                "message": L.message_text(doc.template, _ctx(doc, c)), "paris_campaign": doc.name, "paris_campaign_customer": c["customer"]})
            m.flags.ignore_permissions = m.flags.ignore_links = m.flags.ignore_mandatory = True     # no sale behind a campaign message (as emergency.py)
            m.insert()
            frappe.db.set_value(RECIPIENT, r.name, "whatsapp_message", m.name, update_modified=False)
            queued += 1
    return queued, skipped


@frappe.whitelist(methods=["POST"])
def close(name: str):
    """After the occasion: the code stops working; the report stays."""
    frappe.has_permission(DT, "read", doc=name, throw=True)
    _owner_gate(_("Closing a campaign"))
    doc = _get(name, lock=True)
    _state(doc, "Queued", "Approved")
    _set(doc, {"status": "Closed", "closed_on": now_datetime()})
    _log("campaign_closed", doc.name)
    return {"name": doc.name, "status": doc.status}


# ---------------------------------------------------------------- the report and the customers
@frappe.whitelist(methods=["GET", "POST"])
def campaign_report(name: str):
    """Customers reached vs customers who bought (between queueing and the end of the occasion) and who used the code. The owner sees every
    branch and the sales; a branch viewer (CAMP-VIEW-BRANCH) his own branches' counts only."""
    frappe.has_permission(DT, "read", doc=name, throw=True)
    v = _gate_view()
    doc = _get(name)
    if not doc.queued_on:
        _bad("CAMPAIGN_STATE", _("The campaign has no queued messages yet."))
    start = getdate(doc.queued_on)
    end = min(getdate(doc.ends_on) if doc.ends_on else clock.today(), clock.today())
    rec = frappe.db.sql("""select `customer`, `branch`, `status` from `tabPARIS Campaign Recipient` where `campaign` = %(c)s""", {"c": doc.name}, as_dict=True)
    pur = frappe.db.sql("""select `customer`, `base_net_total` as net from `tabSales Invoice` where `docstatus` = 1 and `is_return` = 0
                           and `posting_date` between %(s)s and %(e)s and `customer` in (select `customer` from `tabPARIS Campaign Recipient`
                           where `campaign` = %(c)s)""", {"s": start, "e": end, "c": doc.name}, as_dict=True)
    red = frappe.db.sql("""select r.`customer` from `tabPARIS Campaign Redemption` r join `tabSales Invoice` si on si.`name` = r.`sales_invoice`
                           where r.`campaign` = %(c)s and si.`docstatus` = 1""", {"c": doc.name}, as_dict=True)
    if not v["owner"]:
        rec = [r for r in rec if r.branch in v["branches"]]
    rep = L.report(rec, pur, red)
    if not v["owner"]:
        rep["total"].pop("sales", None)
        for r in rep["branches"]:
            r.pop("sales", None)
    for r in rep["branches"]:
        r["branch_name"] = _branch_label(r["branch"])
    return {"name": doc.name, "title": doc.title, "occasion": doc.occasion, "from": str(start), "to": str(end), **rep}


@frappe.whitelist(methods=["GET", "POST"])
def recipients(name: str, start: int = 0):
    """The customers of a queued campaign: the owner all; a branch viewer his own branches' only (100 a page)."""
    _gate_view()
    frappe.has_permission(RECIPIENT, "read", throw=True)
    _get(name)
    return frappe.get_list(RECIPIENT, filters={"campaign": name}, fields=["customer", "customer_name", "phone", "branch", "status"],
                           order_by="customer_name asc", start=cint(start), limit_page_length=100)


# ---------------------------------------------------------------- the code at the till (api/pos.py)
def _floors(profile, codes):
    pct = settings_floor_percent()
    if pct <= 0:
        return {}
    out = {}
    for code in set(codes):
        cost = frappe.db.get_value("Bin", {"item_code": code, "warehouse": profile.warehouse}, "valuation_rate")
        if not flt(cost):
            cost = frappe.db.get_value("Item", code, "valuation_rate")
        out[code] = round(flt(cost) * pct / 100.0, 2) if flt(cost) else None
    return out


def settings_floor_percent():
    from paris_erp import settings_read

    raw = settings_read.raw(FLOOR_SETTING)
    return 100.0 if raw in (None, "") else max(flt(raw), 0.0)


def check_code_for_sale(code, customer, profile, rows, other_discount, offline=False):
    """Before the sale is saved: the code's campaign (locked), or a refusal [CODE_...]. rows: the cashier API's lines (rate after the line
    discount). Returns {"campaign", "percent"}; record_use() writes the use in the same transaction."""
    from paris_erp.api.pos import fail

    c = L.normalize_code(code)
    if offline:
        fail("CODE_OFFLINE", "a campaign code is used online only (its limits are checked on the server)")
    camp = frappe.db.sql("""select `name`, `status`, `discount_percent`, `max_uses_per_customer`, `max_uses_total`, `valid_from`, `valid_until`
                            from `tabPARIS Campaign` where `discount_code` = %(c)s for update""", {"c": c}, as_dict=True)
    if not c or not camp or camp[0].status != "Queued":
        fail("CODE_UNKNOWN", f"{c or '(empty)'} is not a live campaign code")
    camp = camp[0]
    walk_in = not customer or customer == profile.customer
    recipient = (not walk_in) and bool(frappe.db.exists(RECIPIENT, {"campaign": camp.name, "customer": customer}))
    # locking reads: they see the uses committed by a parallel sale (a plain read would use this transaction's older snapshot)
    used_c = frappe.db.sql("""select count(*) from `tabPARIS Campaign Redemption` r join `tabSales Invoice` si on si.`name` = r.`sales_invoice`
                              where r.`campaign` = %(c)s and r.`customer` = %(u)s and si.`docstatus` = 1 for update""", {"c": camp.name, "u": customer})[0][0]
    used_t = frappe.db.sql("""select count(*) from `tabPARIS Campaign Redemption` r join `tabSales Invoice` si on si.`name` = r.`sales_invoice`
                              where r.`campaign` = %(c)s and si.`docstatus` = 1 for update""", {"c": camp.name})[0][0]
    why = L.use_problem(clock.today(), camp.valid_from, camp.valid_until, used_c, used_t, camp.max_uses_per_customer, camp.max_uses_total,
                        walk_in, recipient, flt(other_discount) > 0)
    if why:
        fail(why, {"CODE_NEEDS_CUSTOMER": "the code needs the customer (name and mobile), not the walk-in customer",
                   "CODE_NOT_FOR_CUSTOMER": "this customer did not get this campaign",
                   "CODE_EXPIRED": f"the code is valid from {camp.valid_from} to {camp.valid_until}",
                   "CODE_WITH_OTHER_DISCOUNT": "the code is not added to another invoice discount",
                   "CODE_USED_UP_CUSTOMER": "this customer already used the code as many times as allowed",
                   "CODE_USED_UP": "the code reached its total number of uses"}[why])
    fl = _floors(profile, [r["item_code"] for r in rows])
    below = L.floor_lines(rows, flt(camp.discount_percent), [fl.get(r["item_code"]) for r in rows])
    if below:
        fail("CODE_BELOW_FLOOR", f"with the code, line(s) {', '.join(str(i) for i in below)} would go below the price floor: the owner approves that")
    return {"campaign": camp.name, "percent": flt(camp.discount_percent), "code": c}


def record_use(camp, customer, invoice, profile, amount=None):
    """amount: the discount the code gave on this invoice (X28: F37 folds the invoice discount into each line's net price, so the ERPNext
    document discount_amount is 0; the cashier API passes the plan's invoice discount)."""
    given = flt(invoice.discount_amount) if amount is None else flt(amount)
    with _Writer():
        r = frappe.get_doc({"doctype": REDEMPTION, "campaign": camp["campaign"], "customer": customer, "sales_invoice": invoice.name,
                            "branch": profile.warehouse, "pos_profile": profile.name, "discount_amount": given,
                            "used_by": frappe.session.user})
        r.flags.ignore_permissions = True
        r.insert()
    _log("campaign_code_used", camp["campaign"], details={"invoice": invoice.name, "customer": customer, "code": camp["code"],
                                                          "discount": given}, branch=profile.warehouse)


# ---------------------------------------------------------------- log
def _log(event, name, reason=None, details=None, ref_dt=DT, branch=None):
    from paris_erp import audit_log

    audit_log.log(event, ref_dt, name, reason=reason, branch=branch, details=details or {})
