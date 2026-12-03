"""Owner decision D-033 (R8-9): the exemptions that only the OWNER has belong to ONE designated account, not to a role.

What the owner (and nobody else) may do: be listed on a POS Profile with System Manager / accountant roles (the allow-list
of D-032 (2), paris_erp.roles), do the initial data load without typed reasons while the setup load mode is on
(paris_erp.limits, paris_erp.credit_guard), switch the setup load mode on again or extend it (paris_erp.limits), and change
the designation itself.

The designated account is PARIS Settings.owner_account (Link to User, permission level 1). Rules:
- set: owner_account is empty on a fresh install. While it is empty ONLY the built-in Administrator is the owner for the
  exemptions above (a System Manager is not), and only Administrator may set the field, once.
- once set: only that account is the owner (Administrator and every other System Manager are NOT), and only that account may
  change or clear it. Clearing it (the owner's decision, with a reason) returns to the empty-field rule.
- every change is a PARIS Audit Log row (limit_change) with the reason, like any PARIS limit (paris_erp.limits).
A System Manager role alone never grants any of this. If the designated account is lost, the only way back is server access
(bench), which is outside the application: documented in docs/PARIS_POS_API.md."""
import frappe

SETTINGS = "PARIS Settings"


def owner_account():
    # D-051 (RA-3 / RA-4): read RAW (settings_read): a Property Setter or Custom Field cannot remove the designation, and damaged settings answer "nobody is the owner" (LOST).
    from paris_erp import settings_read

    return settings_read.owner()


def stored_name(name):
    """R12-1: the id the database stores for a user id as TYPED. MariaDB matches names case-insensitively and ignores trailing spaces, and Frappe's
    rename / merge / link code finds the record that way, so a comparison of ids by Python string equality is not the comparison the database makes.
    The typed id (stripped) is resolved to the stored one; an unknown id stays as typed."""
    if not isinstance(name, str):
        return None
    typed = name.strip()
    if not typed:
        return None
    try:
        return frappe.db.get_value("User", typed, "name") or typed
    except Exception:  # noqa: BLE001  (no User table yet: install)
        return typed


def same_user(a, b):
    """R12-1: True when `a` and `b` name the same account, as the database matches them: stored names resolved, then strip + casefold.
    Every comparison of a user id typed by a person (owner, protected accounts, grant identity) goes through this, never through ==."""
    ka, kb = stored_name(a), stored_name(b)
    return ka is not None and kb is not None and ka.casefold() == kb.casefold()


def _impersonated():
    try:
        return bool((frappe.session.data or {}).get("impersonated_by"))
    except Exception:  # noqa: BLE001
        return False


def is_designated(user):
    """The account named by the designation (D-033: Administrator before an owner is designated). No context check: see is_owner."""
    designated = owner_account()
    return same_user(user, designated) if designated else same_user(user, "Administrator")


def _in_job():
    return bool(getattr(frappe.local, "job", None)) and getattr(frappe.local, "request", None) is None


def is_owner(user=None):
    user = user or frappe.session.user
    if same_user(user, frappe.session.user) and _impersonated():
        return False        # review 9 R9-2: somebody acting as the owner account (an impersonation session) is not the owner
    if not is_designated(user):
        return False
    # D-062 (NEW-A2-2): inside a background job (an Automation Flow, a Flow Trigger, any job that switched to the owner's identity) the designated owner counts as the
    # owner ONLY with a valid proof of his own request at enqueue time (paris_erp.jobproof, RA-5). Before an owner is designated nothing changes (D-033).
    if owner_account() and _in_job() and same_user(user, frappe.session.user):
        from paris_erp import jobproof

        return bool(jobproof.valid())
    return True
