"""TEAM-1 «فريقك» (owner 23 Dec 2026; design paris-erp/management-team-design.md), the pure part: no Frappe.
The managers, the owner's limits (28 Nov, choice 5), the card key, the life of a card, when to tell him again, the ranking of the top cards,
and the team's state of the day («كله تمام» only when every check ran complete)."""
import hashlib
import re

SEVERITIES = ("Low", "Medium", "High", "Critical")
STATES = ("new", "seen", "mine", "snoozed", "dismissed", "wrong", "closed")
OPEN_STATES = ("new", "seen", "mine", "snoozed")

# the eleven managers; `checks` lists what is built (step 1: executive, stock, risk); learning = choice 6 «تحت التدريب»
MANAGERS = (
    {"id": "executive", "name_ar": "المدير التنفيذي", "checks": ("EX1", "EX2")},
    {"id": "sales", "name_ar": "مدير المبيعات", "checks": ("SA1", "SA2")},
    {"id": "stock", "name_ar": "مدير المخزن", "checks": ("ST1", "ST2", "ST3", "ST4", "ST5", "ST6")},
    {"id": "accounts", "name_ar": "مدير الحسابات", "checks": ("FI1", "FI2", "FI3", "FI4", "FI6", "FI7", "FI9")},
    {"id": "purchasing", "name_ar": "مدير المشتريات", "checks": ("PU1", "PU2", "PU3", "PU4")},
    {"id": "production", "name_ar": "مدير الإنتاج", "checks": (), "waiting": "مستني نسخة المصنع"},
    {"id": "staff", "name_ar": "مدير الموظفين", "checks": ("HR1",)},
    {"id": "customers", "name_ar": "مدير العملاء", "checks": ("CU1",), "learning": True},
    {"id": "marketing", "name_ar": "مدير التسويق", "checks": (), "learning": True},
    {"id": "risk", "name_ar": "مدير المخاطر", "checks": ("RI1", "RI3", "RI4", "RI5")},
    {"id": "growth", "name_ar": "مدير التوسع", "checks": (), "learning": True},
)
MANAGER_OF = {c: m["id"] for m in MANAGERS for c in m["checks"]}
LEARNING_MANAGERS = {m["id"] for m in MANAGERS if m.get("learning")}      # choice 6 «تحت التدريب»: their cards are shown, never sent or counted
# checks whose card can never be dismissed, snoozed or called wrong, and that a person never closes by hand
NO_DISMISS = {"ST1", "RI5"}
CLOSES_ONLY_BY_ITSELF = {"ST1"}

# checks that run once a week (Saturday's round), or whenever he presses «راجع دلوقتي»
WEEKLY = {"ST2", "ST3", "HR1", "FI7"}
SATURDAY = 5          # Python's weekday(): Monday is 0
# an F15 rule whose problem has its own check: once that check is built, RI1 leaves the rule to it (one problem, one card)
COVERED_BY = {"cash_diff_repeat": "FI1"}          # high_discount stays RI1's (one invoice); only a branch day SA2 raised is left out
NO_ORIGINAL = "without an original invoice"      # the F15 finding's own words (anomaly_logic.return_no_original)
BACKUP_LATE_HOURS = 26                            # as the backup screen (backup_logic.is_late)
RI1_HIGH = {"price_edited", "after_close"}


SALES_MIN_AVG, SALES_MIN_DAYS, SALES_DROP = 2000, 3, ((40, "High"), (60, "Medium"))
DISCOUNT_PCT, DISCOUNT_MIN_SALES = 15, 2000
ATTENDANCE_MIN, ATTENDANCE_MIN_DAYS = 85, 3       # HR1: a branch's attendance this month, read once a week from the 3rd day
MONTH_CLOSE_DAY = 5                               # FI9: last month still open from the 5th


def attendance_severity(rate):
    """HR1: a branch whose staff came on under 85 % of their scheduled days this month (None = no scheduled day, no card)."""
    if rate is None:
        return None
    return "Medium" if float(rate) < ATTENDANCE_MIN else None


def attendance_window(today):
    """HR1: (first day of the month, yesterday), or None before the month has three past days (a week's first days say nothing)."""
    import datetime as _dt
    first = today.replace(day=1)
    end = today - _dt.timedelta(days=1)
    if end < first or (end - first).days + 1 < ATTENDANCE_MIN_DAYS:
        return None
    return first, end


RUNOUT_HIGH_DAYS = 7          # PU1: High when an item runs out within a week
DEAD_TOP = 5                  # ST2: the models named on the card


def runout_days(available, velocity):
    """PU1: days until an item's stock runs out at its weekly sales (None when nothing sells: it never runs out)."""
    v = float(velocity or 0)
    if v <= 0:
        return None
    return max(0, int(float(available or 0) * 7 / v))


RUNOUT_KEEP_DAYS = 7          # PU1 (review 8 #3): an open card stays while short of the lead days plus a week (no close and reopen at the line)


def runout_by_supplier(lines, keep=()):
    """PU1: the purchase suggestions' lines that run out before a new order could arrive (days left under the supplier's lead days) and that
    need ordering, grouped per supplier: {supplier: {"items", "min_days", "amount"}} (a line with no supplier is the screen's own warning).
    keep: suppliers whose card is open; their lines count up to the lead days plus a week."""
    keep = set(keep or ())
    out = {}
    for x in lines or []:
        if not x.get("supplier") or float(x.get("suggested") or 0) <= 0:
            continue
        d = runout_days(x.get("available"), x.get("velocity"))
        limit = int(x.get("lead_days") or 0) + (RUNOUT_KEEP_DAYS if x["supplier"] in keep else 0)
        if d is None or d >= limit:
            continue
        g = out.setdefault(x["supplier"], {"items": 0, "min_days": d, "amount": 0.0})
        g["items"] += 1
        g["min_days"] = min(g["min_days"], d)
        g["amount"] = round(g["amount"] + float(x.get("amount") or 0), 2)
    return out


def runout_text(min_days):
    return "فيه صنف خلص خلاص" if int(min_days) <= 0 else f"أقربهم بعد {int(min_days)} يوم"


def runout_severity(min_days):
    return "High" if int(min_days) < RUNOUT_HIGH_DAYS else "Medium"


def dead_by_branch(rows, marked=()):
    """ST2: the dead stock screen's branch rows (one per item and branch; the chain rows left out), per branch: {branch: {"items" (items, not
    models), "qty", "top": 5 models by pieces, "planned": items he already marked this week}}. A branch where every item is planned has no card."""
    marked = set(marked or ())
    out, planned = {}, {}
    for r in rows or []:
        if r.get("chain") or not r.get("branch"):
            continue
        if (r["branch"], r.get("item_code")) in marked:
            planned[r["branch"]] = planned.get(r["branch"], 0) + 1
            continue
        g = out.setdefault(r["branch"], {"items": 0, "qty": 0.0, "_m": {}})
        g["items"] += 1
        g["qty"] += float(r.get("qty") or 0)
        m = str(r.get("model") or r.get("item_code") or "")
        g["_m"][m] = g["_m"].get(m, 0.0) + float(r.get("qty") or 0)
    for b, g in out.items():
        g["top"] = [m for m, _q in sorted(g.pop("_m").items(), key=lambda kv: (-kv[1], kv[0]))[:DEAD_TOP]]
        g["qty"] = round(g["qty"], 2)
        g["planned"] = planned.get(b, 0)
    return out


def prev_month(month):
    y, m = int(month[:4]), int(month[5:7])
    y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return f"{y:04d}-{m:02d}"


MONTHS_BACK = 12


def months_to_close(today, started_on):
    """FI9 (review 7 #1): every month that should be closed by now, oldest first: last month from the 5th (before the 5th, the month before it),
    back to the month before the team was switched on (the one due at switch-on), at most 12 months back."""
    last = prev_month(f"{today.year:04d}-{today.month:02d}")
    if today.day < MONTH_CLOSE_DAY:
        last = prev_month(last)
    first = last
    for _ in range(MONTHS_BACK - 1):
        first = prev_month(first)
    if started_on:
        since = prev_month(f"{started_on.year:04d}-{started_on.month:02d}")
        first = max(first, since)
    out, m = [], last
    while m >= first:
        out.append(m)
        m = prev_month(m)
    return sorted(out)


def sales_drop_severity(net, past):
    """SA1: yesterday's net sales against the same weekday of the weeks before (days with no sale are not counted as days sold)."""
    sold = [float(x) for x in past if float(x or 0) > 0]
    if len(sold) < SALES_MIN_DAYS:
        return None
    avg = sum(sold) / len(sold)
    if avg < SALES_MIN_AVG:
        return None
    pct = float(net or 0) * 100 / avg
    for lim, sev in SALES_DROP:
        if pct < lim:
            return sev
    return None


def discount_pct(discount, sales):
    gross = float(sales or 0) + float(discount or 0)
    return round(float(discount or 0) * 100 / gross, 1) if gross > 0 else 0.0


def discount_severity(discount, sales):
    """SA2: a branch day's discounts as a share of what was sold before them (D1: 15 % with sales of 2,000 or more)."""
    if float(sales or 0) < DISCOUNT_MIN_SALES:
        return None
    return "Medium" if discount_pct(discount, sales) >= DISCOUNT_PCT else None


def due(check_id, weekday, kind, weekly_day=SATURDAY):
    return check_id not in WEEKLY or kind == "now" or int(weekday) == int(weekly_day)


def ri1_rules(rules, built):
    return [r for r in rules if COVERED_BY.get(r) not in set(built)]


def ri1_severity(rule, evidences=()):
    if rule in RI1_HIGH:
        return "High"
    if rule == "return_no_original" and any(NO_ORIGINAL in str(e or "") for e in evidences):
        return "High"
    return "Medium"


def backup_cards(paris_on, last_success, now, failed_after, files_state):
    """RI5's backup cards as (subject, headline). With PARIS backup on, its own record decides (the newest successful run, late after 26 h,
    and the runs that failed after it); with it off, the backup files the owner home reads."""
    out = []
    if paris_on:
        if last_success is None:
            out.append(("backup_age", "مفيش نسخة احتياطية سليمة خالص"))
        elif (now - last_success).total_seconds() > BACKUP_LATE_HOURS * 3600:
            out.append(("backup_age", f"آخر نسخة احتياطية سليمة من {int((now - last_success).total_seconds() // 3600)} ساعة"))
        if failed_after:
            out.append(("backup_failed", f"{int(failed_after)} محاولة نسخ احتياطي فشلت" + (" بعد آخر نسخة سليمة" if last_success else "")))
        return out
    st = files_state or {}
    if not st.get("ok"):
        out.append(("backup_age", "مفيش نسخة احتياطية خالص" if st.get("age_h") is None else f"آخر نسخة احتياطية من {int(st['age_h'])} ساعة"))
    return out


# the owner's limits approved in principle on 28 Nov (D1); he changes them later from the settings
DRAWER_SHORT = ((500, "Critical"), (200, "High"), (20, "Medium"))
DRAWER_OVER = 50
RETURN_ONE = 1000
DAY_RETURNS_COUNT, DAY_RETURNS_PCT = 5, 20
APPROVAL_HOURS = ((72, "High"), (24, "Medium"))


def _r(x):
    return round(float(x or 0) + 1e-9, 2)


def drawer_severity(diff):
    """A drawer difference at closing: short (negative) 20 / 200 / 500, over 50."""
    d = _r(diff)
    if d < 0:
        for lim, sev in DRAWER_SHORT:
            if -d >= lim:
                return sev
        return None
    return "Low" if d >= DRAWER_OVER else None


def return_severity(amount):
    return "High" if _r(amount) >= RETURN_ONE else None


def day_returns_severity(returns, sales_count, returns_value, sales_value):
    if int(returns or 0) >= DAY_RETURNS_COUNT:
        return "Medium"
    if float(sales_value or 0) > 0 and 100.0 * float(returns_value or 0) / float(sales_value) >= DAY_RETURNS_PCT:
        return "Medium"
    return None


def approval_severity(age_hours):
    for lim, sev in APPROVAL_HOURS:
        if float(age_hours or 0) >= lim:
            return sev
    return None


def card_key(check_id, company, branch, subject, period):
    raw = "|".join(str(x or "") for x in (check_id, company, branch, subject, period))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def open_key(kind, key, closed):
    """One-off facts keep their key for good (a closed fact never comes back); a standing problem frees it once closed (it may open again)."""
    if kind == "O":
        return key
    return None if closed else key


_CHANGES = {
    "new": {"seen", "mine", "snoozed", "dismissed", "wrong", "closed"},
    "seen": {"mine", "snoozed", "dismissed", "wrong", "closed"},
    "mine": {"snoozed", "closed", "seen"},
    "snoozed": {"seen", "mine", "closed"},
    "dismissed": set(),
    "wrong": set(),
    "closed": set(),
}


def can_change(old, new, check_id):
    if new not in _CHANGES.get(old, set()):
        return False
    if check_id in NO_DISMISS and new in ("snoozed", "dismissed", "wrong"):
        return False
    if check_id in CLOSES_ONLY_BY_ITSELF and new == "closed":
        return False
    return True


def tell_again(sent_sev, sent_amount, sent_qty, new_sev, new_amount, new_qty):
    """A card already told is told again only when it grew: a higher severity, or the amount up 25 % and 50 EGP, or the count up 25 % and 3
    (compared with what was SENT, so slow growth is not lost)."""
    if SEVERITIES.index(new_sev or "Low") > SEVERITIES.index(sent_sev or "Low"):
        return True
    if sent_amount is not None and new_amount is not None:
        a, b = float(sent_amount), float(new_amount)
        if b - a >= 50 and (a <= 0 or (b - a) / a >= 0.25):
            return True
    if sent_qty is not None and new_qty is not None:
        a, b = float(sent_qty), float(new_qty)
        if b - a >= 3 and (a <= 0 or (b - a) / a >= 0.25):
            return True
    return False


def _rank_key(c):
    sev = SEVERITIES.index(c.get("severity") or "Low")
    return (0 if c.get("severity") == "Critical" else 1, 0 if c.get("check_id") == "ST1" else 1, -sev, -float(c.get("amount") or 0),
            str(c.get("first_seen") or ""), str(c.get("name") or ""))


def rank(cards, limit, per_manager=2):
    """The top cards: Critical, then stocktake differences, then severity, amount, age; for the morning message at most 2 from one manager
    (Critical and ST1 excepted). The screen passes per_manager=None: it always has every card."""
    out, per = [], {}
    for c in sorted(cards or [], key=_rank_key):
        special = c.get("severity") == "Critical" or c.get("check_id") == "ST1"
        m = c.get("manager")
        if per_manager is not None and not special and per.get(m, 0) >= per_manager:
            continue
        if not special:
            per[m] = per.get(m, 0) + 1
        out.append(c)
        if len(out) >= limit:
            break
    return out


def team_state(results, open_cards):
    """needs_you: cards are open; all_fine: nothing open AND every check ran ok and complete; else could_not_check (never «كله تمام»)."""
    if open_cards:
        return "needs_you"
    if results and all(r.get("outcome") == "ok" and r.get("complete") for r in results):
        return "all_fine"
    return "could_not_check"


STATE_AR = {"needs_you": "محتاجينك", "all_fine": "كله تمام", "could_not_check": "في حاجة ما قدرناش نراجعها"}
OUTCOME_AR = {"ok": "كله تمام", "cards": "عنده حاجة ليك", "incomplete": "بياناتي ناقصة", "failed": "ما قدرتش أراجع",
              "not_installed": "الميزة مش موجودة", "off": "مقفول"}

_TAGS = re.compile(r"<[^>]*>")
_LINKS = re.compile(r"(https?://|www\.)\S*", re.I)


def safe_name(text, limit=60):
    """A name from the data (an item, a branch, a person) as plain text: no markup, no link, one line, short."""
    s = _LINKS.sub("", _TAGS.sub("", str(text or "")))
    s = " ".join(s.replace("<", " ").replace(">", " ").split())
    return s[:limit]


# ---------------------------------------------------------------- the morning message and the urgent rule (design 2.9, T4), text only
MESSAGE_MAX = 1000            # the queue cuts there: cards are dropped from the end, never a line cut
MESSAGE_TOP = 3
HEADLINE_MAX = 200            # a longer headline is never cut: that card stays on the screen and is counted
URGENT_CAP = 5                # High and Critical: 5 a day alone, then ONE merged message, then the morning message
QUIET_FROM, QUIET_TO = 0, 8 * 60
NOTICE_TEXT = "فريقك راجع. افتح البرنامج تشوف التفاصيل."
COST_CHECKS = {"PU2", "FI7", "PU5"}           # the design's "$" cards: their own words are cost, never in a message at level (a)
COST_LINE = "في حاجة عن الأسعار والتكلفة، شوفها على الشاشة"
# cards whose headline names a supplier: a fixed line in the message (a name in a message makes it the notice text)
MESSAGE_LINES = {"PU1": "أصناف هتخلص قبل ما الطلبية توصل", "PU3": "مرتجع لمورد لسه مستني إشعار الخصم", "PU4": "طلب شراء مستني موافقتك"}
F20_CUT_LINE = "الملخص كامل على الشاشة."
F20_EMPTY = "لا توجد أرقام متاحة"
PUSH_TEXTS = {"urgent": "فريقك: حاجة عاجلة محتاجاك", "cards": "فريقك راجع: في حاجات محتاجاك", "all_fine": "فريقك راجع: كله تمام",
              "could_not_check": "فريقك راجع، وفي حاجة ما قدرش يراجعها"}
MANAGER_AR = {m["id"]: m["name_ar"] for m in MANAGERS}
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_DIGIT_GAP = re.compile(r"(?<=\d)[ \-\u2013.](?=\d)")
_LONG_NUMBER = re.compile(r"\d{7,}")
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


def _minutes(hm):
    try:
        h, m = str(hm).strip().split(":")[:2]
        return int(h) * 60 + int(m)
    except (ValueError, TypeError):
        return None


def is_quiet(hm):
    m = _minutes(hm)
    return m is not None and QUIET_FROM <= m < QUIET_TO


def urgent_decision(card, hm, sent_today, merged_sent=False):
    """send / merge / morning. ST1 goes as soon as a count is submitted, outside the cap, and waits for the morning message at night; High and
    Critical go alone up to 5 a day, the sixth starts ONE merged message, the rest wait for the morning message; at night only Critical goes."""
    if card.get("check_id") == "ST1":
        return "morning" if is_quiet(hm) else "send"
    sev = card.get("severity")
    if sev not in ("High", "Critical"):
        return "morning"
    if is_quiet(hm) and sev != "Critical":
        return "morning"
    if int(sent_today or 0) < URGENT_CAP:
        return "send"
    return "morning" if merged_sent else "merge"


def has_forbidden(text, names=()):
    """'phone' (7 digits or more, Arabic, Persian or Latin, also split by spaces or dashes; dates and amounts written 1,234,567 pass), 'email',
    'name' (a known person's or supplier's name, as a whole word), or False."""
    t = _ISO_DATE.sub(" ", str(text or "").translate(_ARABIC_DIGITS))
    if _LONG_NUMBER.search(_DIGIT_GAP.sub("", t)):
        return "phone"
    if _EMAIL.search(t):
        return "email"
    low = t.lower()
    for n in names or ():
        n = str(n or "").strip().lower()
        if len(n) >= 3 and re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", low):
            return "name"
    return False


def _card_line(i, c):
    urgent = "عاجل، " if c.get("severity") in ("High", "Critical") else ""
    cid = c.get("check_id")
    words = COST_LINE if cid in COST_CHECKS else MESSAGE_LINES.get(cid) or str(c.get("headline") or "")
    return f"{i}. {urgent}{MANAGER_AR.get(c.get('manager'), '')}: {words}"


def morning_message(f20_text, open_cards, not_checked=(), names=()):
    """The morning text (level a): F20's own summary, the top 3 cards (ranked, 2 a manager), the count of the rest, and what could not be
    checked. Under 1,000 characters: cards dropped from the end and the count corrected, then F20's last lines; a line is never cut. Anything
    personal: the notice-only text (`why` names the check that fired)."""
    cards = list(open_cards or [])
    fits = [c for c in cards if c.get("check_id") in COST_CHECKS or c.get("check_id") in MESSAGE_LINES
            or len(safe_name(c.get("headline"), 10000)) <= HEADLINE_MAX]
    top = rank(fits, MESSAGE_TOP)
    not_checked = [str(x) for x in (not_checked or []) if x]
    if cards:
        push = PUSH_TEXTS["cards"]
    else:
        push = PUSH_TEXTS["could_not_check"] if not_checked else PUSH_TEXTS["all_fine"]
    f20 = [ln for ln in str(f20_text or "").split("\n")[1:] if ln.strip() and F20_EMPTY not in ln]

    def compose(shown, f20_lines, cut):
        lines = ["صباح الخير، فريقك راجع امبارح."] + f20_lines + ([F20_CUT_LINE] if cut else [])
        if not cards:
            lines.append("مفيش حاجة محتاجاك." if not_checked else "كله تمام.")
        else:
            lines.append(f"محتاجينك في {len(cards)}:")
            lines += [_card_line(i, c) for i, c in enumerate(shown, 1)]
            rest = len(cards) - len(shown)
            if rest:
                lines.append(f"وفي {rest} حاجة تانية على الشاشة.")
        if not_checked:
            lines.append("ما قدرتش أراجع: " + "، ".join(not_checked))
        return "\n".join(lines)

    shown, lines, cut = list(top), list(f20), False
    text = compose(shown, lines, cut)
    while len(text) >= MESSAGE_MAX and len(shown) > 1:
        shown.pop()
        text = compose(shown, lines, cut)
    while len(text) >= MESSAGE_MAX and lines:
        lines.pop()
        cut = True
        text = compose(shown, lines, cut)
    while len(text) >= MESSAGE_MAX and shown:
        shown.pop()
        text = compose(shown, lines, cut)
    why = has_forbidden(text, names) or ("too_long" if len(text) >= MESSAGE_MAX else False)
    if why:
        return {"text": NOTICE_TEXT, "push": push, "shown": 0, "rest": len(cards), "fallback": True, "why": why}
    return {"text": text, "push": push, "shown": len(shown), "rest": len(cards) - len(shown), "fallback": False, "why": None}
