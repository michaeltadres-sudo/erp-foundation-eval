"""WP6 early closure (Michael's decision of 18 Dec 2026, on the test copies): the pure rules, no Frappe import (unit-tested by tests/paris/test_wp6e_templates.py).

Three findings recorded since 30 Nov (review 11 T01 / T02, review 13 X01; docs/reviews/BASE_REG.md, docs/features/WP6E.md):
  T01  Frappe renders a server template with get_safe_globals() (frappe.db.sql included): an Email Template written by a non-owner System Manager or by
       Administrator rendered the company's sales count and total back to him (get_email_template). The same holds for the other server-rendered templates a
       non-owner could save: Address Template, Terms and Conditions. Closed by making such a template, once it holds Jinja, the owner's alone to create,
       change or delete (access_registry.CODE_BEARING, condition template_has_jinja). A plain text template stays an ordinary document.
  X01  A Notification is already the owner's alone to save, but its preview methods render / evaluate a document body the CALLER sends (run_doc_method
       with docs, Frappe builds the document from that body): sm2 got the company totals back from preview_message. Closed: the three preview methods
       are the owner's alone, on every route.
  T02  The R10-5 report rule closed Accounts / Selling reports and reports over a money doctype; Stock Ledger and Stock Balance (ref_doctype Stock
       Ledger Entry, a VOLUME doctype since R10-8) still answered Administrator with every movement of the company. Closed for the owner_only_figures
       users (D-036): a report whose ref_doctype is a volume doctype, on run / export / prepared report / its attachment.
"""
import json

# server-rendered templates (frappe.render_template with get_safe_globals) and the fields that hold their text
JINJA_FIELDS = {
    "Email Template": ("subject", "response", "response_html"),
    "Address Template": ("template",),
    "Terms and Conditions": ("terms",),
}
JINJA_MARKS = ("{{", "{%", "{#")

# Notification document methods that render the message / subject or evaluate the condition of the document they run on
PREVIEW_DOC_METHODS = {"Notification": frozenset({"preview_meets_condition", "preview_message", "preview_subject"})}
RUN_DOC_METHOD = ("run_doc_method", "frappe.handler.run_doc_method", "runserverobj", "frappe.handler.runserverobj")      # runserverobj: the deprecated alias


def has_jinja(value):
    """True when a text holds a Jinja statement, expression or comment (fail closed: any mark counts, whatever follows it)."""
    if value is None:
        return False
    if not isinstance(value, str):
        value = str(value)
    return any(m in value for m in JINJA_MARKS)


def template_has_jinja(doctype, new_values, stored_values=None):
    """A template of JINJA_FIELDS is code (the owner's alone) when its new text OR its stored text holds Jinja: a non-owner neither writes Jinja into one nor
    changes or deletes one that holds it."""
    fields = JINJA_FIELDS.get(doctype)
    if not fields:
        return False
    for values in (new_values or {}, stored_values or {}):
        if any(has_jinja(values.get(f)) for f in fields):
            return True
    return False


def _parse(value):
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return None


def doc_method_target(path, cmd, fd):
    """(method, doctype) of a document method call, or (None, None). run_doc_method (any spelling the router resolves to it: cmd = the method name, form_dict
    method + dt or docs), /api/v2/document/<doctype>/<name>/method/<method> and the v1 resource route with run_method. The doctype of a docs body is the body's own doctype."""
    from urllib.parse import unquote

    fd = fd or {}
    path = "" if fd.get("cmd") else (path or "")      # Frappe runs form_dict.cmd before any /api/ route: the path says nothing then (UPG-1664 review)
    if path.startswith("/api/v2/document/") and "/method/" in path:
        head, m = path.rsplit("/method/", 1)
        parts = head[len("/api/v2/document/"):].split("/")
        return unquote(m).strip("/") or None, (unquote(parts[0]) if parts and parts[0] else None)
    for prefix in ("/api/resource/", "/api/v1/resource/"):
        if path.startswith(prefix):
            parts = [x for x in path[len(prefix):].split("/") if x]
            m = fd.get("run_method")
            if len(parts) >= 2 and isinstance(m, str) and m.strip():
                return m.strip(), unquote(parts[0])
            return None, None
    if cmd not in RUN_DOC_METHOD:
        return None, None
    method = fd.get("method")
    dt = fd.get("dt")
    if not dt:
        body = _parse(fd.get("docs") if fd.get("docs") is not None else fd.get("document"))      # v1 docs, v2 document
        if isinstance(body, list):
            body = body[0] if body else None
        dt = body.get("doctype") if isinstance(body, dict) else None
    return (method if isinstance(method, str) else None), (dt if isinstance(dt, str) else None)


def preview_refused(method, doctype, is_owner):
    """A Notification preview runs the template / condition of the document it is given: the owner's alone (he alone may save one)."""
    if is_owner or not isinstance(method, str) or not isinstance(doctype, str):
        return False
    wanted = {k.lower(): v for k, v in PREVIEW_DOC_METHODS.items()}.get(" ".join(doctype.split()).lower(), ())     # MariaDB finds a DocType whatever its case
    return method.strip() in wanted


def report_closed(module, ref_doctype, report_modules, money_doctypes, volume_doctypes):
    """R10-5 + T02: a report closed to an owner_only_figures user: Accounts / Selling module, or a money / volume ref_doctype."""
    return module in report_modules or ref_doctype in money_doctypes or ref_doctype in volume_doctypes
