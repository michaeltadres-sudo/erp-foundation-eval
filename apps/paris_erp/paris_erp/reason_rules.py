"""Pure rules of D-027 B and review 3 F4 (no Frappe; unit tested by tests/paris/test_pos_logic.py PU23-PU26): what a reason must be,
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


# Review 3 F4: look-alike letters (Cyrillic / Greek) count as the Latin letter they imitate, so "тest" is "test".
CONFUSABLES = str.maketrans({
    "а": "a", "в": "b", "е": "e", "ё": "e", "к": "k", "м": "m", "н": "h", "о": "o", "р": "p", "с": "c", "т": "t", "у": "y",
    "х": "x", "і": "i", "ї": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "ɡ": "g", "һ": "h", "ӏ": "l", "ԛ": "q", "ԝ": "w",
    "α": "a", "β": "b", "ε": "e", "η": "n", "ι": "i", "κ": "k", "ν": "v", "ο": "o", "ρ": "p", "τ": "t", "υ": "u", "χ": "x",
    "ω": "w", "γ": "y", "μ": "u",
})
ZERO_WIDTH = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\u200e\u200f\u2060\ufeff"), None)
# Review 6 R6-3: Arabic tatweel (U+0640) and diacritics (U+064B-U+065F, U+0670) are removed too.
ZERO_WIDTH.update(dict.fromkeys([0x0640, 0x0670, *range(0x064B, 0x0660)], None))
# Filler: words and phrases that say nothing, in English and Arabic, and runs of keys along a keyboard row.
FILLER_WORDS = {"lorem", "ipsum", "dolor", "sit", "amet", "blah", "bla", "etc", "whatever", "something", "stuff", "nothing", "none",
                "na", "nil", "null", "xyz", "foo", "bar", "baz", "hello", "hi", "حاجة", "اي", "أي", "اى", "كلام",
                # review 5 F4: Egyptian / Arabic fillers that carry no reason
                "ليه", "بقى", "بقي", "كده", "كدا", "عادي", "عادى", "يعني", "اوكي", "تمام", "ماشي", "مفيش", "معرفش", "لا"}
FILLER_PHRASES = ("no clear reason", "no reason at all", "no reason", "without reason", "for no reason", "lorem ipsum", "i dont know",
                  "i don t know", "dont know", "no idea", "بدون سبب واضح", "بدون سبب", "لا يوجد سبب", "لا يوجد", "مفيش سبب",
                  "من غير سبب", "مش عارف", "مش عارفة", "مش عارفه", "معرفش", "اي حاجة", "أي حاجة", "اى حاجة", "ولا حاجة",
                  "مش مهم", "لا شيء")
# Latin rows, digits, and the Arabic keyboard rows (review 5 F4: "ضصث شسي ئءؤ")
KEYBOARD_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890", "ضصثقفغعهخحجد", "شسيبلاتنمكط", "ئءؤرلاىةوزظ")


def normalize(text):
    """NFKC, invisible characters removed, case folded, look-alike letters mapped, punctuation removed, spaces
    collapsed: what 'the same reason' compares and what the rules read."""
    import unicodedata

    t = unicodedata.normalize("NFKC", _s(text)).translate(ZERO_WIDTH).casefold().translate(CONFUSABLES)
    t = re.sub(r"[\W_]+", " ", t, flags=re.UNICODE)
    return " ".join(t.split())


def _keyboard_run(w):
    return len(w) >= 3 and any(w in row or w in row[::-1] for row in KEYBOARD_ROWS)


def real_word(w):
    """2+ letters, not one letter repeated, not a placeholder / filler word, not a run of keys along a keyboard row."""
    letters = [c for c in w if c.isalpha()]
    return (len(letters) >= 2 and len(set(letters)) >= 2 and w not in PLACEHOLDER_WORDS and w not in FILLER_WORDS
            and not _keyboard_run(w))


MIN_REAL_WORDS = 3


def problem(text, min_len=10):
    """None when the reason is acceptable, else (code, message). Residual risk (review 3 F4): a person can still write
    three real but meaningless words; the owner's daily review of the exceptions report is the real control."""
    raw = _s(text).strip()
    if len(raw) < min_len:
        return ("REASON_REQUIRED", f"write the reason (at least {min_len} characters)")
    norm = normalize(raw)
    letters = norm.replace(" ", "")
    if not letters or len(set(letters)) <= 2 or re.fullmatch(r"(.{1,4}?)\1+", letters):
        return ("REASON_QUALITY", "the reason is one character or a short pattern repeated; write what happened and why")
    if norm in PLACEHOLDERS or all(w in PLACEHOLDER_WORDS for w in norm.split()):
        return ("REASON_QUALITY", "the reason is a placeholder; write what happened and why")
    tokens = norm.split()
    if all(len([c for c in w if c.isalpha()]) <= 2 for w in tokens):
        return ("REASON_QUALITY", "the reason is made only of one- or two-letter pieces; write what happened and why")
    rest = f" {norm} "
    for ph in sorted(FILLER_PHRASES, key=len, reverse=True):
        rest = rest.replace(f" {normalize(ph)} ", " ")
    words = {w for w in rest.split() if real_word(w)}
    if len(words) < MIN_REAL_WORDS:
        return ("REASON_QUALITY", f"the reason needs at least {MIN_REAL_WORDS} real words (not filler, placeholders or keyboard runs); "
                                  "write what happened and why")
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
