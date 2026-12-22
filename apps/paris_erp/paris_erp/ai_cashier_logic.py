"""AI-2 (D-127 (2), D-126 rules, D-136): the cashier pattern watch, pure part (no Frappe). Tested in tests/paris/test_ai2_logic.py.

The program counts, per cashier and branch over the last days, signals it already records: invoices, returns, cancelled invoices, the
discount given, drawer differences at closing and the F15 unusual cases ('الحاجات الغريبة'). It compares each cashier with the average of
the other cashiers of the same branch and lists at most 3 leads. The free Gemini API may only word each lead in plain Egyptian Arabic as
"check this" (a lead to look at, never an accusation). Rules:
- the owner alone (and the owner only sees it); a cashier goes by a pseudonym (كاشير-أ): his name, e-mail and phone never leave the server
  and are put back only in the answer shown to the owner;
- every number of the answer must be a number of the facts, else the ready lines; suggestions only: nothing is changed, nobody is told."""
import json
import re

from paris_erp import ask_ai_logic as X

LETTERS = "أبجدهوزحطيكلمنسعفصقرشتثخذضظغ"
PREFIX = "كاشير-"
MAX_LEADS = 3
MAX_LINE = 240
DEFAULT_DAYS = 28
MIN_INVOICES = 10          # fewer invoices than this: too few to compare
FACTOR = 2.0               # a signal at least twice the branch average of the others ...
SIGNALS = ("returns", "cancels", "discount_pct", "drawer_diffs", "unusual")
MIN_COUNT = {"returns": 3, "cancels": 2, "discount_pct": 5.0, "drawer_diffs": 2, "unusual": 2}     # ... and at least this much
LABEL = {"returns": "المرتجعات", "cancels": "فواتير اتلغت", "discount_pct": "نسبة الخصم %", "drawer_diffs": "أيام فيها فرق درج",
         "unusual": "حالات غريبة"}
PER100 = ("returns", "cancels", "unusual")      # compared, and shown, per 100 invoices (written in words: a digit 100 would read as invented)
RATE = " لكل مية فاتورة"

SYSTEM_RULES = (
    "إنت مساعد لصاحب محلات ملابس في مصر. بتكتب له بالعامية المصرية حاجات تستاهل يراجعها عند الكاشيرية.\n"
    "القواعد:\n"
    f"- سطر واحد لكل كاشير، {MAX_LEADS} سطور بالكتير، كل سطر يبدأ بشرطة (-) والكود بتاع الكاشير زي ما هو (زي كاشير-أ).\n"
    "- دي حاجة تتراجع، مش اتهام: ما تقولش إن حد سرق أو غلط. قول يراجع إيه بالظبط.\n"
    "- استخدم الأرقام اللي في البيانات بس، ونفس الرقم بالظبط. ما تكتبش أي رقم مش موجود: لا نسبة محسوبة ولا فرق ولا ترقيم للسطور.\n"
    "- إنت ما تقدرش تعمل أي حاجة في البرنامج: اقتراحات كنص بس. ما تكتبش روابط."
)


def _r(v, n=1):
    v = round(float(v or 0), n)
    return int(v) if v == int(v) else v


def pseudonyms(users):
    """{user: "كاشير-أ"}: stable (sorted users), unique, no name and no digit (the numbers check counts digits)."""
    out = {}
    for i, u in enumerate(sorted({u for u in users or () if u})):
        out[u] = PREFIX + LETTERS[i % len(LETTERS)] * (i // len(LETTERS) + 1)
    return out


def unmask(text, pseud, names):
    if not text:
        return text or ""
    for user, p in sorted((pseud or {}).items(), key=lambda kv: -len(kv[1])):
        real = (names or {}).get(user) or user
        text = re.sub(re.escape(p) + r"(?![" + LETTERS + r"])", lambda _m, real=real: real, text)
    return text


def rates(row):
    """row: {invoices, returns, cancels, discount, gross, drawer_diffs, unusual}: the comparable signals of one cashier in one branch."""
    gross = float(row.get("gross") or 0)
    return {"returns": int(row.get("returns") or 0), "cancels": int(row.get("cancels") or 0),
            "discount_pct": _r(100.0 * float(row.get("discount") or 0) / gross) if gross > 0 else 0,
            "drawer_diffs": int(row.get("drawer_diffs") or 0), "unusual": int(row.get("unusual") or 0)}


def _per100(sig, v, invoices):
    """Counts compared per 100 invoices (a busy cashier has more returns); the discount % and drawer days as they are."""
    if sig in PER100:
        return 100.0 * v / invoices if invoices else 0.0
    return float(v)


def leads(rows):
    """rows: [{user, branch, invoices, returns, cancels, discount, gross, drawer_diffs, unusual}]. Returns at most MAX_LEADS leads, the
    strongest first: {user, branch, invoices, signals: [(sig, count, cashier's value, branch average of the others)]}: the last two in the unit
    the comparison used (per 100 invoices for PER100, as they are otherwise; Gemini R30 claim 4). A cashier with fewer than MIN_INVOICES
    invoices, or a branch with one cashier, gives no lead (nothing to compare)."""
    by_branch = {}
    for r in rows or ():
        if int(r.get("invoices") or 0) >= MIN_INVOICES and r.get("user"):
            by_branch.setdefault(r.get("branch"), []).append(r)
    out = []
    for branch, group in by_branch.items():
        if len(group) < 2:
            continue
        for r in group:
            mine = rates(r)
            others = [x for x in group if x is not r]
            hits, score = [], 0.0
            for sig in SIGNALS:
                vals = [_per100(sig, rates(o)[sig], int(o.get("invoices") or 0)) for o in others]
                avg = sum(vals) / len(vals)
                me = _per100(sig, mine[sig], int(r.get("invoices") or 0))
                if mine[sig] >= MIN_COUNT[sig] and me >= FACTOR * max(avg, 0.01):
                    hits.append((sig, mine[sig], _r(me), _r(avg)))
                    score += me / max(avg, 0.5)
            if hits:
                out.append({"user": r["user"], "branch": branch, "invoices": int(r.get("invoices") or 0), "signals": hits, "score": score})
    out.sort(key=lambda x: (-x["score"], str(x["branch"]), str(x["user"])))
    return out[:MAX_LEADS]


def build_facts(found, pseud, labels, days):
    out = []
    for f in found:
        item = {"الكاشير": pseud[f["user"]], "الفرع": labels.get(f["branch"], f["branch"]), "الفواتير": str(f["invoices"])}
        for sig, count, me, avg in f["signals"]:
            item[LABEL[sig]] = str(count)
            unit = LABEL[sig] + (RATE if sig in PER100 else "")
            if sig in PER100:
                item[unit] = str(me)
            item[f"متوسط باقي كاشيرية الفرع ({unit})"] = str(avg)
        out.append(item)
    return {"المدة بالأيام": str(int(days)), "حاجات تتراجع": out}


def assert_safe(facts, names=()):
    low = [str(n).strip().lower() for n in names or () if n and len(str(n).strip()) >= 3]
    for s in X._strings(facts):
        if X.looks_personal(s) or X._cost(s):
            raise ValueError("unsafe fact")
        if any(n in s.lower() for n in low):
            raise ValueError("a name in the facts")


def request_body(facts):
    data = json.dumps(facts, ensure_ascii=False)
    return {
        "systemInstruction": {"parts": [{"text": SYSTEM_RULES}]},
        "contents": [{"role": "user", "parts": [{"text": f"البيانات:\n{data}\n\nاكتب لكل كاشير سطر: يراجع إيه."}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 600},
    }


_MARK = re.compile(r"^\s*(?:[-–—•*]+\s*|\d{1,2}\s*[.)\-]\s+)")
ACCUSE = ("سرق", "حرامي", "اختلس", "نصب", "نصاب", "متهم", "اتهام", "steal", "stole", "theft", "thief", "fraud")
_PREFIXES = ("وبال", "فال", "بال", "وال", "ال", "ات", "و", "ف", "ب", "ي", "ت", "ا", "ن")
_TOKEN = re.compile(r"[\w\u0600-\u06FF]+")


def accusing(text):
    """The accusing words of the text, matched as words (a word may carry a common prefix, ال / و / ف / ب / ي / ت / ات, and any ending): «سرقة»,
    «اتسرق» and «نصاب» count; «المنصب», where «نصب» is only inside another word, does not (Gemini R30 claim 3)."""
    found = []
    for tok in _TOKEN.findall(str(text or "").lower()):
        forms = {tok} | {tok[len(p):] for p in _PREFIXES if tok.startswith(p) and len(tok) > len(p) + 1}
        for w in ACCUSE:
            if w not in found and any(f.startswith(w) for f in forms):
                found.append(w)
    return found


def parse_lines(text, n=MAX_LEADS):
    if not isinstance(text, str):
        return []
    out = []
    for line in text.splitlines():
        line = re.sub(r"\s+", " ", X.clean_answer(_MARK.sub("", line))).strip()
        if line:
            out.append(line[:MAX_LINE].strip())
        if len(out) == n:
            break
    return out


def check(lines, facts):
    """(ok, invented numbers). An accusing word refuses the answer too (reported as the word)."""
    if not lines:
        return False, []
    joined = "\n".join(lines)
    bad_words = accusing(joined)
    if bad_words:
        return False, bad_words
    return X.check_answer(joined, facts)


def ready_lines(facts):
    out = []
    for item in facts.get("حاجات تتراجع", []):
        parts = []
        for sig in SIGNALS:
            lab = LABEL[sig]
            if lab not in item:
                continue
            if sig in PER100:
                unit = lab + RATE
                parts.append(f"{lab} {item[lab]} ({unit} {item[unit]}، متوسط باقي الكاشيرية {item[f'متوسط باقي كاشيرية الفرع ({unit})']})")
            else:
                parts.append(f"{lab} {item[lab]} (متوسط باقي الكاشيرية {item[f'متوسط باقي كاشيرية الفرع ({lab})']})")
        out.append(f"راجع {item['الكاشير']} في {item['الفرع']} ({item['الفواتير']} فاتورة في {facts['المدة بالأيام']} يوم): " + "، ".join(parts))
    return out
