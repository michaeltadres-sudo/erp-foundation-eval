"""WA-1 (owner request 19 Dec, track b): D-036 for the WhatsApp add-on (frappe/whatsapp, MIT).
The add-on's records (customers' phones, their messages, the logs) are readable by every System Manager. Once an owner is designated, D-036
closes the company's figures to Administrator and to a System Manager who is no accountant (blind.owner_only_figures); this guard refuses them,
per request, any route naming a "WA ..." doctype or running a "whatsapp." method. It never imports the add-on: with the add-on absent it
changes nothing. Meta's webhook is a Guest request and is not touched."""
import frappe
from frappe import _
from frappe.utils import cstr

from paris_erp import whatsapp_guard_logic as L


def refuse_request(user, path, fd):
    from paris_erp import blind

    if not user or user == "Guest" or not blind.owner_only_figures(user):
        return
    fd = fd or {}
    named = blind._doctypes_named(fd) | {blind._doctype_of(cstr(path), fd)}
    if fd.get("parent"):
        named.add(fd.get("parent"))
    if L.closed(named, blind.method_of(cstr(path), fd)):
        frappe.throw(_("[COMPANY_FIGURES] The WhatsApp messages, customers' numbers and logs are the owner's (D-036)."), frappe.PermissionError)


def before_request():
    request = getattr(frappe.local, "request", None)
    if request is None:
        return
    try:
        user = frappe.session.user
    except AttributeError:
        return
    path = getattr(request, "path", "") or ""
    fd = frappe.local.form_dict or {}
    if path.startswith(("/api/", "/printview", "/app/", "/desk")) or fd.get("cmd"):
        refuse_request(user, path, fd)


def after_auth():
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()
