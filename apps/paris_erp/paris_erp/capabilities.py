"""D-054: capabilities (default deny). A small registry of capability ids, one check function, one revocation hook.

The owner decides who may do what; the matrix (docs/PARIS_PERMISSION_MATRIX.md) is designed and reviewed by the owner BEFORE a grant model exists. Until the grant store is built, a
check passes for the designated owner only (and the callers still require his step-up code): that is today's secure baseline, not a broad default. When the grant store exists it is
read by `_granted` only; every call site already goes through `has_capability`, so nothing else changes.

  has_capability(user, capability, scope)   scope = {"company": .., "branch": .., "pos_profile": .., "doctype": ..}; unknown capability -> False
  revoke_shares(by_user, capability)        the revocation hook: voids at once the DocShare rows that a holder of a share capability created (each removal is an audit row like any share)
"""
import frappe

# capability id -> what it allows (view, share and export are separate checks; a read-only share never allows edit, delete or submit).
# D-057 NF-4: the ids are the PERM-1 ids of docs/PARIS_PERMISSION_MATRIX.md; the ids used before (cashier.link_pos, ...) are accepted through LEGACY.
CAPABILITIES = {
    "CASH-ADD": "create a cashier account",
    "CASH-LINK": "add or remove a user on a POS Profile (the branch's cashier list)",
    "CASH-MOVE": "move a cashier from one POS Profile / branch to another",
    "CASH-TOGGLE": "enable or disable a cashier account",
    "CASH-EDIT": "edit the permissions of a cashier",
    "PUR-VIEW": "view buying records (and purchase cost)",
    "PUR-SHARE": "share a buying record read-only",
    "PUR-EXPORT": "export buying records",
    "STK-VIEW": "view stock records (and stock valuation)",
    "STK-SHARE": "share a stock record read-only",
    "STK-EXPORT": "export stock records",
    "BKP-VIEW": "read the backup status card",
    "BKP-SETTINGS": "change the backup settings (time, retention, target, keys)",
    "BKP-DOWNLOAD": "download an (encrypted) backup",
    "BKP-RESTORE": "point-in-time restore of the data into a NEW site (B3, D-104); never over the live one",
    "BKP-REPLICA": "change the standby server settings: policy strict / degrade, lag alert, wait time (B4, D-105/D-107)",
    "BKP-SWITCHOVER": "ask for a switch-over to the standby server or back (B4, D-105); the promotion itself also needs the owner's switch-over code at the witness",
}
LEGACY = {"cashier.add": "CASH-ADD", "cashier.link_pos": "CASH-LINK", "cashier.move_pos": "CASH-MOVE", "cashier.enable_disable": "CASH-TOGGLE", "cashier.edit_perms": "CASH-EDIT",
          "purchase.view": "PUR-VIEW", "purchase.share_ro": "PUR-SHARE", "purchase.export": "PUR-EXPORT", "stock.view": "STK-VIEW", "stock.share_ro": "STK-SHARE",
          "stock.export": "STK-EXPORT"}
# PERM-1 never-list (N1..N3): these never hold a capability, whatever a future grant says
NEVER_ROLES = ("PARIS IT", "PARIS Cashier")
# module of the shared doctype -> the share capability that could one day be granted; any other sensitive module (Accounts, Selling, Assets, Payments, PARIS ERP) has none: owner only
SHARE_CAPABILITY_BY_MODULE = {"Buying": "PUR-SHARE", "Stock": "STK-SHARE"}


def canonical(capability):
    """The PERM-1 id of a capability id (old ids mapped), or None for an unknown id."""
    c = LEGACY.get(capability, capability)
    return c if c in CAPABILITIES else None


def _never(user):
    from paris_erp.owner import is_owner

    if user == "Administrator":
        return True
    roles = set(frappe.get_roles(user))
    if roles & set(NEVER_ROLES):
        return True
    return "System Manager" in roles and not is_owner(user)


def _granted(user, capability, scope):
    """The explicit grant (D-054: the grant store is not built yet: no grant exists)."""
    return False


def has_capability(user, capability, scope=None):
    """True for the designated owner (not impersonated) in his OWN cookie session with no code or device proof missing (D-057 NF-4: an API key, a token, Basic or OAuth
    never passes, whoever holds it), or for an explicit grant of `capability` covering `scope` to a user who is not on the never-list, in his own cookie session. Never for
    an unknown capability."""
    from paris_erp import audit_log
    from paris_erp.owner import is_owner, same_user

    capability = canonical(capability)
    if capability is None or not user or user == "Guest":
        return False
    if same_user(user, frappe.session.user) and (audit_log.impersonator() or audit_log.auth_method() not in ("cookie", "bench")):
        return False
    if is_owner(user):
        if audit_log.auth_method() == "bench":
            return True
        from paris_erp import stepup

        return not stepup.needed()
    if _never(user):
        return False
    return bool(_granted(user, capability, dict(scope or {})))


def share_capability(module, read_only):
    """The capability under which a share could be made by someone who is not the owner: a READ-ONLY share of a Buying / Stock record. Everything else: None (owner only)."""
    return SHARE_CAPABILITY_BY_MODULE.get(module) if read_only else None


def revoke_shares(by_user=None, capability=None):
    """Revocation hook: removes at once the DocShare rows made by `by_user` (all of them when None) on doctypes of the module of `capability` (every module when None). Each removal passes
    the guard and is an audit row. Called by the grant store when a grant is withdrawn (later); callable from the bench now. Returns the names removed."""
    capability = canonical(capability) if capability is not None else None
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
