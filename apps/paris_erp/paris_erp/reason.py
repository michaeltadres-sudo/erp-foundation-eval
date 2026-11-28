"""Reason quality (owner decision D-027 B). Every out-of-policy action carries a written reason, and the server judges
that reason before the action goes through:

- long enough (each caller gives its minimum: 10 characters for the exceptions, as before);
- a real sentence: at least two distinct words of two or more letters, not one character or a short pattern repeated
  ("aaaaaaaaaa", "abababab", ".........."), not a placeholder ("test", "n/a", "no reason", "تجربة" ...);
- not the very same reason the same person already gave today for another document (one reason, one decision).

problem() is pure (unit tested without a site); repeated() reads today's reasons of the user from the audit log, the
return approval requests and the branch authorities. check() throws, with the PARIS error code in brackets."""
import frappe
from frappe import _
from frappe.utils import getdate, nowdate

from paris_erp.reason_rules import PLACEHOLDER_WORDS, PLACEHOLDERS, day_bounds, normalize, problem  # noqa: F401


def _today_bounds():
    return day_bounds(getdate(nowdate()))


def repeated(text, user=None, reference_doctype=None, reference_name=None):
    """True when the same user already gave this very reason today for ANOTHER document (the same document may carry its
    reason through several steps, e.g. a closing cancelled with the reason written on it)."""
    user = user or frappe.session.user
    want = normalize(text)
    start, end = _today_bounds()
    same_ref = lambda dt, dn: bool(reference_name) and dt == reference_doctype and dn == reference_name  # noqa: E731
    for r in frappe.get_all("PARIS Audit Log", filters=[["user", "=", user], ["logged_at", ">=", start], ["logged_at", "<", end]],
                            fields=["reason", "reference_doctype", "reference_name"], limit_page_length=0):
        if r.reason and normalize(r.reason) == want and not same_ref(r.reference_doctype, r.reference_name):
            return True
    for dt, field in (("PARIS Return Approval", "requested_by"), ("PARIS Branch Authority", "granted_by")):
        if not frappe.db.exists("DocType", dt):
            continue
        for r in frappe.get_all(dt, filters=[[field, "=", user], ["creation", ">=", start], ["creation", "<", end]], fields=["name", "reason"],
                                limit_page_length=0):
            if r.reason and normalize(r.reason) == want and not same_ref(dt, r.name):
                return True
    return False


def verdict(text, min_len=10, user=None, reference_doctype=None, reference_name=None):
    p = problem(text, min_len)
    if p:
        return p
    if repeated(text, user, reference_doctype, reference_name):
        return ("REASON_REPEATED", "you already gave this very reason today for another document; write the reason for this one")
    return None


def check(text, min_len=10, what=None, reference_doctype=None, reference_name=None, exc=frappe.ValidationError):
    v = verdict(text, min_len, reference_doctype=reference_doctype, reference_name=reference_name)
    if v:
        frappe.throw(_("[{0}] {1}{2}").format(v[0], f"{what}: " if what else "", v[1]), exc, title=_("PARIS reason"))
