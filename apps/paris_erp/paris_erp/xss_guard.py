"""Review C RC-1 (NF-3): HTML hidden in a JSON string.

Frappe sanitises the text fields of every document on save (Document._sanitize_content -> frappe.utils.html_utils.sanitize_html), but sanitize_html returns any value that
is valid JSON UNCHANGED. A value such as "\\"<img src=x onerror=...>\\"" (a JSON string) or a JSON list / object whose strings carry HTML is therefore stored as typed, and the
desk later inserts it as HTML. This hook runs before Frappe's own sanitising for every document and every child row, for every writer: in a field Frappe would sanitise, a
value that is JSON is decoded, each string inside it is sanitised with the same sanitiser (always_sanitize=True), and it is encoded again only when something changed.
Fields Frappe leaves alone on purpose (Code, JSON, Attach, ignore_xss_filter, e-mail fields, submitted rows) are left alone here too: the code-bearing doctypes that hold
them are the owner's (access_registry.CODE_BEARING)."""
import json

import frappe
from frappe.utils import cstr

SKIP_TYPES = ("Attach", "Attach Image", "Barcode", "Code", "JSON", "Password", "Signature", "Geolocation", "Read Only")


def _looks_like_html(text):
    t = text.lower()
    return "<" in t or "\\u003c" in t


def _clean(value):
    from frappe.utils.html_utils import sanitize_html

    try:
        data = json.loads(value)
    except (ValueError, TypeError):
        return value
    changed = []

    def walk(x):
        if isinstance(x, str):
            if "<" in x:
                y = sanitize_html(x, always_sanitize=True)
                if y != x:
                    changed.append(1)
                return y
            return x
        if isinstance(x, list):
            return [walk(i) for i in x]
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items()}
        return x

    out = walk(data)
    return json.dumps(out) if changed else value


def _row(d):
    if d.docstatus == 2:
        return
    meta = d.meta
    for fieldname, value in d.get_valid_dict(ignore_virtual=True).items():
        if not value or not isinstance(value, str) or not _looks_like_html(value):
            continue
        v = value.lstrip()
        if not v or v[0] not in "\"[{":
            continue
        df = meta.get_field(fieldname)
        if df is None or df.get("ignore_xss_filter") or df.fieldtype in SKIP_TYPES:
            continue
        if df.fieldtype in ("Data", "Small Text", "Text") and df.get("options") == "Email":
            continue
        if d.docstatus == 1 and not df.get("allow_on_submit"):
            continue
        new = _clean(value)
        if new != value:
            d.set(fieldname, new)


def clean_json_html(doc, method=None):
    """doc_events["*"]: validate and before_update_after_submit. Never stops a save by a fault of its own (Frappe's own sanitising still runs after it)."""
    if frappe.flags.in_install or frappe.flags.in_migrate:
        return
    try:
        _row(doc)
        for child in doc.get_all_children():
            _row(child)
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp xss_guard", message=cstr(exc)[:500])
