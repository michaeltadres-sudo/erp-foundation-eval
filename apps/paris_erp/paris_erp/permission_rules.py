"""D-097 (Michael, 11 Dec): every permission a feature checks is the OWNER's per-person choice: Grant, Ask (needs his approval) or Block.

Each feature names its actions (ids such as "CHQ-CONFIRM") and their DEFAULT roles in its own module, and checks them here only:

    permission_rules.require(action, default_roles, what, branch=None)      refuses (PermissionError) unless the decision is Grant
    permission_rules.decide(user, action, default_roles, branch=None)       "Grant" / "Ask" / "Block"

The decision: the designated owner always Grant (D-033); else the owner's PARIS Permission Rule for this person and action (a rule for the
branch beats one for every branch; it is bound to the User record it was made for, like a figures grant, R9-3; an expired rule counts as
none); else the default: Grant when the person holds one of the default roles, else Block.
What is NEVER configurable here (D-097, the owner's own protection): only the owner writes a rule and nobody gives himself a rule; a rule
never opens another branch (each feature still checks branch isolation on its own), and (D-118) a rule naming a branch is set
only for a branch the person works in (works_in_branch; refused NOT_HIS_BRANCH); the D-036 company figures, logging and the owner /
Administrator exemptions are outside these rules. "Ask" refuses the act with [ASK_OWNER], logs the request and alerts the owner (desk, and
a WhatsApp message queued Pending); the owner answers by changing the rule (an approve-by-tap flow comes with the owner permissions screen)."""
import frappe
from frappe import _
from frappe.utils import getdate

from paris_erp import clock

DT = "PARIS Permission Rule"
DECISIONS = ("Grant", "Ask", "Block")


def _rules(user, action):
    try:
        return frappe.get_all(DT, filters={"user": user, "action": action}, fields=["name", "decision", "branch", "valid_until", "user_creation"])
    except Exception as exc:  # noqa: BLE001
        if frappe.db.is_table_missing(exc):     # install / migrate only; any other error must not drop a Block or Ask rule to the default
            return []
        raise


def _live(r, user):
    if r.valid_until and getdate(r.valid_until) < clock.today():
        return False
    created = frappe.db.get_value("User", user, "creation")
    return bool(created) and str(r.user_creation or "")[:19] == str(created)[:19]


def works_in_branch(user, branch):
    """D-118 (Michael, 15 Dec) and the F29 NOT_HIS_BRANCH fix: ONE definition of "the person works in this branch". No branch (a chain-wide
    rule) always passes; a chain-wide person (branch.is_restricted False: System Manager, Accounts Manager, Accounts User, Administrator) is not
    limited here (D-114, the accounts roles' all-branch view as a permission, is built on its own branch); a branch-restricted person works
    only in the warehouses of his POS Profiles (branch.user_branches). A PARIS Branch Authority does not count."""
    from paris_erp import branch as B

    if not branch:
        return True
    return not B.is_restricted(user) or branch in B.user_branches(user)


def duplicate_rule(user, action, branch=None, name=None):
    """The rule already kept for this person, action and branch (None when there is none), read under a lock (V4 claim 4: two identical rules
    saved at the same moment). The person's User row is locked first, so two saves of rules for the same person run one after the other; the
    look-up is a locking read, which sees the rule the other save has just committed (a plain read keeps the transaction's older snapshot)."""
    frappe.db.sql("select name from `tabUser` where name = %s for update", (user,))
    rows = frappe.db.sql("select name from `tabPARIS Permission Rule` where user = %s and action = %s and ifnull(branch, '') = %s and name != %s "
                         "for update", (user, action, branch or "", name or ""))
    return rows[0][0] if rows else None


def decide(user, action, default_roles, branch=None):
    from paris_erp.owner import is_owner

    if not user or user == "Guest":
        return "Block"
    if is_owner(user):
        return "Grant"
    live = [r for r in _rules(user, action) if _live(r, user) and r.decision in DECISIONS]
    specific = [r for r in live if r.branch and branch and r.branch == branch]
    general = [r for r in live if not r.branch]
    for group in (specific, general):
        if group:
            # the strictest decision of the same level wins (two rows can only come from a race)
            return max((r.decision for r in group), key=lambda d: ("Grant", "Ask", "Block").index(d))
    return "Grant" if set(frappe.get_roles(user)) & set(default_roles) else "Block"


def require(action, default_roles, what, branch=None, reference=None, user=None, code="NOT_ALLOWED"):
    user = user or frappe.session.user
    d = decide(user, action, default_roles, branch)
    if d == "Grant":
        return True
    from paris_erp import audit_log

    if d == "Ask":
        # the refusal rolls the request's transaction back: the record and the owner's alert are written after it (deferred), never lost
        audit_log.defer("permission_ask", reference[0] if reference else None, reference[1] if reference else None, reason=what,
                        details={"action": action, "branch": branch, "user": user}, extra={"outcome": "refused"})
        # one alert per (person, action, document) within the hour, whatever the wording (the wording cannot bypass the limit)
        _queue_ask(f"{user} asks to: {what} ({action})", key=f"{user} {action} {reference[1] if reference else (branch or '')}")
        frappe.throw(_("[ASK_OWNER] {0}: this needs the owner's approval; the request was sent to him.").format(what), frappe.PermissionError,
                     title=_("PARIS permissions"))
    audit_log.defer("permission_refused", reference[0] if reference else None, reference[1] if reference else None, reason=what,
                    details={"action": action, "branch": branch, "user": user})
    # code: a feature that refused with its own code before D-097 keeps it, so its old attack tests stay as they were (D-072)
    frappe.throw(_("[{0}] {1}: you do not have this permission (the owner can give it).").format(code, what), frappe.PermissionError,
                 title=_("PARIS permissions"))


def _queue_ask(text, key=None):
    if not getattr(frappe.local, "request", None) and not frappe.flags.in_test:
        frappe.enqueue("paris_erp.permission_rules.alert_owner", queue="short", enqueue_after_commit=False, text=text, key=key)
        return
    pend = getattr(frappe.local, "paris_permission_asks", None)
    if pend is None:
        pend = frappe.local.paris_permission_asks = []
    if (text, key) not in pend:
        pend.append((text, key))


def flush_asks(response=None, request=None):
    """after_request: the owner's alerts of the requests refused with [ASK_OWNER] in this request, each in its own commit."""
    pend = getattr(frappe.local, "paris_permission_asks", None)
    if not pend:
        return
    frappe.local.paris_permission_asks = []
    for item in pend[:20]:
        text, key = item if isinstance(item, tuple) else (item, None)
        alert_owner(text, key=key)
    try:
        frappe.db.commit()  # nosemgrep: the owner's alert of a refused request survives the refusal
    except Exception:  # noqa: BLE001
        frappe.db.rollback()


def alert_owner(text, key=None):
    from paris_erp.owner import owner_account

    owner = owner_account() or "Administrator"
    subject = frappe.utils.escape_html(f"PARIS permission request: {key}" if key else f"PARIS: {text}")[:140]
    if frappe.db.exists("Notification Log", {"for_user": owner, "subject": subject, "creation": [">", frappe.utils.add_to_date(None, hours=-1)]}):
        return          # the same request within the hour: one alert (repeated tries do not flood his phone)
    try:
        frappe.db.savepoint("paris_permission_ask")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "subject": subject,
                            "email_content": frappe.utils.escape_html(text)})
        n.flags.ignore_permissions = True
        n.insert()
        phone = frappe.db.get_value("User", owner, "mobile_no") or "(no phone on file)"
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": owner, "message": f"PARIS - طلب صلاحية: {text}"[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_permission_ask")
        frappe.log_error(title="paris_erp permission ask alert", message=str(exc)[:300])
