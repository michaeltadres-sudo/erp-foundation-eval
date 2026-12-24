"""STK-PHONE (Michael 19 Dec 2026, after the Hasr lab trial): the phone counting screen /stocktake on top of the F4 stocktake.

- /stocktake: one Arabic, right-to-left phone page (public/html/stocktake.html). It holds no figure. It lists the open counts the person is named on
  (paris_erp.stocktake.my_counts), reads barcodes with the phone's back camera (the browser's BarcodeDetector, else the vendored ZXing decoder) or
  a typed / Bluetooth-scanner code, and adds pieces with paris_erp.stocktake.add_count. Every entry carries an id made on the phone; entries wait in
  the phone's storage while there is no internet and are sent in order when it is back; the server counts an id once (add_count). The counter
  sees what was counted in this round and can take his last entry back (void_count); never a system quantity (F4 blind counting unchanged).
- /stocktake/decoder.js: the vendored decoder (public/vendor/zxing, licence and sha256 in its README), served from this app: an app installed
  at runtime has no /assets build, and nothing is loaded from an outside address.
- Who: a person who may count (D-097 STK-COUNT: branch manager, stock keeper by default). Guest is sent to the login; Administrator and a
  non-owner System Manager once an owner is designated (D-036) and everyone else get 403 with no data. The methods keep their own gates.
- Headers: no-store, DENY framing, a CSP with a per-request nonce (no inline script without it, connect-src self), and the camera allowed on
  this origin only (Permissions-Policy camera=(self))."""
import secrets

import frappe
from werkzeug.wrappers import Response

PATH = "stocktake"
DECODER = "stocktake/decoder.js"
REFUSED_PAGE = ("<!doctype html><html lang=\"ar\" dir=\"rtl\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width\">"
                "<title>PARIS</title></head><body><p>مش مسموح لك تفتح شاشة الجرد.</p></body></html>")


def _csrf():
    try:
        return frappe.sessions.get_csrf_token()
    except Exception:  # noqa: BLE001
        return ""


def refusal(user):
    """None when the person may open the counting screen, else a code. Writes nothing."""
    from paris_erp import stocktake as S
    if S._d036_blind(user):
        return "COMPANY_FIGURES"
    return None if S._allowed("STK-COUNT", user) else "NOT_ALLOWED"


def _with_nav(html):
    """MENU (24 Dec): the fixed bar and «رجوع» (public/js/paris_nav.js, inlined with this page's nonce; paris_erp.menu.with_nav)."""
    from paris_erp import menu

    return menu.with_nav(html)


class StocktakePage:
    """hooks.page_renderer: /stocktake and /stocktake/decoder.js."""

    def __init__(self, path=None, http_status_code=None):
        self.path = (path or "").strip("/ ")

    def can_render(self):
        return self.path in (PATH, DECODER)

    @staticmethod
    def _headers(r, nonce=None):
        r.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "same-origin"
        r.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
        if nonce:
            r.headers["Content-Security-Policy"] = (f"default-src 'self'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src 'self' data:; "
                                                    "media-src 'self' blob:; connect-src 'self'; base-uri 'none'; form-action 'none'; "
                                                    "frame-ancestors 'none'")
        return r

    def render(self):
        user = frappe.session.user
        if not user or user == "Guest":
            r = Response("", status=302)
            r.headers["Location"] = "/login?redirect-to=/" + PATH
            return self._headers(r)
        if refusal(user):
            return self._headers(Response(REFUSED_PAGE, status=403, mimetype="text/html"))
        if self.path == DECODER:
            with open(frappe.get_app_path("paris_erp", "public", "vendor", "zxing", "index.min.js"), encoding="utf-8") as fh:
                return self._headers(Response(fh.read(), status=200, mimetype="application/javascript"))
        nonce = secrets.token_urlsafe(16)
        token = "".join(c for c in str(_csrf() or "") if c.isalnum() or c in "-_")
        with open(frappe.get_app_path("paris_erp", "public", "html", "stocktake.html"), encoding="utf-8") as fh:
            body = _with_nav(fh.read()).replace("{{NONCE}}", nonce).replace("{{CSRF}}", token)
        return self._headers(Response(body, status=200, mimetype="text/html"), nonce)
