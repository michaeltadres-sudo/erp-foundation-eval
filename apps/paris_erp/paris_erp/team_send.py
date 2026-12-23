"""TEAM-1 T4 (D-139, design 2.9): the morning message and the urgent notices of the team «فريقك», QUEUED ONLY.

- One PARIS Team Message row per event (unique dedup key): the morning message once a day, an urgent notice (High and Critical, the cap and the
  quiet hours of the owner's settings, then one merged message), a stocktake difference on its own. Each row carries its text at the owner's text
  level, the fixed push text and the push state «queued» (the push itself is piece T5a, after the trial copy).
- No WhatsApp line is linked (his decision of 23 Dec 2026: a NEW number, not available yet; his business number is never the sender), so no
  row of the WhatsApp queue is written at all (design 2.9 «no line, no row»); wa_state says so. Nothing here calls the network.
- Rows are written by the team only and read by the owner alone (team.py guards PARIS Team Message like the cards).
- Being told: a card in a message gets its sent severity, amount and quantity (2.6 worth_telling_again compares with them) and loses
  needs_notice; a held card keeps it and goes in the next morning message, never dropped."""
import datetime
import json

import frappe
from frappe.utils import get_datetime, getdate, now_datetime

from paris_erp import team_logic as L

MESSAGE = "PARIS Team Message"
CARD = "PARIS Team Card"
WA_LINE_LINKED = False            # G-LINE (design 2.9) is not passed: no sending line, so no queue row
TOLD_STATES = ("new", "seen", "assigned")
FIELDS = ["name", "check_id", "manager", "severity", "amount", "quantity", "headline", "is_cost", "figures", "first_seen", "needs_notice", "state",
          "identity"]


def recipient():
    from paris_erp.owner import owner_account

    return owner_account() or "Administrator"


def _settings():
    from paris_erp import team as T

    return T.settings()


def _cards(where=None):
    """The cards a message may hold: told states, never a learning check's (T7: on the screen only)."""
    f = {"state": ["in", list(TOLD_STATES)], "check_id": ["not in", list(L.LEARNING) or ["-"]]}
    f.update(where or {})
    rows = frappe.get_all(CARD, filters=f, fields=FIELDS, limit_page_length=0)
    now = now_datetime()
    out = []
    for r in rows:
        try:
            figs = json.loads(r.figures or "[]")
        except ValueError:
            figs = []
        out.append(dict(r, figures=figs, age=(now - get_datetime(r.first_seen)).total_seconds() if r.first_seen else 0))
    return out


def _names():
    """Names that must never leave the program in a message: customers and suppliers."""
    out = list(frappe.get_all("Customer", pluck="customer_name", limit_page_length=0))
    out += list(frappe.get_all("Supplier", pluck="supplier_name", limit_page_length=0))
    return out


def _f20(day):
    """(text, failed, refused): the F20 morning summary text (morning_summary.build); refused = its own name check raised."""
    try:
        import importlib.util

        if importlib.util.find_spec("paris_erp.morning_summary") is None:
            return None, True, False
        from paris_erp import morning_summary as MS

        return MS.build(day)["text"], False, False
    except ValueError:
        return None, False, True
    except Exception as exc:  # noqa: BLE001
        frappe.log_error(title="paris_erp team morning F20 part", message=type(exc).__name__)
        return None, True, False


def compose_morning(day, results=(), level=None):
    """The morning text for `day` at `level` (the owner's setting when None), without writing anything. A snoozed or dismissed card is still
    open: it is not named, but the day is not «كله تمام» (review)."""
    s = _settings()
    level = int(level or s["team_text_level"])
    text, failed, refused = _f20(getdate(day))
    cards = _cards()
    still_open = frappe.db.count(CARD, {"state": ["in", list(L.OPEN_STATES)], "check_id": ["not in", list(L.LEARNING) or ["-"]]})
    m = L.morning_text(text, cards, L.without_learning(results), level=level, names=_names(), f20_failed=failed, f20_refused=refused,
                       open_count=still_open)
    m["cards"] = cards
    m["level"] = level
    return m


def _told(names):
    for n in names:
        r = frappe.db.get_value(CARD, n, ["severity", "amount", "quantity"], as_dict=True)
        if r:
            _card_set(n, {"needs_notice": 0, "sent_severity": r.severity, "sent_amount": r.amount, "sent_quantity": r.quantity})


def _card_set(name, values):
    from paris_erp import team as T

    with T._Writer():
        frappe.db.set_value(CARD, name, values, update_modified=False)


def _insert(row):
    """One row per dedup key: True when written, False when the key exists already (another run told it: K1)."""
    from paris_erp import team as T

    row = dict(row, doctype=MESSAGE, push_state="queued", wa_state="linked" if WA_LINE_LINKED else "no_line")
    try:
        with T._Writer():
            d = frappe.get_doc(row)
            d.flags.ignore_permissions = d.flags.ignore_links = True
            d.flags.ignore_version = True
            frappe.db.savepoint("paris_team_message")
            d.insert()
        return d.name
    except (frappe.DuplicateEntryError, frappe.UniqueValidationError):
        frappe.db.rollback(save_point="paris_team_message")
        return None


def morning(now, results=(), to=None):
    """The day's one morning message (it always goes, even when all is well: S12). Every card it holds, shown or counted, is told.
    to: the recipient (the owner when None; the runtime test passes a fake one so it never takes a real day's key)."""
    day = now.date() if isinstance(now, datetime.datetime) else getdate(now)
    me = to or recipient()
    key = L.dedup("morning", day, me)
    if frappe.db.exists(MESSAGE, {"dedup": key}):
        return None
    m = compose_morning(day, results)
    created = now if isinstance(now, datetime.datetime) else now_datetime()
    names = [c["name"] for c in m["cards"]]
    got = _insert({"kind": "morning", "dedup": key, "day": day, "recipient": me, "cards": json.dumps(names), "count": len(names),
                   "level": m["level"], "notice_only": 1 if m["notice_only"] else 0, "notice_reason": m["reason"], "text": m["text"],
                   "push_text": L.push_text("morning", m["state"]), "expires_at": L.expires_at("morning", created, day)})
    if got:
        _told(names)
        if m["notice_only"] and m["reason"] not in ("level",):
            frappe.log_error(title="paris_erp team message notice only", message=f"morning {day}: {m['reason']}")   # the check id, no figure
    return got


def _one(c, level, names):
    """The text of one notice (urgent or stocktake): level (c) or a forbidden detail gives the notice-only text."""
    kind = "stock" if c["check_id"] == "ST1" else "urgent"
    if int(level) == 3:
        return L.notice_text(kind, "cards"), True, "level"
    t = L.urgent_text(c, level)
    if L.forbidden(t + " " + str(c.get("headline") or ""), names):
        return L.notice_text(kind, "cards"), True, c["check_id"]
    return t, False, None


def urgent(now, cards=None):
    """The notices due now: cards still to be told (needs_notice) that are urgent by the table of team_logic.urgent_decision."""
    s = _settings()
    me = recipient()
    day = now.date()
    level = int(s["team_text_level"])
    names = None
    todo = [c for c in (cards if cards is not None else _cards({"needs_notice": 1})) if c.get("check_id") not in L.LEARNING]   # never a learning card
    todo = sorted(todo, key=lambda c: (L._rank_key(c), str(c["name"])))
    out = []
    for c in todo:
        sent = frappe.db.count(MESSAGE, {"kind": "urgent", "day": day, "recipient": me, "severity": ["in", ["High", "Critical"]]})
        what = L.urgent_decision(c, s, now, sent)
        if what in ("none", "held"):
            continue
        names = names if names is not None else _names()
        if what == "merged":
            got = _merge(c, day, me, now, level)
        else:
            kind = "stock" if c["check_id"] == "ST1" else "urgent"
            number = frappe.db.count(MESSAGE, {"card": c["name"], "kind": kind}) + 1
            key = L.dedup("stock", c["identity"], me) if kind == "stock" else L.dedup("urgent", c["name"], number, me)
            text, notice, reason = _one(c, level, names)
            got = _insert({"kind": kind, "dedup": key, "day": day, "recipient": me, "severity": c["severity"], "card": c["name"],
                           "cards": json.dumps([c["name"]]), "count": 1, "level": level, "notice_only": 1 if notice else 0, "notice_reason": reason,
                           "text": text, "push_text": L.push_text(kind, "cards"), "expires_at": L.expires_at(kind, now, day)})
            if not got and kind == "stock":
                got = "told before"          # one message per stocktake: a later change of the same one is on the screen and the morning
        if got:
            _told([c["name"]])
            out.append(c["name"])
    return out


def _merge(c, day, me, now, level):
    """Past the cap: one merged message for the rest of the day; while it is still queued, later ones are added to its count."""
    key = L.dedup("merged", day, me)
    row = frappe.db.get_value(MESSAGE, {"dedup": key}, ["name", "cards", "push_state", "expires_at"], as_dict=True)
    if not row:
        return _insert({"kind": "merged", "dedup": key, "day": day, "recipient": me, "severity": c["severity"], "cards": json.dumps([c["name"]]),
                        "count": 1, "level": level, "notice_only": 1 if int(level) == 3 else 0, "notice_reason": "level" if int(level) == 3 else None,
                        "text": L.notice_text("merged", "cards") if int(level) == 3 else L.merged_text(1),
                        "push_text": L.push_text("merged", "cards"), "expires_at": L.expires_at("merged", now, day)})
    if row.push_state != "queued" or L.expired(get_datetime(row.expires_at), now):
        return None                          # it went or expired: the card is not told, it waits for the morning message (review)
    got = json.loads(row.cards or "[]")
    if c["name"] not in got:
        got.append(c["name"])
    from paris_erp import team as T

    with T._Writer():
        frappe.db.set_value(MESSAGE, row.name, {"cards": json.dumps(got), "count": len(got),
                                                "text": L.notice_text("merged", "cards") if int(level) == 3 else L.merged_text(len(got))},
                            update_modified=False)
    return row.name


def pending(now):
    """Rows the push sender (T5a) may take: queued and not expired (S6). Rows already sent or expired are never taken again."""
    return frappe.get_all(MESSAGE, filters={"push_state": "queued", "expires_at": [">", now]}, fields=["name", "dedup", "kind", "push_text"],
                          order_by="creation asc", limit_page_length=0)




# ================================================================ D-142 (the owner's decision 3, 23 Dec 2026): the message after the branches close
def _sold_and_closed(day):
    """({profile: branch} of the tills that sold today, {profile} of those with a closing that did not fail)."""
    sold = {p for p in frappe.get_all("Sales Invoice", filters={"docstatus": 1, "posting_date": day, "pos_profile": ["is", "set"]},
                                      pluck="pos_profile", distinct=True, limit_page_length=0) if p}
    closed = {p for p in frappe.get_all("POS Closing Entry", filters={"docstatus": 1, "status": ["!=", "Failed"], "posting_date": day},
                                        pluck="pos_profile", distinct=True, limit_page_length=0) if p}
    branch = {p: (frappe.db.get_value("POS Profile", p, "warehouse") or p) for p in sold}
    return branch, closed


def closing(now, to=None):
    """The day's one closing message, once every till that sold today has its closing, or at 23:30 at the latest (never before noon).
    to: the recipient (the owner when None; the runtime test passes a fake one so it never takes a real day's key)."""
    s = _settings()
    if not int(s.get("team_closing_on", 1)):
        return None
    day = now.date()
    me = to or recipient()
    key = L.dedup("closing", day, me)
    if frappe.db.exists(MESSAGE, {"dedup": key}):
        return None
    sold, closed = _sold_and_closed(day)
    if not L.closing_due(now, set(sold), closed):
        return None
    not_closed = sorted({frappe.db.get_value("Warehouse", sold[p], "warehouse_name") or sold[p] for p in sold if p not in closed})
    cards = _cards({"first_seen": [">=", str(day)]})
    level = int(s["team_text_level"])
    m = L.closing_text(len(cards), cards, not_closed, level=level, names=_names())
    return _insert({"kind": "closing", "dedup": key, "day": day, "recipient": me, "cards": json.dumps([c["name"] for c in cards]),
                    "count": len(cards), "level": level, "notice_only": 1 if m["notice_only"] else 0, "notice_reason": m["reason"],
                    "text": m["text"], "push_text": L.push_text("closing", "cards"), "expires_at": L.expires_at("closing", now, day)})
