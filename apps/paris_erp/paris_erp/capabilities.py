"""D-054: capabilities (default deny). A small registry of capability ids, one check function, one revocation hook.

The owner decides who may do what; the matrix (docs/PARIS_PERMISSION_MATRIX.md) is designed and reviewed by the owner BEFORE a grant model exists. Until the grant store is built, a
check passes for the designated owner only (and the callers still require his step-up code): that is today's secure baseline, not a broad default. When the grant store exists it is
read by `_granted` only; every call site already goes through `has_capability`, so nothing else changes.

  has_capability(user, capability, scope)   scope = {"company": .., "branch": .., "pos_profile": .., "doctype": ..}; unknown capability -> False
  revoke_shares(by_user, capability)        the revocation hook: voids at once the DocShare rows that a holder of a share capability created (each removal is an audit row like any share)
"""
import frappe

# capability id -> what it allows (view, share and export are separate checks; a read-only share never allows edit, delete or submit)
CAPABILITIES = {
    "cashier.add": "create a cashier account",
    "cashier.link_pos": "add or remove a user on a POS Profile (the branch's cashier list)",
    "cashier.move_pos": "move a cashier from one POS Profile / branch to another",
    "cashier.enable_disable": "enable or disable a cashier account",
    "cashier.edit_perms": "edit the permissions of a cashier",
    "purchase.view": "view buying records",
    "purchase.share_ro": "share a buying record read-only",
    "purchase.export": "export buying records",
    "stock.view": "view stock records",
    "stock.share_ro": "share a stock record read-only",
    "stock.export": "export stock records",
}
# module of the shared doctype -> the share capability that could one day be granted; any other sensitive module (Accounts, Selling, Assets, Payments, PARIS ERP) has none: owner only
SHARE_CAPABILITY_BY_MODULE = {"Buying": "purchase.share_ro", "Stock": "stock.share_ro"}


def _granted(user, capability, scope):
    """The explicit grant (D-054: the grant store is not built yet: no grant exists)."""
    return False


def has_capability(user, capability, scope=None):
    """True for the designated owner (not impersonated), or for an explicit grant of `capability` covering `scope`. Never for an unknown capability. The caller is responsible for
    the owner's step-up (access_control.decide / require_owner do it)."""
    from paris_erp import audit_log
    from paris_erp.owner import is_owner, same_user

    if capability not in CAPABILITIES or not user or user == "Guest":
        return False
    if same_user(user, frappe.session.user) and audit_log.impersonator():
        return False
    if is_owner(user):
        return True
    return bool(_granted(user, capability, dict(scope or {})))


def share_capability(module, read_only):
    """The capability under which a share could be made by someone who is not the owner: a READ-ONLY share of a Buying / Stock record. Everything else: None (owner only)."""
    return SHARE_CAPABILITY_BY_MODULE.get(module) if read_only else None


def revoke_shares(by_user=None, capability=None):
    """Revocation hook: removes at once the DocShare rows made by `by_user` (all of them when None) on doctypes of the module of `capability` (every module when None). Each removal passes
    the guard and is an audit row. Called by the grant store when a grant is withdrawn (later); callable from the bench now. Returns the names removed."""
    modules = [m for m, c in SHARE_CAPABILITY_BY_MODULE.items() if capability in (None, c)]
    removed = []
    for r in frappe.get_all("DocShare", fields=["name", "share_doctype", "owner"], limit_page_length=0):
        if by_user and r.owner != by_user:
            continue
        if capability is not None and frappe.db.get_value("DocType", r.share_doctype, "module") not in modules:
            continue
        frappe.delete_doc("DocShare", r.name, ignore_permissions=True, force=True)
        removed.append(r.name)
    return removed
