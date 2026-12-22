"""AI-3 (D-127 (3), D-126 rules, D-136): the dead-stock action plan, pure part (no Frappe). Tested in tests/paris/test_ai3_logic.py.

For the F19 dead / slow rows a person may see (dead_stock.view_rows), the program builds a few plain facts per item (the item, the branch,
the pieces, the days without a sale, F19's own suggestion: transfer to the branch that sells it, markdown %, return, bundle) and asks the free
Gemini API to write one short line of advice per item in Egyptian Arabic. Rules:
- facts never hold a supplier, a customer, a person, a phone, a cost, a value or a margin; a markdown % is sent only when it keeps the price at
  or above the owner's floor (F37, computed on the server from the cost, which is never sent); otherwise the item is marked "no markdown";
- the model has no tool; every number of its lines must be a number of the facts, else the ready lines below are shown (also with the switch
  off, no key, an outage, a quota refusal or an empty answer);
- suggestions only, as text: nothing moves, no price changes; the owner marks his decision on the F19 list as before."""
import json
import re

from paris_erp import ask_ai_logic as X

MAX_ITEMS = 5
MAX_LINE = 220
ACTION_AR = {"Transfer": "نقل لفرع بيبيعه", "Markdown": "تخفيض السعر", "Return": "مرتجع للمورد", "Bundle": "عرض مجمّع مع صنف تاني", "Keep": "يفضل زي ما هو"}

SYSTEM_RULES = (
    "إنت مساعد لصاحب محلات ملابس في مصر. بتكتب له بالعامية المصرية خطة قصيرة للبضاعة الراكدة.\n"
    "القواعد:\n"
    f"- اكتب سطر واحد لكل صنف، {MAX_ITEMS} سطور بالكتير، كل سطر يبدأ بشرطة (-) واسم الصنف زي ما هو مكتوب، وبعده الخطوة العملية.\n"
    "- استخدم الأرقام اللي في البيانات بس، ونفس الرقم بالظبط. ما تكتبش أي رقم مش موجود: لا نسبة محسوبة ولا مجموع ولا ترقيم للسطور.\n"
    "- لو الصنف مكتوب عليه 'من غير تخفيض' ما تقترحش تخفيض سعر.\n"
    "- إنت ما تقدرش تعمل أي حاجة في البرنامج: اقتراحات كنص بس، وصاحب الشغل هو اللي يقرر. ما تكتبش روابط."
)


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if f == int(f) else round(f, 2)


def item_label(r):
    parts = [str(r.get("model") or r.get("item_code") or "")]
    for k in ("size", "colour"):
        if r.get(k):
            parts.append(str(r[k]))
    return " ".join(p for p in parts if p).strip()


def pick_rows(rows, n=MAX_ITEMS):
    """The branch rows (never the chain rows) with pieces, most pieces x oldest first."""
    live = [r for r in rows or () if not r.get("chain") and (_num(r.get("qty")) or 0) > 0]
    live.sort(key=lambda r: (-(_num(r.get("qty")) or 0) * max(_num(r.get("days_since_last_sale")) or 1, 1), str(r.get("item_code")), str(r.get("branch"))))
    return live[:n]


def markdown_check(price, floor, pct):
    """'ok' when the price after pct % stays at or above the owner's floor; 'below' when it would go under it; 'unknown' when the price or the
    floor (it comes from the cost) is not known. Unknown FAILS CLOSED: the owner's rule is never below cost (Michael, 16 Dec; Gemini R30 claim 1)."""
    price, pct = _num(price), _num(pct)
    if not price or price <= 0 or pct is None or floor in (None, ""):
        return "unknown"
    return "ok" if price * (1 - pct / 100.0) >= float(floor) - 0.005 else "below"


def markdown_allowed(price, floor, pct):
    return markdown_check(price, floor, pct) == "ok"


NO_MARKDOWN = {"below": "من غير تخفيض (تحت الحد بتاعك)", "unknown": "من غير تخفيض (التكلفة مش معروفة)"}


def _why_not(v):
    """markdown_ok's value: 'ok' / 'below' / 'unknown' (True / False from an older caller: ok / below)."""
    if v is True or v == "ok":
        return None
    if v is False or v == "below":
        return "below"
    return "unknown"


def build_facts(rows, labels, markdown_ok):
    """rows: picked F19 rows as the person may see them; labels: {warehouse: branch label}; markdown_ok: {(item, branch): 'ok' / 'below' / 'unknown'}.
    Every value is text (the numbers validator reads the facts' strings)."""
    out = []
    for r in rows:
        f = {"الصنف": item_label(r), "الفرع": labels.get(r.get("branch"), r.get("branch")), "القطع": str(_num(r.get("qty")) or 0)}
        if r.get("days_since_last_sale") is not None:
            f["أيام من غير بيع"] = str(_num(r.get("days_since_last_sale")))
        action = r.get("action") or "Keep"
        why = _why_not(markdown_ok.get((r.get("item_code"), r.get("branch")))) if action == "Markdown" else None
        if action == "Markdown" and why:
            action = "Bundle" if (_num(r.get("qty")) or 0) <= 3 else "Keep"
            f["التخفيض"] = NO_MARKDOWN[why]
        f["اقتراح البرنامج"] = ACTION_AR.get(action, ACTION_AR["Keep"])
        if action == "Transfer":
            f["قطع النقل"] = str(_num(r.get("action_qty")) or 0)
            if r.get("target") and not r.get("target_hidden"):
                f["الفرع اللي بيبيعه"] = labels.get(r["target"], r["target"])
        if action == "Markdown" and r.get("markdown_pct") is not None:
            f["نسبة التخفيض"] = f"{_num(r.get('markdown_pct'))}%"
        out.append(f)
    return {"الأصناف": out}


def assert_safe(facts, names=()):
    """ValueError when a fact holds a phone, an e-mail, a cost word or one of the given names (suppliers, customers, people)."""
    low = [str(n).strip().lower() for n in names or () if n and len(str(n).strip()) >= 3]
    for s in X._strings(facts):
        if X.looks_personal(s) or X._cost(s):
            raise ValueError("unsafe fact")
        t = s.lower()
        if any(n in t for n in low):
            raise ValueError("a name in the facts")


def request_body(facts):
    data = json.dumps(facts, ensure_ascii=False)
    return {
        "systemInstruction": {"parts": [{"text": SYSTEM_RULES}]},
        "contents": [{"role": "user", "parts": [{"text": f"البيانات:\n{data}\n\nاكتب خطة البضاعة الراكدة: سطر لكل صنف."}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 700},
    }


_MARK = re.compile(r"^\s*(?:[-–—•*]+\s*|\d{1,2}\s*[.)\-]\s+)")


def parse_lines(text, n=MAX_ITEMS):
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
    """(ok, invented numbers): every number of the lines must be a number of the facts as sent."""
    if not lines:
        return False, []
    return X.check_answer("\n".join(lines), facts)


def ready_lines(facts):
    """The plan without AI, from F19's own suggestion (the same numbers as the facts)."""
    out = []
    for f in facts.get("الأصناف", []):
        head = f"{f['الصنف']} في {f['الفرع']} ({f['القطع']} قطعة"
        head += f"، {f['أيام من غير بيع']} يوم من غير بيع)" if f.get("أيام من غير بيع") else ")"
        act = f["اقتراح البرنامج"]
        if act == ACTION_AR["Transfer"]:
            where = f" لـ{f['الفرع اللي بيبيعه']}" if f.get("الفرع اللي بيبيعه") else " لفرع بيبيعه"
            tail = f"انقل {f['قطع النقل']} قطعة{where}"
        elif act == ACTION_AR["Markdown"]:
            tail = f"خفّض السعر {f['نسبة التخفيض']}" if f.get("نسبة التخفيض") else "خفّض السعر"
        elif act == ACTION_AR["Return"]:
            tail = "رجّعه للمورد"
        elif act == ACTION_AR["Bundle"]:
            tail = "اعمله عرض مع صنف بيتباع"
        else:
            tail = "سيبه دلوقتي وراجعه الأسبوع الجاي"
        if f.get("التخفيض"):
            tail += " (التكلفة مش معروفة، فمفيش تخفيض)" if "مش معروفة" in f["التخفيض"] else " (التخفيض تحت الحد بتاعك)"
        out.append(f"{head}: {tail}")
    return out
