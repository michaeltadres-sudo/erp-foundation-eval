"""WA-1: which routes belong to the WhatsApp add-on (frappe/whatsapp). Pure Python, no Frappe and no add-on import."""
import re

_SPACES = re.compile(r"\s+")


def _norm(value):
    return _SPACES.sub(" ", value).strip().casefold() if isinstance(value, str) else ""


def is_whatsapp_doctype(name):
    """Every doctype of the add-on is named "WA ..." (WA Message, WA Log, WA Profile, WA Account, WA Settings, WA Template, WA Flow and their
    child tables). PARIS's own queue is "PARIS WhatsApp Message" and is not one of them."""
    return _norm(name).startswith("wa ")


def is_whatsapp_method(method):
    return _norm(method).startswith("whatsapp.")


def closed(doctypes, method):
    """True when a request names a WhatsApp doctype or runs a method of the add-on."""
    return any(is_whatsapp_doctype(d) for d in (doctypes or ())) or is_whatsapp_method(method)
