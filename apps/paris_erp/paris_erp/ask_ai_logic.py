"""PAI-2 (D-126) "اسأل باريس" with the free Gemini API: the pure part (no Frappe). Tested in tests/paris/test_ask_ai_logic.py.

Michael's rules (D-126, 18 Dec 2026):
- only figures the program already computed are sent: the labelled figures of the PAI-1 answers (ask_logic), filtered here per question, never
  their sentences; never a customer or supplier name, a phone, an e-mail, a purchase cost or value, a margin, a document;
- the model gets no tool: it can only write text (analysis and suggestions);
- every number in its answer must be one of the facts' numbers (Arabic or Latin digits, thousands separators, decimals and % read the same
  way); otherwise the answer is refused and the ready PAI-1 answers are shown;
- quota, terms, outage, a blocked or cut answer: the ready answers, no error.
Known limit of the validator: a number written in words ("خمستاشر") is not a digit and is not checked."""
import json
import re
from decimal import Decimal, InvalidOperation

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
MAX_QUESTION = 300
MAX_ANSWER = 2000
MODEL_RE = re.compile(r"^[a-z0-9][a-z0-9.\-]{0,62}$")

# the PAI-1 questions whose figures may be sent; margin (gross margin = sales - cost) is never sent
AI_QUESTIONS = ("sales_today", "reorder", "overdue", "branch_rank", "dead_stock", "cashflow", "anomalies", "approvals", "sales_compare")
# per question: the figure labels that may be sent (None = every label, after the generic filters); a branch's own label is always allowed
# where marked "branches"
KEEP = {
    "sales_today": None,
    "reorder": ({"عدد الموردين", "عدد الأصناف", "إجمالي القطع المقترحة", "عدد الأصناف الناقصة", "القطع المطلوبة"}, "branches"),
    "overdue": ({"عدد العملاء", "إجمالي المتأخر", "أقدم تأخير (يوم)"}, None),
    "branch_rank": None,
    "dead_stock": ({"عدد الأصناف", "إجمالي القطع"}, "branches"),
    "cashflow": None,
    "anomalies": None,
    "approvals": None,
    "sales_compare": None,          # net sales per period and branch, changes in %: no name, no cost
}
# a figure whose label or value holds one of these is never sent, whatever the question
COST_MARKS = ("تكلفة", "التكلفة", "بالتكلفة", "هامش", "القيمة التقريبية", "سعر الشراء", "cost", "margin", "fifo", "valuation", "purchase")

_ARABIC = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬٪", "01234567890123456789.,%")
_NUM = re.compile(r"\d+(?:[.,]\d+)*")
_MARKER = re.compile(r"^\s*\d{1,2}\s*[.)\-]\s+", re.M)
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
_LONG_RUN = re.compile(r"(?:\+?\d[\s\-]?){7,}")
_LINK = re.compile(r"(?:https?://|www\.)\S+", re.I)
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}:\d{2}(?::\d{2})?\b")

SYSTEM_RULES = (
    "إنت مساعد لصاحب محلات ملابس في مصر ولمديرين فروعه، بتكتب بالعامية المصرية وباختصار.\n"
    "القواعد:\n"
    "- استخدم الأرقام اللي في البيانات بس، ونفس الرقم بالظبط زي ما هو مكتوب. ما تكتبش أي رقم مش موجود في البيانات: "
    "لا نسبة محسوبة ولا فرق ولا توقع ولا ترقيم للنقط.\n"
    "- اكتب تحليل قصير واقتراحات عملية كنص بس. إنت ما تقدرش تعمل أي حاجة في البرنامج ولا تغيّر أي بيانات.\n"
    "- لو البيانات مش كفاية للسؤال قول كده بوضوح.\n"
    "- ما تكتبش روابط، واستخدم شرطة (-) في أول كل نقطة بدل الأرقام.\n"
    "- البيانات أرقام مجمعة من البرنامج وتخص اللي بيسأل بس."
)


def to_latin(s):
    return str(s).translate(_ARABIC)


def numbers(text):
    """The numbers of a text as Decimals (absolute values), Arabic or Latin digits; a list marker at a line's start is not a number."""
    if not isinstance(text, str):
        return []
    t = _MARKER.sub("", to_latin(text))
    out = []
    for tok in _NUM.findall(t):
        parts = tok.split(".")
        whole = parts[0].replace(",", "")
        dec = parts[1].replace(",", "") if len(parts) == 2 else ""
        if len(parts) > 2:                      # 2026.12.20 style: each part is its own number
            out.extend(Decimal(p.replace(",", "")) for p in parts if p.replace(",", ""))
            continue
        try:
            v = Decimal(f"{whole}.{dec}") if dec else Decimal(whole)
        except InvalidOperation:
            continue
        out.append(_norm(v))
    return out


def _norm(v):
    v = abs(v)
    n = v.normalize()
    return n.quantize(Decimal(1)) if n == n.to_integral() else n


def _strings(x):
    if isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _strings(v)
    elif isinstance(x, str):
        yield x


def fact_numbers(facts):
    out = set()
    for s in _strings(facts):
        out.update(numbers(s))
    return out


def check_answer(answer, facts):
    """(ok, the numbers of the answer that are not in the facts, as text). An empty or non-text answer is refused."""
    if not isinstance(answer, str) or not answer.strip():
        return False, []
    known = fact_numbers(facts)
    bad = []
    for n in numbers(answer):
        if n not in known:
            s = format(n, "f")
            if s not in bad:
                bad.append(s)
    return not bad, bad


def looks_personal(s):
    s = to_latin(s)
    if _EMAIL.search(s):
        return True
    s = _DATE.sub(" ", s)                       # a date (2026-12-20) or a time is not a phone
    return any(len(re.sub(r"\D", "", m)) >= 7 for m in re.findall(r"\+?\d[\d\s\-]{6,}\d", s))


def _cost(s):
    s = str(s).lower()
    return any(m in s for m in COST_MARKS)


def safe_facts(qid, ans, branch_labels):
    """{"question", "figures"} of one PAI-1 answer, filtered for sending; None for a question that is never sent."""
    if qid not in AI_QUESTIONS or not isinstance(ans, dict):
        return None
    keep = KEEP[qid]
    labels, branches = (keep if keep else (None, None))
    out = []
    for f in ans.get("figures") or []:
        label, value = str(f.get("label", "")), str(f.get("value", ""))
        if looks_personal(label) or looks_personal(value) or _cost(label) or _cost(value):
            continue
        if labels is not None and label not in labels and not (branches and label in (branch_labels or ())):
            continue
        out.append({"label": label, "value": value})
    title = ans.get("title") or qid
    return {"question": title, "figures": out}


def scrub_question(q):
    """The person's own question: control characters, e-mails and phone-like digit runs removed, cut to MAX_QUESTION."""
    if not isinstance(q, str):
        return ""
    q = _CTRL.sub(" ", q)
    q = _EMAIL.sub("[…]", q)
    q = _LONG_RUN.sub(lambda m: "[رقم] " if len(re.sub(r"\D", "", to_latin(m.group(0)))) >= 7 else m.group(0), to_latin(q))
    q = re.sub(r"\s+", " ", q).strip()
    return q[:MAX_QUESTION]


MAX_WORDS = 6            # a name of up to six words (review note 1, 19 Dec)
MAX_WINDOWS = 800          # PAI-3b: room for the runs without their one-letter prefix (was 400)
_PUNCT = "؟?!.,،:;()[]«»\"'"


PREFIXES = "وفبلك"       # Arabic one-letter prefixes that stick to the next word ("ونور"); scrub_names keeps them


def name_windows(q):
    """Every run of 1 to MAX_WORDS consecutive words of the question (punctuation trimmed): the candidates looked up as names. PAI-3b (lab,
    21 Dec): each run whose first word starts with a one-letter prefix (PREFIXES) is also looked up without it ("ونور الهدى" -> "نور الهدى")."""
    words = [w.strip(_PUNCT) for w in str(q or "").split()]
    words = [w for w in words if w]
    out = set()
    for i in range(len(words)):
        for n in range(1, MAX_WORDS + 1):
            if i + n <= len(words):
                run = words[i:i + n]
                cands = [" ".join(run)]
                if len(run[0]) > 1 and run[0][0] in PREFIXES:
                    cands.append(" ".join([run[0][1:]] + run[1:]))
                for c in cands:
                    out.add(c)
                    if len(out) >= MAX_WINDOWS:
                        return out
    return out


def scrub_names(q, names):
    """The question with every known name (3 letters or more, whole words only, the longest first) replaced by [اسم]."""
    if not q or not names:
        return q or ""
    for name in sorted((n for n in names if isinstance(n, str) and len(n.strip()) >= 3), key=len, reverse=True):
        # an Arabic one-letter prefix (و ف ب ل ك) may stick to the name ("ونور"): it stays, the name goes
        q = re.sub(r"(?<!\w)([وفبلك]?)" + re.escape(name.strip()) + r"(?!\w)", r"\1[اسم]", q)
    return q

def valid_model(m):
    return isinstance(m, str) and bool(MODEL_RE.match(m))


def endpoint(model):
    if not valid_model(model):
        raise ValueError("bad model id")
    return API.format(model=model)


def request_body(question, facts):
    """The Gemini generateContent body: the rules, the facts (labelled figures) and the question. No tool, low temperature."""
    data = json.dumps(facts, ensure_ascii=False)
    return {
        "systemInstruction": {"parts": [{"text": SYSTEM_RULES}]},
        "contents": [{"role": "user", "parts": [{"text": f"البيانات:\n{data}\n\nالسؤال:\n{question}"}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 800},
    }


def answer_text(resp):
    """The text of the first candidate, or None (no candidate, blocked, cut by the token limit, anything odd)."""
    try:
        c = resp["candidates"][0]
        if c.get("finishReason") not in (None, "STOP"):
            return None
        t = "".join(p.get("text", "") for p in c["content"]["parts"] if isinstance(p, dict))
    except (KeyError, IndexError, TypeError, AttributeError):
        return None
    return t if t.strip() else None


def clean_answer(t):
    t = _LINK.sub("", str(t))
    t = _CTRL.sub(" ", t)
    t = re.sub(r"[ \t]+", " ", t).strip()
    return t[:MAX_ANSWER]
