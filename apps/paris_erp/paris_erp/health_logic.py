"""MON-1 (D-133 (3)): the pure part of the program's health watch. Standard library only (no Frappe): used inside the application
(paris_erp/health.py, the scheduled health job every 5 minutes, the owner's status page, the morning line) AND by the OUTSIDE watchdog
(scripts/paris_health_watchdog.py, from cron on the server host or the standby, which loads this file by path). Unit-tested in
tests/paris/test_mon1_health_logic.py.

THE RULES
- Each check reads one number. Its level is ok / warn / bad against the owner's two thresholds (warn, bad); "off" when the check does not apply
  here (feature switched off, not configured); "unknown" when the reading failed. Unknown never raises nor clears an alert (a broken reader is
  not a broken server), it is shown.
- ONE alert per problem: a check is alerted after `confirm_runs` bad runs in a row (default 2: one slow moment is not a problem), and ONE
  recovery note after `confirm_runs` runs that are not bad. Nothing in between (no repeat, no storm).
- The backup age, the binary-log shipping age and the standby lag are SHOWN here but alerted by their own features (B1 backup.check_late, B3 binlog,
  B4 replica), which already alert the owner: they are never alerted twice.
- When the checks themselves did not run for `gap_minutes` (the scheduler or the whole server stopped), the next run says so after the fact.
- Every text the owner reads is plain Egyptian Arabic, one line, no long digit run (no phone-like number), no secret.
"""
import json
import math

UNKNOWN = "unknown"
UNITS = ("ms", "min", "s", "h", "pct", "count", "flag")

# (code, Arabic label, unit, direction, warn, bad, alerted by, where it is read)
# direction "max": bad when value >= bad, warn when value >= warn.  "min": bad when value <= bad, warn when value <= warn.
CHECKS = (
    ("site_up", "الموقع شغال", "flag", "min", 0, 0, "MON-1", "outside"),
    ("response_ms", "سرعة رد البرنامج", "ms", "max", 1500, 4000, "MON-1", "both"),
    ("app_health_age_min", "آخر فحص من جوه البرنامج", "min", "max", 15, 30, "MON-1", "outside"),
    ("scheduler_age_min", "المهام المجدولة (آخر مهمة اشتغلت)", "min", "max", 15, 30, "MON-1", "app"),
    ("workers", "عمال الخلفية الشغالين", "count", "min", 1, 0, "MON-1", "app"),
    ("queue_wait_s", "انتظار المهام في الطابور", "s", "max", 300, 900, "MON-1", "app"),
    ("disk_free_pct", "المساحة الفاضية على الهارد", "pct", "min", 20, 10, "MON-1", "both"),
    ("ram_free_pct", "الذاكرة الفاضية", "pct", "min", 15, 7, "MON-1", "both"),
    ("replica_lag_s", "تأخير السيرفر الاحتياطي", "s", "max", 30, 120, "B4", "app"),
    ("backup_age_h", "عمر آخر نسخة احتياطية", "h", "max", 7, 13, "B1", "app"),
    ("binlog_age_min", "عمر آخر شحنة من سجل التعديلات", "min", "max", 10, 15, "B3", "app"),
    ("failed_jobs_1h", "مهام فشلت آخر ساعة", "count", "max", 1, 5, "MON-1", "app"),
    ("errors_1h", "أخطاء البرنامج آخر ساعة", "count", "max", 20, 100, "MON-1", "app"),
    ("watchdog_age_min", "آخر مرة اشتغل المراقب الخارجي", "min", "max", 10, 20, "MON-1", "app"),
)
CODES = tuple(c[0] for c in CHECKS)
_BY = {c[0]: c for c in CHECKS}
SHORT = {"site_up": "الموقع", "response_ms": "البطء", "app_health_age_min": "الفحص الداخلي", "scheduler_age_min": "المهام المجدولة",
         "workers": "عمال الخلفية", "queue_wait_s": "الطابور", "disk_free_pct": "المساحة", "ram_free_pct": "الذاكرة", "replica_lag_s": "السيرفر الاحتياطي",
         "backup_age_h": "النسخة الاحتياطية", "binlog_age_min": "سجل التعديلات", "failed_jobs_1h": "مهام فاشلة", "errors_1h": "الأخطاء",
         "watchdog_age_min": "المراقب الخارجي"}
GAP_CODE = "health_gap"
CONFIRM_RANGE = (1, 10)
GAP_RANGE = (10, 1440)
MAX_VALUE = 10 ** 6
STATUS_MAX_BYTES = 65536
_RANK = {"off": 0, "ok": 1, "unknown": 2, "warn": 3, "bad": 4}


# ------------------------------------------------------------------------------------------------------------------------------ thresholds
def defaults():
    d = {c[0]: {"warn": c[4], "bad": c[5]} for c in CHECKS}
    d["confirm_runs"] = 2
    d["gap_minutes"] = 20
    return d


def _num(v, name, lo=0, hi=MAX_VALUE):
    if isinstance(v, bool) or v is None or isinstance(v, (list, dict)):
        raise ValueError(f"{name} must be a number")
    try:
        f = float(str(v).strip())
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None
    if math.isnan(f) or f != int(f) or not lo <= f <= hi:
        raise ValueError(f"{name} must be a whole number from {lo} to {hi}")
    return int(f)


def clean_thresholds(values, current=None):
    """The owner's thresholds, checked and merged over `current` (or the defaults). Unknown keys are dropped. ValueError when a value is not allowed:
    not a whole number, out of range (a percent above 100), or the two limits in the wrong order (a warning must come before the alarm)."""
    out = json.loads(json.dumps(current)) if isinstance(current, dict) else defaults()
    for k, v in defaults().items():
        out.setdefault(k, v)
    for k, v in (values or {}).items():
        if k == "confirm_runs":
            out[k] = _num(v, "confirm_runs", *CONFIRM_RANGE)
        elif k == "gap_minutes":
            out[k] = _num(v, "gap_minutes", *GAP_RANGE)
        elif k in _BY:
            if not isinstance(v, dict):
                raise ValueError(f"{k}: give warn and bad")
            hi = 100 if _BY[k][2] == "pct" else (1 if _BY[k][2] == "flag" else MAX_VALUE)
            w = _num(v.get("warn", out[k]["warn"]), f"{k} warn", 0, hi)
            b = _num(v.get("bad", out[k]["bad"]), f"{k} bad", 0, hi)
            if _BY[k][3] == "max" and w > b:
                raise ValueError(f"{k}: the warning ({w}) must not be above the alarm ({b})")
            if _BY[k][3] == "min" and w < b:
                raise ValueError(f"{k}: the warning ({w}) must not be below the alarm ({b})")
            out[k] = {"warn": w, "bad": b}
    return out


# ------------------------------------------------------------------------------------------------------------------------------ levels
def _value(v):
    """(number or None or UNKNOWN, note) from what a reader gave."""
    note = ""
    if isinstance(v, tuple):
        v, note = (v + ("",))[:2]
    if v is None or v == UNKNOWN:
        return v, str(note or "")[:200]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return UNKNOWN, "not a number"
    return v, str(note or "")[:200]


def level(code, value, th):
    if value is None:
        return "off"
    if value == UNKNOWN or code not in _BY:
        return "unknown"
    t = (th or {}).get(code) or {"warn": _BY[code][4], "bad": _BY[code][5]}
    if _BY[code][3] == "max":
        return "bad" if value >= t["bad"] else ("warn" if value >= t["warn"] else "ok")
    return "bad" if value <= t["bad"] else ("warn" if value <= t["warn"] else "ok")


def evaluate(readings, th):
    """{code: {"level", "value", "note"}} for the codes read (an unknown code is ignored)."""
    out = {}
    for code, raw in (readings or {}).items():
        if code not in _BY:
            continue
        v, note = _value(raw)
        out[code] = {"level": level(code, v, th), "value": (None if v in (None, UNKNOWN) else v), "note": note}
    return out


def summary(results):
    """The worst level read ("ok" when nothing applies)."""
    worst = "ok"
    for r in (results or {}).values():
        lv = r.get("level") or "unknown"
        if _RANK.get(lv, 2) > _RANK[worst]:
            worst = lv
    return worst


# ------------------------------------------------------------------------------------------------------------------------------ texts
def _n(x):
    x = float(x)
    return str(int(x)) if x == int(x) else f"{x:.1f}"


def fmt(value, unit):
    if value is None:
        return "-"
    v = min(float(value), float(MAX_VALUE - 1))          # at most 6 digits: never a phone-like number
    if unit == "ms":
        return f"{_n(round(v / 1000, 1))} ثانية"
    if unit == "pct":
        return f"{_n(round(v))}%"
    if unit == "min":
        return f"{_n(round(v / 60, 1))} ساعة" if v >= 60 else f"{_n(round(v))} دقيقة"
    if unit == "h":
        return f"{_n(round(v, 1))} ساعة"
    if unit == "s":
        return f"{_n(round(v / 60))} دقيقة" if v >= 120 else f"{_n(round(v))} ثانية"
    if unit == "flag":
        return "شغال" if v else "واقف"
    return _n(round(v))


def _limit_text(code, th):
    c = _BY[code]
    t = (th or {}).get(code) or {"warn": c[4], "bad": c[5]}
    if c[2] == "flag":
        return ""
    return f" (الحد {fmt(t['bad'], c[2])})"


def raise_text(code, value, th, note=""):
    c = _BY[code]
    if code == "site_up":
        base = "تنبيه: الموقع مش بيرد"
    else:
        base = f"تنبيه: {c[1]}: {fmt(value, c[2])}{_limit_text(code, th)}"
    return base + (f" - {note}" if note and code == "site_up" else "")


def clear_text(code, value):
    c = _BY[code]
    return f"رجع طبيعي: {c[1]}" + ("" if value is None else f": {fmt(value, c[2])}")


# ------------------------------------------------------------------------------------------------------------------------------ one alert per problem
def _counts(d):
    if not isinstance(d, dict):
        return {}
    out = {}
    for k, v in d.items():
        if k in _BY and isinstance(v, int) and not isinstance(v, bool):
            out[k] = v
    return out


def step(state, results, now, confirm_runs=2, th=None):
    """(events, new state). events: [("raise" | "clear", code, Arabic text)], only for the checks MON-1 alerts (not B1 / B3 / B4).
    state (JSON): {"bad": {code: runs}, "good": {code: runs}, "alerted": {code: {"since", "value"}}, "last_run": ts}."""
    st = state if isinstance(state, dict) else {}
    bad, good = _counts(st.get("bad")), _counts(st.get("good"))
    alerted = {k: v for k, v in (st.get("alerted") or {}).items() if k in _BY and isinstance(v, dict)} if isinstance(st.get("alerted"), dict) else {}
    confirm = max(CONFIRM_RANGE[0], min(CONFIRM_RANGE[1], int(confirm_runs or 1)))
    events = []
    for code in CODES:
        r = (results or {}).get(code)
        if r is None:
            continue
        lv = r.get("level")
        if lv == "off":
            bad.pop(code, None)
            good.pop(code, None)
            alerted.pop(code, None)          # a check switched off drops its alert silently
            continue
        if lv == "unknown":
            continue
        if lv == "bad":
            bad[code] = bad.get(code, 0) + 1
            good.pop(code, None)
        else:
            bad.pop(code, None)
            if code in alerted:
                good[code] = good.get(code, 0) + 1
        if _BY[code][6] != "MON-1":
            continue
        if lv == "bad" and code not in alerted and bad.get(code, 0) >= confirm:
            alerted[code] = {"since": now, "value": r.get("value")}
            events.append(("raise", code, raise_text(code, r.get("value"), th, r.get("note") or "")))
        elif lv != "bad" and code in alerted and good.get(code, 0) >= confirm:
            alerted.pop(code, None)
            good.pop(code, None)
            events.append(("clear", code, clear_text(code, r.get("value"))))
    for code in list(alerted):
        if _BY[code][6] != "MON-1":
            alerted.pop(code, None)
    return events, {"bad": bad, "good": good, "alerted": alerted, "last_run": now}


def gap_event(last_run, now, gap_minutes=20):
    """("gap", GAP_CODE, Arabic text, minutes) when the checks did not run for gap_minutes or more (first run, or a clock that went back: None)."""
    try:
        last, now = float(last_run), float(now)
    except (TypeError, ValueError):
        return None
    mins = int((now - last) // 60)
    if mins < int(gap_minutes or 20):
        return None
    length = f"{_n(round(mins / 60, 1))} ساعة" if mins >= 120 else f"{mins} دقيقة"
    return ("gap", GAP_CODE, f"تنبيه: فحص البرنامج ماشتغلش حوالي {length} (يا السيرفر يا المهام المجدولة كانت واقفة)، ورجع دلوقتي", mins)


# ------------------------------------------------------------------------------------------------------------------------------ the morning line, the page
def morning_line(raises_yesterday, gap_minutes_yesterday, results_now):
    """One Arabic line for the morning summary: yesterday's alerts and longest stop, and the state now."""
    now_bad = [SHORT[c] for c in CODES if (results_now or {}).get(c, {}).get("level") == "bad"]
    now_warn = [SHORT[c] for c in CODES if (results_now or {}).get(c, {}).get("level") == "warn"]
    now_unknown = [SHORT[c] for c in CODES if (results_now or {}).get(c, {}).get("level") == "unknown"]
    parts = []
    n = int(raises_yesterday or 0)
    gaps = [int(g) for g in (gap_minutes_yesterday or []) if isinstance(g, (int, float))]
    if n:
        parts.append(f"أمس {min(n, 999)} تنبيه")
    if gaps:
        longest = min(max(gaps), 99999)
        parts.append(f"أطول توقف {longest // 60} ساعة" if longest >= 120 else f"أطول توقف {longest} دقيقة")
    if now_bad:
        parts.append("مشكلة دلوقتي: " + "، ".join(now_bad[:3]) + (f" و{len(now_bad) - 3} غيرهم" if len(now_bad) > 3 else ""))
    elif now_warn:
        parts.append("ملاحظة: " + "، ".join(now_warn[:3]))
    if now_unknown and not now_bad:
        parts.append("مقدرتش أقرا: " + "، ".join(now_unknown[:2]))
    if not parts:
        return "• حالة البرنامج: سليم"
    if not now_bad and not now_warn and not now_unknown:
        parts.append("دلوقتي سليم")
    return "• حالة البرنامج: " + " | ".join(parts)


def rows(results, th):
    """The status page rows, in CHECKS order: code, label, level, value text, limits, who alerts."""
    out = []
    for c in CHECKS:
        r = (results or {}).get(c[0])
        if r is None:
            continue
        t = (th or {}).get(c[0]) or {"warn": c[4], "bad": c[5]}
        out.append({"code": c[0], "label": c[1], "level": r.get("level"), "value": r.get("value"),
                    "value_text": fmt(r.get("value"), c[2]) if r.get("value") is not None else ("-" if r.get("level") == "off" else "غير معروف"),
                    "warn_text": fmt(t["warn"], c[2]), "bad_text": fmt(t["bad"], c[2]), "alert_by": c[6], "note": r.get("note") or ""})
    return out


# ------------------------------------------------------------------------------------------------------------------------------ the status file of the outside watchdog
def status_doc(name, now, results):
    return {"at": int(now), "name": str(name)[:60], "summary": summary(results),
            "problems": [c for c in CODES if (results or {}).get(c, {}).get("level") == "bad"]}


def parse_status(text, now):
    """The outside watchdog's status file, read strictly (it crosses a trust boundary): known keys only, problem codes only, bounded size."""
    if not isinstance(text, str) or not text or len(text) > STATUS_MAX_BYTES:
        return None
    try:
        d = json.loads(text)
    except ValueError:
        return None
    if not isinstance(d, dict) or isinstance(d.get("at"), bool) or not isinstance(d.get("at"), (int, float)):
        return None
    probs = d.get("problems", [])
    if not isinstance(probs, list):
        return None
    summ = d.get("summary") if d.get("summary") in _RANK else "unknown"
    return {"at": int(d["at"]), "age_min": max(0, int((float(now) - float(d["at"])) // 60)), "name": str(d.get("name") or "")[:60],
            "summary": summ, "problems": [p for p in probs if isinstance(p, str) and p in _BY][:20]}
