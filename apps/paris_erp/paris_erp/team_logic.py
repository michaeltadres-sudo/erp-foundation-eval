"""TEAM-1 (D-139, D-016 / R-23; design docs/design/TEAM1_DESIGN.md part 2): the pure rules of the owner's management team «فريقك».

A manager is a registry entry of deterministic checks over the program's existing calculators: no model, no user account, no write access to
business documents. This module holds no Frappe: the registry, severities, the card key, the life of a card (an explicit table, no Frappe
Workflow), the repeat rule, the «كله تمام» rule, the text cleaner, the fixed routes and the owner's settings with their limits.
The owner's seven open choices (design part 1) are NOT recorded here: the defaults below are the design's cautious ones, changeable by him."""
import datetime as _dt
import hashlib
import re

MANAGERS = (
    ("exec", "المدير التنفيذي"), ("sales", "مدير المبيعات"), ("stock", "مدير المخزن"), ("finance", "المدير المالي"),
    ("purchasing", "مدير المشتريات"), ("production", "مدير الإنتاج"), ("hr", "مدير الموظفين"), ("customers", "مدير العملاء"),
    ("marketing", "مدير التسويق"), ("risk", "مدير المخاطر"), ("strategy", "مدير التوسع"),
)
MANAGER_IDS = tuple(m[0] for m in MANAGERS)
SEVERITIES = ("Low", "Medium", "High", "Critical")
OUTCOMES = ("ok", "cards", "incomplete", "failed", "not_installed")
OPEN_STATES = ("new", "seen", "assigned", "snoozed", "dismissed")
STATES = OPEN_STATES + ("closed",)
PERSON_ACTIONS = ("seen", "snooze", "dismiss", "wrong", "close", "assign", "done", "help")
SNOOZE_DAYS = (1, 3, 7)
MUTE_DAYS = 30
ONE_OFF_DAYS = 14
BACK_AGAIN_DAYS = 14
REASON_MIN = 10
TEXT_MAX = 120
ALL_CLEAR_AR = "كله تمام"
STOCKTAKE_DECIDED = ("Posted", "Rejected", "Cancelled")


def _c(manager, kind, when, piece, label, owner_only=False, person=False, always_show=False, cost=False, learning=False):
    return {"manager": manager, "kind": kind, "when": when, "piece": piece, "label": label, "owner_only": owner_only, "person": person,
            "always_show": always_show, "cost": cost, "learning": learning}


# 2.4: id -> manager, kind (O one-off fact / S standing condition), when (U urgent sweep, D daily, W Saturday, M monthly), the build piece (2.13)
CHECKS = {
    "EX1": _c("exec", "S", "D", 1, "موافقات مستنية أكتر من يوم", owner_only=True),
    "EX2": _c("exec", "S", "D", 1, "وردية مفتوحة من يوم قبل النهارده", person=True),
    "EX3": _c("exec", "S", "D", 6, "كارت متحول ومعاده عدى", owner_only=True),
    "SA1": _c("sales", "O", "D", 6, "مبيعات فرع أقل من العادي"),
    "SA2": _c("sales", "O", "D", 6, "خصومات فرع عالية"),
    "SA3": _c("sales", "S", "W", 6, "بياع بعيد عن هدفه", person=True),
    "ST1": _c("stock", "O", "UD", 1, "فرق جرد", always_show=True, cost=True),
    "ST2": _c("stock", "S", "W", 1, "بضاعة راكدة أو بطيئة", cost=True),
    "ST3": _c("stock", "S", "W", 1, "اقتراحات نقل بضاعة مفتوحة"),
    "ST4": _c("stock", "S", "D", 1, "رصيد بالسالب"),
    "ST5": _c("stock", "S", "D", 3, "تحويل فرع ما اتأكدش", person=True),
    "ST6": _c("stock", "S", "D", 3, "بضاعة تالفة مستنية", cost=True),
    "FI1": _c("finance", "O", "U", 3, "فرق درج عند القفل", person=True),
    "FI2": _c("finance", "S", "UD", 3, "تسليم نقدية متأخر أو بفرق", person=True),
    "FI3": _c("finance", "S", "D", 3, "شيكات مستحقة"),
    "FI4": _c("finance", "S", "D", 3, "عملاء متأخرين في الدفع"),
    "FI5": _c("finance", "S", "D", 3, "الفلوس المتوقعة أقل من حدك", owner_only=True),
    "FI6": _c("finance", "S", "D", 3, "إيجار أو ضريبة أو التزام مستحق"),
    "FI7": _c("finance", "O", "W", 3, "هوامش ربح ملحوظة", owner_only=True, cost=True),
    "FI8": _c("finance", "S", "W", 3, "مصروفات فرع أعلى من الشهر اللي فات"),
    "FI9": _c("finance", "S", "D", 3, "الشهر اللي فات لسه مفتوح", owner_only=True),      # design M; daily, a card from day 5 (month_to_close)
    "PU1": _c("purchasing", "S", "D", 3, "أصناف هتخلص قبل ما البضاعة توصل"),
    "PU2": _c("purchasing", "S", "D", 3, "مورد رفع السعر", owner_only=True, cost=True),
    "PU3": _c("purchasing", "S", "D", 3, "مرتجع مستني إشعار خصم"),
    "PU4": _c("purchasing", "S", "D", 3, "طلب شراء مسودة مستني"),
    "PU5": _c("purchasing", "O", "M", 3, "تقييم مورد نزل", owner_only=True, cost=True),
    "HR1": _c("hr", "S", "W", 6, "حضور فرع أقل من 85%"),
    "HR2": _c("hr", "S", "D", 6, "بياعين من غير هدف"),                 # design M on day 3; daily, a card from day 3 (targets_missing)
    "HR3": _c("hr", "O", "M", 6, "سلف مفتوحة قبل المرتبات", person=True),
    "CU1": _c("customers", "S", "D", 7, "حجز عدى معاده"),
    "CU2": _c("customers", "O", "W", 7, "عملاء كويسين بطلوا ييجوا", owner_only=True, learning=True),
    "MK1": _c("marketing", "O", "D", 7, "حملة خلصت من أسبوعين", owner_only=True, learning=True),
    "MK2": _c("marketing", "S", "W", 7, "فلوس عند شركة الشحن"),
    "MK3": _c("marketing", "O", "W", 7, "مرتجعات أونلاين عالية", learning=True),
    "RI1": _c("risk", "O", "D", 1, "حاجات غريبة في الفروع", person=True),
    "RI2": _c("risk", "S", "W", 1, "كاشير مختلف عن زمايله", owner_only=True, person=True),
    "RI3": _c("risk", "O", "U", 6, "مرتجعات كبيرة أو كتير", person=True),
    "RI4": _c("risk", "S", "U", 6, "مشكلة مزامنة بعد رجوع النت"),
    "RI5": _c("risk", "S", "UD", 1, "مشكلة في صحة البرنامج", owner_only=True),
    "RI6": _c("risk", "O", "D", 6, "استثناءات ومحاولات اترفضت امبارح", owner_only=True, person=True),
    "SG1": _c("strategy", "O", "M", 7, "ترتيب الفروع الشهري", owner_only=True, cost=True),
    "SG2": _c("strategy", "O", "M", 7, "جاهزية فرع جديد", owner_only=True, cost=True, learning=True),
}

ROUTES = {"approvals": "/desk/paris-approvals", "pos_opening": "/app/pos-opening-entry", "stocktake": "/desk/paris-stocktake",
          "dead_stock": "/desk/paris-dead-stock", "transfers": "/desk/paris-transfer-suggestions", "stock_balance": "/app/query-report/Stock Balance",
          "anomalies": "/desk/paris-anomalies", "cashier_watch": "/paris-home", "health": "/paris-health", "team": "/paris-team",
          "cheques": "/app/paris-cheque", "overdue": "/app/paris-overdue-alert", "obligations": "/paris-obligations",
          "handover": "/desk/paris-cash-handover", "transfers_in": "/app/stock-entry", "damaged": "/desk/paris-damaged",
          "month_close": "/desk/paris-month-close", "supplier_alerts": "/app/paris-supplier-alert", "purchase_orders": "/app/purchase-order",
          "closings": "/app/pos-closing-entry", "cashflow": "/paris-cashflow", "auto_po": "/app/purchase-order",
          "margin": "/app/query-report/Gross Profit", "expenses": "/app/query-report/PARIS Monthly Branch Expenses",
          "daily_report": "/desk/paris-daily-report", "attendance": "/desk/paris-attendance", "sales_targets": "/app/paris-sales-target",
          "sync_issues": "/app/paris-sync-issue", "exceptions": "/app/paris-exceptions-digest", "returns": "/app/sales-invoice",
          "deposits": "/app/paris-deposit", "branch_rank": "/desk/paris-branch-rank"}


class TeamError(Exception):
    def __init__(self, code, msg=""):
        super().__init__(f"[{code}] {msg}".strip())
        self.code = code


def built_checks(upto_piece):
    return [k for k, v in CHECKS.items() if v["piece"] <= upto_piece]


# ---------------------------------------------------------------- severity
def rank(sev):
    return SEVERITIES.index(sev) + 1 if sev in SEVERITIES else 0


def higher(a, b):
    return a if rank(a) >= rank(b) else b


def drawer_severity(diff):
    """FI1 (D1 limits, 28 Nov): short 20 / 200 / 500 = Medium / High / Critical; over 50 = Low. diff < 0 is short."""
    d = round(float(diff or 0), 2)
    if d <= -500:
        return "Critical"
    if d <= -200:
        return "High"
    if d <= -20:
        return "Medium"
    if d >= 50:
        return "Low"
    return None


def approval_severity(hours):
    h = float(hours or 0)
    return "High" if h >= 72 else ("Medium" if h >= 24 else None)


def stocktake_severity(tier):
    return "High" if tier == "Large" else "Medium"


HIGH_RULES = ("price_edited", "after_close")


def anomaly_severity(rule, no_invoice_at_all=False):
    if rule in HIGH_RULES or (rule == "return_no_original" and no_invoice_at_all):
        return "High"
    return "Medium"


# ---------------------------------------------------------------- keys
def _h(*parts):
    return hashlib.sha256("\x1f".join(str(p or "") for p in parts).encode("utf-8")).hexdigest()


def card_key(check_id, company, branch, identity):
    return _h("card", check_id, company, branch, identity)[:32]


def person_identity(user, branch=None):
    """A card that names a person carries a hash, not the user id, in its identity."""
    return "p" + _h("person", str(user or "").strip().lower(), branch)[:24]


def open_key(kind, key, is_open):
    """A one-off fact keeps its key open or closed (it never comes back); a standing problem frees it once closed (it may open again)."""
    if kind == "O":
        return key
    return key if is_open else None


# ---------------------------------------------------------------- the life of a card
def _need_reason(reason):
    if len(str(reason or "").strip()) < REASON_MIN:
        raise TeamError("REASON_REQUIRED", f"write the reason (at least {REASON_MIN} letters)")
    return str(reason).strip()[:300]


def act(card, action, now, reason=None, days=None, assignee=None):
    """A person's action on a card -> the changes to store ({state, ...}); raises TeamError with the refusal code."""
    if action not in PERSON_ACTIONS:
        raise TeamError("BAD_PAYLOAD", "unknown action")
    state, cid, kind = card.get("state"), card.get("check_id"), card.get("kind")
    if state not in OPEN_STATES:
        raise TeamError("TEAM_CLOSED", "the card is closed")
    if action == "seen":
        return {"state": "seen" if state == "new" else state, "owner_seen_on": now}
    if action in ("assign", "done", "help"):
        raise TeamError("TEAM_NOT_YET", "assigning a card comes with the staff view")
    if cid == "ST1":
        raise TeamError("TEAM_STOCKTAKE_STAYS", "a stocktake difference stays until it is decided and you saw it")
    if action == "snooze":
        try:
            d = int(days)
        except (TypeError, ValueError):
            d = 0
        if d not in SNOOZE_DAYS:
            raise TeamError("BAD_PAYLOAD", "snooze for 1, 3 or 7 days")
        if card.get("severity") == "Critical" and d > 1:
            raise TeamError("TEAM_CRITICAL_ONE_DAY", "a critical card is snoozed for one day at most")
        if state == "dismissed":
            raise TeamError("TEAM_BAD_STATE", "the card is already muted")
        return {"state": "snoozed", "snooze_until": now + _dt.timedelta(days=d), "owner_seen_on": now}
    if action == "dismiss":
        if cid == "RI5":
            raise TeamError("TEAM_NOT_DISMISSABLE", "a program health problem cannot be muted")
        why = _need_reason(reason)
        return {"state": "dismissed", "snooze_until": now + _dt.timedelta(days=MUTE_DAYS), "close_reason": "dismissed", "reason": why,
                "owner_seen_on": now}
    if action == "wrong":
        why = _need_reason(reason)
        if kind == "O":
            return {"state": "closed", "closed_on": now, "close_reason": "wrong", "feedback": "wrong", "reason": why, "owner_seen_on": now}
        return {"state": "dismissed", "snooze_until": now + _dt.timedelta(days=MUTE_DAYS), "close_reason": "wrong", "feedback": "wrong",
                "reason": why, "owner_seen_on": now}
    # close
    if kind != "O":
        raise TeamError("TEAM_CLOSES_ITSELF", "a standing problem closes by itself once it is gone")
    why = _need_reason(reason)
    return {"state": "closed", "closed_on": now, "close_reason": "closed", "reason": why, "owner_seen_on": now}


def stocktake_may_close(status, owner_seen_on, card_status):
    """The stocktake is decided, the card itself already shows that same decision (the stock check put it there and cleared an earlier «شفته»),
    and he saw it since (Gemini R31 claim 1: a pass without the stock check must not close on the live decision alone)."""
    return status in STOCKTAKE_DECIDED and card_status == status and bool(owner_seen_on)


def one_off_expired(seen_on, now):
    return bool(seen_on) and now - seen_on >= _dt.timedelta(days=ONE_OFF_DAYS)


def back_again(last_closed_on, now):
    return bool(last_closed_on) and now - last_closed_on <= _dt.timedelta(days=BACK_AGAIN_DAYS)


def wake(card, now):
    """The end of a snooze (back to seen) or of a mute (back to new, the problem is still true): the new state, or None."""
    until = card.get("snooze_until")
    if not until or until > now:
        return None
    return {"snoozed": "seen", "dismissed": "new"}.get(card.get("state"))


def rise_wakes(card, new_severity):
    if rank(new_severity) <= rank(card.get("severity")):
        return None
    return {"snoozed": "seen", "dismissed": "new"}.get(card.get("state"))


def worth_telling_again(sent_sev, sent_amount, sent_qty, new_sev, new_amount, new_qty):
    """2.6: no new message unless the severity rises, or the amount grows by 25% and at least 50, or the count / pieces by 25% and at least 3,
    compared with the last value SENT (so slow growth is not lost)."""
    if sent_sev is None:
        return True
    if rank(new_sev) > rank(sent_sev):
        return True
    if sent_amount is not None and new_amount is not None:
        g = float(new_amount) - float(sent_amount)
        if g >= 50 and g >= 0.25 * abs(float(sent_amount)) - 1e-9:
            return True
    if sent_qty is not None and new_qty is not None:
        g = float(new_qty) - float(sent_qty)
        if g >= 3 and g >= 0.25 * abs(float(sent_qty)) - 1e-9:
            return True
    return False


# ---------------------------------------------------------------- «كله تمام»
def all_clear(results, open_cards=0):
    """«كله تمام» only when every check ran complete and ok AND no card is still open (a card waiting for him is not «تمام»)."""
    results = list(results or ())
    return not open_cards and bool(results) and all(x.get("outcome") == "ok" and x.get("complete", True) for x in results)


def summary(results, open_cards=0):
    results = list(results or ())
    if all_clear(results, open_cards):
        return "all_clear"
    if not results or any(x.get("outcome") not in ("ok", "cards") or not x.get("complete", True) for x in results):
        return "doubt"            # failed, incomplete, not installed, or never ran
    return "cards"


def summary_text(results, open_cards=0):
    s = summary(results, open_cards)
    if s == "all_clear":
        return ALL_CLEAR_AR
    if s == "doubt":
        return "فيه حاجات ما قدرتش أراجعها"
    return "فيه حاجات محتاجاك"


# ---------------------------------------------------------------- text and routes
_URL = re.compile(r"(?i)\b(?:https?://|www\.)\S*|\[[^\]]*\]\([^)]*\)|\b[\w-]+(?:\.[\w-]+)+/\S*|\b[\w-]+\.(?:example|com|net|org|io|me|ly|app)\b\S*")
_TAG = re.compile(r"<[^>]*>?")
_CTRL = re.compile(r"[\x00-\x1f\x7f]+")


def clean_text(v, limit=TEXT_MAX):
    """A name from the data on a card: no link, no HTML, no line break or control character, one line, length-limited."""
    t = "" if v is None else str(v)
    t = _CTRL.sub(" ", t)
    t = _URL.sub(" ", t)
    t = _TAG.sub(" ", t).replace("<", " ").replace(">", " ")
    t = re.sub(r"\s+", " ", t).strip()
    return t[:limit].strip()


def route(key):
    return ROUTES.get(key)


# ---------------------------------------------------------------- the owner's settings (cautious defaults, his to change)
SETTINGS_FIELDS = ("team_enabled", "team_round_hour", "team_round_minute", "team_urgent_on", "team_urgent_cap", "team_quiet_start", "team_quiet_end",
                   "team_text_level", "team_closing_on")
EARLIEST = 7 * 60 + 45        # F15 runs at 07:30 and the supplier alerts at 07:40
LATEST = 13 * 60
MISSED_AFTER = 22 * 60        # a round missed (server down) still runs on return up to 22:00, marked late (design 2.5, Gemini claim 1, 23 Dec)
LATE_AFTER_MIN = 60           # a round that starts an hour or more after its time is a late round: «المراجعة اتأخرت النهارده»
LATE_AR = "المراجعة اتأخرت النهارده"


def defaults():
    # D-142 (the owner's decision 3, 23 Dec 2026): the morning message at 10:00, quiet hours to 10:00, a second message after the branches close
    return {"team_enabled": 0, "team_round_hour": 10, "team_round_minute": 0, "team_urgent_on": 1, "team_urgent_cap": 5, "team_quiet_start": 0,
            "team_quiet_end": 10, "team_text_level": 1, "team_closing_on": 1}


def _int(v, default):
    try:
        return int(float(v)) if v not in (None, "") else default
    except (TypeError, ValueError):
        raise TeamError("BAD_PAYLOAD", "a whole number is needed") from None


def clean_settings(values):
    d = defaults()
    v = {f: _int((values or {}).get(f), d[f]) for f in SETTINGS_FIELDS}
    if v["team_enabled"] not in (0, 1) or v["team_urgent_on"] not in (0, 1) or v["team_closing_on"] not in (0, 1):
        raise TeamError("BAD_PAYLOAD", "a switch is 0 or 1")
    if not (0 <= v["team_round_minute"] <= 59) or not (EARLIEST <= v["team_round_hour"] * 60 + v["team_round_minute"] <= LATEST):
        raise TeamError("BAD_PAYLOAD", "the morning round is between 07:45 and 13:00")
    if not (1 <= v["team_urgent_cap"] <= 20):
        raise TeamError("BAD_PAYLOAD", "urgent messages a day: 1 to 20")
    if not (0 <= v["team_quiet_start"] <= 23) or not (0 <= v["team_quiet_end"] <= 23):
        raise TeamError("BAD_PAYLOAD", "quiet hours are 0 to 23")
    if v["team_text_level"] not in (1, 2, 3):
        raise TeamError("BAD_PAYLOAD", "text level 1 (problem and size), 2 (all) or 3 (notice only)")
    return v


def round_due(settings, now):
    m = now.hour * 60 + now.minute
    start = int(settings["team_round_hour"]) * 60 + int(settings["team_round_minute"])
    return start <= m < MISSED_AFTER


def round_late(settings, now):
    start = int(settings["team_round_hour"]) * 60 + int(settings["team_round_minute"])
    return now.hour * 60 + now.minute >= start + LATE_AFTER_MIN


def cadence_today(when, day):
    if when in ("U", "D"):
        return True
    if when == "W":
        return day.weekday() == 5          # Saturday
    if when == "M":
        return day.day == 1
    return False


def rank_cards(cards):
    """The screen and the message: Critical first, then a stocktake difference, then by severity, amount and age."""
    def key(c):
        return (-(rank(c.get("severity")) == 4), -(c.get("check_id") == "ST1"), -rank(c.get("severity")), -float(c.get("amount") or 0),
                -float(c.get("age") or 0), str(c.get("check_id")))
    return sorted(cards, key=key)


# ---------------------------------------------------------------- T3: finance (design 2.4 FI3, FI4, FI6)
KIND_AR = {"Rent": "إيجار", "Electricity": "كهربا", "Water": "مية", "Gas": "غاز", "Phone / Internet": "تليفون / إنترنت", "Social Insurance": "تأمينات",
           "Tax (via accountant)": "ضريبة", "Lease Contract": "عقد إيجار", "Licence": "رخصة"}


def _d(v):
    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, _dt.date):
        return v
    try:
        return _dt.date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _money(v):
    try:
        return round(float(v or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def cheque_groups(rows, today):
    """FI3: the due rows of F10 (cheques.due already applied the owner's window) by direction and branch. High when we pay (Issued)."""
    today = _d(today)
    groups = {}
    for r in rows:
        key = (r.get("direction"), r.get("branch") or None)
        g = groups.setdefault(key, {"direction": key[0], "branch": key[1], "identity": f"{key[0]}|{key[1] or '-'}", "count": 0, "amount": 0.0,
                                    "late": 0, "names": [], "first": None,
                                    "severity": "High" if key[0] == "Issued" else "Medium"})
        day = _d(r.get("cheque_date"))
        g["count"] += 1
        g["amount"] = _money(g["amount"] + _money(r.get("amount")))
        g["late"] += 1 if day and day < today else 0
        g["names"].append(str(r.get("name")))
        g["first"] = day if g["first"] is None or (day and day < g["first"]) else g["first"]
    return sorted(groups.values(), key=lambda g: (g["direction"] or "", g["branch"] or ""))


def cheque_headline(g):
    what = "شيكات علينا مستحقة" if g["direction"] == "Issued" else "شيكات لينا مستحقة"
    late = f"، منهم {g['late']} فات ميعادهم" if g["late"] else ""
    return clean_text(f"{what}: {g['count']} شيك{late}")


def overdue_groups(rows):
    """FI4: the overdue rows of F7 (one per customer and branch) by branch: how many customers, the amount, the oldest days. No customer name."""
    groups = {}
    for r in rows:
        b = r.get("branch") or None
        g = groups.setdefault(b, {"branch": b, "identity": b or "-", "customers": 0, "amount": 0.0, "max_days": 0, "invoices": []})
        g["customers"] += 1
        g["amount"] = _money(g["amount"] + _money(r.get("overdue_amount")))
        g["max_days"] = max(g["max_days"], int(r.get("max_days_overdue") or 0))
        g["invoices"] += [str(n) for n in (r.get("invoices") or [])]
    return sorted(groups.values(), key=lambda g: g["branch"] or "")


def overdue_headline(g):
    return clean_text(f"{g['customers']} عميل متأخرين في الدفع، أقدمهم من {g['max_days']} يوم")


def obligation_due(o, today, default_days):
    """FI6: an Open obligation whose due date is inside its reminder days (its own, else the owner's) or has passed; None otherwise."""
    today, due = _d(today), _d(o.get("due_date"))
    if not due:
        return None
    try:
        own = int(o.get("reminder_days") or 0)
    except (TypeError, ValueError):
        own = 0
    days = own if own > 0 else int(default_days)
    left = (due - today).days
    if left > days:
        return None
    return {"name": o.get("name"), "kind": o.get("kind"), "title": o.get("title"), "branch": o.get("branch") or None, "company": o.get("company"),
            "due": due, "days_left": left, "amount": _money(o.get("amount")), "identity": f"{o.get('name')}|{due.isoformat()}",
            "severity": "High" if left < 0 else "Medium"}


def obligation_headline(x):
    kind = KIND_AR.get(x.get("kind"), x.get("kind") or "التزام")
    when = f"فات ميعاده من {-x['days_left']} يوم" if x["days_left"] < 0 else ("مستحق النهارده" if x["days_left"] == 0 else f"مستحق بعد {x['days_left']} يوم")
    return clean_text(f"{kind}: {x.get('title') or ''} {when} ({x['due'].isoformat()})")


# ---------------------------------------------------------------- T3 step 2 (FI2, ST5, ST6, FI9, PU4)
def _dtm(v):
    if isinstance(v, _dt.datetime):
        return v
    if isinstance(v, _dt.date):
        return _dt.datetime.combine(v, _dt.time())
    try:
        return _dt.datetime.fromisoformat(str(v)[:19]) if v else None
    except ValueError:
        return None


def handover_problem(r, now, late_hours):
    """FI2: a Pending handover older than the owner's hours (late), or one confirmed with a difference that is not booked yet; None otherwise."""
    now = _dtm(now)
    if r.get("status") == "Pending":
        sent = _dtm(r.get("sent_on"))
        if not sent:
            return None
        exact = max(0.0, round((now - sent).total_seconds() / 3600.0, 1))      # handover_logic.age_hours: the screen's own rounding
        if exact < float(late_hours):
            return None
        hours = int(exact)
        return {"identity": f"late|{r.get('name')}", "severity": "High", "hours": hours, "amount": _money(r.get("amount")),
                "headline": clean_text(f"تسليم نقدية ما اتأكدش من {hours} ساعة")}
    if r.get("status") == "Confirmed with Difference" and (r.get("difference_status") or "Not Booked") == "Not Booked":
        diff = abs(_money(r.get("difference")))
        return {"identity": f"diff|{r.get('name')}", "severity": "High", "hours": None, "amount": diff,
                "headline": clean_text(f"تسليم نقدية اتأكد بفرق {diff:g} ولسه ما اتسجلش على حد")}
    return None


def days_waiting(day, today):
    return (_d(today) - _d(day)).days if _d(day) else None


def late_after(day, today, days):
    w = days_waiting(day, today)
    return w is not None and w >= int(days)


def damaged_groups(rows, now, days):
    """ST6: lots still waiting for the owner's decision more than `days` days, by branch (pieces and their value; the value is cost)."""
    now = _dtm(now)
    groups = {}
    for r in rows:
        rec = _dtm(r.get("recorded_on"))
        if not rec or now - rec <= _dt.timedelta(days=int(days)):
            continue
        b = r.get("branch") or None
        g = groups.setdefault(b, {"branch": b, "identity": b or "-", "lots": 0, "qty": 0.0, "value": 0.0, "names": [], "days": 0})
        g["lots"] += 1
        g["qty"] = _money(g["qty"] + _money(r.get("qty")))
        g["value"] = _money(g["value"] + _money(r.get("value")))
        g["names"].append(str(r.get("name")))
        g["days"] = max(g["days"], (now - rec).days)
    return sorted(groups.values(), key=lambda g: g["branch"] or "")


def month_to_close(day):
    """FI9: from day 5 of a month, the month before it (first and last day); None before day 5."""
    day = _d(day)
    if day.day < 5:
        return None
    last = day.replace(day=1) - _dt.timedelta(days=1)
    return last.replace(day=1), last


def waiting_over(created, now, days):
    c = _dtm(created)
    return bool(c) and _dtm(now) - c > _dt.timedelta(days=int(days))


# ---------------------------------------------------------------- T3 step 3 (FI1, FI5)
def drawer_headline(diff, repeated):
    d = round(float(diff or 0), 2)
    if d < 0:
        return clean_text(f"عجز في الدرج عند القفل: {abs(d):g}" + ("، تاني عجز الأسبوع ده" if repeated else ""))
    return clean_text(f"زيادة في الدرج عند القفل: {d:g}")


def forecast_severity(f, today):
    """FI5: the forecast goes under the owner's limit inside 30 days (High), inside 7 days (Critical); None when it stays above."""
    if not f or not f.get("below") or not f.get("first_below"):
        return None
    left = (_d(f["first_below"]) - _d(today)).days
    return "Critical" if left <= 7 else "High"


# ---------------------------------------------------------------- T3 step 4 (PU1, FI7)
def reorder_groups(lines, drafts):
    """PU1: F22's lines at their reorder point (the goods run out before an order can arrive), by supplier: how many items, the fewest days of
    cover left, the suggested order value (cost), and the PARIS drafts already waiting for that supplier. High under 7 days."""
    groups = {}
    for x in lines:
        if not x.get("at_reorder_point"):
            continue
        sup = x.get("supplier") or None
        g = groups.setdefault(sup, {"supplier": sup, "identity": sup or "-", "items": 0, "min_days": None, "value": 0.0, "codes": [],
                                    "drafts": len((drafts or {}).get(sup) or [])})
        vel = float(x.get("velocity") or 0)
        avail = max(0.0, float(x.get("available") or 0))
        days = int(avail / (vel / 7.0)) if vel > 0 else (0 if avail <= 0 else None)
        g["items"] += 1
        g["value"] = _money(g["value"] + _money(x.get("amount")))
        g["codes"].append(str(x.get("item_code")))
        if days is not None and (g["min_days"] is None or days < g["min_days"]):
            g["min_days"] = days
    for g in groups.values():
        g["severity"] = "High" if g["min_days"] is not None and g["min_days"] < 7 else "Medium"
    return sorted(groups.values(), key=lambda g: g["supplier"] or "")


def last_week_ref(day):
    return _d(day) - _dt.timedelta(days=7)


def _month_span(first):
    nxt = (first.replace(day=28) + _dt.timedelta(days=4)).replace(day=1)
    return first, nxt - _dt.timedelta(days=1)


def months_to_check(day, started_on, back=3):
    """FI9 (review High): every month still to be closed, oldest first: the `back` months before this one, not before the month the team was
    switched on; the month just ended counts from day 5 only. An older month is checked on every day, so its card never closes while open."""
    day = _d(day)
    this_first = day.replace(day=1)
    start = _d(started_on).replace(day=1) if started_on else None
    out, first = [], this_first
    for _i in range(int(back)):
        first = (first - _dt.timedelta(days=1)).replace(day=1)
        if start and first < start:
            break
        out.append(_month_span(first))
    out.reverse()
    if out and day.day < 5 and out[-1][0] == (this_first - _dt.timedelta(days=1)).replace(day=1):
        out = out[:-1]
    return out


# ---------------------------------------------------------------- FI8
def month_to_date(day):
    day = _d(day)
    return day.replace(day=1), day


def same_days_last_month(day):
    """The first day of last month to the same day of the month (its last day when last month is shorter)."""
    day = _d(day)
    first, last = _month_span((day.replace(day=1) - _dt.timedelta(days=1)).replace(day=1))
    return first, min(last, first.replace(day=min(day.day, last.day)))


def expense_rise(cur, prev):
    """FI8: the percent above last month when the branch spent more than 125% of it by the same day; None otherwise (or with no last month)."""
    cur, prev = _money(cur), _money(prev)
    if prev <= 0 or cur <= 1.25 * prev + 1e-9:
        return None
    return round((cur / prev - 1) * 100, 1)


# ================================================================ T4: the morning message and the urgent notices (design 2.9), queued only
SHORT_AR = {"exec": "التنفيذي", "sales": "المبيعات", "stock": "المخزن", "finance": "الحسابات", "purchasing": "المشتريات", "production": "الإنتاج",
            "hr": "الموظفين", "customers": "العملاء", "marketing": "التسويق", "risk": "المخاطر", "strategy": "التوسع"}
MSG_MAX = 1000                 # the queue cuts there: under it, drop cards from the end, never cut a line
MSG_TOP = 3
PER_MANAGER = 2
URGENT_HOURS = 6
MORNING_EXPIRES = 22 * 60
MSG_KINDS = ("morning", "urgent", "merged", "stock", "closing")
PUSH_AR = {"urgent": "فريقك: حاجة عاجلة محتاجاك", "cards": "فريقك راجع: في حاجات محتاجاك", "all_clear": "فريقك راجع: كله تمام",
           "closing": "فريقك: اليوم اتقفل، افتح البرنامج",
           "doubt": "فريقك راجع، وفي حاجة ما قدرش يراجعها"}
GREETING_AR = "صباح الخير، فريقك راجع امبارح."
COST_LINE_AR = "حاجة عن التكلفة، على الشاشة"


def in_quiet(settings, now):
    """Quiet hours [start, end) in whole hours; start == end means none; start > end runs across midnight."""
    s, e = int(settings["team_quiet_start"]), int(settings["team_quiet_end"])
    if s == e:
        return False
    h = now.hour
    return s <= h < e if s < e else (h >= s or h < e)


def counts_in_cap(card):
    """The cap counts High and Critical notices; a stocktake difference goes out on its own, outside it."""
    return card.get("check_id") != "ST1"


def urgent_decision(card, settings, now, sent_today):
    """send / held (waits for the morning message) / merged (one message for the rest of the day) / none (morning message only).
    ST1: at once, outside the cap; in quiet hours held, never dropped. Critical: always at once (it is never pushed out, cap or quiet hours).
    High: at once in the day while the cap is free, then merged; in quiet hours held. Lower severities wait for the morning."""
    sev = card.get("severity")
    if not int(settings["team_urgent_on"]):
        return "held"                      # urgent off: the sweep does not run; everything waits for the morning message
    if sev == "Critical":
        return "send"
    if card.get("check_id") == "ST1":
        return "held" if (in_quiet(settings, now) or not int(settings["team_urgent_on"])) else "send"
    if sev != "High":
        return "none"
    if in_quiet(settings, now) or not int(settings["team_urgent_on"]):
        return "held"
    return "send" if int(sent_today) < int(settings["team_urgent_cap"]) else "merged"


def pick_for_message(cards, top=MSG_TOP):
    """(shown, rest count): the ranked cards, at most PER_MANAGER from one manager; Critical and ST1 are never pushed out (past `top` too)."""
    ranked = sorted(cards, key=lambda c: (_rank_key(c), str(c.get("name") or c.get("headline"))))    # rank_cards' order, ties by name
    must = [c for c in ranked if c.get("severity") == "Critical" or c.get("check_id") == "ST1"]
    shown, per = list(must), {}
    for c in must:
        per[c.get("manager")] = per.get(c.get("manager"), 0) + 1
    for c in ranked:
        if len(shown) >= top or c in must:
            continue
        m = c.get("manager")
        if per.get(m, 0) >= PER_MANAGER:
            continue
        per[m] = per.get(m, 0) + 1
        shown.append(c)
    shown = sorted(shown, key=lambda c: (_rank_key(c), str(c.get("name") or c.get("headline"))))
    return shown, len(cards) - len(shown)


def _rank_key(c):
    return (-(rank(c.get("severity")) == 4), -(c.get("check_id") == "ST1"), -rank(c.get("severity")), -float(c.get("amount") or 0),
            -float(c.get("age") or 0), str(c.get("check_id")))


_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_PHONE = re.compile(r"(?:\d[ \-./]{0,2}){8,}\d")     # 9 digits or more with separators (a mobile, 02 and a landline)
_LANDLINE = re.compile(r"\d{8,}")                    # 8 digits together (a landline without its code)
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


def forbidden(text, names=()):
    """What makes a text unfit to leave the program as it is: a phone (9 digits or more, Arabic or Latin, spaces and dashes allowed; amounts are
    written 1,234,567 and dates 2026-12-23), an e-mail address, or one of `names` (customers and suppliers). None when clean."""
    t = (text or "").translate(_ARABIC_DIGITS)
    t = re.sub(r"[()\u060c\u066b\u066c]", " ", t)       # brackets and the Arabic comma and separators split digits like spaces
    if _PHONE.search(t) or _LANDLINE.search(t):
        return "phone"
    if _EMAIL.search(t):
        return "email"
    low = t.lower()
    for n in names or ():
        n = " ".join(str(n or "").split()).lower()
        if len(n) >= 3 and n in low:
            return "name"
    return None


_F20_VALUE = (re.compile(r"^(• بضاعة راكدة: \d[\d,]* صنف)(?: بقيمة .*| \(القيمة غير متاحة\))?$"),
              re.compile(r"^(• جرد ينتظر قرارك: \d[\d,]*)(?: \(.*\))?$"))


def strip_f20_values(text):
    """Level (a): the dead-stock and stocktake VALUE parts of the F20 text come from purchase cost and are dropped (the counts stay)."""
    out = []
    for line in (text or "").split("\n"):
        for rx in _F20_VALUE:
            m = rx.match(line)
            if m:
                line = m.group(1)
                break
        out.append(line)
    return "\n".join(out)


def _fig_text(f):
    v = f.get("value")
    if isinstance(v, (int, float)):
        v = f"{v:,.2f}".rstrip("0").rstrip(".")
    return f"{clean_text(f.get('label'), 30)} {v}"


def card_line(i, c, level):
    """One line: number, «عاجل،» for High and Critical, the manager, the headline. Level (a): a card whose mere existence reveals cost says so
    without its headline, and no figure; level (b): the first two figures too, cost included."""
    head = f"{i}. " if i else ""
    urgent = "عاجل، " if rank(c.get("severity")) >= 3 else ""
    who = SHORT_AR.get(c.get("manager"), "")
    if int(level) == 1 and c.get("is_cost"):
        return f"{head}{urgent}{who}: {COST_LINE_AR}"
    line = f"{head}{urgent}{who}: {clean_text(c.get('headline'))}"
    if int(level) == 2 and c.get("figures"):
        line += " (" + "، ".join(_fig_text(f) for f in list(c["figures"])[:2]) + ")"
    return line


def _undone(results):
    bad = [r for r in results or () if r.get("outcome") not in ("ok", "cards") or not r.get("complete", True)]
    labels = []
    for r in bad:
        lbl = F20_AR if r.get("check_id") == "F20" else (CHECKS.get(r.get("check_id"), {}).get("label") or str(r.get("check_id")))
        if lbl not in labels:
            labels.append(lbl)
    return labels


def notice_text(kind, state):
    """The notice-only text (c): no figure, manager, branch, person or document."""
    if kind == "closing":
        return PUSH_AR["closing"]
    if kind in ("urgent", "merged", "stock"):
        return PUSH_AR["urgent"]
    return PUSH_AR.get(state, PUSH_AR["cards"])


def push_text(kind, state):
    return notice_text(kind, state)


def _notice(kind, state, reason, shown=(), rest=0):
    return {"text": notice_text(kind, state), "notice_only": True, "reason": reason, "shown": list(shown), "rest": rest, "state": state}


F20_AR = "ملخص الصبح"


def morning_text(f20, cards, results, level=1, names=(), f20_failed=False, f20_refused=False, limit=MSG_MAX, open_count=None):
    """The morning message: greeting, the F20 text (level (a): without its value lines), the top cards, the count of the rest and what could not
    be checked. Under `limit`: cards are dropped from the end and the count corrected; a line is never cut. Forbidden content anywhere, the F20
    text refusing itself, or level (c): the notice-only text, with the reason (the check id, 'f20', 'level' or 'long')."""
    cards = list(cards or ())
    results = list(results or ())
    if f20_failed:                         # the F20 part is missing: say so, and never «كله تمام» (review)
        results.append({"check_id": "F20", "outcome": "failed", "complete": False})
    state = summary(results, max(len(cards), int(open_count or 0)))
    shown, rest = pick_for_message(cards)
    if int(level) == 3:
        return _notice("morning", state, "level", shown, rest)
    if f20_refused:
        return _notice("morning", state, "f20", shown, rest)
    f20 = None if f20_failed else f20
    if f20 and forbidden(f20, names):
        return _notice("morning", state, "f20", shown, rest)
    for c in shown:
        if forbidden(card_line(0, c, level) + " " + str(c.get("headline") or ""), names):     # the raw headline too: cleaning may hide part of it
            return _notice("morning", state, c.get("check_id"), shown, rest)
    part20 = (strip_f20_values(f20) if int(level) == 1 else f20) if f20 else None
    undone = _undone(results)

    def compose(shown, rest, undone):
        lines = [GREETING_AR]
        if part20:
            lines += part20.split("\n")
        if shown:
            lines.append(f"محتاجينك في {len(shown)}:")
            lines += [card_line(i, c, level) for i, c in enumerate(shown, 1)]
            if rest:
                lines.append(f"وفي {rest} حاجات أقل أهمية على الشاشة.")
        elif rest:
            lines.append(f"فيه {rest} حاجات على الشاشة.")
        elif state == "all_clear":
            lines.append(ALL_CLEAR_AR)
        if undone:
            shown_u = undone[:3]
            more = len(undone) - len(shown_u)
            lines.append("ما قدرتش أراجع: " + "، ".join(shown_u) + (f" و{more} كمان" if more > 0 else ""))
        return "\n".join(lines)

    text = compose(shown, rest, undone)
    must = sum(1 for c in shown if c.get("severity") == "Critical" or c.get("check_id") == "ST1")
    while len(text) >= limit and len(shown) > max(must, 0):
        shown, rest = shown[:-1], rest + 1
        text = compose(shown, rest, undone)
    if len(text) >= limit and undone:
        undone = undone[:1]
        text = compose(shown, rest, undone)
    if len(text) >= limit:
        return _notice("morning", state, "long", shown, rest)
    return {"text": text, "notice_only": False, "reason": None, "shown": shown, "rest": rest, "state": state}


def urgent_text(c, level=1):
    return card_line(0, c, level)


def merged_text(n):
    return f"وفي {int(n)} حاجات عاجلة تانية النهارده، على الشاشة"


def dedup(kind, *parts):
    return "|".join([kind] + [str(p) for p in parts])


def expires_at(kind, created, day):
    """Urgent, merged and stocktake notices: 6 hours after they were written; the morning message: 22:00 of its day; the closing message: the
    next morning message's time (10:00 the next day)."""
    if kind == "closing":
        d = _d(day) + _dt.timedelta(days=1)
        return _dt.datetime(d.year, d.month, d.day, 10, 0)
    if kind == "morning":
        d = _d(day)
        return _dt.datetime(d.year, d.month, d.day, MORNING_EXPIRES // 60, MORNING_EXPIRES % 60)
    return created + _dt.timedelta(hours=URGENT_HOURS)


def expired(expires, now):
    return now >= expires


# ================================================================ T6 step 1: sales, staff, risk (design 2.4 SA1, HR1, HR2, RI4, RI6)
SALES_WEEKS = 4
SALES_MIN_DAYS = 3
SALES_MIN_AVG = 2000
ATTENDANCE_MIN = 85
TARGET_DAY = 3


def same_weekdays(day, weeks=SALES_WEEKS):
    day = _d(day)
    return [day - _dt.timedelta(days=7 * k) for k in range(1, weeks + 1)]


def sales_drop(net, past):
    """SA1: (severity, average, percent below) when the day's net sales are under 60% (Medium) / 40% (High) of the same weekdays' average, with at
    least 3 of them and an average of 2,000 or more; None otherwise."""
    vals = [float(v) for v in past if v is not None]
    if len(vals) < SALES_MIN_DAYS:
        return None
    avg = round(sum(vals) / len(vals), 2)
    if avg < SALES_MIN_AVG:
        return None
    ratio = float(net or 0) / avg
    if ratio >= 0.6:
        return None
    return ("High" if ratio < 0.4 else "Medium"), avg, round((1 - ratio) * 100, 1)


def sales_drop_headline(net, avg, pct):
    return f"مبيعات الفرع {_money(net):,.0f} بس، أقل من العادي في نفس اليوم بـ {pct:g}%"


def attendance_low(rate):
    return "Medium" if rate is not None and float(rate) < ATTENDANCE_MIN else None


def attendance_headline(rate):
    return f"حضور الفرع الشهر ده {float(rate):g}%"


def targets_missing(day, n):
    """HR2: from day 3 of the month, the salespeople without a target this month (a count; Low)."""
    return "Low" if _d(day).day >= TARGET_DAY and int(n or 0) > 0 else None


def targets_headline(n):
    return f"{int(n)} بياع من غير هدف الشهر ده"


def sync_headline(n):
    return f"{int(n)} مشكلة مزامنة مفتوحة على الكاشير ده بعد ما النت رجع"


RI6_ROUTINE = ("exchange", "stepup_verified", "privileged_login", "credential_self", "return_approval_used")


def exception_counts(rows, labels, owner=None):
    """RI6: (exceptions, refused attempts) among a day's log rows: the events of the owner's exceptions report less the routine ones (an exchange
    at the till, his own second-factor code, a privileged sign-in, an own password change, an approved return executed), and every refused
    attempt; the owner's own rows are left out (review). The card names this subset, not the digest's count of every row."""
    ex = ref = 0
    for r in rows or ():
        if owner and r.get("employee") == owner:
            continue
        e = str(r.get("event") or "")
        if e in RI6_ROUTINE:
            continue
        if e.endswith("_refused"):
            ref += 1
        elif e in labels:
            ex += 1
    return ex, ref


def exceptions_headline(ex, ref):
    parts = []
    if ex:
        parts.append(f"{int(ex)} استثناء")
    if ref:
        parts.append("محاولة واحدة اترفضت" if ref == 1 and not ex else f"{int(ref)} محاولة اترفضت")
    return "امبارح " + " و".join(parts)


# ================================================================ T6 step 2: SA2, RI3 and «one problem, one card» (design 2.4)
DISCOUNT_MIN_PCT = 15
DISCOUNT_MIN_SALES = 2000
RETURN_SINGLE = 1000
RETURN_DAY_COUNT = 5
RETURN_DAY_PCT = 20
OWNERSHIP = ("ST1", "FI1", "FI2", "RI3", "SA2", "RI1", "EX1")
COVERING = {"high_discount": "SA2"}       # an RI1 rule a branch-day card of an owner check holds (many cancels count cancelled sales too: not RI3's)


def discount_share(disc, sales):
    """The day's discounts as a share of the list value (sold + discounted), the way F15 measures an invoice's discount."""
    disc, sales = _money(disc), _money(sales)
    base = sales + disc
    return round(100 * disc / base, 1) if base > 0 else 0.0


def discount_flag(disc, sales):
    disc, sales = _money(disc), _money(sales)
    if sales < DISCOUNT_MIN_SALES or sales + disc <= 0:
        return None
    return "Medium" if 100 * disc / (sales + disc) >= DISCOUNT_MIN_PCT - 1e-9 else None      # the exact share, not the rounded one


def discount_headline(pct, disc):
    return f"خصومات الفرع امبارح {pct:g}% من قيمة البيع ({_money(disc):,.0f})"


def return_single(amount):
    return "High" if abs(_money(amount)) >= RETURN_SINGLE else None


def return_day(count, returned, sales):
    count, returned, sales = int(count or 0), abs(_money(returned)), _money(sales)
    if count >= RETURN_DAY_COUNT or (sales > 0 and 100 * returned / sales >= RETURN_DAY_PCT - 1e-9):
        return "Medium"
    return None


def return_single_headline(amount):
    return f"مرتجع واحد بـ {abs(_money(amount)):,.0f}"


def return_day_headline(count, returned, pct):
    return f"مرتجعات الفرع في اليوم {int(count)} بـ {abs(_money(returned)):,.0f} ({pct:g}% من البيع)"


def ownership_order(ids):
    """The checks in the order that decides who holds a document: ST1, FI1, FI2, RI3, SA2, then RI1, then EX1; the rest after, as they came."""
    ids = list(ids)
    first = [c for c in OWNERSHIP if c in ids]
    return first + [c for c in ids if c not in OWNERSHIP]


def _cost_ok(holder, is_cost):
    return not is_cost or (len(holder) > 2 and bool(holder[2]))        # a cost finding is held only by a cost card (staff review)


def holder_of(rule, branch, day, docs, severity, doc_holders, key_holders, is_cost=False):
    """RI1: the card that already holds this finding, or None. A branch-day rule (an unusual discount) is held by that branch and day's SA2 card;
    any other finding when every one of its documents is the evidence of an owner card. Never by a card of a lower severity (review)."""
    owner = COVERING.get(rule)
    if owner:
        got = key_holders.get((owner, f"{branch}|{day}"))
        if got and rank(got[1]) >= rank(severity) and _cost_ok(got, is_cost):
            return got[0]
    docs = [tuple(d) for d in docs or ()]
    if not docs or any(d not in doc_holders for d in docs):
        return None
    best = max((doc_holders[d] for d in docs), key=lambda h: rank(h[1]))
    return best[0] if rank(best[1]) >= rank(severity) and _cost_ok(best, is_cost) else None


# ================================================================ T7 step 1: customers, strategy, learning mode (design 2.4, 2.13)
LEARNING = tuple(c for c, m in CHECKS.items() if m["learning"])      # cards on the screen only, never in a message or a notice


def late_reservations(rows, today):
    """CU1: open reservations (F21 PARIS Deposit) whose pickup date has passed, by branch: count, deposits held, the oldest date; no name."""
    today = _d(today)
    by = {}
    for r in rows or ():
        p = r.get("pickup_date")
        if not p or not r.get("branch"):
            continue
        try:
            p = _d(p)
        except (TypeError, ValueError):
            p = None
        if p is None or p >= today:
            continue
        g = by.setdefault(r["branch"], {"branch": r["branch"], "count": 0, "deposits": 0.0, "names": [], "oldest": p})
        g["count"] += 1
        g["deposits"] = round(g["deposits"] + _money(r.get("deposit_amount")), 2)
        g["names"].append(r.get("name"))
        g["oldest"] = min(g["oldest"], p)
    return [dict(g, names=sorted(g["names"])) for _b, g in sorted(by.items())]


def reservations_headline(n, deposits):
    return f"{int(n)} حجز عدى معاد استلامه، وعليهم عربون {_money(deposits):,.0f}"


def rank_moves(rank, prev_rank):
    """SG1: (branches that rose, branches that fell) between last month and the month before (F33 positions)."""
    up, down = [], []
    for b in sorted(rank or {}):
        p = (prev_rank or {}).get(b)
        if not p:
            continue
        if rank[b]["position"] < p["position"]:
            up.append(b)
        elif rank[b]["position"] > p["position"]:
            down.append(b)
    return up, down


def _branches_ar(n, verb_one, verb_many):
    return f"فرع {verb_one}" if n == 1 else f"{int(n)} فروع {verb_many}"


def rank_headline(up, down, month):
    parts = []
    if up:
        parts.append(_branches_ar(up, "طلع", "طلعت"))
    if down:
        parts.append(_branches_ar(down, "نزل", "نزلت"))
    return f"ترتيب الفروع شهر {month}: " + " و".join(parts)


def catch_up_due(when, day, last_good):
    """A weekly / monthly check missed on its day runs on the next round: due when it has had no good run since its period began (the 1st of
    the month; the last Saturday), whatever ran before (a tap on «شغّلهم دلوقتي» included). Review of T7: a run 31 days back could slip weeks."""
    day = _d(day)
    start = day.replace(day=1) if when == "M" else day - _dt.timedelta(days=(day.weekday() - 5) % 7)
    if last_good is None:
        return True
    last = last_good.date() if isinstance(last_good, _dt.datetime) else _d(last_good)
    return last < start


def without_learning(results):
    """The results that speak for the day: a learning check's (T7) never decides «كله تمام» nor goes on the «ما قدرتش أراجع» line."""
    return [r for r in results or () if r.get("check_id") not in LEARNING]


# ================================================================ T6 step 3: the staff view (design 2.7)
DAILY = ("daily_report", "RPT-DAILY-VIEW")
# the source action a staff reader must also hold for the card's branch (design 2.4 "Needs"); None = no source screen of its own (P cards stay
# hidden from the person they are about). Owner-only and learning checks are absent: never shown to staff.
STAFF_SOURCE = {
    "EX2": None, "SA1": DAILY, "SA2": DAILY, "SA3": ("sales_team", "SALES-REPORT"),
    "ST1": ("stocktake", "STK-REVIEW"), "ST2": ("dead_stock", "DSA-VIEW"), "ST3": ("transfer_suggest", "TRS-VIEW"), "ST4": None, "ST5": None,
    "ST6": ("damaged", "DMG-VIEW"), "FI1": DAILY, "FI2": ("cash_handover", "HO-VIEW"), "FI3": ("cheques", "CHQ-VIEW"), "FI4": ("overdue", "OVD-VIEW"),
    "FI6": ("obligations", "OBL-VIEW"), "FI8": ("expenses", "EXP-REPORT"), "PU1": ("auto_po", "APO-VIEW"), "PU3": ("supplier_watch", "SUP-ALERT-VIEW"),
    "PU4": ("auto_po", "APO-VIEW"), "HR1": ("attendance", "ATT-REPORT"), "HR2": ("sales_team", "SALES-REPORT"), "HR3": ("advances", "ADV-VIEW"),
    "CU1": ("deposits", "DEP-VIEW"), "MK2": ("online_orders", "OO-COD-VIEW"), "RI1": ("anomaly", "ANM-VIEW"), "RI3": DAILY, "RI4": None,
}
STAFF_FIELDS = ("name", "check_id", "manager", "branch", "severity", "headline", "state", "quantity", "unit", "last_seen", "last_change")
BLIND_NOTE_AR = "افتحها بعد قفل الوردية"
STAFF_STOCK = ("ST1", "ST2", "ST3", "ST4", "ST5", "ST6")     # stock quantities: hidden from a named counter of an open count of that branch


def staff_may_see(card, user, branches, people=()):
    """Fixed for every reader but the owner, whatever a rule says: a card of one of his branches, of a check staff may read, whose existence does
    not reveal cost, and not about him."""
    cid = card.get("check_id")
    if cid not in STAFF_SOURCE or CHECKS.get(cid, {}).get("owner_only") or CHECKS.get(cid, {}).get("learning"):
        return False
    if not card.get("branch") or card["branch"] not in set(branches or ()):
        return False
    if int(card.get("is_cost") or 0):
        return False
    me = str(user or "").strip().casefold()
    return me not in {str(p or "").strip().casefold() for p in people or ()}     # people rows can carry typed ids: never compared with ==


def staff_card(row):
    """The allow-list a staff reader gets: no amount, no people, no cost figure; the route as its fixed path."""
    import json as _json

    out = {k: row.get(k) for k in STAFF_FIELDS}
    try:
        figs = _json.loads(row.get("figures") or "[]")
    except ValueError:
        figs = []
    out["figures"] = [{"label": f.get("label"), "value": f.get("value")} for f in figs if isinstance(f, dict) and not f.get("cost")]
    try:
        ev = _json.loads(row.get("evidence") or "[]")
    except ValueError:
        ev = []
    out["evidence"] = [{"doctype": e.get("doctype"), "name": e.get("name")} for e in ev if isinstance(e, dict)
                       and (e.get("doctype") != "PARIS Anomaly" or row.get("check_id") == "RI1")]     # a held anomaly needs ANM-VIEW (RI1's)
    out["route"] = route(row.get("route"))
    out["label"] = CHECKS.get(row.get("check_id"), {}).get("label")
    out["manager_label"] = dict(MANAGERS).get(row.get("manager"))
    return out


# ================================================================ D-142 (the owner's decision 3, 23 Dec 2026): the message after the branches close
CLOSING_DEADLINE = 23 * 60 + 30     # rule picked by the Duet thread, his to change: every branch that sold has closed, or 23:30 at the latest
CLOSING_EARLIEST = 12 * 60
CLOSING_AR = "اليوم اتقفل."
CLOSING_QUIET_AR = "ومفيش حاجة جديدة محتاجاك النهارده."


def closing_due(now, sold, closed):
    """True once every branch that sold today has its closing (none sold: only at the deadline), and at 23:30 at the latest; never before noon."""
    m = now.hour * 60 + now.minute
    if m < CLOSING_EARLIEST:
        return False
    if m >= CLOSING_DEADLINE:
        return True
    return bool(sold) and set(sold) <= set(closed)


def closing_text(new_open, cards, not_closed, level=1, names=()):
    """The closing message: the day is closed, how many new things of today still wait for him (the top ones at the owner's text level), and the
    branches that did not close. Level (c), or a forbidden detail: the notice-only text."""
    if int(level) == 3:
        return {"text": PUSH_AR["closing"], "notice_only": True, "reason": "level"}
    lines = [CLOSING_AR]
    shown, _rest = pick_for_message(list(cards or ()))
    if new_open:
        lines.append(f"اتفتح النهارده {int(new_open)} حاجات جديدة لسه مستنياك.")
        lines += [card_line(i, c, level) for i, c in enumerate(shown, 1)]
    else:
        lines.append(CLOSING_QUIET_AR)
    if not_closed:
        nc = list(not_closed)
        lines.append("ما قفلش لسه: " + "، ".join(nc[:4]) + (f" و{len(nc) - 4} كمان" if len(nc) > 4 else ""))
    text = "\n".join(lines)
    if forbidden(text, names) or len(text) >= MSG_MAX:
        return {"text": PUSH_AR["closing"], "notice_only": True, "reason": "forbidden" if forbidden(text, names) else "long"}
    return {"text": text, "notice_only": False, "reason": None}
