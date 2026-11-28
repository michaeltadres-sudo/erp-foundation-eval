"""Serve the cashier screen's service worker at /paris-pos-sw.js (docs/PARIS_POS_UI.md, "Offline").

A service worker controls only pages inside its scope, and its scope can be no wider than the folder of its own URL.
/assets/paris_erp/... would limit it to /assets/paris_erp/, so it is served from the site root by this page renderer
(hooks.page_renderer) and registered by the page with scope /desk/paris-pos only: the rest of the desk is untouched.
The file is read from the app (public/js/paris_pos_sw.js), so no `bench build` and no asset copy is needed."""
import os

from werkzeug.wrappers import Response

PATH = "paris-pos-sw.js"
FILE = os.path.join(os.path.dirname(__file__), "public", "js", "paris_pos_sw.js")


class ServiceWorkerPage:
    def __init__(self, path=None, http_status_code=None):
        self.path = (path or "").strip("/ ")

    def can_render(self):
        return self.path == PATH

    def render(self):
        with open(FILE, encoding="utf-8") as f:
            body = f.read()
        r = Response(body, status=200, mimetype="application/javascript")
        # Always revalidate: a new app version must replace the worker (and its caches) on the next online visit.
        r.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        r.headers["Service-Worker-Allowed"] = "/desk/paris-pos"
        return r
