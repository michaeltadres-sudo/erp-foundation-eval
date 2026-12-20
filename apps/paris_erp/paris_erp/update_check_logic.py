"""MON-1 (D-133 (3), D-071 lanes): the pure part of the update routine. Standard library only, no network (paris_erp/update_check.py fetches;
the tests hand recorded answers). Unit-tested in tests/paris/test_mon1_update_logic.py.

WHAT IT DOES
- Reads the public GitHub tags of Frappe, ERPNext and HRMS (https://api.github.com/repos/<owner>/<repo>/tags, no token) and keeps the stable
  version 16 tags (vMAJOR.MINOR.PATCH, no -beta / -rc). The release notes of the same public API (/releases) are read when they answer, for two
  things only: whether a newer release is a SECURITY release (its notes name "Security", a CVE or a GHSA advisory) and its "feat:" lines for the
  monthly "what is new" note. Without the notes the versions are still found and the report says the notes were missing.
- Compares with the installed versions and writes a plain-Arabic report. A report with a newer version starts in WAITING_LAB.
- THE LANES (D-071): nothing is ever applied by this routine. WAITING_LAB -> (the full regression on the lab) -> WAITING_OWNER or LAB_FAILED;
  WAITING_OWNER -> (Michael) APPROVED or REJECTED. APPROVED only records his yes: applying it to production is a separate, human step in the
  night window, with a backup whose restore was tested (docs/MON1_watch_and_update.md). There is no "apply" result and no state after APPROVED.
- When: monthly on the owner's day and hour (caught up later in the month when the server was off that day), and every day a quick look for a
  new SECURITY release, reported at once and once only.
"""
import calendar
import datetime
import re

MAJOR = 16
APPS = (("frappe", "frappe/frappe", "Frappe"), ("erpnext", "frappe/erpnext", "ERPNext"), ("hrms", "frappe/hrms", "HRMS (المرتبات والموظفين)"))
DEFAULT_ADDONS = ("frappe/print_designer", "frappe/insights", "frappe/helpdesk")
MAX_FEATURES = 8
API = "https://api.github.com/repos/"

NO_UPDATE = "No update"
CHECK_FAILED = "Check failed"
WAITING_LAB = "Waiting for the lab test"
LAB_FAILED = "Failed in the lab - not applied"
WAITING_OWNER = "Passed in the lab - waiting for Michael"
APPROVED = "Approved by Michael - to be applied by a person in the night window"
REJECTED = "Rejected by Michael"
STATUSES = (NO_UPDATE, CHECK_FAILED, WAITING_LAB, LAB_FAILED, WAITING_OWNER, APPROVED, REJECTED)
RESULTS = ("pass", "fail", "approve", "reject")
MOVES = {(WAITING_LAB, "pass"): WAITING_OWNER, (WAITING_LAB, "fail"): LAB_FAILED,
         (WAITING_OWNER, "approve"): APPROVED, (WAITING_OWNER, "reject"): REJECTED}

_VER = re.compile(r"^v?(\d{1,3})\.(\d{1,4})\.(\d{1,4})$")
_SLUG = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
_SEC = re.compile(r"(^|[^a-z])security([^a-z]|$)|CVE-\d{4}-\d+|GHSA-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{4}", re.I)
_FEAT = re.compile(r"^\s*[*-]\s*feat(?:\([^)]{0,40}\))?\s*:\s*(.+?)\s*(?:\(#\d+\)|\([0-9a-f]{7,40}\))*\s*$", re.I)
_URL = re.compile(r"https?://\S+|token[=:]\S+|[A-Za-z0-9_]{30,}")


# ------------------------------------------------------------------------------------------------------------------------------ versions
def parse_version(tag):
    if not isinstance(tag, str):
        return None
    m = _VER.match(tag.strip())
    return tuple(int(x) for x in m.groups()) if m else None


def vtext(v):
    return ".".join(str(x) for x in v)


def versions(tags_json, major=MAJOR):
    """[(version tuple, tag)] of the stable tags of `major`, oldest first."""
    if not isinstance(tags_json, list):
        return []
    out = {}
    for t in tags_json:
        name = t.get("name") if isinstance(t, dict) else None
        v = parse_version(name)
        if v and v[0] == major:
            out[v] = name
    return sorted(out.items())


def is_security(text):
    return bool(text) and isinstance(text, str) and bool(_SEC.search(text))


def releases_info(releases_json, major=MAJOR):
    """{tag: {"security": bool, "features": [text]}} of the stable releases of `major` (drafts and pre-releases left out)."""
    out = {}
    if not isinstance(releases_json, list):
        return out
    for r in releases_json:
        if not isinstance(r, dict) or r.get("draft") or r.get("prerelease"):
            continue
        tag = r.get("tag_name")
        v = parse_version(tag)
        if not v or v[0] != major:
            continue
        body = r.get("body") if isinstance(r.get("body"), str) else ""
        feats = []
        for line in body.splitlines():
            m = _FEAT.match(line)
            if m:
                feats.append(_clean(m.group(1))[:120])
        out[tag] = {"security": is_security(body) or is_security(r.get("name") or ""), "features": feats}
    return out


def _clean(text):
    return re.sub(r"\s+", " ", _URL.sub("", str(text or ""))).strip()


# ------------------------------------------------------------------------------------------------------------------------------ the plan
def plan(installed, fetched, major=MAJOR):
    """installed: {app: "16.60.2" or None (not installed)}; fetched: {app: {"tags": [...], "releases": [...] or None, "error": text}}.
    Returns {"apps": [...], "newer", "security", "errors", "status"}."""
    apps, errors = [], []
    names = {a[0]: a[2] for a in APPS}
    for app in [a[0] for a in APPS if a[0] in (fetched or {})] + [a for a in (fetched or {}) if a not in names]:
        f = fetched.get(app) or {}
        if f.get("error"):
            errors.append(f"{app}: {_clean(f['error'])[:160]}")
            continue
        vs = versions(f.get("tags"), major)
        info = releases_info(f.get("releases"), major) if f.get("releases") is not None else None
        cur = parse_version(installed.get(app)) if installed.get(app) else None
        newer = [t for v, t in vs if cur and v > cur]
        sec = [t for t in newer if info and info.get(t, {}).get("security")]
        feats = []
        for t in newer:
            feats += (info or {}).get(t, {}).get("features", [])
        apps.append({"app": app, "title": names.get(app, app), "installed": vtext(cur) if cur else None, "latest": vs[-1][1] if vs else None,
                     "newer": newer, "security": sec, "features": feats, "notes_missing": info is None})
    any_newer = any(a["newer"] for a in apps)
    status = CHECK_FAILED if errors and not any_newer else (WAITING_LAB if any_newer else NO_UPDATE)
    return {"apps": apps, "newer": any_newer, "security": any(a["security"] for a in apps), "errors": errors, "status": status}


def new_security(report, already):
    """The security releases of `report` not yet reported ("app tag")."""
    return [f"{a['app']} {t}" for a in report.get("apps", []) for t in a.get("security", []) if f"{a['app']} {t}" not in (already or set())]


def next_status(status, result):
    """The only moves of a report (D-071). ValueError for anything else: no approval before the lab, nothing after the owner's answer, no apply."""
    if result not in RESULTS or (status, result) not in MOVES:
        raise ValueError(f"'{result}' is not allowed when the report is '{status}'")
    return MOVES[(status, result)]


# ------------------------------------------------------------------------------------------------------------------------------ when
def _d(x):
    if x in (None, ""):
        return None
    if isinstance(x, datetime.datetime):
        return x.date()
    if isinstance(x, datetime.date):
        return x
    try:
        return datetime.date.fromisoformat(str(x)[:10])
    except ValueError:
        return None


def due(now, day=1, hour=4, last_monthly=None, last_daily=None):
    """"monthly" once a month from the owner's day and hour on (a day past the month's end means its last day; a missed day is caught up later in
    the month); else "security" once a day from the owner's hour; else None."""
    if now.hour < int(hour):
        return None
    lm, ld = _d(last_monthly), _d(last_daily)
    eff = min(max(1, int(day)), calendar.monthrange(now.year, now.month)[1])
    if now.day >= eff and not (lm and (lm.year, lm.month) == (now.year, now.month)):
        return "monthly"
    if ld != now.date():
        return "security"
    return None


# ------------------------------------------------------------------------------------------------------------------------------ texts
def report_text(report, kind):
    """Plain Egyptian Arabic, a few lines, no link and no secret."""
    head = "تقرير التحديثات الشهري" if kind == "monthly" else "تنبيه تحديث أمني"
    lines = [f"PARIS - {head}"]
    for a in report.get("apps", []):
        if a["installed"] is None:
            lines.append(f"• {a['title']}: مش متركب عندنا (آخر إصدار {a['latest'] or '-'})")
        elif a["newer"]:
            sec = f"، منهم {len(a['security'])} إصلاح أمني ({', '.join(t.lstrip('v') for t in a['security'][:3])})" if a["security"] else ""
            lines.append(f"• {a['title']}: عندنا {a['installed']} وفيه {a['latest'].lstrip('v')} ({len(a['newer'])} إصدار جديد{sec})")
        else:
            lines.append(f"• {a['title']}: عندنا {a['installed']} وده آخر إصدار")
        if a.get("notes_missing") and a["newer"]:
            lines.append("  (ملاحظات الإصدار مقدرتش أقراها، فمش متأكد إذا كان فيه إصلاح أمني)")
    for e in report.get("errors", []):
        lines.append(f"• مقدرتش أشوف التحديثات: {_clean(e)[:120]}")
    if report.get("newer"):
        lines.append("الخطوة الجاية: نجرب التحديث على المعمل (نسخة التجربة) بكل الاختبارات، وبعدها نبعتلك النتيجة ونستنى موافقتك قبل أي حاجة على البرنامج الحقيقي.")
        if report.get("security"):
            lines.append("فيه إصلاح أمني: الأفضل نجربه ونطبقه بسرعة بعد موافقتك.")
    elif not report.get("errors"):
        lines.append("مفيش تحديث جديد لنسخة 16. مفيش حاجة مطلوبة منك.")
    return "\n".join(lines)


def valid_slug(slug):
    return isinstance(slug, str) and bool(_SLUG.match(slug)) and ".." not in slug


def urls(slug):
    if not valid_slug(slug):
        raise ValueError("not a GitHub owner/repo name")
    return f"{API}{slug}/tags?per_page=100", f"{API}{slug}/releases?per_page=30"


def whats_new(report, addons):
    """The monthly "what is new" note: new features of the newer versions (at most MAX_FEATURES) and the latest version of each watched FREE add-on
    (addons: {"owner/repo": tags json}). A person judges what is worth adopting: the note proposes, it changes nothing."""
    lines = ["PARIS - الجديد في ERPNext والإضافات المجانية"]
    feats = []
    for a in report.get("apps", []):
        for f in a.get("features", []):
            feats.append(f"{a['title']}: {f}")
    if feats:
        lines.append("مميزات جديدة في الإصدارات الأحدث:")
        lines += [f"• {f}" for f in feats[:MAX_FEATURES]]
        if len(feats) > MAX_FEATURES:
            lines.append(f"  و{len(feats) - MAX_FEATURES} غيرهم")
    else:
        lines.append("مفيش مميزات جديدة مكتوبة في ملاحظات الإصدارات الأحدث.")
    shown = []
    for slug, tags in sorted((addons or {}).items()):
        if not valid_slug(slug) or not isinstance(tags, list):
            continue
        stable = sorted({parse_version(t.get("name")): t.get("name") for t in tags if isinstance(t, dict) and parse_version(t.get("name"))}.items())
        if stable:
            shown.append(f"• {slug.split('/')[1]}: آخر إصدار {stable[-1][1]}")
    if shown:
        lines.append("إضافات مجانية بنتابعها (نقترح نجرب المفيد منها على المعمل الأول):")
        lines += shown
    return "\n".join(lines)
