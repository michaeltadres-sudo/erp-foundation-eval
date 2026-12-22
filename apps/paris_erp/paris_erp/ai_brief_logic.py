"""AI-1 (D-127 (1), D-126 rules, D-136): the AI morning brief - the pure part (no Frappe). Tested in tests/paris/test_ai1_logic.py.

On top of the F20 morning summary, the model writes at most MAX_ACTIONS short actions for today, in plain Egyptian Arabic, from facts the
program computed itself (ai_brief.py reads them; here they become labelled text):
- per branch: yesterday's net sales against the same weekday a week earlier, returns and discounts against their daily average of the
  AVG_DAYS days before (with an "unusual" flag), the drawer difference;
- items about to run out (F22's own branch rows: at most a week of cover left), by model, size and colour; never a supplier or a cost;
- unusual cases of yesterday (F15), cost rules left out; cash differences per cashier.
Aggregates only: never a customer or supplier name, a phone, an e-mail, a purchase cost or value. A cashier is named by a pseudonym
("كاشير-أ"): his name is put back after the numbers check, in the text the owner reads (unmask).
Every number of the answer must be one of the facts' numbers (ask_ai_logic.check_answer, the PAI-2 validator); otherwise the answer is refused
and the brief goes out without the AI part."""
import importlib.util
import json
import os
import re

try:
    from paris_erp import ask_ai_logic as X
    from paris_erp import morning_summary_logic as MSL
except ImportError:                       # the pure tests load this file on its own: the siblings by path
    def _sibling(name):
        spec = importlib.util.spec_from_file_location(name, os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    X = _sibling("ask_ai_logic")
    MSL = _sibling("morning_summary_logic")

MAX_ACTIONS = 3
MAX_ACTION_CHARS = 220
RUNOUT_TOP = 5
RUNOUT_WEEKS = 1               # about to run out: at most this many weeks of cover left at the current selling pace
AVG_DAYS = 28
CASHIERS_TOP = 10
LETTERS = "أبجدهوزحطيكلمنسعفصقرشتثخذضظغ"
PREFIX = "كاشير-"

SYSTEM_RULES = (
    "إنت مساعد لصاحب محلات ملابس في مصر. كل يوم الصبح بتكتب له بالعامية المصرية أهم حاجات يعملها النهارده.\n"
    "القواعد:\n"
    f"- اكتب {MAX_ACTIONS} نقط بالكتير (تلات نقط)، كل نقطة سطر واحد قصير يبدأ بشرطة (-)، وكل نقطة حاجة عملية يعملها النهارده.\n"
    "- استخدم الأرقام اللي في البيانات بس، ونفس الرقم بالظبط زي ما هو مكتوب. ما تكتبش أي رقم مش موجود في البيانات: "
    "لا نسبة محسوبة ولا فرق ولا مجموع ولا توقع ولا ترقيم للنقط.\n"
    "- الكاشير مكتوب بكود (زي كاشير-أ): اكتبه بنفس الكود. الحالة غير المعتادة حاجة تتراجع، مش اتهام لحد.\n"
    "- إنت ما تقدرش تعمل أي حاجة في البرنامج ولا تغيّر بيانات: اقتراحات كنص بس. ما تكتبش روابط.\n"
    "- لو مفيش حاجة مهمة قول كده في نقطة واحدة."
)


# ---------------------------------------------------------------- small helpers
def money(v):
    return MSL.money(v)


def _pct(cur, prev):
    p = MSL.pct(cur, prev)
    if p is None:
        return "لا مبيعات الأسبوع اللي فات"
    return f"{'+' if p > 0 else ''}{p}%"


def _qty(v):
    v = float(v or 0)
    return str(int(v)) if v == int(v) else f"{v:.1f}"


def _drawer(v):
    v = round(float(v or 0))
    if v < 0:
        return f"عجز {money(-v)}"
    if v > 0:
        return f"زيادة {money(v)}"
    return "مضبوط"


def unusual(value, avg):
    """True when yesterday's value is above twice its daily average (any value when the average is nothing)."""
    value, avg = float(value or 0), float(avg or 0)
    return value > 0 and value > 2 * avg


def _cost(s):
    s = str(s).lower()
    return any(m in s for m in X.COST_MARKS)


# ---------------------------------------------------------------- cashier pseudonyms
def pseudonyms(users):
    """{user: "كاشير-أ"}: stable (sorted users), unique, no name and no digit (the numbers check counts digits)."""
    out = {}
    n = len(LETTERS)
    for i, u in enumerate(sorted({u for u in users or () if u})):
        out[u] = PREFIX + LETTERS[i % n] * (i // n + 1)
    return out


def unmask(text, pseud, names):
    """The text with every pseudonym replaced by the person's name (names: {user: full name}), longest pseudonym first."""
    if not text:
        return text or ""
    for user, p in sorted((pseud or {}).items(), key=lambda kv: -len(kv[1])):
        real = (names or {}).get(user) or user
        text = re.sub(re.escape(p) + r"(?![" + LETTERS + r"])", lambda _m, real=real: real, text)
    return text


class Facts(dict):
    """The labelled facts (exactly what is sent), with the pseudonym map kept beside them as an attribute: never in the dict, never sent."""
    pseudonyms = None


def pseudonym_map(facts):
    return dict(getattr(facts, "pseudonyms", None) or {})


# ---------------------------------------------------------------- the facts
def runout(rows):
    """F22's branch rows (item_code, model, size, colour, branch, sold, velocity (per week), on_hand, need) of the items with at most
    RUNOUT_WEEKS weeks of cover left, the shortest cover first."""
    out = []
    for r in rows or ():
        vel = float(r.get("velocity") or 0)
        if vel <= 0 or float(r.get("need") or 0) <= 0:
            continue
        on_hand = max(0.0, float(r.get("on_hand") or 0))
        if on_hand <= vel * RUNOUT_WEEKS:
            out.append(dict(r, _cover=on_hand / vel))
    return sorted(out, key=lambda r: (r["_cover"], -float(r.get("velocity") or 0), str(r.get("branch")), str(r.get("item_code"))))


def item_label(r):
    s = " ".join(str(x) for x in (r.get("model"), r.get("size"), r.get("colour")) if x)
    return (s or str(r.get("item_code") or "?"))[:40]


def build_facts(branches, runout_rows, cashiers, anomalies, labels):
    """branches: [{branch, sales, last_week, returns_count, returns_total, returns_avg, discount_total, discount_avg, drawer_diff}];
    runout_rows: F22 branch rows; cashiers: [{user, branch, diff}]; anomalies: [{branch, rule_label, actor}] (cost rules already left out by
    the caller, and again here); labels: {branch: label}. Returns the labelled facts (text values, a Facts dict) with the pseudonym map as
    its attribute (never in the dict, never sent)."""
    labels = labels or {}
    lab = lambda b: labels.get(b) or MSL.short_branch(b)  # noqa: E731
    out_rows = runout(runout_rows)
    per_branch = {}
    for r in out_rows:
        per_branch[r.get("branch")] = per_branch.get(r.get("branch"), 0) + 1
    an = [a for a in anomalies or () if not _cost(a.get("rule_label") or "") and not a.get("cost_rule")]
    cash = sorted([c for c in cashiers or () if abs(float(c.get("diff") or 0)) >= 0.5], key=lambda c: (-abs(float(c["diff"])), str(c.get("user"))))
    cash = cash[:CASHIERS_TOP]
    pseud = pseudonyms([c.get("user") for c in cash] + [a.get("actor") for a in an])
    facts = Facts({"الفروع": [], "أصناف قربت تخلص": [], "الكاشيرية": [], "حالات غير معتادة أمس": []})
    for b in sorted(branches or (), key=lambda x: (-float(x.get("sales") or 0), str(x.get("branch")))):
        facts["الفروع"].append({
            "الفرع": lab(b["branch"]),
            "مبيعات أمس": money(b.get("sales")),
            "نفس اليوم الأسبوع اللي فات": money(b.get("last_week")),
            "التغيير": _pct(b.get("sales"), b.get("last_week")),
            "عدد المرتجعات أمس": str(int(b.get("returns_count") or 0)),
            "قيمة المرتجعات أمس": money(b.get("returns_total")),
            f"متوسط المرتجعات اليومي آخر {AVG_DAYS} يوم": money(b.get("returns_avg")),
            "مرتجعات غير معتادة": "نعم" if unusual(b.get("returns_total"), b.get("returns_avg")) else "لا",
            "الخصومات أمس": money(b.get("discount_total")),
            f"متوسط الخصومات اليومي آخر {AVG_DAYS} يوم": money(b.get("discount_avg")),
            "خصومات غير معتادة": "نعم" if unusual(b.get("discount_total"), b.get("discount_avg")) else "لا",
            "فرق الأدراج أمس": _drawer(b.get("drawer_diff")),
            "عدد الأصناف اللي قربت تخلص": str(per_branch.get(b["branch"], 0)),
        })
    for r in out_rows[:RUNOUT_TOP]:
        facts["أصناف قربت تخلص"].append({"الفرع": lab(r.get("branch")), "الصنف": item_label(r), "الرصيد": _qty(r.get("on_hand")),
                                          "بيع الأسبوع": _qty(r.get("velocity"))})
    for c in cash:
        facts["الكاشيرية"].append({"الكاشير": pseud[c["user"]], "الفرع": lab(c.get("branch")), "فرق الدرج أمس": _drawer(c.get("diff"))})
    groups = {}
    for a in an:
        k = (a.get("branch"), str(a.get("rule_label") or "?")[:40], a.get("actor"))
        groups[k] = groups.get(k, 0) + 1
    for (b, label, actor), n in sorted(groups.items(), key=lambda kv: (-kv[1], str(kv[0]))):
        row = {"الفرع": lab(b), "النوع": label, "العدد": str(n)}
        if actor:
            row["الكاشير"] = pseud[actor]
        facts["حالات غير معتادة أمس"].append(row)
    facts.pseudonyms = pseud
    return facts


def sendable(facts):
    """The facts as sent (a plain dict)."""
    return {k: v for k, v in (facts or {}).items() if not str(k).startswith("_")}


def has_figures(facts):
    return bool((facts or {}).get("الفروع"))


def _strings(x):
    if isinstance(x, dict):
        for k, v in x.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _strings(v)
    elif x is not None:
        yield str(x)


def assert_safe(facts, names=(), allow=()):
    """Raises ValueError when a fact holds a phone, an e-mail, a cost word or one of `names` (customers, suppliers, people), a value in
    `allow` (the branch labels) aside. A check, not a filter: the brief then goes out without the AI part."""
    allow = {str(a) for a in allow or ()}
    allow_low = {a.lower() for a in allow}
    low_names = sorted({str(n).strip().lower() for n in names or () if n and len(str(n).strip()) >= 3} - allow_low)
    strings = list(_strings(sendable(facts)))
    for s in strings:
        if X.looks_personal(s):
            raise ValueError("a fact looks like a phone or an e-mail")
        if _cost(s):
            raise ValueError("a fact holds a cost word")
    # a name counts as a whole word run (not inside another word: "Ali" is not found in "Alice")
    text = "\n".join(s.lower() for s in strings if s not in allow)
    for n in low_names:
        if n in text and re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", text):
            raise ValueError("a fact holds a person's name")
    return True


def scope_of(viewer, all_branches, one=None):
    """The branches of the brief: every branch for a chain viewer, else his granted branches; `one` narrows to one of them (ValueError when it
    is not his)."""
    allowed = list(all_branches) if viewer.get("chain") else [b for b in all_branches if b in (viewer.get("branches") or set())]
    if one:
        if one not in allowed:
            raise ValueError("not your branch")
        return [one]
    return allowed


# ---------------------------------------------------------------- the request and the answer
def request_body(facts):
    data = json.dumps(sendable(facts), ensure_ascii=False)
    return {
        "systemInstruction": {"parts": [{"text": SYSTEM_RULES}]},
        "contents": [{"role": "user", "parts": [{"text": f"البيانات:\n{data}\n\nاكتب أهم {MAX_ACTIONS} حاجات النهارده بالكتير."}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 600},
    }


_MARK = re.compile(r"^\s*(?:[-–—•*]+\s*|\d{1,2}\s*[.)\-]\s+)")


def parse_actions(text):
    """The answer's first MAX_ACTIONS non-empty lines, without list markers and links, each cut to MAX_ACTION_CHARS."""
    if not isinstance(text, str):
        return []
    out = []
    for line in text.splitlines():
        line = X.clean_answer(_MARK.sub("", line))
        line = re.sub(r"\s+", " ", line).strip()
        if not line:
            continue
        out.append(line[:MAX_ACTION_CHARS].strip())
        if len(out) == MAX_ACTIONS:
            break
    return out


def check(actions, facts):
    """(ok, invented numbers): every number of the actions must be a number of the facts as sent."""
    if not actions:
        return False, []
    return X.check_answer("\n".join(actions), sendable(facts))


def section(actions):
    if not actions:
        return ""
    return "\n".join(["• اقتراحات اليوم (ذكاء اصطناعي، راجعها قبل ما تنفذ):"] + [f"  - {a}" for a in actions])
