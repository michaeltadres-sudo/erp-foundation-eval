"""WA-FREE (D-140): the pure rules of the internal WhatsApp alerts (no Frappe). Customer messages never come here.

A message goes out only when: the owner switched it on, a gateway is chosen (only the test gateway "mock" exists until he confirms the real
one), the person agreed (consent) and has not stopped, his number is an Egypt mobile, and today's cap is not reached. A failed send is tried
again a few times, then the owner gets the program's own notification instead (the fallback)."""
import datetime
import hashlib
import secrets

DEFAULT_CAP = 20
MAX_CAP = 200
MAX_TRIES = 4
MAX_CHARS = 1000
PROVIDERS = ("mock",)          # the real free gateway is added only after the owner confirms which one (D-140)
STOP_AR = "لإيقاف رسايل البرنامج على الواتساب:"
LINK_ONLY_AR = "عندك تنبيه جديد من برنامج باريس. افتح البرنامج تشوفه:"
RISKS_AR = ("قبل ما تشغّل الواتساب المجاني: الطريقة دي مش رسمية من واتساب، فالرقم اللي بيبعت ممكن يتقفل في أي وقت، عشان كده لازم يكون رقم "
            "جديد مش رقم شغلك. والشركة اللي بتبعت بتقدر تقرا نص الرسايل، فالرسالة فيها المشكلة وحجمها بس من غير أسماء عملاء ولا تكلفة ولا ربح، "
            "ولو حابب تقدر تخليها لينك بس. والخطة المجانية ليها حد في عدد الرسايل.")
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def normalize_phone(v):
    """An Egypt mobile as 20 + 10 digits (010, 011, 012, 015), or ValueError."""
    if not isinstance(v, str) or not v.strip():
        raise ValueError("no phone")
    s = v.strip().translate(_DIGITS)
    if any(ch not in "+0123456789 -()" for ch in s):
        raise ValueError("not a phone")
    d = "".join(ch for ch in s if ch.isdigit())
    if d.startswith("0020"):
        d = d[2:]
    if d.startswith("20") and len(d) == 12:
        d = "0" + d[2:]
    if not (len(d) == 11 and d[:3] in ("010", "011", "012", "015")):
        raise ValueError("not an Egypt mobile")
    return "20" + d[1:]


def settings(raw):
    raw = raw or {}

    def flag(k):
        return str(raw.get(k) or "0").strip() in ("1", "True", "true")

    cap = raw.get("wa_free_daily_cap")
    if cap in (None, ""):
        cap = DEFAULT_CAP
    try:
        cap = int(str(cap).strip())
    except ValueError:
        raise ValueError("the daily cap must be a whole number") from None
    if not 1 <= cap <= MAX_CAP:
        raise ValueError(f"the daily cap must be 1 to {MAX_CAP}")
    prov = str(raw.get("wa_free_provider") or "").strip()
    if prov and prov not in PROVIDERS:
        raise ValueError("unknown gateway")
    return {"on": flag("wa_free_on"), "provider": prov, "daily_cap": cap, "link_only": flag("wa_free_link_only")}


def decide(s, recipient, sent_today):
    """("send", "") / ("hold", why: stays queued) / ("skip", why: never sent, the owner's notification is the fallback)."""
    if not s["on"]:
        return ("hold", "off")
    if not s["provider"]:
        return ("hold", "no_provider")
    if not recipient:
        return ("skip", "no_recipient")
    if not recipient.get("consent_on"):
        return ("skip", "no_consent")
    if recipient.get("stopped_on"):
        return ("skip", "stopped")
    try:
        normalize_phone(recipient.get("phone"))
    except ValueError:
        return ("skip", "bad_phone")
    if sent_today >= s["daily_cap"]:
        return ("hold", "cap")
    return ("send", "")


def retry_after(tries):
    """The wait after the `tries`-th failed try, or None when it is time to give up."""
    if tries >= MAX_TRIES:
        return None
    return datetime.timedelta(minutes=(1, 5, 15, 60)[min(tries, 4) - 1])


def outgoing_text(text, link_only, stop_url, open_url=None):
    tail = f"\n\n{STOP_AR}\n{stop_url}"
    if link_only:
        body = LINK_ONLY_AR + (f"\n{open_url}" if open_url else "")
    else:
        body = (text or "").strip()
    room = MAX_CHARS - len(tail)
    if len(body) > room:
        body = body[: room - 1] + "…"
    return body + tail


def dedup_key(kind, day, user, extra=""):
    h = hashlib.sha256(f"{kind}|{day}|{user}|{extra}".encode()).hexdigest()[:32]
    return f"{kind[:20]}|{h}"


def new_stop_key():
    return secrets.token_urlsafe(32)


def stop_hash(key):
    return hashlib.sha256(("paris-wa-stop|" + (key or "")).encode()).hexdigest()
