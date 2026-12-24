"""PAI-2 (D-126) "اسأل باريس" STAGE 2: the person's own question answered by the free Gemini API, from the program's own figures only.

- Who: exactly the people of "اسأل باريس" stage 1 (ask._require_reader: the owner, or a person he granted ASK-VIEW, per branch for a
  branch-restricted person; Guest, Administrator / a non-owner System Manager once an owner is designated, blind users and cashiers never).
- Off by default: PARIS Settings "ask_ai_enabled" (permission level 1). Only the owner switches it on, signed in as himself (and with his step-up
  code when the access guard enforces); switching it off is always allowed (the safe direction); both are logged. The Gemini key and model id are
  in the site config only (paris_gemini_api_key, paris_gemini_model): never a stored field, never logged, sent in a header, never in the URL.
- Facts: the PAI-1 answers this person may read (each built by the feature's own read function as him, ask.BUILDERS), narrowed to his branches,
  then filtered by ask_ai_logic.safe_facts: labelled figures only, never a sentence, a name, a phone, a cost or a margin.
- The model has no tool: it can only write text. Every number in its answer must be a number of the facts (ask_ai_logic.check_answer); otherwise
  the ready PAI-1 answers are shown. Off, not configured, an outage, a quota refusal, a blocked or cut answer: the ready answers, no error.
- Every question is logged (PARIS Audit Log, event ai_question, owner sensitivity): the question as sent, what was shown and why.
- Writes nothing else. Page: /ask-ai (public/html/ask_ai.html), the same refusal as /ask. See docs/features/PAI2.md."""
import secrets

import frappe
from frappe import _
from frappe.utils import cint, cstr, now_datetime
from werkzeug.wrappers import Response

from paris_erp import ask as A
from paris_erp import ask_ai_logic as X
from paris_erp.ask import _require_reader

SETTINGS = "PARIS Settings"
SWITCH = "ask_ai_enabled"
PATH = "ask-ai"
WHAT = "Ask PARIS AI"
TIMEOUT = 25


# ---------------------------------------------------------------- the switch (owner only to switch on)
def enabled():
    return bool(cint(frappe.db.get_single_value(SETTINGS, SWITCH)))


def validate_settings(doc, method=None):
    """PARIS Settings validate: switching the AI on is the owner's alone (his own session; his step-up code when enforcing). Off is always allowed."""
    from paris_erp import limits
    from paris_erp.owner import is_owner

    if limits._skip():
        return
    before = doc.get_doc_before_save()
    old = cint(before.get(SWITCH)) if before is not None else cint(frappe.db.get_single_value(SETTINGS, SWITCH))
    new = cint(doc.get(SWITCH))
    if old == new:
        return
    if new:
        from paris_erp import access_control as AC

        if not is_owner(frappe.session.user):
            limits._refuse_owner(_("Switching on the AI answers of Ask PARIS (questions go to Google's free Gemini API)"))
        if AC.mode() == "enforce":
            if not AC._owner_himself():
                limits._refuse_owner(_("Switching on the AI answers of Ask PARIS with an API key or another kind of session"))
            if AC._stepup_needed():
                AC._refuse_direct("AC-STEPUP", f"change of PARIS Settings: {SWITCH}", why="step-up required")
    doc.flags.paris_ai_switch = {"before": old, "after": new}


def on_update_settings(doc, method=None):
    info = doc.flags.get("paris_ai_switch")
    doc.flags.paris_ai_switch = None
    if not info:
        return
    from paris_erp import audit_log

    audit_log.log("ai_switch", SETTINGS, SETTINGS, reason=f"Ask PARIS AI switched {'on' if info['after'] else 'off'}", branch="(ask paris)",
                  details={"control": "ask paris ai", "before": {SWITCH: info["before"]}, "after": {SWITCH: info["after"]}},
                  sensitivity="owner", outcome="allowed", rule="ASK-AI", route=audit_log.route())


# ---------------------------------------------------------------- the model (replaced by a recorder in the tests: nothing leaves a test machine)
def _post(url, body, key, timeout):
    """One generateContent call. Returns (status code, json or None). The key travels in a header only."""
    import requests

    r = requests.post(url, json=body, headers={"x-goog-api-key": key, "Content-Type": "application/json"}, timeout=timeout)
    try:
        data = r.json()
    except ValueError:
        data = None
    return r.status_code, data


def _config():
    key, model = frappe.conf.get("paris_gemini_api_key"), frappe.conf.get("paris_gemini_model") or "gemini-2.5-flash"
    if not key or not isinstance(key, str) or not X.valid_model(model):
        return None, None
    return key, model


# ---------------------------------------------------------------- facts and ready answers
def _ready(v, scope):
    """[(qid, PAI-1 answer)] this person may read within the scope; a question a feature refuses him (or that fails) is left out."""
    out = []
    as_of = now_datetime().strftime("%Y-%m-%d %H:%M")
    for qid in X.AI_QUESTIONS:
        if not A._installed(qid):
            continue
        q = A.L.question(qid)
        try:
            ans = A.BUILDERS[qid](scope, v)
        except frappe.PermissionError:
            frappe.local.message_log = []
            continue
        except Exception as exc:  # noqa: BLE001
            frappe.local.message_log = []
            frappe.log_error(title="paris_erp ask_ai", message=f"{qid}: {cstr(exc)[:300]}")
            continue
        out.append((qid, {"title": q["title"], "as_of": as_of, "text": ans["text"], "figures": ans["figures"], "link": q["link"]}))
    return out


def _labels(v, scope):
    names = scope if scope is not None else A.all_branches()
    return set(A._labels(list(names)).values())


def _log(question, mode, reason, text=None, invented=None, facts=None, branch=None):
    from paris_erp import audit_log

    try:
        audit_log.log("ai_question", "(ask paris)", WHAT, reason=f"{WHAT}: {mode} ({reason})", branch=cstr(branch or "")[:140] or None,
                      details={"control": "ask paris ai", "question": question, "mode": mode, "reason": reason, "answer": (text or "")[:X.MAX_ANSWER],
                               "invented_numbers": invented or [], "facts_of": facts or []},
                      sensitivity="owner", outcome="allowed", rule="ASK-AI", route=audit_log.route())
    except Exception:  # noqa: BLE001
        frappe.log_error(title="paris_erp ask_ai", message="the question could not be logged")


NAME_FIELDS = (("Customer", "customer_name"), ("Supplier", "supplier_name"), ("Employee", "employee_name"), ("Sales Person", "sales_person_name"),
               ("Contact", "full_name"))


def _known_names(q):
    """The names of customers, suppliers, employees, sales people and contacts that the question contains (looked up by its word runs only:
    nothing is returned or shown; used to remove them before the question leaves the server)."""
    windows = list(X.name_windows(q))
    if not windows:
        return set()
    found = set()
    for dt, field in NAME_FIELDS:
        try:
            found.update(n for n in frappe.get_all(dt, filters={field: ["in", windows]}, pluck=field, limit=50) if n)
        except Exception:  # noqa: BLE001  (a doctype or field missing on this site: that list is skipped)
            frappe.local.message_log = []
    return found

# ---------------------------------------------------------------- the methods
@frappe.whitelist(methods=["GET"])
def status():
    """{"enabled"}: whether the AI answers are switched on (the page shows its question box then)."""
    _require_reader(f"{WHAT}: status")
    return {"enabled": enabled()}


@frappe.whitelist(methods=["POST"])
def ask(question=None, branch=None):
    """{"mode": "ai"|"ready", "reason", "text" (ai), "answers" (ready: the PAI-1 answers), "as_of"}. 403 refused, 417 no question."""
    v = _require_reader(f"{WHAT}: ask")
    q = X.scrub_question(question)
    q = X.scrub_names(q, _known_names(q))        # review note 1 (19 Dec): no customer / supplier / staff name typed into the question reaches Google
    if not q:
        frappe.throw(_("[BAD_QUESTION] {0}: write a question.").format(WHAT), frappe.ValidationError, title=_("PARIS"))
    b = A._branch(v, branch)
    scope = [b] if b else (None if v["chain"] else sorted(v["branches"]))
    ready = _ready(v, scope)
    as_of = now_datetime().strftime("%Y-%m-%d %H:%M")

    def fallback(reason, text=None, invented=None, facts_of=None):
        _log(q, "ready", reason, text, invented, facts_of, b)
        return {"mode": "ready", "reason": reason, "answers": [a for _qid, a in ready], "as_of": as_of}

    if not enabled():
        return fallback("off")
    key, model = _config()
    if not key:
        return fallback("not_configured")
    labels = _labels(v, scope)
    facts = [f for f in (X.safe_facts(qid, a, labels) for qid, a in ready) if f and f["figures"]]
    if not facts:
        return fallback("no_facts")
    facts_of = [qid for qid, _a in ready]
    try:
        code, data = _post(X.endpoint(model), X.request_body(q, {"as_of": as_of, "facts": facts}), key, TIMEOUT)
    except Exception:  # noqa: BLE001  (outage, timeout, DNS: the ready answers; the exception text could name the request, so it is not kept)
        return fallback("unavailable", facts_of=facts_of)
    if code != 200:
        return fallback("unavailable", facts_of=facts_of)
    text = X.answer_text(data)
    if not text:
        return fallback("blocked", facts_of=facts_of)
    text = X.clean_answer(text)
    ok, invented = X.check_answer(text, {"as_of": as_of, "facts": facts})
    if not ok:
        return fallback("number", text, invented, facts_of)
    _log(q, "ai", "ok", text, None, facts_of, b)
    return {"mode": "ai", "reason": "ok", "text": text, "as_of": as_of}


# ---------------------------------------------------------------- the page
def _csrf():
    try:
        return frappe.sessions.get_csrf_token()
    except Exception:  # noqa: BLE001
        return ""


def _with_nav(html):
    """MENU (24 Dec): the fixed bar and «رجوع» (public/js/paris_nav.js, inlined with this page's nonce; paris_erp.menu.with_nav)."""
    from paris_erp import menu

    return menu.with_nav(html)


class AskAiPage:
    """hooks.page_renderer: /ask-ai (the people of /ask). The page holds no figure."""

    def __init__(self, path=None, http_status_code=None):
        self.path = (path or "").strip("/ ")

    def can_render(self):
        return self.path == PATH

    def render(self):
        user = frappe.session.user
        if not user or user == "Guest":
            r = Response("", status=302)
            r.headers["Location"] = "/login?redirect-to=/" + PATH
            return A.AskPage._headers(r)
        if A.refusal(user):
            return A.AskPage._headers(Response(A.REFUSED_PAGE, status=403, mimetype="text/html"))
        nonce = secrets.token_urlsafe(16)
        token = "".join(c for c in cstr(_csrf()) if c.isalnum() or c in "-_")
        with open(frappe.get_app_path("paris_erp", "public", "html", "ask_ai.html"), encoding="utf-8") as fh:
            body = _with_nav(fh.read()).replace("{{NONCE}}", nonce).replace("{{CSRF}}", token)
        r = A.AskPage._headers(Response(body, status=200, mimetype="text/html"), nonce)
        r.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"    # the voice button: this page's own microphone only
        return r
