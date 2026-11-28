"""Limit changes are exceptions too (owner decision D-027 B). The PARIS limits (POS Profile: shift cash-out cap, cash
move cap, cashier and manager discount caps; PARIS Settings: shift cash-out limit, gift card maximum) are changed by the
owner only (permission level 1, review 2 #7). Every change is a PARIS Audit Log row (event limit_change) with the value
before and after, and needs a fresh written reason (POS Profile.paris_limit_change_reason, PARIS Settings.
limit_change_reason), judged like any other exception reason (paris_erp/reason.py).

One case needs no reason: the first configuration of a new POS Profile (its creation with other than the default limits,
or the first change of a profile whose limits were never set). It is logged all the same (details.initial = 1)."""
import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

from paris_erp import reason as RQ

PROFILE_FIELDS = ("paris_cash_out_shift_cap", "paris_cash_move_cap", "paris_max_discount_percent", "paris_max_discount_percent_manager")
PROFILE_REASON = "paris_limit_change_reason"
SETTINGS = "PARIS Settings"
SETTINGS_FIELDS = ("enable_cash_difference_posting", "cash_out_shift_limit", "gift_card_max_balance", "setup_load_mode")   # review 3 F3: the posting flag too
SETTINGS_REASON = "limit_change_reason"
EVENT = "limit_change"


def _value(v):
    return None if v in (None, "") else flt(v)


def _differs(a, b):
    a, b = _value(a), _value(b)
    if a is None or b is None:
        return (a is None) != (b is None) and (a or b or 0) != 0
    return abs(a - b) > 1e-9


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _changes(doc, fields, before):
    if before is None:
        defaults = {f: _value((doc.meta.get_field(f) or frappe._dict()).get("default")) for f in fields}
        return {f: [defaults[f], _value(doc.get(f))] for f in fields if _differs(defaults[f], doc.get(f))}
    return {f: [_value(before.get(f)), _value(doc.get(f))] for f in fields if _differs(before.get(f), doc.get(f))}


def _fresh_reason(doc, field, before):
    reason = cstr(doc.get(field)).strip()
    if not reason:
        return None
    if before is not None and RQ.normalize(reason) == RQ.normalize(before.get(field)):
        return None              # the reason of the previous change, not one for this change
    return reason


SETUP_REASON = "[SETUP_LOAD] initial setup load while PARIS Settings 'Initial setup load in progress' is on (D-032 (5))"


def setup_load_mode():
    """D-032 (5): the initial data load is allowed without a typed reason only while the owner keeps this mode on."""
    return bool(cint(frappe.db.get_single_value(SETTINGS, "setup_load_mode")))


def _require(doc, field, changes, before, initial, what):
    reason = _fresh_reason(doc, field, before)
    if initial and not reason:
        if setup_load_mode() and (frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles()):
            doc.flags.paris_limit_change = {"changes": changes, "reason": SETUP_REASON, "initial": 1, "setup_load": 1}
            return
        initial = False         # outside the setup mode a first configuration needs a reason like any change
    if not initial and not reason:
        frappe.throw(_("[LIMIT_REASON_REQUIRED] {0}: changing {1} is logged for the owner; write a new reason in the field {2}.").format(
            what, ", ".join(changes), field), frappe.ValidationError, title=_("PARIS limits"))
    if reason:
        RQ.check(reason, 10, what, doc.doctype, doc.name)
    doc.flags.paris_limit_change = {"changes": changes, "reason": reason, "initial": int(bool(initial))}


def _log(doc, pos_profile=None):
    info = doc.flags.get("paris_limit_change")
    if not info:
        return
    doc.flags.paris_limit_change = None
    from paris_erp.audit_log import log

    ch = info["changes"]
    log(EVENT, doc.doctype, doc.name, reason=info["reason"], pos_profile=pos_profile,
        details={"initial": info["initial"], "setup_load": info.get("setup_load", 0), "fields": list(ch), "before": {f: v[0] for f, v in ch.items()}, "after": {f: v[1] for f, v in ch.items()}})


def validate_pos_profile(doc, method=None):
    if _skip():
        return
    before = None if doc.is_new() else doc.get_doc_before_save()
    if before is None and not doc.is_new():
        before = frappe.get_doc("POS Profile", doc.name)
    changes = _changes(doc, PROFILE_FIELDS, before)
    if not changes:
        return
    initial = doc.is_new() or not frappe.db.exists("PARIS Audit Log", {"event": EVENT, "reference_doctype": "POS Profile",
                                                                       "reference_name": doc.name})
    _require(doc, PROFILE_REASON, changes, before, initial, f"POS Profile {doc.name}")


def on_update_pos_profile(doc, method=None):
    _log(doc, pos_profile=doc.name)


def validate_settings(doc, method=None):
    if _skip():
        return
    before = doc.get_doc_before_save()
    if before is None:
        before = frappe._dict({f: frappe.db.get_single_value(SETTINGS, f) for f in SETTINGS_FIELDS + (SETTINGS_REASON,)})
    changes = _changes(doc, SETTINGS_FIELDS, before)
    if changes:
        _require(doc, SETTINGS_REASON, changes, before, False, SETTINGS)


def on_update_settings(doc, method=None):
    _log(doc)
