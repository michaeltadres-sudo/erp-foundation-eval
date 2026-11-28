"""Pure rules of D-027 B (no Frappe; unit tested by tests/paris/test_pos_logic.py PU23-PU25): what a reason must be,
what "the same reason" means, and which timestamps belong to one day of the owner's exceptions report."""
import datetime
import re


def _s(value):
    return "" if value is None else str(value)


PLACEHOLDERS = {
    "test", "tests", "testing", "tst", "asdf", "asd", "qwerty", "xxx", "xx", "x", "na", "n a", "none", "nothing", "null", "nil",
    "no reason", "reason", "the reason", "ok", "okay", "yes", "no", "abc", "abcd", "123", "1234", "12345", "123456",
    "aaa", "dummy", "sample", "temp", "todo", "tbd", "fix", "done", "same", "same reason", "as above", "see above", "idk",
    "تجربة", "اختبار", "سبب", "لا يوجد", "لا شيء", "تمام", "ماشي",
}
PLACEHOLDER_WORDS = {"test", "tests", "testing", "tst", "asdf", "qwerty", "xxx", "reason", "dummy", "sample", "temp", "todo",
                     "na", "none", "ok", "okay", "abc", "تجربة", "اختبار", "سبب"}


def normalize(text):
    """Lower case, punctuation removed, spaces collapsed: what 'the same reason' compares."""
    t = re.sub(r"[\W_]+", " ", _s(text).lower(), flags=re.UNICODE)
    return " ".join(t.split())


def problem(text, min_len=10):
    """None when the reason is acceptable, else (code, message)."""
    raw = _s(text).strip()
    if len(raw) < min_len:
        return ("REASON_REQUIRED", f"write the reason (at least {min_len} characters)")
    norm = normalize(raw)
    letters = norm.replace(" ", "")
    if not letters or len(set(letters)) <= 2 or re.fullmatch(r"(.{1,4}?)\1+", letters):
        return ("REASON_QUALITY", "the reason is one character or a short pattern repeated; write what happened and why")
    if norm in PLACEHOLDERS or all(w in PLACEHOLDER_WORDS for w in norm.split()):
        return ("REASON_QUALITY", "the reason is a placeholder; write what happened and why")
    words = {w for w in norm.split() if len(w) >= 2 and not w.isdigit()}
    if len(words) < 2:
        return ("REASON_QUALITY", "the reason needs at least two words; write what happened and why")
    if len(words - PLACEHOLDER_WORDS) < 1:
        return ("REASON_QUALITY", "the reason is a placeholder; write what happened and why")
    return None


def day_bounds(day):
    """[start, end) of one calendar day as 'YYYY-MM-DD HH:MM:SS' strings (what the database compares)."""
    if isinstance(day, str):
        day = datetime.date.fromisoformat(day[:10])
    if isinstance(day, datetime.datetime):
        day = day.date()
    return f"{day} 00:00:00", f"{day + datetime.timedelta(days=1)} 00:00:00"


def in_day(ts, day):
    start, end = day_bounds(day)
    return start <= str(ts)[:19] < end
