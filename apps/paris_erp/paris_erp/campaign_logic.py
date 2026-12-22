"""F28 (D-085) seasonal customer campaigns: the pure rules (no Frappe; tests/paris/test_campaign_logic.py runs them without a site).

A campaign is PREPARED, never sent: the owner approves it (step-up) and its messages are queued as PARIS WhatsApp Message, Pending.
- Occasions: Eid al-Fitr, Eid al-Adha, Christmas, Easter, back to school, season launch, end-of-season sale, win-back (no purchase for
  4 weeks, DM-35) and birthdays (when the customer's birthday is recorded).
- Segment: branch (the branch of the customer's latest purchase), category (item group), size, spend in a window, lapsed weeks,
  birthday within N days. A customer who opted out, or whose phone belongs to any opted-out customer, is ALWAYS left out; so is a
  customer without a valid mobile; one message per phone per campaign.
- Template: the owner's Arabic text with a closed list of placeholders ({name}, {code}, {percent}, {until}, {branch}); anything else
  in braces is refused (no format-string tricks).
- Discount code: optional, with a per-customer and a total use limit; a line can never go below the floor (cost x floor %) because of it.
- Report after the occasion: customers reached vs customers who bought (and who used the code)."""
import hashlib
import json
import re
from datetime import date, timedelta

OCCASIONS = {
    "Eid al-Fitr": "عيد الفطر",
    "Eid al-Adha": "عيد الأضحى",
    "Christmas": "الكريسماس",
    "Easter": "عيد القيامة وشم النسيم",
    "Back to School": "العودة للمدارس",
    "Season Launch": "نزول الموسم الجديد",
    "End of Season Sale": "أوكازيون نهاية الموسم",
    "Win-back": "وحشتنا (عملاء لم يشتروا من فترة)",
    "Birthday": "عيد ميلاد العميل",
    "Other": "مناسبة أخرى",
}
WIN_BACK_WEEKS = 4          # DM-35 (Michael): 4 weeks without a purchase = lapsed customer
BIRTHDAY_DAYS = 7
MAX_TEMPLATE = 900
MAX_PERCENT = 50.0          # the highest campaign discount the screen accepts (the floor still applies to every line)
PLACEHOLDERS = ("name", "code", "percent", "until", "branch")
DEFAULT_TEMPLATES = {
    "Eid al-Fitr": "كل سنة وانت طيب يا {name}! عيد فطر سعيد من PARIS. استخدم الكود {code} وخد خصم {percent}% لحد {until}.",
    "Eid al-Adha": "عيد أضحى مبارك يا {name}! PARIS بتهنيك وعاملالك خصم {percent}% بالكود {code} لحد {until}.",
    "Christmas": "Merry Christmas يا {name}! عيد ميلاد مجيد من PARIS. خصم {percent}% بالكود {code} لحد {until}.",
    "Easter": "عيد قيامة مجيد وشم نسيم سعيد يا {name}! خصم {percent}% بالكود {code} لحد {until}.",
    "Back to School": "يا {name}، المدارس قربت! تشكيلة المدارس وصلت PARIS، وخصم {percent}% بالكود {code} لحد {until}.",
    "Season Launch": "يا {name}، الموسم الجديد نزل في PARIS {branch}! تعالى شوف التشكيلة الجديدة.",
    "End of Season Sale": "يا {name}، أوكازيون نهاية الموسم بدأ في PARIS! خصم {percent}% إضافي بالكود {code} لحد {until}.",
    "Win-back": "وحشتنا يا {name}! عاملينلك خصم {percent}% بالكود {code} لحد {until} في PARIS {branch}.",
    "Birthday": "كل سنة وانت طيب يا {name}! هدية عيد ميلادك من PARIS: خصم {percent}% بالكود {code} لحد {until}.",
    "Other": "أهلا يا {name}، عندنا جديد في PARIS {branch}.",
}
# the fields whose values the owner approves: a change after approval is refused (or needs a new approval in Draft)
CONTENT_FIELDS = ("title", "occasion", "template", "seg_branch", "seg_item_group", "seg_size", "seg_min_spend", "seg_spend_days",
                  "seg_lapsed_weeks", "seg_birthday_days", "discount_code", "discount_percent", "max_uses_per_customer", "max_uses_total",
                  "valid_from", "valid_until", "starts_on", "ends_on")
_BRACES = re.compile(r"\{([^{}]*)\}")
_CODE = re.compile(r"^[A-Z0-9]{4,20}$")


class CampaignError(ValueError):
    def __init__(self, code, message):
        super().__init__(f"[{code}] {message}")
        self.code, self.message = code, message


# ---------------------------------------------------------------- phones
def canonical_phone(phone):
    """The same mobile however it is written: digits only (Arabic-Indic digits too), +20 / 0020 / 20 turned into the leading 0."""
    if not phone:
        return ""
    s = str(phone).translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"))
    d = re.sub(r"\D", "", s)
    if d.startswith("0020"):
        d = "0" + d[4:]
    elif d.startswith("20") and len(d) == 12:
        d = "0" + d[2:]
    elif len(d) == 10 and d.startswith("1"):
        d = "0" + d
    return d


def valid_mobile(phone):
    return bool(re.match(r"^01[0125]\d{8}$", canonical_phone(phone)))


# ---------------------------------------------------------------- code
def normalize_code(code):
    return re.sub(r"[\s\-_]", "", str(code or "")).upper()


def check_code_format(code):
    c = normalize_code(code)
    if not _CODE.match(c):
        raise CampaignError("BAD_PAYLOAD", "the discount code is 4 to 20 letters or digits (A-Z, 0-9)")
    return c


# ---------------------------------------------------------------- template
def template_problems(template, has_code):
    """The owner's text: not empty, not too long, only known placeholders; {code}/{percent}/{until} only when the campaign has a code."""
    t = str(template or "")
    out = []
    if not t.strip():
        out.append("the message text is empty")
    if len(t) > MAX_TEMPLATE:
        out.append(f"the message text is longer than {MAX_TEMPLATE} characters")
    for m in _BRACES.findall(t):
        key = m.strip()
        if key not in PLACEHOLDERS:
            out.append(f"unknown placeholder {{{m}}} (allowed: {', '.join('{' + p + '}' for p in PLACEHOLDERS)})")
        elif key in ("code", "percent", "until") and not has_code:
            out.append(f"{{{key}}} needs a discount code on the campaign")
    if t.count("{") != t.count("}"):
        out.append("unbalanced braces in the message text")
    return out


def render(template, ctx):
    """Plain replacement of the known placeholders only (never str.format: no attribute or index access)."""
    def one(m):
        key = m.group(1).strip()
        return str(ctx.get(key, "")) if key in PLACEHOLDERS else m.group(0)
    return _BRACES.sub(one, str(template or ""))[:1000]


# D-110 (Michael, 13 Dec 2026): campaigns reach every customer until he asks to stop, so every message tells him how to stop.
STOP_LINE = "لو مش عايز توصلك عروض تاني، ابعت كلمة «وقف» أو قول لأي فرع من فروع باريس."


def message_text(template, ctx):
    """The message as queued: the owner's text rendered, then the stop line, never cut off and never doubled (at most 1000 characters)."""
    body = render(template, ctx)
    if body.rstrip().endswith(STOP_LINE):
        body = body.rstrip()[: -len(STOP_LINE)]
    body = body.rstrip()[: 1000 - len(STOP_LINE) - 1].rstrip()
    return (body + "\n" + STOP_LINE) if body else STOP_LINE


# ---------------------------------------------------------------- the campaign as approved
def fingerprint(values):
    """sha256 of the content fields: the owner approves exactly this; queueing checks it is still the same."""
    canon = {f: ("" if values.get(f) in (None, "") else str(values.get(f))) for f in CONTENT_FIELDS}
    for f in ("seg_min_spend", "discount_percent"):
        try:
            canon[f] = "" if canon[f] == "" else f"{float(canon[f]):.4f}"
        except ValueError:
            pass
    for f in ("seg_spend_days", "seg_lapsed_weeks", "seg_birthday_days", "max_uses_per_customer", "max_uses_total"):
        try:
            canon[f] = "" if canon[f] == "" else str(int(float(canon[f])))
        except ValueError:
            pass
    return hashlib.sha256(json.dumps(canon, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _d(v):
    if v in (None, ""):
        return None
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def campaign_problems(c):
    """Every rule a campaign must meet before approval. c: dict of the campaign's fields. Returns a list of messages."""
    out = []
    if c.get("occasion") not in OCCASIONS:
        out.append("unknown occasion")
    if not str(c.get("title") or "").strip():
        out.append("the campaign needs a title")
    code = c.get("discount_code")
    out += template_problems(c.get("template"), bool(code))
    if code:
        try:
            check_code_format(code)
        except CampaignError as e:
            out.append(e.message)
        pct = float(c.get("discount_percent") or 0)
        if pct <= 0 or pct > MAX_PERCENT:
            out.append(f"the code's discount is between 0 and {MAX_PERCENT:g} %")
        if int(float(c.get("max_uses_per_customer") or 0)) < 1:
            out.append("a code needs a use limit per customer (1 or more)")
        if int(float(c.get("max_uses_total") or 0)) < 0:
            out.append("the total use limit cannot be negative (0 = no total limit)")
        vf, vu = _d(c.get("valid_from")), _d(c.get("valid_until"))
        if not vf or not vu or vu < vf:
            out.append("a code needs valid from / valid until dates (until on or after from)")
        elif (vu - vf).days > 120:
            out.append("a code is valid for 120 days at most")
    elif float(c.get("discount_percent") or 0):
        out.append("a discount needs a code")
    s, e = _d(c.get("starts_on")), _d(c.get("ends_on"))
    if not s or not e or e < s:
        out.append("the occasion needs start and end dates (end on or after start)")
    for f in ("seg_min_spend", "seg_spend_days", "seg_lapsed_weeks", "seg_birthday_days"):
        try:
            if float(c.get(f) or 0) < 0:
                out.append(f"{f} cannot be negative")
        except (TypeError, ValueError):
            out.append(f"{f} is not a number")
    if c.get("occasion") == "Birthday" and not int(float(c.get("seg_birthday_days") or 0)):
        out.append("a birthday campaign needs the number of days ahead (birthdays within N days)")
    if c.get("occasion") == "Win-back" and not int(float(c.get("seg_lapsed_weeks") or 0)):
        out.append("a win-back campaign needs the lapsed weeks (DM-35: 4)")
    return out


def defaults_for(occasion):
    """What a new campaign of this occasion starts with (the owner changes any of it)."""
    out = {"template": DEFAULT_TEMPLATES.get(occasion, DEFAULT_TEMPLATES["Other"]), "seg_spend_days": 365}
    if occasion == "Win-back":
        out["seg_lapsed_weeks"] = WIN_BACK_WEEKS
    if occasion == "Birthday":
        out["seg_birthday_days"] = BIRTHDAY_DAYS
    return out


# ---------------------------------------------------------------- segments
def birthday_within(birthday, today, days):
    """True when the next birthday (this year or next; 29 Feb counts as 28 Feb in other years) falls in [today, today + days]."""
    b, t = _d(birthday), _d(today)
    if not b or days is None or days < 0:
        return False
    for year in (t.year, t.year + 1):
        try:
            nxt = b.replace(year=year)
        except ValueError:                       # 29 February in a year that has none
            nxt = date(year, 2, 28)
        if t <= nxt <= t + timedelta(days=int(days)):
            return True
    return False


def lapsed(last_purchase, today, weeks):
    lp, t = _d(last_purchase), _d(today)
    return bool(lp) and (t - lp).days >= int(weeks) * 7


def segment(customers, rules, today, opted_out_phones=(), require_consent=False):
    """customers: [{"customer", "name", "phone", "opted_out", "branch", "spend", "last_purchase", "categories", "sizes", "birthday"}].
    rules: {"branch", "item_group", "size", "min_spend", "lapsed_weeks", "birthday_days"} (empty = no condition).
    Returns (included, excluded) where excluded is [(customer, reason)]. Opt-out (by customer or by phone) always wins.
    require_consent (D-134 (3), opt-in, replacing the opt-out basis of D-110): a customer without a recorded consent ("consented") is left out."""
    blocked = {canonical_phone(p) for p in opted_out_phones if p}
    inc, exc, seen = [], [], set()
    for c in sorted(customers, key=lambda x: str(x.get("customer"))):
        phone = canonical_phone(c.get("phone"))
        why = None
        if c.get("opted_out"):
            why = "opted_out"
        elif phone and phone in blocked:
            why = "phone_opted_out"
        elif require_consent and not c.get("consented"):
            why = "no_consent"
        elif not valid_mobile(phone):
            why = "no_mobile"
        elif phone in seen:
            why = "same_phone"
        elif rules.get("branch") and c.get("branch") != rules["branch"]:
            why = "branch"
        elif rules.get("item_group") and rules["item_group"] not in set(c.get("categories") or ()):
            why = "category"
        elif rules.get("size") and str(rules["size"]).strip().lower() not in {str(s).strip().lower() for s in c.get("sizes") or ()}:
            why = "size"
        elif float(rules.get("min_spend") or 0) and float(c.get("spend") or 0) < float(rules["min_spend"]):
            why = "spend"
        elif int(float(rules.get("lapsed_weeks") or 0)) and not lapsed(c.get("last_purchase"), today, int(float(rules["lapsed_weeks"]))):
            why = "not_lapsed"
        elif int(float(rules.get("birthday_days") or 0)) and not birthday_within(c.get("birthday"), today, int(float(rules["birthday_days"]))):
            why = "no_birthday"
        if why:
            exc.append((c.get("customer"), why))
            continue
        seen.add(phone)
        inc.append(dict(c, phone=phone))
    return inc, exc


# ---------------------------------------------------------------- the code at the till
def use_problem(today, valid_from, valid_until, used_by_customer, used_total, per_customer, total, walk_in, recipient, other_discount):
    """The first reason the code cannot be used on this sale (an error code), or None."""
    t, vf, vu = _d(today), _d(valid_from), _d(valid_until)
    if walk_in:
        return "CODE_NEEDS_CUSTOMER"
    if not recipient:
        return "CODE_NOT_FOR_CUSTOMER"
    if not vf or not vu or t < vf or t > vu:
        return "CODE_EXPIRED"
    if other_discount:
        return "CODE_WITH_OTHER_DISCOUNT"
    if int(per_customer or 0) < 1 or int(used_by_customer or 0) >= int(per_customer):
        return "CODE_USED_UP_CUSTOMER"
    if int(total or 0) > 0 and int(used_total or 0) >= int(total):
        return "CODE_USED_UP"
    return None


def floor_lines(lines, percent, floors):
    """lines: [{"item_code", "rate"}] (rate after the line discount); percent: the code's invoice discount; floors: one value per line
    (None = no floor). Returns the 1-based numbers of the lines whose net price after the code would go below their floor."""
    out = []
    for i, (x, fl) in enumerate(zip(lines, floors), start=1):
        if fl is None:
            continue
        net = round(float(x.get("rate") or 0) * (1 - float(percent) / 100.0), 2)
        if net + 1e-9 < round(float(fl), 2):
            out.append(i)
    return out


# ---------------------------------------------------------------- the report
def report(recipients, purchases, redemptions):
    """recipients: [{"customer", "branch", "status"}]; purchases: [{"customer", "branch", "net"}] in the occasion's window;
    redemptions: [{"customer"}]. Returns totals and per-branch rows (reached, bought, used_code, conversion %, sales)."""
    reached = {r["customer"]: r.get("branch") or "" for r in recipients if r.get("status") != "Opted Out"}
    bought, sales = set(), {}
    for p in purchases:
        if p["customer"] in reached:
            bought.add(p["customer"])
            b = reached[p["customer"]]
            sales[b] = round(sales.get(b, 0.0) + float(p.get("net") or 0), 2)
    used = {r["customer"] for r in redemptions if r["customer"] in reached}
    rows = {}
    for cust, b in reached.items():
        row = rows.setdefault(b, {"branch": b, "reached": 0, "bought": 0, "used_code": 0, "sales": 0.0})
        row["reached"] += 1
        row["bought"] += int(cust in bought)
        row["used_code"] += int(cust in used)
    for b, row in rows.items():
        row["sales"] = sales.get(b, 0.0)
        row["conversion"] = round(100.0 * row["bought"] / row["reached"], 1) if row["reached"] else 0.0
    total = {"reached": len(reached), "bought": len(bought), "used_code": len(used), "sales": round(sum(sales.values()), 2)}
    total["conversion"] = round(100.0 * total["bought"] / total["reached"], 1) if total["reached"] else 0.0
    return {"total": total, "branches": sorted(rows.values(), key=lambda r: r["branch"])}


# ---------------------------------------------------------------- D-138 (2): reading an incoming WhatsApp stop message
INBOUND_EVENTS = ("message", "left_group")
_TASHKEEL = re.compile("[\u064b-\u065f\u0670\u0640]")
STOP_WORDS = {"وقف", "اوقف", "وقفو", "وقفوا", "ستوب", "stop", "unsubscribe", "الغاء", "الغي", "كفايه", "بطل", "بطلو", "بطلوا",
              "ماتبعتليش", "متبعتليش", "ماتبعتوليش", "متبعتوليش", "متبعتوش", "ماتبعتوش", "ماتبعتش", "متبعتش"}
STOP_PHRASES = ("لا ترسل", "لا تبعت", "لا تراسلني", "مش عايز", "مش عاوز", "مش عايزه", "مش عاوزه", "مش محتاج")
# the words that may stand beside a stop word in the same message (so "إلغاء الطلب" or "مش عايز اعرف السعر" never opt a customer out)
STOP_FILLER = {"العروض", "عروض", "الرسايل", "الرسائل", "رسايل", "رسائل", "الاشتراك", "اشتراك", "الاعلانات", "اعلانات", "لو", "سمحت",
               "فضلك", "من", "تاني", "ثاني", "خلاص", "بقي", "please", "pls", "thanks", "شكرا", "دي", "ده", "يا", "ارجوك", "الجروب", "جروب",
               "all", "me", "now"}


def _norm_text(text):
    s = _TASHKEEL.sub("", str(text or "")).lower()
    s = s.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"}))
    return " ".join(re.sub(r"[^\w\s]", " ", s).split())


def is_stop_request(text):
    """True only for a short message that asks for no more offers: a stop word or phrase, with nothing beside it but polite filler and words
    for the offers themselves. A question, an order or a long message is never read as a stop."""
    s = _norm_text(text)
    if not s or len(s) > 80:
        return False
    hit = False
    for p in STOP_PHRASES:
        if p in s:
            s, hit = s.replace(p, " "), True
    words = s.split()
    if len(words) > 6:
        return False
    for w in words:
        if w in STOP_WORDS:
            hit = True
        elif w not in STOP_FILLER:
            return False
    return hit


def inbound_stops(event, text):
    if event == "left_group":
        return True
    if event == "message":
        return is_stop_request(text)
    return False


def mask_phone(phone):
    p = canonical_phone(phone)
    return ("*" * max(len(p) - 4, 0)) + p[-4:] if p else ""
