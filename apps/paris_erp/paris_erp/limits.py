"""Limit changes are exceptions too (owner decision D-027 B). The PARIS limits (POS Profile: shift cash-out cap, cash
move cap, cashier and manager discount caps; PARIS Settings: shift cash-out limit, gift card maximum) are changed by the
owner only (permission level 1, review 2 #7). Every change is a PARIS Audit Log row (event limit_change) with the value
before and after, and needs a fresh written reason (POS Profile.paris_limit_change_reason, PARIS Settings.
limit_change_reason), judged like any other exception reason (paris_erp/reason.py).

One case needs no reason: the first configuration of a new POS Profile (its creation with other than the default limits,
or the first change of a profile whose limits were never set). It is logged all the same (details.initial = 1)."""
import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, getdate

from paris_erp import anomaly_logic, clock, morning_summary_logic
from paris_erp import reason as RQ
from paris_erp import transfer_suggest_logic as _TRS
from paris_erp.owner import is_owner, same_user

PROFILE_FIELDS = ("paris_cash_out_shift_cap", "paris_cash_move_cap", "paris_max_discount_percent", "paris_max_discount_percent_manager",
                  # F37 (D-091): the discount caps per role as % of the invoice and as amounts, per line and per invoice; changed by the owner account only
                  "paris_max_invoice_discount_percent", "paris_max_invoice_discount_percent_manager", "paris_max_discount_amount_line",
                  "paris_max_discount_amount_line_manager", "paris_max_discount_amount_invoice", "paris_max_discount_amount_invoice_manager")
OWNER_PROFILE_FIELDS = PROFILE_FIELDS[4:]
PROFILE_REASON = "paris_limit_change_reason"
SETTINGS = "PARIS Settings"
SETTINGS_FIELDS = ("enable_cash_difference_posting", "cash_out_shift_limit", "gift_card_max_balance", "setup_load_mode",   # review 3 F3: the posting flag too
                   "setup_load_mode_days", "mutual_approval_window_days",                                                  # review 8 R8-4 / R8-6
                   "overdue_default_credit_days", "overdue_alert_every_days", "overdue_block_credit_sales", "overdue_block_threshold",
                   "reconcile_ai_extraction")
TEXT_SETTINGS_FIELDS = ("overdue_alert_schedule",)     # F7: a text control, compared as text (paris_erp.overdue.text_setting_changes)
SETTINGS_FIELDS += ("supplier_price_alert_percent", "supplier_price_require_approval", "supplier_credit_note_days")      # F13 (D-083): the owner's alone
SETTINGS_FIELDS += anomaly_logic.settings_fields()       # F15: the anomaly thresholds and on/off: a fresh reason, logged before and after
SETTINGS_FIELDS += tuple(_TRS.NUMERIC_FIELDS)        # F18 (D-084): the transfer suggestion settings: a fresh reason, logged before and after (owner check: transfer_suggest)
SETTINGS_FIELDS += morning_summary_logic.settings_fields()       # F20: the morning summary ticks and time: a fresh reason, logged before and after
SETTINGS_FIELDS += ("bank_rec_date_window_days", "bank_rec_fee_tolerance")      # F9 / D-083: owner only, see _owner_changes
SETTINGS_FIELDS += ("discount_floor_cost_percent",)      # F37: the discount floor (owner only)
EXCHANGE_OWNER_FIELDS = ("exchange_window_days", "exchange_offline_limit", "exchange_cash_limit")     # EXCH-1 (D-130 / D-131): owner only
SETTINGS_FIELDS += EXCHANGE_OWNER_FIELDS
OWNER_SETTINGS_FIELDS = ("discount_floor_cost_percent",) + EXCHANGE_OWNER_FIELDS
SETTINGS_FIELDS += ("expense_no_receipt_below",)        # D-145 item 6: the amount under which an expense needs no photo (owner only)
OWNER_SETTINGS_FIELDS += ("expense_no_receipt_below",)
SETTINGS_FIELDS += ("commission_held_percent",)        # D-146: the pay sheet's commission rule (owner only)
OWNER_SETTINGS_FIELDS += ("commission_held_percent",)
TEXT_SETTINGS_FIELDS += ("piece_defect_pay",)          # PIECE-1: how a defective piece is paid (owner only, a text choice)
OWNER_SETTINGS_FIELDS += ("piece_defect_pay",)
SETTINGS_FIELDS += ("team_enabled",)        # TEAM-1: the master switch (off by default); the morning time (choice 3: 10:00) is a text setting
TEXT_SETTINGS_FIELDS += ("team_round_time",)
OWNER_SETTINGS_FIELDS += ("team_enabled", "team_round_time")
SETUP_DAYS_DEFAULT = 14        # review 8 R8-4: the setup load mode switches itself off this many days after it was switched on
MUTUAL_DAYS_DEFAULT = 7        # review 8 R8-6: rolling window of the mutual approvals report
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


def setup_load_days():
    return cint(frappe.db.get_single_value(SETTINGS, "setup_load_mode_days")) or SETUP_DAYS_DEFAULT


def mutual_window_days():
    return max(1, cint(frappe.db.get_single_value(SETTINGS, "mutual_approval_window_days")) or MUTUAL_DAYS_DEFAULT)


def setup_load_expired():
    """Review 8 R8-4: the mode has an end date (switch-on date + setup_load_mode_days); from that date it counts as off,
    whether or not the daily job has switched it off yet."""
    ends = frappe.db.get_single_value(SETTINGS, "setup_load_mode_expires")
    return bool(ends) and clock.today() >= getdate(ends)


def setup_load_mode():
    """D-032 (5): the initial data load is allowed without a typed reason only while the owner keeps this mode on (and
    review 8 R8-4: only until its end date)."""
    return bool(cint(frappe.db.get_single_value(SETTINGS, "setup_load_mode"))) and not setup_load_expired()


def switch_on_at_install():
    """Review 8 R8-4: a fresh install starts in the setup load mode. The switch-on is logged like any other (PARIS Audit
    Log, event limit_change, reason [SETUP_LOAD]) and carries its end date."""
    from paris_erp.audit_log import log

    ends = add_days(clock.today(), setup_load_days())
    frappe.db.set_single_value(SETTINGS, "setup_load_mode", 1)
    frappe.db.set_single_value(SETTINGS, "setup_load_mode_expires", ends)
    log(EVENT, SETTINGS, SETTINGS, reason="[SETUP_LOAD] switched on automatically when PARIS ERP was installed (D-032 (5))",
        details={"initial": 1, "setup_load": 1, "install": 1, "fields": ["setup_load_mode"], "before": {"setup_load_mode": 0},
                 "after": {"setup_load_mode": 1, "ends_on": str(ends)}})


def expire_setup_load_mode():
    """Review 8 R8-4, the daily job: when the mode is still on at its end date it is switched off, with a log entry
    (event limit_change, reason [SETUP_LOAD_EXPIRED]). A mode that is on without an end date (a site that had it on before
    this rule) gets one now (switch-on date unknown: today + the days). Returns what it did."""
    if not cint(frappe.db.get_single_value(SETTINGS, "setup_load_mode")):
        return "off"
    from paris_erp.audit_log import log

    ends = frappe.db.get_single_value(SETTINGS, "setup_load_mode_expires")
    if not ends:
        ends = add_days(clock.today(), setup_load_days())
        frappe.db.set_single_value(SETTINGS, "setup_load_mode_expires", ends)
        log(EVENT, SETTINGS, SETTINGS, reason="[SETUP_LOAD] the setup load mode, on without an end date, got one (review 8 R8-4)",
            details={"initial": 0, "setup_load": 1, "fields": ["setup_load_mode_expires"], "before": {"setup_load_mode_expires": None},
                     "after": {"setup_load_mode_expires": str(ends)}})
        frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
        return "armed"
    if clock.today() < getdate(ends):
        return "on"
    frappe.db.set_single_value(SETTINGS, "setup_load_mode", 0)
    frappe.db.set_single_value(SETTINGS, "setup_load_mode_expires", None)
    log(EVENT, SETTINGS, SETTINGS, reason=f"[SETUP_LOAD_EXPIRED] the setup load mode switched itself off on its end date {ends} "
                                           f"(review 8 R8-4; PARIS Settings 'setup load mode ends')",
        details={"initial": 0, "setup_load": 0, "auto": 1, "fields": ["setup_load_mode"], "before": {"setup_load_mode": 1},
                 "after": {"setup_load_mode": 0, "ended_on": str(ends)}})
    frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
    return "expired"


def _require(doc, field, changes, before, initial, what):
    reason = _fresh_reason(doc, field, before)
    if initial and not reason:
        if setup_load_mode() and is_owner(frappe.session.user):       # D-033 (R8-9): the designated owner account only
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


def _owner_fields(changes, fields, what):
    """F37 (D-091 / D-097): the discount caps and the floor are the owner account's alone (not System Manager, not Administrator once an owner
    is designated), and with the access guard enforcing only in his own session."""
    touched = [f for f in fields if f in changes]
    if not touched:
        return
    from paris_erp import access_control as AC

    if not is_owner(frappe.session.user):
        _refuse_owner(_("{0}: changing {1}").format(what, ", ".join(touched)))
    if AC.mode() == "enforce" and not AC._owner_himself():
        _refuse_owner(_("{0}: changing {1} with an API key or another kind of session").format(what, ", ".join(touched)))


def validate_pos_profile(doc, method=None):
    if _skip():
        return
    before = None if doc.is_new() else doc.get_doc_before_save()
    if before is None and not doc.is_new():
        before = frappe.get_doc("POS Profile", doc.name)
    changes = _changes(doc, PROFILE_FIELDS, before)
    if not changes:
        return
    _owner_fields(changes, OWNER_PROFILE_FIELDS, f"POS Profile {doc.name}")
    initial = doc.is_new() or not frappe.db.exists("PARIS Audit Log", {"event": EVENT, "reference_doctype": "POS Profile",
                                                                       "reference_name": doc.name})
    _require(doc, PROFILE_REASON, changes, before, initial, f"POS Profile {doc.name}")


def on_update_pos_profile(doc, method=None):
    _log(doc, pos_profile=doc.name)


MCL_OWNER_FIELDS = ("month_close_blocking",)        # F17 (D-083): owner only, logged with its reason like every PARIS limit
HANDOVER_OWNER_FIELDS = ("handover_treasury_account", "handover_owner_account", "handover_transit_account", "handover_late_hours",
                         "handover_shortage_account", "handover_cash_over_account", "handover_shortage_expense_account")      # X25 (D-121)


def _handover_value(v):      # F25's comparison (text; '' and '0' are empty); not F10's numeric _value_or_none
    v = cstr(v).strip() if v is not None else ""
    return None if v in ("", "0") else v
APPROVALS_OWNER_FIELDS = ("approvals_reminder_hours",)
RECEIPT_OWNER_FIELDS = ("receipt_policy", "receipt_logo", "receipt_width")      # D-145 item 5: what the customer's copy prints is the owner's


def _refuse_owner(what):
    frappe.throw(_("[OWNER_ONLY] {0}: only the designated owner account (PARIS Settings 'Owner account') may do this; the System "
                   "Manager role and Administrator do not (D-033). While no owner is designated only Administrator is the owner.").format(what),
                 frappe.PermissionError, title=_("PARIS owner"))


def _owner_changes(doc, before):
    """D-033 (R8-9): who may do what to the owner designation and to the setup load mode's life. Returns the changes to
    log (the designation), after refusing the ones this user may not make.
    D-047 WP3b: with enforcement on, the designation needs a second-factor code in this session (stepup), lowering the access guard mode needs the single-use code of its own
    (checked in validate_settings, after the reason), raising it needs neither, and the step-up setting itself is the bench's alone."""
    from paris_erp import access_control as AC

    from paris_erp import settings_read

    out = {}
    enforcing = AC.mode() == "enforce" and not _skip()
    # D-051 RA-1 / RA-3: the stored values of the three guard switches are read RAW (settings_read): a field type changed by a Property Setter must not change what "before" says
    old, new = settings_read.owner() or None, doc.get("owner_account") or None
    if old != new:
        user = frappe.session.user
        if (not same_user(user, old)) if old else (not same_user(user, "Administrator")):
            _refuse_owner(_("Changing the owner account"))
        if old and enforcing:
            if not AC._owner_himself():
                _refuse_owner(_("Changing the owner account with an API key or another kind of session"))
            if AC._stepup_needed():
                AC._refuse_direct("AC-STEPUP", "change of PARIS Settings: owner_account", why="step-up required")
        out["owner_account"] = [old, new]
    old_s = 1 if settings_read.stepup_required() else 0
    new_s = 1 if doc.get("stepup_required") in (None, "") else cint(doc.get("stepup_required"))
    if old_s != new_s:
        _refuse_owner(_("Changing the step-up setting (the bench does that: docs/PARIS_WP3_ROLLBACK.md)"))
    old_m, new_m = settings_read.mode(), doc.get("access_guard_mode") or "audit"
    if old_m != new_m:
        # D-046 WP3: switching the access guard on, and back to audit (the rollback), is the owner's decision, with a reason like any PARIS limit
        if not is_owner(frappe.session.user):
            _refuse_owner(_("Changing the access guard mode"))
        if enforcing and not AC._owner_himself():
            _refuse_owner(_("Changing the access guard mode with an API key or another kind of session"))
        out["access_guard_mode"] = [old_m, new_m]
    for f in MCL_OWNER_FIELDS:
        # F17 (D-083): which checklist lines block closing a month is the owner's setting (signed in as himself, with his step-up when enforcing)
        a, b = cstr(before.get(f) or "").strip(), cstr(doc.get(f) or "").strip()
        if a != b:
            if not is_owner(frappe.session.user):
                _refuse_owner(_("Changing {0}").format(f))
            if enforcing:
                if not AC._owner_himself():
                    _refuse_owner(_("Changing {0} with an API key or another kind of session").format(f))
                if AC._stepup_needed():
                    AC._refuse_direct("AC-STEPUP", f"change of PARIS Settings: {f}", why="step-up required")
            out[f] = [a, b]
    # F25 (D-085): where the branches' cash goes (the treasury / owner / transit accounts) and when an unconfirmed handover is late are the owner's
    # alone (permission level 1), with a fresh reason, logged with before and after; with enforcement on, from his own session only
    for f in HANDOVER_OWNER_FIELDS:
        a, b = _handover_value(before.get(f)), _handover_value(doc.get(f))
        if a != b:
            if not is_owner(frappe.session.user):
                _refuse_owner(_("Changing the cash handover setting {0}").format(f))
            if enforcing and not AC._owner_himself():
                _refuse_owner(_("Changing the cash handover setting {0} with an API key or another kind of session").format(f))
            out[f] = [a, b]
    # D-145 item 5: the customer's copy (exchange policy text, logo, paper width) is the owner's alone (permission level 1), with a fresh
    # reason, logged with before and after; with enforcement on, from his own session only
    for f in RECEIPT_OWNER_FIELDS:
        a, b = cstr(before.get(f) or "").strip(), cstr(doc.get(f) or "").strip()
        if f == "receipt_width":
            a, b = a or "80", b or "80"
        if a != b:
            if not is_owner(frappe.session.user):
                _refuse_owner(_("Changing the customer's copy setting {0}").format(f))
            if enforcing and not AC._owner_himself():
                _refuse_owner(_("Changing the customer's copy setting {0} with an API key or another kind of session").format(f))
            out[f] = [a, b]
    # F29 (D-086): when the owner's approvals inbox reminds him is his alone (permission level 1), with a fresh reason, logged with before and
    # after; with enforcement on, from his own session and with a fresh step-up code
    for f in APPROVALS_OWNER_FIELDS:
        a, b = cint(before.get(f) or 0), cint(doc.get(f) or 0)
        if a != b:
            if not is_owner(frappe.session.user):
                _refuse_owner(_("Changing the approvals inbox setting {0}").format(f))
            if enforcing and not AC._owner_himself():
                _refuse_owner(_("Changing the approvals inbox setting {0} with an API key or another kind of session").format(f))
            if enforcing and AC._stepup_needed():
                AC._refuse_direct("AC-STEPUP", f"change of PARIS Settings: {f}", why="step-up required")
            out[f] = [a, b]
    was_on, now_on = cint(before.get("setup_load_mode")), cint(doc.get("setup_load_mode"))
    if now_on and not is_owner(frappe.session.user) and (
            not was_on or cint(doc.get("setup_load_mode_days")) > (cint(before.get("setup_load_mode_days")) or SETUP_DAYS_DEFAULT)):
        _refuse_owner(_("Switching the setup load mode on again or extending it"))
    # F7 (D-082): the overdue alerts' schedule and the block of credit sales are the owner's settings (the task calls them so); a System
    # Manager or an accountant may not change them (Fable review of 11 Dec)
    for f in OVERDUE_OWNER_FIELDS:
        if cstr(doc.get(f) if doc.get(f) is not None else "").strip() != cstr(before.get(f) if before.get(f) is not None else "").strip() \
                and not (_num(doc.get(f)) is not None and _num(doc.get(f)) == _num(before.get(f))):
            if not is_owner(frappe.session.user):
                _refuse_owner(_("Changing the overdue alerts or the block of credit sales"))
            if enforcing and not AC._owner_himself():
                _refuse_owner(_("Changing the overdue alerts or the block of credit sales with an API key or another kind of session"))
    # F8 / D-082: the AI reading of statements sends a statement to the Claude API (a cost per statement): the owner switches it on
    if cint(doc.get("reconcile_ai_extraction")) and not cint(before.get("reconcile_ai_extraction")) and not is_owner(frappe.session.user):
        _refuse_owner(_("Switching on the AI reading of statements"))
    # F10 (D-083): the cheque alert days and the two cheque accounts are the owner's settings (Fable design check of 11 Dec); a System Manager or an
    # accountant may not change them. A safety guard of D-097: not a per-person permission.
    for f, a, b in _cheque_changes(doc, before):
        if not is_owner(frappe.session.user):
            _refuse_owner(_("Changing the cheque settings"))
        if enforcing and not AC._owner_himself():
            _refuse_owner(_("Changing the cheque settings with an API key or another kind of session"))
        out[f] = [a, b]
    # F16 (D-083): the advance owner limit and the two advance accounts are the owner's settings (a safety guard, not a per-person permission)
    from paris_erp import advances

    for f, a, b in advances.owner_setting_changes(doc, before):
        if not is_owner(frappe.session.user):
            _refuse_owner(_("Changing the employee advance settings"))
        if enforcing and not AC._owner_himself():
            _refuse_owner(_("Changing the employee advance settings with an API key or another kind of session"))
        if enforcing and AC._stepup_needed():
            AC._refuse_direct("AC-STEPUP", f"change of PARIS Settings: {f}", why="step-up required")
        out[f] = [a, b]
    out.update(_deposit_changes(doc, before, enforcing))
    # F27 (D-085): the online orders customer and the two COD accounts are the owner's settings; a System Manager or an accountant may not
    # change them. A safety guard of D-097: not a per-person permission.
    for f, a, b in _online_changes(doc, before):
        if not is_owner(frappe.session.user):
            _refuse_owner(_("Changing the online orders settings"))
        if enforcing and not AC._owner_himself():
            _refuse_owner(_("Changing the online orders settings with an API key or another kind of session"))
        out[f] = [a, b]
    # F31 (D-086): the loss account of damaged-goods write-offs and the supplier-notice switch are the owner's settings (D-097 DMG-SETTINGS is
    # owner-only and fixed here): a System Manager or an accountant may not change them; with an owner designated and enforcement on, his step-up.
    for f, a, b in _damaged_changes(doc, before):
        if not is_owner(frappe.session.user):
            _refuse_owner(_("Changing the damaged-goods settings"))
        if enforcing and not AC._owner_himself():
            _refuse_owner(_("Changing the damaged-goods settings with an API key or another kind of session"))
        if enforcing and settings_read.owner() and AC._stepup_needed():
            AC._refuse_direct("AC-STEPUP", f"change of PARIS Settings: {f}", why="step-up required")
        out[f] = [a, b]
    # F34 (D-086): the default reminder days of the fixed obligations are the owner's setting (a safety guard, not a per-person permission)
    from paris_erp import obligations

    for f, a, b in obligations.owner_setting_changes(doc):
        if not is_owner(frappe.session.user):
            _refuse_owner(_("Changing the fixed obligations reminder"))
        if enforcing and not AC._owner_himself():
            _refuse_owner(_("Changing the fixed obligations reminder with an API key or another kind of session"))
        if enforcing and AC._stepup_needed():
            AC._refuse_direct("AC-STEPUP", f"change of PARIS Settings: {f}", why="step-up required")
        out[f] = [a, b]
    # F9 / D-083: the bank reconciliation's date window and fee tolerance decide what counts as matched: the owner's settings (a safety guard,
    # not a D-097 per-person permission); with enforcement on, the owner signed in as himself
    for f in BANK_OWNER_FIELDS:
        if _bank_setting(f, before.get(f)) != _bank_setting(f, doc.get(f)):
            if not is_owner(frappe.session.user):
                _refuse_owner(_("Changing the bank reconciliation settings"))
            if enforcing and not AC._owner_himself():
                _refuse_owner(_("Changing the bank reconciliation settings with an API key or another kind of session"))
    return out


DAMAGED_OWNER_FIELDS = ("damaged_loss_account", "damaged_supplier_notice")


def _damaged_changes(doc, before):
    out = []
    for f in DAMAGED_OWNER_FIELDS:
        a, b = before.get(f), doc.get(f)
        if f == "damaged_supplier_notice":
            a, b = cint(a), cint(b)                      # unset and 0 are the same (off)
        else:
            a, b = (None if a in (None, "") else cstr(a).strip()), (None if b in (None, "") else cstr(b).strip())
        if a != b:
            out.append((f, a, b))
    return out


ONLINE_OWNER_FIELDS = ("online_order_customer", "cod_receipt_account", "cod_fee_account")


def _online_changes(doc, before):
    out = []
    for f in ONLINE_OWNER_FIELDS:
        a, b = before.get(f), doc.get(f)
        a, b = (None if a in (None, "") else cstr(a).strip()), (None if b in (None, "") else cstr(b).strip())
        if a != b:
            out.append((f, a, b))
    return out


DEPOSIT_OWNER_FIELDS = ("deposit_refund_rule", "deposit_keep_percent", "deposit_forfeit_account")


def _deposit_changes(doc, before, enforcing):
    """F21 (D-084): the refund rule of cancelled deposits is the owner's (keeping a customer's money is his decision): the designated owner only,
    in his own session and with step-up when enforcement is on, a reason, logged before / after (like the cheque settings)."""
    from paris_erp import access_control as AC

    out = {}
    for f in DEPOSIT_OWNER_FIELDS:
        was, value = before.get(f), doc.get(f)
        if f == "deposit_keep_percent":
            if abs(flt(was) - flt(value)) < 1e-9:
                continue
            was, value = flt(was), flt(value)
        elif cstr(was or "") == cstr(value or ""):
            continue
        out[f] = [None if was == "" else was, None if value == "" else value]
    if not out:
        return out
    if not is_owner(frappe.session.user):
        _refuse_owner(_("Changing the deposit refund rule"))
    if enforcing:
        if not AC._owner_himself():
            _refuse_owner(_("Changing the deposit refund rule with an API key or another kind of session"))
        if AC._stepup_needed():
            AC._refuse_direct("AC-STEPUP", "change of PARIS Settings: deposit refund rule", why="step-up required")
    return out


CHEQUE_OWNER_FIELDS = ("cheque_alert_days_ahead", "cheque_collection_account", "cheque_issued_account")


def _cheque_changes(doc, before):
    out = []
    for f in CHEQUE_OWNER_FIELDS:
        a, b = before.get(f), doc.get(f)
        a, b = (None if a in (None, "") else cstr(a).strip()), (None if b in (None, "") else cstr(b).strip())
        if a != b and not (a is not None and b is not None and _value_or_none(a) is not None and _value_or_none(a) == _value_or_none(b)):
            out.append((f, a, b))
    return out


OVERDUE_OWNER_FIELDS = ("overdue_default_credit_days", "overdue_alert_schedule", "overdue_alert_every_days", "overdue_block_credit_sales",
                        "overdue_block_threshold")


def _num(v):
    try:
        return round(float(v), 6)
    except (TypeError, ValueError):
        return None


_value_or_none = _num      # F10's name for the same helper (merge of F7 and F10)


BANK_OWNER_FIELDS = ("bank_rec_date_window_days", "bank_rec_fee_tolerance")


def _bank_setting(field, v):
    """The value the bank reconciliation reads (empty = its default); a value out of range stays as typed, so it counts as a change."""
    from paris_erp import bank_rec_logic as BL

    try:
        return BL.window_days(v) if field == "bank_rec_date_window_days" else BL.fee_tolerance(v)
    except (TypeError, ValueError):
        return cstr(v)


def validate_settings(doc, method=None):
    if _skip():
        return
    before = doc.get_doc_before_save()
    if before is None:
        before = frappe._dict({f: frappe.db.get_single_value(SETTINGS, f) for f in SETTINGS_FIELDS + TEXT_SETTINGS_FIELDS + OVERDUE_OWNER_FIELDS + CHEQUE_OWNER_FIELDS + MCL_OWNER_FIELDS + (SETTINGS_REASON, "setup_load_mode_expires", "owner_account", "access_guard_mode", "stepup_required") + DEPOSIT_OWNER_FIELDS + HANDOVER_OWNER_FIELDS + ONLINE_OWNER_FIELDS + APPROVALS_OWNER_FIELDS + DAMAGED_OWNER_FIELDS + RECEIPT_OWNER_FIELDS})
    changes_extra = _owner_changes(doc, before)
    for f in ("setup_load_mode_days", "mutual_approval_window_days"):
        if doc.get(f) is not None and cint(doc.get(f)) < 1:
            frappe.throw(_("[BAD_PAYLOAD] {0} must be at least 1 day.").format(f), frappe.ValidationError, title=_("PARIS limits"))
    for f in BANK_OWNER_FIELDS:                        # F9 / D-083: 0 to 15 days; a fee tolerance of 0 to 1,000
        if isinstance(_bank_setting(f, doc.get(f)), str):
            frappe.throw(_("[BAD_PAYLOAD] {0}: the date window is 0 to 15 days, the fee tolerance 0 to 1000.").format(f), frappe.ValidationError,
                         title=_("PARIS limits"))
    # review 8 R8-4: the end date is the server's: set when the mode is switched on, cleared when it is switched off, else kept
    if cint(doc.get("setup_load_mode")) and not cint(before.get("setup_load_mode")):
        doc.setup_load_mode_expires = add_days(clock.today(), cint(doc.get("setup_load_mode_days")) or SETUP_DAYS_DEFAULT)
    elif not cint(doc.get("setup_load_mode")):
        doc.setup_load_mode_expires = None
    else:
        doc.setup_load_mode_expires = before.get("setup_load_mode_expires")
    changes = _changes(doc, SETTINGS_FIELDS, before)
    from paris_erp import overdue

    changes.update(overdue.text_setting_changes(doc, before))
    _owner_fields(changes, OWNER_SETTINGS_FIELDS, SETTINGS)
    changes.update(changes_extra)
    if changes:
        _require(doc, SETTINGS_REASON, changes, before, False, SETTINGS)
    mode_change = changes_extra.get("access_guard_mode")
    if mode_change:
        from paris_erp import access_control as AC
        from paris_erp import stepup

        lowering = mode_change[0] == "enforce" and mode_change[1] != "enforce"
        used_ticket = False
        if lowering and AC.mode() == "enforce" and not _skip():
            # D-047 WP3b: a written reason (checked above) AND a code entered for this action alone, single use, whatever the ten minutes say
            if not stepup.consume_ticket("lower_mode"):
                AC._refuse_direct("AC-STEPUP", "lowering the access guard mode", why="step-up required (lower_mode)")
            used_ticket = True
        doc.flags.paris_mode_change = {"before": mode_change[0], "after": mode_change[1], "lowered": lowering, "stepup": "lower_mode ticket" if used_ticket else None,
                                       "reason": doc.get(SETTINGS_REASON)}


def on_update_settings(doc, method=None):
    info = doc.flags.get("paris_mode_change")
    doc.flags.paris_mode_change = None
    owner_change = (doc.flags.get("paris_limit_change") or {}).get("changes", {}).get("owner_account")
    _log(doc)
    if owner_change and owner_change[1]:
        from paris_erp import audit_log as _al

        # D-066 (D): the sealed marker that an owner was designated on this site; the bench bootstrap path is closed for good from here on
        _al.log("owner_designated", SETTINGS, SETTINGS, reason=f"owner designated: {owner_change[1]}", branch="(owner account)", sensitivity="owner", outcome="allowed",
                rule="AC-OWNER-DESIGNATION", details={"control": "owner designation", "before": {"owner_account": owner_change[0]}, "after": {"owner_account": owner_change[1]}})
    if info:
        from paris_erp import emergency

        if info.get("lowered") and getattr(frappe.local, "request", None):
            emergency.desk_lowering(info.get("reason"))        # D-073 (review E RE-2 option B): the D-066 four hours, alerts, rows and automatic restore
        elif info.get("after") == "enforce":
            emergency.desk_raised()                            # the owner raises it again from the desk: the open lowering ends now
        emergency.expect_current()          # D-066: the owner's own change of the mode is a legitimate one
    if info:
        from paris_erp import audit_log

        audit_log.log("access_mode_change", SETTINGS, SETTINGS, reason=info["reason"], branch="(access control)",
                      details={"control": "access mode", "lowered": info["lowered"], "stepup": info["stepup"], "before": {"access_guard_mode": info["before"]}, "after": {"access_guard_mode": info["after"]}},
                      sensitivity="owner", outcome="allowed", rule="AC-MODE", route=audit_log.route())
