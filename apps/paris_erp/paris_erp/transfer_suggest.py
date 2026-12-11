"""F18 SMART BRANCH TRANSFER SUGGESTIONS (owner decision D-084). The rules are in transfer_suggest_logic.py; this is the Frappe side.

- Weekly (PARIS Settings: the owner's weekday, on / off) and on demand (run_now), the analysis reads per item and branch the stock (Bin), what is
  reserved, the DRAFT D-075 transfers leaving / coming (in transit), the open D-075 transfers per pair of branches, and the sales of the last N
  weeks (Stock Ledger of sales invoices, POS invoices and delivery notes, returns included). It writes one PARIS Transfer Suggestion per line;
  the Open lines of the previous run become Superseded. Nothing moves: a suggestion is a proposal.
- The owner, or a holder of the chain-wide stock grant (STK-CHAIN, D-075 part 2), approves the lines he selects: they become ordinary D-075
  DRAFT transfers (stock_transfer.make_draft_transfer), one per pair of branches. The sending branch's stock keeper still checks and submits it,
  and the receiving branch still confirms receipt: the D-075 approval and confirmation rules are not changed here.
- Who may do what is the owner's per-person choice (D-097, permission_rules): ACTIONS below. Defaults: the owner always; a holder of the
  chain-wide stock grant Grant (TRS-VIEW, TRS-APPROVE, TRS-RUN); everybody else Block. Fixed (not configurable): a cashier, Administrator and a
  non-owner System Manager once an owner is designated (D-036) see nothing; a person the owner allows who is branch-restricted sees only the lines
  touching his branches, without the other branch's figures, through list_suggestions (never the doctype itself), and approves only a line whose
  two branches are both his. The settings are the owner's alone (TRS-SETTINGS is not delegable): validate_settings.
- A suggestion is written by the server only and never edited, deleted, renamed, shared or given a file, by anybody (Administrator included);
  approving it twice, or approving one whose values were changed in the database (sealed), is refused. Expected benefit is in UNITS (no price,
  cost or margin: D-095 (2))."""
import secrets

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, now_datetime

from paris_erp import branch as B
from paris_erp import clock
from paris_erp import permission_rules as PR
from paris_erp import settings_read
from paris_erp import transfer_suggest_logic as L

DT = "PARIS Transfer Suggestion"
CASHIER_ROLE = "PARIS Cashier"
KEEPER_ROLE = "PARIS Stock Keeper"
# D-097: the actions of this feature and their DEFAULT roles (none: the owner is always Grant; a holder of the chain-wide stock grant is Grant by
# default, see _defaults); the owner changes them per person (PARIS Permission Rule). TRS-SETTINGS is the owner's alone and is not listed here.
ACTIONS = {"TRS-VIEW": (), "TRS-APPROVE": (), "TRS-RUN": ()}
READ_PTYPES = ("read", "select", "report", "print", "export")
# The API's role gate (audit_static: every whitelisted method has a gate). Fable review (D-097): the doctype's roles PLUS the accountants, so a
# person the owner grants by a PARIS Permission Rule is not refused by the doctype's role list; the fixed guards (_fixed_out: cashier, Guest,
# Administrator, D-036) and the owner's rule (viewer / _require) decide inside. Accountants are chain-wide people (branch.CHAIN_WIDE_ROLES).
GATE_ROLES = ("System Manager", "PARIS Owner", KEEPER_ROLE, B.MANAGER_ROLE, "Accounts Manager", "Accounts User")
FIELDS = ["name", "run_id", "status", "item_code", "item_name", "from_branch", "to_branch", "qty", "expected_extra_units", "reason_code", "reason",
          "src_free", "src_velocity", "src_cover_before", "src_cover_after", "tgt_free", "tgt_velocity", "tgt_cover_before", "tgt_cover_after",
          "stock_entry", "decided_by", "decided_on", "decision_note", "run_on", "run_by", "seal"]
SALES_VOUCHERS = ("Sales Invoice", "POS Invoice", "Delivery Note")


def _skip():
    return bool(frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_uninstall)


def _is_owner(user):
    from paris_erp.owner import is_owner

    return bool(is_owner(user))


def seal_key():
    """The HMAC key of a line's seal: derived from the site's encryption key (never printed, never stored in a row)."""
    import hashlib

    from frappe.utils.password import get_encryption_key

    return hashlib.sha256(("paris-transfer-suggestion|" + str(get_encryption_key())).encode()).hexdigest()


# ---------------------------------------------------------------- who
def _holder(user):
    return bool(B.chain_stock_reader(user))


def _defaults(user, action):
    from paris_erp.stock_chain_logic import HOLDER_ROLES

    return HOLDER_ROLES if _holder(user) else ACTIONS[action]


def _fixed_out(user):
    from paris_erp import blind

    if not user or user in ("Guest", "Administrator"):
        return "NOT_ALLOWED"
    if blind.owner_only_figures(user):
        return "COMPANY_FIGURES"
    roles = set(frappe.get_roles(user))
    if CASHIER_ROLE in roles and not roles & {B.MANAGER_ROLE, KEEPER_ROLE}:
        return "NOT_ALLOWED"
    return None


def viewer(user=None, action="TRS-VIEW"):
    """{"user", "owner", "chain", "branches", "decision", "fixed"}: chain = every line; branches = the branches whose lines this person may see /
    act on (branch-restricted people only); decision = the D-097 decision (for a branch-restricted person: Grant when one of his branches is)."""
    user = user or frappe.session.user
    if _is_owner(user):
        return {"user": user, "owner": True, "chain": True, "branches": set(), "decision": "Grant", "fixed": None}
    fixed = _fixed_out(user)
    if fixed:
        return {"user": user, "owner": False, "chain": False, "branches": set(), "decision": "Block", "fixed": fixed}
    defaults = _defaults(user, action)
    if _holder(user) or not B.is_restricted(user):
        d = PR.decide(user, action, defaults)
        return {"user": user, "owner": False, "chain": d == "Grant", "branches": set(), "decision": d, "fixed": None}
    mine = set(B.user_branches(user))
    kb = B.keeper_branch(user)
    if kb:
        mine.add(kb)
    decisions = {b: PR.decide(user, action, defaults, branch=b) for b in sorted(mine)}
    allowed = {b for b, d in decisions.items() if d == "Grant"}
    asks = sorted(b for b, d in decisions.items() if d == "Ask")
    d = "Grant" if allowed else ("Ask" if asks else (PR.decide(user, action, defaults) if not mine else "Block"))
    return {"user": user, "owner": False, "chain": False, "branches": allowed, "decision": d, "fixed": None, "ask_branch": asks[0] if asks else None}


def _require(action, what, chain_only=False):
    v = viewer(frappe.session.user, action)
    if v["fixed"] == "COMPANY_FIGURES":
        frappe.throw(_("[COMPANY_FIGURES] {0}: the chain's stock and sales are the owner's (D-036).").format(what), frappe.PermissionError, title=_("PARIS"))
    if v["fixed"]:
        frappe.throw(_("[NOT_ALLOWED] {0}: you do not have this permission.").format(what), frappe.PermissionError, title=_("PARIS"))
    if v["chain"] or (v["branches"] and not chain_only):
        return v
    if v["decision"] != "Grant":
        # Ask: [ASK_OWNER], logged and the owner alerted; Block: [NOT_ALLOWED] (permission_rules)
        PR.require(action, _defaults(frappe.session.user, action), what, branch=v.get("ask_branch"))
    frappe.throw(_("[NOT_ALLOWED] {0}: this needs the whole chain (the owner or the chain-wide stock grant).").format(what) if chain_only else
                 _("[NOT_ALLOWED] {0}: you have no branch.").format(what), frappe.PermissionError, title=_("PARIS"))


def has_permission(doc, ptype=None, user=None, **kwargs):
    """The doctype itself is read by chain-wide viewers only (the owner, a chain-wide stock grant holder the owner did not block); nobody writes
    it through a form or REST. Frappe 16: False refuses, True is no objection."""
    user = user or frappe.session.user
    if (ptype or "read") not in READ_PTYPES:
        return False
    return bool(viewer(user)["chain"])


def query_conditions(user=None, doctype=None):
    user = user or frappe.session.user
    return "" if viewer(user)["chain"] else "1=0"


# ---------------------------------------------------------------- the document: server-written only
def guard_doc(doc, method=None, *args, **kwargs):
    """before_insert / validate / on_trash / before_update_after_submit / before_rename: refused unless the server itself writes the line."""
    if _skip() or (doc.flags.get("paris_trs") and method in ("before_insert", "validate")):
        return
    from paris_erp import audit_log

    audit_log.defer("control_change_refused", DT, doc.get("name"), reason=f"{method} of a transfer suggestion",
                    details={"control": DT, "attempt": method, "user": frappe.session.user})
    frappe.throw(_("[TRS_LOCKED] A transfer suggestion is written by the weekly analysis only; it is approved or dismissed, never edited, renamed or deleted."),
                 frappe.PermissionError, title=_("PARIS"))


def guard_share(doc, method=None):
    """DocShare: a share would open a suggestion whatever the hooks say (F9 / F11 lesson): refused for everybody."""
    if not _skip() and doc.get("share_doctype") == DT:
        frappe.throw(_("[TRS_NO_SHARE] Transfer suggestions are not shared."), frappe.PermissionError, title=_("PARIS"))


def guard_file(doc, method=None):
    """File: nothing is attached to a suggestion (and so no file of one is ever deleted or read)."""
    if not _skip() and doc.get("attached_to_doctype") == DT:
        frappe.throw(_("[TRS_NO_FILE] Nothing is attached to a transfer suggestion."), frappe.PermissionError, title=_("PARIS"))


def refuse_request(user, path, fd):
    """D-036 on every route: Frappe skips has_permission hooks for Administrator, so once an owner is designated a request that names this
    doctype is refused to Administrator and to a non-owner System Manager who is no accountant (form, REST, print, export, frappe.client)."""
    from paris_erp import blind

    if not user or user == "Guest" or _is_owner(user):
        return
    named = blind._doctypes_named(fd) | {blind._doctype_of(path, fd)}
    if (fd or {}).get("parent") == DT:
        named.add(DT)
    if DT not in named:
        return
    if user == "Administrator" or blind.owner_only_figures(user):
        frappe.throw(_("[COMPANY_FIGURES] The transfer suggestions are the owner's (D-036)."), frappe.PermissionError, title=_("PARIS"))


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
    if path.startswith(("/api/", "/printview", "/app/")) or fd.get("cmd"):
        refuse_request(user, path, fd)


def after_auth():
    """Token / API key requests are authenticated after before_request: the same check again (like blind.after_auth)."""
    if not getattr(frappe.local, "request", None) or not frappe.get_request_header("Authorization"):
        return
    if frappe.session.user in ("", "Guest"):
        return
    before_request()


# ---------------------------------------------------------------- the line: written and re-sealed by the server only
def _reseal(name, key=None):
    """The seal of the line as it is stored NOW (name, status and decision included): every server-side change of a line ends here."""
    row = frappe.db.sql("select * from `tabPARIS Transfer Suggestion` where name = %s", (name,), as_dict=True)
    if row:
        frappe.db.set_value(DT, name, "seal", L.compute_seal(key or seal_key(), row[0]), update_modified=False)


def _set_line(name, values, key=None):
    frappe.db.set_value(DT, name, values, update_modified=False)
    _reseal(name, key)


def _supersede_open(why):
    """Every Open line becomes Superseded (re-sealed: a SQL reset to Open breaks the seal). Returns how many."""
    key = seal_key()
    names = frappe.get_all(DT, filters={"status": "Open"}, pluck="name", limit_page_length=0)
    for n in names:
        _set_line(n, {"status": "Superseded"}, key)
    if names:
        from paris_erp import audit_log

        audit_log.log("transfer_suggestion_superseded", DT, None, reason=why, details={"lines": len(names), "why": why})
    return len(names)


def _lock_run():
    """Fable review: one analysis at a time. A row lock on the settings row (held to the end of the transaction): a second run, or a change of
    the settings, waits for this one to commit. The row is written first when a fresh site has none."""
    if not frappe.db.sql("select value from `tabSingles` where doctype = 'PARIS Settings' and field = 'trs_enabled' for update"):
        frappe.db.set_single_value("PARIS Settings", "trs_enabled", L.DEFAULTS["trs_enabled"])
        frappe.db.sql("select value from `tabSingles` where doctype = 'PARIS Settings' and field = 'trs_enabled' for update")


def on_stock_entry_trash(doc, method=None):
    """Fable review: an F18 draft deleted (by somebody with the delete right; never the keeper under D-075) marks its approved lines Draft Deleted,
    re-sealed and logged; the line is never Open again. hooks: ignore_links_on_delete lets the draft be deleted although a line links it."""
    if _skip() or doc.get("docstatus") != 0:
        return
    names = frappe.get_all(DT, filters={"stock_entry": doc.name, "status": "Approved"}, pluck="name", limit_page_length=0)
    if not names:
        return
    from paris_erp import audit_log

    key = seal_key()
    for n in names:
        _set_line(n, {"status": "Draft Deleted"}, key)
        audit_log.log("transfer_suggestion_draft_deleted", DT, n, reason=f"draft {doc.name} deleted", details={"stock_entry": doc.name,
                      "by": frappe.session.user})


# ---------------------------------------------------------------- the owner's settings
def _raw_settings():
    return {f: settings_read.raw(f) for f in L.NUMERIC_FIELDS + L.TEXT_FIELDS}


def _has_season_field():
    return bool(frappe.get_meta("Item").has_field("paris_season"))


def _season_setup(cfg):
    if L.season_problem(cfg, _has_season_field()):
        frappe.throw(_("[TRS_SETUP] \"This season only\" is on but the items carry no season on this site (Item.paris_season): switch it off, "
                       "or add the seasons first."), frappe.ValidationError, title=_("PARIS"))


def settings():
    """The settings in force (a missing row is the default). A damaged value raises [TRS_SETUP]: the analysis never runs on nonsense."""
    try:
        return L.norm_settings(_raw_settings())
    except ValueError as e:
        frappe.throw(_("[TRS_SETUP] The transfer suggestion settings are not valid ({0}); the owner corrects them in PARIS Settings.").format(cstr(e)),
                     frappe.ValidationError, title=_("PARIS"))


def validate_settings(doc, method=None):
    """PARIS Settings validate: the TRS fields are the owner's alone (a fresh reason, logged before and after through limits.py), with his own
    session and step-up once an owner is designated and the access guard enforces (like the other owner settings)."""
    from paris_erp import limits

    if limits._skip():
        return
    stored = _raw_settings()
    for f, d in L.DEFAULTS.items():
        if doc.get(f) in (None, ""):
            doc.set(f, d)          # a blank number is the default, never a stored 0 (frappe reads a missing numeric row as 0)
    changed = {}
    for f in L.NUMERIC_FIELDS:
        a = L.DEFAULTS[f] if stored.get(f) in (None, "") else stored.get(f)
        if abs(flt(a) - flt(doc.get(f))) > 1e-9:
            changed[f] = [flt(a), flt(doc.get(f))]
    text_changed = {}
    for f in L.TEXT_FIELDS:
        a, b = cstr(stored.get(f) or "").strip(), cstr(doc.get(f) or "").strip()
        if a != b:
            text_changed[f] = [a or None, b or None]
    if not changed and not text_changed:
        return
    what = ", ".join(sorted(set(changed) | set(text_changed)))
    if not _is_owner(frappe.session.user):
        from paris_erp import audit_log

        audit_log.defer("control_change_refused", "PARIS Settings", "PARIS Settings", reason="transfer suggestion settings",
                        details={"control": "transfer suggestion settings", "fields": what, "user": frappe.session.user})
        frappe.throw(_("[OWNER_ONLY] Only the owner changes the transfer suggestion settings ({0}).").format(what), frappe.PermissionError, title=_("PARIS"))
    from paris_erp import access_control as AC
    from paris_erp import audit_log, stepup
    from paris_erp.owner import owner_account

    if owner_account() and AC.mode() == "enforce":
        if not AC._owner_himself():
            AC._refuse_direct("AC-STEPUP", "change of the transfer suggestion settings", why="owner session required")
        if audit_log.auth_method() != "bench" and stepup.needed():
            AC._refuse_direct("AC-STEPUP", "change of the transfer suggestion settings", why="step-up required")
    try:
        cfg = L.norm_settings({f: doc.get(f) for f in L.NUMERIC_FIELDS + L.TEXT_FIELDS})
    except ValueError as e:
        frappe.throw(_("[BAD_PAYLOAD] {0}").format(cstr(e)), frappe.ValidationError, title=_("PARIS"))
    for wh in cfg["trs_excluded_branches"]:
        if not frappe.db.exists("Warehouse", wh):
            frappe.throw(_("[BAD_PAYLOAD] Excluded branch {0} is not a warehouse.").format(wh), frappe.ValidationError, title=_("PARIS"))
    _season_setup(cfg)
    if text_changed:
        # the numeric fields are in limits.SETTINGS_FIELDS (reason checked there); the text fields join the same logged change
        info = doc.flags.get("paris_limit_change")
        if info:
            info["changes"].update(text_changed)
        else:
            before = doc.get_doc_before_save() or frappe._dict({limits.SETTINGS_REASON: settings_read.raw(limits.SETTINGS_REASON)})
            limits._require(doc, limits.SETTINGS_REASON, text_changed, before, False, "PARIS Settings")
    # Fable review: lines made under other settings are no longer offered (an excluded branch, other thresholds): the next run makes new ones
    _lock_run()                       # the same lock as a run: a change of the settings and an analysis never interleave
    _supersede_open(f"settings changed: {what}")


# ---------------------------------------------------------------- the data
def branches():
    """The branches: the warehouses of the enabled POS Profiles (branch.py's definition), stock warehouses only."""
    whs = sorted({w for w in frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="warehouse") if w})
    if not whs:
        return []
    return sorted(frappe.get_all("Warehouse", filters={"name": ["in", whs], "is_group": 0, "disabled": 0}, pluck="name"))


def _transfers(whs):
    """Open D-075 transfers touching these branches: drafts (in transit: out of the source, into the target) and submitted ones still waiting
    for the receiving branch's confirmation (the stock already moved). Returns (draft_out, draft_in, open_pairs)."""
    rows = frappe.db.sql(
        """select d.item_code, d.s_warehouse, d.t_warehouse, se.docstatus, sum(coalesce(nullif(d.transfer_qty, 0), d.qty)) as q
           from `tabStock Entry Detail` d join `tabStock Entry` se on se.name = d.parent
           where se.purpose = 'Material Transfer' and (se.docstatus = 0 or (se.docstatus = 1 and se.paris_receipt_status = 'Pending'))
             and (d.s_warehouse in %(w)s or d.t_warehouse in %(w)s)
           group by d.item_code, d.s_warehouse, d.t_warehouse, se.docstatus""", {"w": tuple(whs)}, as_dict=True)
    out, inn, pairs = {}, {}, set()
    for r in rows:
        if r.s_warehouse and r.t_warehouse and r.s_warehouse != r.t_warehouse:
            pairs.add((r.item_code, r.s_warehouse, r.t_warehouse))
        if cint(r.docstatus) == 0:
            if r.s_warehouse:
                out[(r.item_code, r.s_warehouse)] = out.get((r.item_code, r.s_warehouse), 0) + flt(r.q)
            if r.t_warehouse:
                inn[(r.item_code, r.t_warehouse)] = inn.get((r.item_code, r.t_warehouse), 0) + flt(r.q)
    return out, inn, pairs


def _bins(whs, items=None):
    fields = ["item_code", "warehouse", "actual_qty", "reserved_qty"]
    if frappe.get_meta("Bin").has_field("reserved_stock"):
        fields.append("reserved_stock")
    filters = {"warehouse": ["in", whs]}
    if items:
        filters["item_code"] = ["in", list(items)]
    return frappe.get_all("Bin", filters=filters, fields=fields, limit_page_length=0)


def _sales(whs, weeks):
    since = add_days(clock.today(), -7 * int(weeks))
    rows = frappe.db.sql(
        """select item_code, warehouse, sum(actual_qty) as q from `tabStock Ledger Entry`
           where is_cancelled = 0 and voucher_type in %(v)s and posting_date > %(since)s and warehouse in %(w)s
           group by item_code, warehouse""", {"v": SALES_VOUCHERS, "since": since, "w": tuple(whs)}, as_dict=True)
    return {(r.item_code, r.warehouse): max(0.0, -flt(r.q)) for r in rows}


def gather(cfg):
    whs = branches()
    if len(whs) < 2:
        return [], set(), {}
    draft_out, draft_in, pairs = _transfers(whs)
    sold = _sales(whs, cfg["trs_weeks"])
    rows = {}
    for b in _bins(whs):
        rows[(b.item_code, b.warehouse)] = {"item_code": b.item_code, "branch": b.warehouse, "actual": flt(b.actual_qty),
                                            "reserved": flt(b.reserved_qty) + flt(b.get("reserved_stock"))}
    for key in set(sold) | set(draft_in):
        rows.setdefault(key, {"item_code": key[0], "branch": key[1], "actual": 0.0, "reserved": 0.0})
    for key, r in rows.items():
        r["sold"] = sold.get(key, 0.0)
        r["draft_out"] = draft_out.get(key, 0.0)
        r["draft_in"] = draft_in.get(key, 0.0)
    seasons = {}
    _season_setup(cfg)
    if cfg.get("trs_season_only"):
        codes = sorted({k[0] for k in rows})
        for i in range(0, len(codes), 500):
            for it in frappe.get_all("Item", filters={"name": ["in", codes[i:i + 500]]}, fields=["name", "paris_season"]):
                seasons[it.name] = it.paris_season
    return list(rows.values()), pairs, seasons


def compute(cfg=None):
    cfg = cfg or settings()
    rows, pairs, seasons = gather(cfg)
    return L.suggest(rows, cfg, open_pairs=pairs, seasons=seasons)


# ---------------------------------------------------------------- the run
def run(by=None):
    """One analysis: the previous run's Open lines become Superseded, the new lines are written (sealed). Returns {"run_id", "lines"}."""
    _lock_run()
    cfg = settings()
    _season_setup(cfg)
    lines = compute(cfg)
    now = now_datetime()
    run_id = f"TRS-{now:%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    _supersede_open(f"new analysis {run_id}")
    key = seal_key()
    names = {it.name: it.item_name for it in frappe.get_all("Item", filters={"name": ["in", sorted({ln["item_code"] for ln in lines})]},
                                                             fields=["name", "item_name"])} if lines else {}
    for ln in lines:
        ln["run_id"] = run_id
        doc = frappe.get_doc(dict({k: v for k, v in ln.items()}, doctype=DT, status="Open", item_name=names.get(ln["item_code"]),
                                  run_on=now, run_by=by or frappe.session.user))
        doc.flags.paris_trs = True
        doc.flags.ignore_permissions = True
        doc.flags.ignore_links = True
        doc.insert()
        _reseal(doc.name, key)          # the seal covers the name, known once inserted
    from paris_erp import audit_log

    audit_log.log("transfer_suggestion_run", DT, run_id, reason=f"{len(lines)} lines",
                  details={"run_id": run_id, "lines": len(lines), "by": by or frappe.session.user,
                           "settings": {k: v for k, v in cfg.items() if k != "trs_excluded_branches"}, "excluded": cfg["trs_excluded_branches"]})
    return {"run_id": run_id, "lines": len(lines)}


def scheduled():
    """Daily job (hooks): runs on the owner's weekday only, when switched on; tells the owner (desk alert, WhatsApp QUEUED Pending: never sent here)."""
    try:
        cfg = settings()
    except frappe.ValidationError:
        frappe.log_error(title="paris_erp transfer suggestions", message="settings not valid: no run")
        return "settings"
    if not L.due(cfg, clock.today().weekday()):
        return "not due"
    r = run(by="scheduler")
    _alert_owner(r)
    frappe.db.commit()  # nosemgrep: a scheduled job commits its own work
    return r


def _alert_owner(r):
    from paris_erp.owner import owner_account

    if not r.get("lines"):
        return
    owner = owner_account() or "Administrator"
    text = f"PARIS - اقتراحات نقل بين الفروع: {r['lines']} اقتراح في انتظار موافقتك ({r['run_id']})"
    try:
        frappe.db.savepoint("paris_trs_alert")
        n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert", "document_type": DT,
                            "subject": frappe.utils.escape_html(f"PARIS: {r['lines']} transfer suggestions ({r['run_id']})")})
        n.flags.ignore_permissions = True
        n.insert()
        phone = frappe.db.get_value("User", owner, "mobile_no") or "(no phone on file)"
        m = frappe.get_doc({"doctype": "PARIS WhatsApp Message", "status": "Pending", "phone": phone, "customer_name": owner, "message": text[:1000]})
        m.flags.ignore_permissions = m.flags.ignore_mandatory = m.flags.ignore_links = True
        m.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.db.rollback(save_point="paris_trs_alert")
        frappe.log_error(title="paris_erp transfer suggestion alert", message=str(exc)[:300])


# ---------------------------------------------------------------- the owner's screen (API)
def _names(names):
    import json

    if isinstance(names, str):
        s = names.strip()
        names = json.loads(s) if s[:1] == "[" else [n for n in s.replace(",", "\n").splitlines()]
    if not isinstance(names, (list, tuple)):
        frappe.throw(_("[BAD_PAYLOAD] names is a list of suggestion names."), frappe.ValidationError)
    out = sorted({cstr(n).strip() for n in names if isinstance(n, str) and n.strip()})
    if not out or len(out) > 500:
        frappe.throw(_("[BAD_PAYLOAD] Choose between 1 and 500 suggestions."), frappe.ValidationError)
    return out


@frappe.whitelist()
def list_suggestions(status="Open", limit=500):
    """The list on the owner's phone: the lines this person may see (a branch-scoped person: his branches only, without the other branch's figures)."""
    frappe.only_for(GATE_ROLES)
    v = _require("TRS-VIEW", _("Seeing the transfer suggestions"))
    if status not in L.STATUSES + ("All",):
        frappe.throw(_("[BAD_PAYLOAD] Unknown status."), frappe.ValidationError)
    filters = {} if status == "All" else {"status": status}
    or_filters = None
    if not v["chain"]:
        br = sorted(v["branches"])
        or_filters = [[DT, "from_branch", "in", br], [DT, "to_branch", "in", br]]
    rows = frappe.get_all(DT, filters=filters, or_filters=or_filters, fields=FIELDS, order_by="expected_extra_units desc, item_code asc, name asc",
                          limit_page_length=max(1, min(cint(limit) or 500, 2000)))
    out = [x for x in (L.view_of(r, v) for r in rows) if x]
    for x in out:
        x.pop("seal", None)
    return {"rows": out, "scope": "chain" if v["chain"] else sorted(v["branches"])}


@frappe.whitelist(methods=["POST"])
def run_now():
    """The analysis now (the owner, or a chain-wide stock grant holder he did not block)."""
    frappe.only_for(GATE_ROLES)
    _require("TRS-RUN", _("Running the transfer analysis"), chain_only=True)
    return run(by=frappe.session.user)


def _free_now(item, wh):
    """Fable review: LOCKING reads. The Bin row is locked for update (a sale or a submit of the same item in the same branch waits for this
    approval to commit), and the draft transfers leaving the branch are read with a locking read (the newest committed rows, and this
    transaction's own drafts: a second line of the same item and branch sees the first one's draft)."""
    b = frappe.db.sql("select actual_qty, reserved_qty from `tabBin` where item_code = %s and warehouse = %s for update", (item, wh), as_dict=True)
    reserved_stock = 0
    if frappe.get_meta("Bin").has_field("reserved_stock"):
        reserved_stock = sum(flt(r[0]) for r in frappe.db.sql("select reserved_stock from `tabBin` where item_code = %s and warehouse = %s for update",
                                                              (item, wh)))
    actual = sum(flt(r.actual_qty) for r in b)
    reserved = sum(flt(r.reserved_qty) for r in b) + reserved_stock
    out = frappe.db.sql(
        """select sum(coalesce(nullif(d.transfer_qty, 0), d.qty)) from `tabStock Entry Detail` d join `tabStock Entry` se on se.name = d.parent
           where se.purpose = 'Material Transfer' and se.docstatus = 0 and d.item_code = %(i)s and d.s_warehouse = %(w)s
           for update""", {"i": item, "w": wh})
    return L.free_stock(actual, reserved, flt(out[0][0]) if out and out[0][0] else 0)


def _open_transfer(item, src, tgt):
    return bool(frappe.db.sql(
        """select 1 from `tabStock Entry Detail` d join `tabStock Entry` se on se.name = d.parent
           where se.purpose = 'Material Transfer' and (se.docstatus = 0 or (se.docstatus = 1 and se.paris_receipt_status = 'Pending'))
             and d.item_code = %(i)s and d.s_warehouse = %(s)s and d.t_warehouse = %(t)s limit 1 for update""", {"i": item, "s": src, "t": tgt}))


def _decided_before(name):
    """Fable review: an approval or a dismissal already in the sealed PARIS Audit Log: the line is never Open again, whatever its row says."""
    return bool(frappe.db.exists("PARIS Audit Log", {"reference_doctype": DT, "reference_name": name,
                                                     "event": ["in", ["transfer_suggestion_approved", "transfer_suggestion_dismissed"]]}))


def _locked(names, v, what):
    lines = []
    for n in names:
        r = frappe.db.sql("select * from `tabPARIS Transfer Suggestion` where name = %s for update", (n,), as_dict=True)
        if not r or not L.may_see(r[0], v):
            frappe.throw(_("[TRS_NOT_FOUND] {0}: no such suggestion.").format(n), frappe.PermissionError, title=_("PARIS"))
        if not L.may_approve(r[0], v):
            frappe.throw(_("[NOT_ALLOWED] {0}: both branches of {1} must be yours.").format(what, n), frappe.PermissionError, title=_("PARIS"))
        lines.append(r[0])
    return lines


@frappe.whitelist(methods=["POST"])
def approve(names, note=None):
    """The selected lines become D-075 DRAFT transfers (one per pair of branches). Nothing moves: the sending branch submits, the receiving
    branch confirms. All or nothing: one line that cannot be approved refuses the whole call."""
    frappe.only_for(GATE_ROLES)
    names = _names(names)
    v = _require("TRS-APPROVE", _("Approving transfer suggestions"))
    lines = _locked(names, v, _("Approving transfer suggestions"))
    dups = L.duplicate_lines([dict(ln) for ln in lines])
    if dups:
        frappe.throw(_("[TRS_DUPLICATE] {0}: two suggestions of the same item between the same branches cannot be approved together. Run the "
                       "analysis again.").format(", ".join(dups)), frappe.ValidationError, title=_("PARIS"))
    cfg = settings()                  # Fable BLOCKER 1: the settings and branches in force NOW, not those of the run
    now_branches = set(branches())
    key = seal_key()
    taken = {}
    for ln in lines:
        k = (ln.item_code, ln.from_branch)
        seal_ok = L.seal_ok(key, ln)
        row = dict(ln, approved_by=ln.decided_by)
        if seal_ok and ln.status == "Open" and _decided_before(ln.name):
            row["status"] = "Decided"          # reset to Open with an old seal: the audit log already holds its decision
        problem = L.approval_problem(row, seal_ok, _open_transfer(ln.item_code, ln.from_branch, ln.to_branch), _free_now(*k) - taken.get(k, 0),
                                     excluded=bool(L.branch_problem(ln, now_branches, cfg["trs_excluded_branches"])))
        if problem:
            if problem == "TRS_TAMPERED":
                from paris_erp import audit_log

                audit_log.defer("control_change_refused", DT, ln.name, reason="a transfer suggestion changed after the analysis",
                                details={"control": DT, "attempt": "approve a changed line", "user": frappe.session.user})
            frappe.throw(_("[{0}] {1}: this suggestion cannot be approved now ({2}). Run the analysis again.").format(problem, ln.name, {
                "TRS_NOT_OPEN": _("it is no longer open: approved, dismissed or replaced by a newer run"),
                "TRS_TAMPERED": _("its values were changed after the analysis"),
                "TRS_EXCLUDED": _("one of its branches is excluded by the owner or is no longer a branch"),
                "TRS_OPEN_TRANSFER": _("an open transfer of this item between these branches already exists"),
                "TRS_STOCK_CHANGED": _("the sending branch no longer has this quantity free")}[problem]),
                frappe.ValidationError if problem != "TRS_TAMPERED" else frappe.PermissionError, title=_("PARIS"))
        taken[k] = taken.get(k, 0) + flt(ln.qty)
    from paris_erp import audit_log, stock_transfer

    user, now, made = frappe.session.user, now_datetime(), []
    for (src, tgt), items in L.group_by_pair([dict(ln) for ln in lines]).items():
        ref = ", ".join(ln.name for ln in lines if ln.from_branch == src and ln.to_branch == tgt)
        se = stock_transfer.make_draft_transfer(src, tgt, items, remarks=f"PARIS transfer suggestion (F18) approved by {user}: {ref}")
        made.append({"stock_entry": se, "from_branch": src, "to_branch": tgt, "items": items})
        for ln in lines:
            if ln.from_branch == src and ln.to_branch == tgt:
                _set_line(ln.name, {"status": "Approved", "stock_entry": se, "decided_by": user, "decided_on": now,
                                    "decision_note": cstr(note or "")[:500] or None}, key)
                audit_log.log("transfer_suggestion_approved", DT, ln.name, reason=cstr(note or "")[:500] or None, branch=src,
                              details={"item_code": ln.item_code, "from_branch": src, "to_branch": tgt, "qty": ln.qty, "stock_entry": se,
                                       "run_id": ln.run_id, "scope": "chain" if v["chain"] else sorted(v["branches"])})
        _tell_sender(src, se)
    return {"approved": names, "transfers": made}


def _tell_sender(src, se):
    """A desk alert to the sending branch's stock keeper(s): a draft transfer waits for him to check and submit."""
    try:
        for u in frappe.get_all("PARIS Stock Keeper", filters={"warehouse": src}, pluck="user"):
            n = frappe.get_doc({"doctype": "Notification Log", "for_user": u, "type": "Alert", "document_type": "Stock Entry", "document_name": se,
                                "subject": frappe.utils.escape_html(f"PARIS: draft transfer {se} from your branch waits for you to check and submit")})
            n.flags.ignore_permissions = True
            n.insert()
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp transfer suggestion sender alert", message=str(exc)[:300])


@frappe.whitelist(methods=["POST"])
def dismiss(names, note=None):
    """The selected Open lines are dismissed (kept, with who and why)."""
    frappe.only_for(GATE_ROLES)
    names = _names(names)
    v = _require("TRS-APPROVE", _("Dismissing transfer suggestions"))
    lines = _locked(names, v, _("Dismissing transfer suggestions"))
    key = seal_key()
    for ln in lines:
        if ln.status != "Open" or ln.stock_entry or _decided_before(ln.name):
            frappe.throw(_("[TRS_NOT_OPEN] {0}: this suggestion is no longer open.").format(ln.name), frappe.ValidationError, title=_("PARIS"))
        if not L.seal_ok(key, ln):
            frappe.throw(_("[TRS_TAMPERED] {0}: its values were changed after the analysis.").format(ln.name), frappe.PermissionError, title=_("PARIS"))
    from paris_erp import audit_log

    user, now = frappe.session.user, now_datetime()
    for ln in lines:
        _set_line(ln.name, {"status": "Dismissed", "decided_by": user, "decided_on": now, "decision_note": cstr(note or "")[:500] or None}, key)
        audit_log.log("transfer_suggestion_dismissed", DT, ln.name, reason=cstr(note or "")[:500] or None, branch=ln.from_branch,
                      details={"item_code": ln.item_code, "from_branch": ln.from_branch, "to_branch": ln.to_branch, "qty": ln.qty})
    return {"dismissed": names}
