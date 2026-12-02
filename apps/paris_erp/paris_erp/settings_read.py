"""D-051 repair round A (RA-1, RA-3, RA-4): the access guard reads its own switches RAW.

`frappe.db.get_single_value` casts a stored text by the field's fieldtype, and the fieldtype can be changed by a Property Setter or a Custom Field; the guard's answer must not depend on
anything customisation can alter. These readers take the stored text from `tabSingles` with a constant SQL, no meta, no cast, and strict validation:
  mode            exactly "audit" or "enforce"; every other value, an unreadable row or a MISSING row answers "enforce" (a fresh install and the patch write the row explicitly)
  owner           the stored id; "no designation" (the D-033 bootstrap, Administrator is the owner) only while the mode row exists and the owner row is empty; when the mode row is
                  missing PARIS Settings is LOST (deleted or damaged): the sentinel LOST is returned as if it were a designation, so nobody (Administrator included) is the owner
  stepup_required "0" only when the row says exactly that; anything else is "required"
Only the bench (set_mode, set_stepup_required, restore_settings) can write these rows without the owner's act."""
import frappe

SETTINGS = "PARIS Settings"
LOST = "PARIS-SETTINGS-LOST (no owner)"      # not a valid user id (no @): no account can ever be equal to it


def raw(field):
    """The stored text of one PARIS Settings field, or None when there is no row. A database fault raises (the callers fail closed)."""
    rows = frappe.db.sql("select `value` from `tabSingles` where `doctype` = %s and `field` = %s", (SETTINGS, field))
    return rows[0][0] if rows else None


def lost():
    return raw("access_guard_mode") is None


def mode():
    try:
        v = raw("access_guard_mode")
    except Exception:  # noqa: BLE001
        return "enforce"
    return v if v in ("audit", "enforce") else "enforce"


def owner():
    """The designated account as stored, None for the genuine 'no designation', LOST for damaged settings."""
    if lost():
        return LOST
    v = raw("owner_account")
    return v.strip() if isinstance(v, str) and v.strip() else None


def stepup_required():
    try:
        return raw("stepup_required") != "0"
    except Exception:  # noqa: BLE001
        return True
