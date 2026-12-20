"""D-072: D-132 (Michael 20 Dec 2026, SHIFT-1): since D-132 a cashier (PARIS Cashier, or a branch manager selling) no longer makes a POS
Opening Entry himself: the role has no create right, and paris_erp.shift_open.guard_opening refuses an opening made outside
paris_erp.api.pos.open_shift. The older HTTP suites opened their cashiers' shifts with a REST insert as the cashier; their setup now goes
through open_shift with the same amounts. The checks of those suites are unchanged.

post_opening(sess, url, json=<the old POS Opening Entry body>, timeout=...) answers like the old REST insert: status_code, text and
json()["data"] (name, period_start_date, user, pos_profile, status, docstatus, balance_details). On app code that has no open_shift yet
(an answer without a PARIS [CODE], e.g. 404 / 500), it falls back to the old REST insert, so a red run on older code still sets up."""
import json as _json
import re

PATH = "/api/method/paris_erp.api.pos.open_shift"


class _Answer:
    def __init__(self, data, raw):
        self.status_code = 200
        self.ok = True
        self._data = data
        self.text = _json.dumps({"data": data}, default=str)
        self.raw = raw

    def json(self):
        return {"data": self._data}

    def raise_for_status(self):
        return None


def post_opening(sess, url, json=None, timeout=120):
    doc = json or {}
    opening = {r["mode_of_payment"]: r.get("opening_amount") or 0 for r in doc.get("balance_details") or [] if float(r.get("opening_amount") or 0)}
    r = sess.post(url + PATH, data={"pos_profile": doc.get("pos_profile"), "opening_cash": _json.dumps(opening)}, timeout=timeout)
    if r.status_code >= 400:
        if not re.search(r"\[[A-Z_]{3,}\]", r.text or ""):
            return sess.post(f"{url}/api/resource/POS Opening Entry", json=doc, timeout=timeout)     # older app code: no open_shift yet
        return r
    msg = r.json().get("message") or {}
    data = dict(msg, doctype="POS Opening Entry", docstatus=1, company=doc.get("company"))
    return _Answer(data, r)
