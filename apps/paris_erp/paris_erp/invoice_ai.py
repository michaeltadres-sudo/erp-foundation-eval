"""AI-4 (D-126 / D-127 / D-136): a supplier invoice photo read by the Gemini API into a DRAFT Purchase Invoice (or Receipt) that the person reviews
and submits through the normal steps. The model only PROPOSES values; nothing here submits, approves or posts anything. See docs/features/AI4.md.

- Who (D-097 action INV-AI-READ, default roles Purchase Manager / Purchase User; the owner always): never Guest, a cashier, a branch manager,
  a stock keeper (STAFF_ROLES), Administrator or a non-owner System Manager once an owner is designated (D-036), nor anyone who may not see
  purchase prices (cost_guard.sees_cost, PUR-VIEW). The warehouse of the draft must be one of the person's branches for a branch-restricted
  person, and the owner's rule may block a branch. The draft is inserted AS the person (his own create permission and every PARIS hook).
- Off by default: PARIS Settings "invoice_ai_enabled" (permission level 1); only the owner switches it on (his own session, his step-up code when
  the access guard enforces); off is always allowed; both logged. The site config must also name the tier the owner approved
  (paris_invoice_ai_tier: "free_test" on a fake-data test site, "paid" after D-127's cost approval); unset -> no call. The key and the model are
  read by ask_ai._config (site config only) and the key travels in a header only (ask_ai._post); never stored, never logged.
- What is sent: the image alone and fixed rules. No name, user, company, supplier list or price list.
- The reply is checked by invoice_ai_logic (JSON object only, numbers > 0, totals, exact matching); every value from the model is marked and
  shown next to the image on /invoice-ai. Off, no tier, no key, an outage, a quota refusal, a bad reply: the reading is kept with its image and
  no value (the person types the invoice by hand), never an error.
- Every reading is logged (PARIS Audit Log ai_invoice_read: who, which file, the outcome; never the key). The image is a private File attached
  to the reading (PARIS Invoice Reading) and to the draft."""
import base64
import json
import secrets
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.utils import cint, cstr, getdate, nowdate
from werkzeug.wrappers import Response

from paris_erp import ask_ai as AI
from paris_erp import ask_ai_logic as X
from paris_erp import invoice_ai_logic as L
from paris_erp import permission_rules as PR

DT = "PARIS Invoice Reading"
SETTINGS = "PARIS Settings"
SWITCH = "invoice_ai_enabled"
ACTION = "INV-AI-READ"
DEFAULT_ROLES = ("Purchase Manager", "Purchase User")
TARGETS = ("Purchase Invoice", "Purchase Receipt")
TIERS = ("free_test", "paid")
PATH = "invoice-ai"
FILE_PREFIX = "paris-ai4-"
WHAT = "Invoice reading (AI)"
TIMEOUT = 40
EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


# ---------------------------------------------------------------- the switch (owner only to switch on)
def enabled():
    return bool(cint(frappe.db.get_single_value(SETTINGS, SWITCH)))


def validate_settings(doc, method=None):
    """PARIS Settings validate: switching the invoice reading on is the owner's alone (his own session; his step-up code when enforcing)."""
    from paris_erp import limits
    from paris_erp.owner import is_owner

    if limits._skip() or not doc.meta.get_field(SWITCH):
        return
    before = doc.get_doc_before_save()
    old = cint(before.get(SWITCH)) if before is not None else cint(frappe.db.get_single_value(SETTINGS, SWITCH))
    new = cint(doc.get(SWITCH))
    if old == new:
        return
    if new:
        from paris_erp import access_control as AC

        if not is_owner(frappe.session.user):
            limits._refuse_owner(_("Switching on the supplier invoice reading (invoice photos go to Google's Gemini API)"))
        if AC.mode() == "enforce":
            if not AC._owner_himself():
                limits._refuse_owner(_("Switching on the supplier invoice reading with an API key or another kind of session"))
            if AC._stepup_needed():
                AC._refuse_direct("AC-STEPUP", f"change of PARIS Settings: {SWITCH}", why="step-up required")
    doc.flags.paris_ai4_switch = {"before": old, "after": new}


def on_update_settings(doc, method=None):
    info = doc.flags.get("paris_ai4_switch")
    doc.flags.paris_ai4_switch = None
    if not info:
        return
    from paris_erp import audit_log

    audit_log.log("ai_switch", SETTINGS, SETTINGS, reason=f"Invoice reading AI switched {'on' if info['after'] else 'off'}", branch="(invoice ai)",
                  details={"control": "invoice reading ai", "before": {SWITCH: info["before"]}, "after": {SWITCH: info["after"]}},
                  sensitivity="owner", outcome="allowed", rule=ACTION, route=audit_log.route())


# ---------------------------------------------------------------- who
def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(user and user != "Guest" and is_owner(user))


def _fixed_out(user):
    from paris_erp import blind
    from paris_erp.cost_guard import STAFF_ROLES, sees_cost

    if not user or user == "Guest":
        return "NOT_ALLOWED"
    if blind.owner_only_figures(user):
        return "COMPANY_FIGURES"
    if user == "Administrator":
        return "NOT_ALLOWED"
    if set(frappe.get_roles(user)) & set(STAFF_ROLES):
        return "NOT_ALLOWED"           # a cashier, a branch manager, a stock keeper: never, whatever the owner's rule
    if not sees_cost(user):
        return "NOT_ALLOWED"           # an invoice holds purchase prices (PUR-VIEW)
    return None


def refusal(user=None, warehouse=None):
    """None when the person may use the reading (for this warehouse when given), else the code. Writes nothing."""
    from paris_erp import branch as B

    user = user or frappe.session.user
    if _is_owner(user):
        return None
    fixed = _fixed_out(user)
    if fixed:
        return fixed
    if warehouse and B.is_restricted(user) and warehouse not in B.user_branches(user):
        return "NOT_YOUR_BRANCH"
    d = PR.decide(user, ACTION, DEFAULT_ROLES, branch=warehouse)
    return None if d == "Grant" else ("ASK_OWNER" if d == "Ask" else "NOT_ALLOWED")


def _refuse(code, what, branch=None):
    """Recorded (its own commit: the record of a refused attempt must survive) and refused with a 403."""
    from paris_erp import audit_log

    user = frappe.session.user
    try:
        audit_log.log("access_refused", DT, what[:140], reason=f"{ACTION}: {what} refused ({code})", branch=cstr(branch or "")[:140] or None,
                      details={"control": "invoice reading ai", "rule": ACTION, "code": code, "attempt": what, "user": user, "request": audit_log.route()},
                      sensitivity="sensitive", rule=ACTION, route=audit_log.route(), outcome="refused")
        frappe.db.commit()  # nosemgrep: the record of a refused attempt must survive
    except Exception:  # noqa: BLE001
        frappe.db.rollback()
    frappe.local.message_log = []
    frappe.throw(_("[{0}] {1}: not allowed.").format(code, WHAT), frappe.PermissionError, title=_("PARIS"))


def _warehouse(warehouse):
    if warehouse in (None, ""):
        return None
    if not isinstance(warehouse, str) or len(warehouse) > 140:
        _refuse("BAD_WAREHOUSE", f"{WHAT}: warehouse")
    row = frappe.db.get_value("Warehouse", warehouse, ["name", "is_group", "disabled", "company"], as_dict=True)
    if not row or row.is_group or row.disabled:
        _refuse("BAD_WAREHOUSE", f"{WHAT}: warehouse", warehouse)
    return row.name


def _need(what, warehouse=None, need_warehouse=False):
    """The gate of every method here: {"user", "owner", "warehouse"} or a refusal (logged, frappe.PermissionError)."""
    user = frappe.session.user
    fixed = None if _is_owner(user) else _fixed_out(user)
    if fixed:
        _refuse(fixed, what)
    wh = _warehouse(warehouse)
    if need_warehouse and not wh:
        _refuse("BAD_WAREHOUSE", f"{what}: choose the warehouse")
    code = refusal(user, wh)
    if code == "ASK_OWNER":
        PR.require(ACTION, DEFAULT_ROLES, what, branch=wh)          # [ASK_OWNER]: logged, the owner alerted
    if code:
        _refuse(code, what, wh)
    return {"user": user, "owner": _is_owner(user), "warehouse": wh}


# ---------------------------------------------------------------- the reading record (read by its maker and the owner; written by this module only)
def _may_read(doc, user):
    from paris_erp.owner import same_user

    if _is_owner(user):
        return True
    return bool(doc.get("made_by")) and same_user(doc.get("made_by"), user) and refusal(user) is None


def reading_permission(doc, ptype=None, user=None, **kwargs):
    """has_permission hook (can only deny): read by its maker and the owner; never written, deleted or shared through the desk or REST."""
    user = user or frappe.session.user
    if ptype not in (None, "read", "select", "print", "report", "export"):
        return False
    return _may_read(doc, user)


def q_reading(user=None, doctype=None):
    user = user or frappe.session.user
    if _is_owner(user):
        return ""
    if refusal(user) is not None:
        return "1=0"
    return f"`tab{DT}`.`made_by` = {frappe.db.escape(user)}"


def guard_share(doc, method=None):
    if doc.get("share_doctype") == DT:
        frappe.throw(_("[NOT_ALLOWED] {0}: a reading is not shared.").format(WHAT), frappe.PermissionError, title=_("PARIS"))


def _touches(path, fd):
    text = unquote(cstr(path)) + " " + json.dumps(fd or {}, default=str, ensure_ascii=False)
    return DT in text or "paris-invoice-reading" in text.lower() or FILE_PREFIX in text


def before_request():
    """D-036: Administrator / a non-owner System Manager skip has_permission hooks; the readings (purchase prices) and their image files are closed
    to them at every route. This module's own methods carry their own gate."""
    from paris_erp import blind

    request = getattr(frappe.local, "request", None)
    if request is None:
        return
    try:
        user = frappe.session.user
    except AttributeError:
        return
    if not blind.owner_only_figures(user):
        return
    path = getattr(request, "path", "") or ""
    if ".invoice_ai." in path:
        return
    if _touches(path, frappe.local.form_dict):
        frappe.local.message_log = []
        frappe.throw(_("[COMPANY_FIGURES] {0}: the supplier invoice readings are not open to you.").format(WHAT), frappe.PermissionError, title=_("PARIS"))


def after_auth():
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()


# ---------------------------------------------------------------- the model (replaced by a recorder in the tests: nothing leaves a test machine)
def _post(url, body, timeout_key, timeout):
    """One generateContent call through Ask PARIS's caller (the key in a header only)."""
    return AI._post(url, body, timeout_key, timeout)


def tier():
    t = frappe.conf.get("paris_invoice_ai_tier")
    return t if t in TIERS else None


def _ask_model(data, mime):
    """(mode, reason, validated reply or None)."""
    if not enabled():
        return "fallback", "off", None
    if not tier():
        return "fallback", "tier_not_set", None
    secret, model = AI._config()
    if not secret:
        return "fallback", "not_configured", None
    body = L.request_body(base64.b64encode(data).decode("ascii"), mime)
    try:
        code, resp = _post(X.endpoint(model), body, secret, TIMEOUT)
    except Exception:  # noqa: BLE001  (outage, timeout, DNS: the exception text could name the request, so it is not kept)
        return "fallback", "unavailable", None
    if code != 200:
        return "fallback", "unavailable", None
    val = L.validate(L.parse_reply(resp), today=getdate(nowdate()))
    if val is None:
        return "fallback", "bad_reply", None
    return "ai", "ok", val


# ---------------------------------------------------------------- matching against the site's own records
def _match_supplier(text):
    if not text:
        return None
    rows = frappe.get_all("Supplier", filters={"disabled": 0}, fields=["name", "supplier_name"], limit_page_length=0)
    return L.match_supplier(text, rows)


def _match_items(lines):
    """The candidates are read by the exact code / name and, for a name the database does not find as it is (Arabic letter forms, spaces), by the
    items whose name starts with the text's first word; invoice_ai_logic.match_item then compares them normalised and unique."""
    fields = ["name", "item_name", "has_variants", "variant_of"]
    base = {"disabled": 0, "is_purchase_item": 1}
    codes = sorted({ln["code"] for ln in lines if ln.get("code")})
    names = sorted({ln["name"] for ln in lines if ln.get("name")})
    cands = {}
    if codes:
        for i in frappe.get_all("Item", filters=dict(base, name=["in", codes]), fields=fields, limit_page_length=500):
            cands[i.name] = i
    if names:
        for i in frappe.get_all("Item", filters=dict(base, item_name=["in", names]), fields=fields, limit_page_length=500):
            cands[i.name] = i
    seen = {L.norm(i.item_name) for i in cands.values()}
    for t in names:
        if L.norm(t) in seen:
            continue
        w = t.split(" ")[0][:40]
        if len(w) >= 3:
            for i in frappe.get_all("Item", filters=dict(base, item_name=["like", f"{w}%"]), fields=fields, limit_page_length=50):
                cands[i.name] = i
    items = list(cands.values())
    return [L.match_item(ln.get("code"), ln.get("name"), items) for ln in lines]


# ---------------------------------------------------------------- the draft (inserted AS the person: his create permission, every PARIS hook)
def _make_draft(reading, supplier, rows):
    target = reading.target_doctype
    doc = frappe.new_doc(target)
    doc.company = reading.company
    doc.supplier = supplier
    doc.set_warehouse = reading.warehouse
    if target == "Purchase Invoice":
        doc.update_stock = 0
        doc.bill_no = reading.ai_invoice_no or None
        if reading.ai_invoice_date and getdate(reading.ai_invoice_date) <= getdate(nowdate()):
            doc.bill_date = reading.ai_invoice_date
    else:
        doc.supplier_delivery_note = reading.ai_invoice_no or None
    doc.remarks = (f"مسودة من قراءة فاتورة بالذكاء الاصطناعي ({reading.name}). كل القيم مقترحة من الصورة ولازم تتراجع قبل الاعتماد. "
                   f"AI-4 draft from reading {reading.name}: every value is the model's proposal; check it against the image.")
    for r in rows:
        doc.append("items", {"item_code": r["item_code"], "qty": r["qty"], "rate": r["rate"], "price_list_rate": r["rate"],
                             "warehouse": reading.warehouse})
    doc.insert()
    if reading.image:
        f = frappe.get_doc({"doctype": "File", "file_url": reading.image, "file_name": reading.image.rsplit("/", 1)[-1], "is_private": 1,
                            "attached_to_doctype": target, "attached_to_name": doc.name})
        f.flags.paris_ai4 = True
        f.insert(ignore_permissions=True)
    rows_by_reading = {r["reading_row"]: i for i, r in enumerate(rows, 1)}
    for ln in reading.lines:
        ln.draft_row = rows_by_reading.get(ln.idx) or 0
    reading.draft_doctype = target
    reading.draft_name = doc.name
    reading.supplier = supplier
    reading.state = "draft_made"
    return doc


def _rows_of(reading):
    return [{"item_code": ln.item, "qty": cint(ln.ai_qty), "rate": ln.ai_price, "reading_row": ln.idx}
            for ln in reading.lines if cint(ln.ok) and ln.item]


def _log(reading, outcome, reason, extra=None):
    from paris_erp import audit_log

    try:
        audit_log.log("ai_invoice_read", DT, reading.name, reason=f"{WHAT}: {outcome} ({reason})", branch=cstr(reading.warehouse or "")[:140] or None,
                      details=dict({"control": "invoice reading ai", "file": reading.image, "mode": reading.mode, "outcome": outcome, "reason": reason,
                                    "draft": [reading.draft_doctype, reading.draft_name] if reading.draft_name else None,
                                    "lines": len(reading.lines), "totals": reading.totals_state, "ignored_keys": json.loads(reading.ignored_keys or "[]")},
                                   **(extra or {})),
                      sensitivity="owner", outcome="allowed", rule=ACTION, route=audit_log.route())
    except Exception:  # noqa: BLE001
        frappe.log_error(title="paris_erp invoice_ai", message="the reading could not be logged")


def view(reading):
    lines = [{"row": ln.idx, "ai_code": ln.ai_code, "ai_name": ln.ai_name, "ai_qty": ln.ai_qty, "ai_price": ln.ai_price, "ai_amount": ln.ai_amount,
              "ok": bool(ln.ok), "item": ln.item, "matched_by": ln.matched_by, "draft_row": ln.draft_row or None} for ln in reading.lines]
    draft_url = None
    if reading.draft_name:
        draft_url = f"/app/{frappe.scrub(reading.draft_doctype).replace('_', '-')}/{reading.draft_name}"
    return {"reading": reading.name, "state": reading.state, "mode": reading.mode, "reason": reading.reason, "image_url": reading.image,
            "warehouse": reading.warehouse, "target": reading.target_doctype, "draft": reading.draft_name, "draft_doctype": reading.draft_doctype,
            "draft_url": draft_url, "ai_supplier": reading.ai_supplier, "supplier": reading.supplier, "ai_invoice_no": reading.ai_invoice_no,
            "ai_invoice_date": reading.ai_invoice_date, "ai_total": reading.ai_total, "totals_state": reading.totals_state,
            "lines_total": reading.lines_total, "line_amounts_differ": json.loads(reading.line_amounts_differ or "[]"),
            "ignored_keys": json.loads(reading.ignored_keys or "[]"), "marks": json.loads(reading.ai_marks or "[]"), "lines": lines}


def _warehouse_of(reading):
    """The warehouse of an existing reading (its branch is checked by the gate), else None."""
    if not isinstance(reading, str) or len(reading) > 140:
        return None
    return frappe.db.get_value(DT, reading, "warehouse")


# ---------------------------------------------------------------- the methods
@frappe.whitelist(methods=["GET"])
def status():
    """{"enabled", "tier"}: whether the reading calls the model (the page says so)."""
    _need(f"{WHAT}: status")
    return {"enabled": enabled(), "tier": tier()}


@frappe.whitelist(methods=["GET"])
def warehouses():
    """The warehouses the person may draft into: his branches (branch-restricted), else every enabled stock warehouse; the owner's rule decides."""
    v = _need(f"{WHAT}: warehouses")
    from paris_erp import branch as B

    if not v["owner"] and B.is_restricted(v["user"]):
        names = B.user_branches(v["user"])
    else:
        names = frappe.get_all("Warehouse", filters={"is_group": 0, "disabled": 0}, pluck="name", order_by="name asc", limit_page_length=300)
    return [w for w in names if refusal(v["user"], w) is None]


@frappe.whitelist(methods=["POST"])
def read(image=None, warehouse=None, target=None):
    """Reads one invoice photo (base64, PNG / JPEG / WebP) into a reading and, when the supplier and at least one line match, a DRAFT."""
    v = _need(f"{WHAT}: read", warehouse, need_warehouse=True)
    target = target or "Purchase Invoice"
    if target not in TARGETS:
        frappe.throw(_("[BAD_TARGET] {0}: a Purchase Invoice or a Purchase Receipt.").format(WHAT), frappe.ValidationError, title=_("PARIS"))
    if not frappe.has_permission(target, "create", user=v["user"]):
        _refuse("NOT_ALLOWED", f"{WHAT}: create a {target}", v["warehouse"])
    try:
        data, mime = L.decode_image(image)
    except ValueError as e:
        frappe.throw(_("[BAD_IMAGE] {0}: {1}").format(WHAT, cstr(e)), frappe.ValidationError, title=_("PARIS"))
    reading = frappe.get_doc({"doctype": DT, "made_by": v["user"], "warehouse": v["warehouse"], "target_doctype": target,
                              "company": frappe.db.get_value("Warehouse", v["warehouse"], "company"), "state": "needs_you", "mode": "fallback",
                              "reason": "reading"})
    reading.flags.ignore_permissions = True
    reading.insert()
    f = frappe.get_doc({"doctype": "File", "file_name": f"{FILE_PREFIX}{reading.name}.{EXT[mime]}", "is_private": 1, "content": data,
                        "attached_to_doctype": DT, "attached_to_name": reading.name, "attached_to_field": "image"})
    f.flags.paris_ai4 = True
    f.insert(ignore_permissions=True)
    reading.image = f.file_url
    reading.mode, reading.reason, val = _ask_model(data, mime)
    error = None
    if val is not None:
        check = L.cross_check(val)
        matched = _match_items(val["lines"])
        reading.ai_supplier = val["supplier"] or None
        reading.ai_invoice_no = val["invoice_no"] or None
        reading.ai_invoice_date = val["invoice_date"]
        reading.ai_total = val["total"]
        reading.totals_state = check["state"]
        reading.lines_total = check["lines_total"]
        reading.line_amounts_differ = json.dumps(check["line_amounts_differ"])
        reading.ignored_keys = json.dumps(val["ignored_keys"][:100], ensure_ascii=False)
        reading.ai_marks = json.dumps(L.marks(val))
        for ln, (item, how) in zip(val["lines"], matched):
            reading.append("lines", {"ai_code": ln["code"] or None, "ai_name": ln["name"] or None, "ai_qty": ln["qty"], "ai_price": ln["price"],
                                     "ai_amount": ln["amount"], "ok": 1 if ln["ok"] else 0, "item": item, "matched_by": how})
        reading.supplier = _match_supplier(val["supplier"])
        rows = L.draft_plan(val, matched)["rows"]
        if reading.supplier and rows:
            frappe.db.savepoint("paris_ai4_draft")
            try:
                _make_draft(reading, reading.supplier, rows)
            except Exception as e:  # noqa: BLE001  (an ERPNext / PARIS rule refused the draft: the reading stays, the person types it)
                frappe.db.rollback(save_point="paris_ai4_draft")
                frappe.local.message_log = []
                error = f"{type(e).__name__}: {cstr(e)[:300]}"
                reading.draft_name = reading.draft_doctype = None
                reading.supplier = reading.supplier or None
                for ln in reading.lines:
                    ln.draft_row = 0
    reading.state = "draft_made" if reading.draft_name else "needs_you"
    reading.save(ignore_permissions=True)
    _log(reading, reading.state, reading.reason, {"draft_error": error} if error else None)
    out = view(reading)
    out["draft_error"] = error
    return out


@frappe.whitelist(methods=["POST"])
def make_draft(reading=None, supplier=None):
    """The draft of a reading whose supplier was not matched: the person names the supplier; the lines are the checked lines of the reading."""
    v = _need(f"{WHAT}: make the draft", _warehouse_of(reading))
    name, wh = reading, v["warehouse"]
    if not wh:
        _refuse("NOT_FOUND", f"{WHAT}: make the draft")
    doc = frappe.get_doc(DT, name)
    if not _may_read(doc, v["user"]):
        _refuse("NOT_YOURS", f"{WHAT}: make the draft", wh)
    if doc.draft_name:
        frappe.throw(_("[ALREADY_DRAFTED] {0}: this reading already has its draft {1}.").format(WHAT, doc.draft_name), frappe.ValidationError, title=_("PARIS"))
    if not frappe.has_permission(doc.target_doctype, "create", user=v["user"]):
        _refuse("NOT_ALLOWED", f"{WHAT}: create a {doc.target_doctype}", wh)
    if not isinstance(supplier, str) or not frappe.db.get_value("Supplier", {"name": supplier, "disabled": 0}) \
            or not frappe.has_permission("Supplier", "read", doc=supplier, user=v["user"]):
        frappe.throw(_("[BAD_SUPPLIER] {0}: choose an existing supplier.").format(WHAT), frappe.ValidationError, title=_("PARIS"))
    rows = _rows_of(doc)
    if not rows:
        frappe.throw(_("[NO_LINES] {0}: no checked line to put in a draft; type the invoice by hand.").format(WHAT), frappe.ValidationError, title=_("PARIS"))
    _make_draft(doc, supplier, rows)
    doc.save(ignore_permissions=True)
    _log(doc, "draft_made", "supplier chosen by the person", {"supplier_chosen": supplier})
    return view(doc)


@frappe.whitelist(methods=["GET"])
def get(reading=None):
    v = _need(f"{WHAT}: open a reading")
    name = reading if isinstance(reading, str) and len(reading) <= 140 else None
    wh = frappe.db.get_value(DT, name, "warehouse") if name else None
    if not wh:
        _refuse("NOT_FOUND", f"{WHAT}: open a reading")
    doc = frappe.get_doc(DT, name)
    if not _may_read(doc, v["user"]):
        _refuse("NOT_YOURS", f"{WHAT}: open a reading", wh)
    return view(doc)


# ---------------------------------------------------------------- the page
class InvoiceAiPage:
    """hooks.page_renderer: /invoice-ai. The page holds no figure; it calls the methods above."""

    def __init__(self, path=None, http_status_code=None):
        self.path = (path or "").strip("/ ")

    def can_render(self):
        return self.path == PATH

    def render(self):
        from paris_erp import ask as A

        user = frappe.session.user
        if not user or user == "Guest":
            r = Response("", status=302)
            r.headers["Location"] = "/login?redirect-to=/" + PATH
            return A.AskPage._headers(r)
        if refusal(user):
            return A.AskPage._headers(Response(A.REFUSED_PAGE, status=403, mimetype="text/html"))
        nonce = secrets.token_urlsafe(16)
        token = "".join(c for c in cstr(AI._csrf()) if c.isalnum() or c in "-_")
        with open(frappe.get_app_path("paris_erp", "public", "html", "invoice_ai.html"), encoding="utf-8") as fh:
            body = fh.read().replace("{{NONCE}}", nonce).replace("{{CSRF}}", token)
        r = A.AskPage._headers(Response(body, status=200, mimetype="text/html"), nonce)
        r.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"       # the phone camera of this page only
        return r
