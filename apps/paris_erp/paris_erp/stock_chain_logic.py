"""D-075 part 2 (D-076 T2): the pure rules of the CHAIN-WIDE STOCK capability (STK-CHAIN). No Frappe: unit-tested in tests/paris/test_stock_chain_grant.py.

Only the designated owner, in his own cookie session with a fresh step-up (passkey once bound), grants or revokes it, per person. A grant is a sealed row (HMAC over its fields with the
site's key): a row put in the table by SQL, a role, or an edit of a field is not a grant. It lets a keeper or branch manager READ the Stock Entry / Material Request of every branch.
It never writes, never shows cost (cost_guard stays as it is), never holds another role, is never on by default, and applies and ends at once (read from the database on every call)."""
import hashlib
import hmac

CAPABILITY = "STK-CHAIN"
HOLDER_ROLES = ("PARIS Stock Keeper", "PARIS Branch Manager")
# a holder holds none of these (D-057: the never-list, the cost readers and the other staff roles): else the grant opens nothing
HOLDER_FORBIDDEN = frozenset({"PARIS Cashier", "PARIS IT", "PARIS Owner", "System Manager", "Accounts Manager", "Accounts User", "Purchase Manager", "Purchase User",
                              "Stock Manager", "Stock User", "Sales Manager", "Sales User", "Administrator"})
CHAIN_READ = {"Stock Entry": ("read", "select"), "Material Request": ("read", "select")}
SEAL_FIELDS = ("user", "user_creation", "granted_by", "granted_on", "valid_until", "reason")


def may_change_grant(is_owner, stepup_fresh, auth_method, impersonated):
    """Grant, change or revoke: the owner, not impersonated, in his own cookie session with a fresh step-up. The bench console is the exempt path (like capabilities.has_capability)."""
    if not is_owner:
        return False
    if auth_method == "bench":
        return True
    return bool(stepup_fresh) and auth_method == "cookie" and not impersonated


def _payload(row):
    return "\x1f".join(str(row.get(f) or "") for f in SEAL_FIELDS)


def compute_seal(key, row):
    return hmac.new(str(key).encode(), _payload(row).encode(), hashlib.sha256).hexdigest()


def holder_roles_ok(roles):
    """A keeper or a branch manager who holds no forbidden role."""
    roles = set(roles or ())
    return bool(roles & set(HOLDER_ROLES)) and not (roles & HOLDER_FORBIDDEN)


def grant_valid(row, user, user_creation_now, today, key, roles):
    """True only for a sealed, current grant of THIS user (fail closed: no row, no key, bad seal, wrong user, re-created user id, expired, empty granter, forbidden roles)."""
    if not row or not key or not user or not row.get("granted_by") or not row.get("user_creation"):
        return False
    if str(row.get("user")) != str(user) or str(row.get("user_creation")) != str(user_creation_now):
        return False
    seal = str(row.get("seal") or "")
    if not seal or not hmac.compare_digest(seal, compute_seal(key, row)):
        return False
    if row.get("valid_until") and str(row["valid_until"])[:10] < str(today)[:10]:
        return False
    return holder_roles_ok(roles)


def chain_read(pair):
    """(doctype, ptype) -> may a chain-wide holder do it: read / select of the two stock documents, nothing else."""
    doctype, ptype = pair
    return ptype in CHAIN_READ.get(doctype, ())
