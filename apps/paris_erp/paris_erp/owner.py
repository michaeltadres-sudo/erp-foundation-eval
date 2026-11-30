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
    # Before the field exists (an upgrade that has not migrated yet) the safe default applies: only Administrator.
    if not frappe.get_meta(SETTINGS).has_field("owner_account"):
        return None
    return frappe.db.get_single_value(SETTINGS, "owner_account") or None


def _impersonated():
    try:
        return bool((frappe.session.data or {}).get("impersonated_by"))
    except Exception:  # noqa: BLE001
        return False


def is_owner(user=None):
    user = user or frappe.session.user
    if user == frappe.session.user and _impersonated():
        return False        # review 9 R9-2: somebody acting as the owner account (an impersonation session) is not the owner
    designated = owner_account()
    return user == designated if designated else user == "Administrator"
