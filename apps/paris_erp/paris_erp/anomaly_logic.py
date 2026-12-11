"""F15 (D-083) 'الحاجات الغريبة': deterministic anomaly rules, pure Python (no Frappe, no AI decision).

Each rule takes plain rows (read by paris_erp.anomaly for one window of days) and a threshold the owner sets, and returns findings:
    {rule, key, branch, actor, people, documents, evidence, figures, cost}
- key: stable for the same facts (rerun = no new row); a later change of the facts gives a new key, so the first row stays (insert only).
- people: every user tied to the item (who made, changed, cancelled, approved or closed it). Nobody but the owner sees an item about himself.
- evidence: text without any figure; figures: the numbers (read only by roles allowed to see them, never cost for staff).
- cost: True for rules whose finding reveals cost or valuation (below_cost, stock_adjust): only users who see cost read them."""
import hashlib

RULES = (
    {"id": "dup_invoice", "label_ar": "فاتورة مكررة", "label_en": "Duplicate invoice", "threshold": 10.0, "unit": "minutes", "min": 1, "max": 1440, "cost": False},
    {"id": "high_discount", "label_ar": "خصم غير عادي", "label_en": "Unusual discount", "threshold": 20.0, "unit": "%", "min": 0, "max": 100, "cost": False},
    {"id": "many_cancels", "label_ar": "إلغاءات أو مرتجعات كتير", "label_en": "Many cancellations or returns", "threshold": 3.0, "unit": "count",
     "min": 1, "max": 1000, "cost": False},
    {"id": "return_no_original", "label_ar": "مرتجع من غير فاتورة أو من فرع تاني", "label_en": "Return without invoice or from another branch",
     "threshold": 0.0, "unit": "", "min": 0, "max": 0, "cost": False},
    {"id": "below_cost", "label_ar": "بيع تحت التكلفة", "label_en": "Sale below cost", "threshold": 0.0, "unit": "%", "min": 0, "max": 100, "cost": True},
    {"id": "price_edited", "label_ar": "سعر اتعدل على الكاشير", "label_en": "Price edited at the till", "threshold": 1.0, "unit": "%", "min": 0, "max": 100,
     "cost": False},
    {"id": "cash_diff_repeat", "label_ar": "فرق خزنة متكرر", "label_en": "Repeated cash difference", "threshold": 2.0, "unit": "count in 7 days",
     "min": 1, "max": 100, "cost": False},
    {"id": "stock_adjust", "label_ar": "تسوية مخزن", "label_en": "Stock adjustment", "threshold": 0.0, "unit": "value", "min": 0, "max": 10 ** 9, "cost": True},
    {"id": "after_close", "label_ar": "تعديل أو إلغاء بعد قفل اليوم", "label_en": "Changed or cancelled after day close", "threshold": 0.0, "unit": "",
     "min": 0, "max": 0, "cost": False},
    {"id": "outside_hours", "label_ar": "شغل بره مواعيد العمل", "label_en": "Activity outside working hours", "threshold": 0.0, "unit": "", "min": 0, "max": 0,
     "cost": False},
)
RULE = {r["id"]: r for r in RULES}
WORK_START, WORK_END = 8 * 60, 23 * 60          # minutes of the day
REPEAT_DAYS = 7
NOT_PEOPLE = ("", "Administrator", "Guest")


def settings_fields():
    out = []
    for r in RULES:
        out += [f"anomaly_{r['id']}_on", f"anomaly_{r['id']}_threshold"]
    return tuple(out + ["anomaly_work_start", "anomaly_work_end"])


def defaults():
    out = {}
    for r in RULES:
        out[f"anomaly_{r['id']}_on"], out[f"anomaly_{r['id']}_threshold"] = 1, r["threshold"]
    out["anomaly_work_start"], out["anomaly_work_end"] = WORK_START, WORK_END
    return out


def _num(v, default):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def read_settings(values):
    """values: the PARIS Settings fields (missing = default). Thresholds are kept inside each rule's bounds."""
    rules = {}
    for r in RULES:
        on = values.get(f"anomaly_{r['id']}_on")
        t = _num(values.get(f"anomaly_{r['id']}_threshold"), r["threshold"]) if values.get(f"anomaly_{r['id']}_threshold") not in (None, "") else r["threshold"]
        rules[r["id"]] = {"on": True if on in (None, "") else bool(int(_num(on, 1))), "threshold": float(min(max(t, r["min"]), r["max"]))}
    ws = values.get("anomaly_work_start")
    we = values.get("anomaly_work_end")
    ws = WORK_START if ws in (None, "") else int(min(max(_num(ws, WORK_START), 0), 1439))
    we = WORK_END if we in (None, "") else int(min(max(_num(we, WORK_END), 0), 1440))
    return {"rules": rules, "work_start": ws, "work_end": we}


# ---------------------------------------------------------------- helpers
def _people(*users):
    return sorted({str(u) for u in users if u and str(u) not in NOT_PEOPLE})


def _key(rule, *parts, facts=None):
    base = ":".join([rule] + [str(p) for p in parts])
    if facts is not None:
        base += ":" + hashlib.sha1(repr(facts).encode()).hexdigest()[:10]
    if len(base) > 140:
        base = base[:120] + ":" + hashlib.sha1(base.encode()).hexdigest()[:12]
    return base


def _finding(rule, key, branch, actor, people, documents, evidence, figures=""):
    return {"rule": rule, "key": key, "branch": branch or None, "actor": actor if actor not in NOT_PEOPLE else None, "people": _people(*people),
            "documents": [list(d) for d in documents], "evidence": evidence, "figures": figures, "cost": RULE[rule]["cost"]}


def _r2(v):
    return round(float(v or 0), 2)


# ---------------------------------------------------------------- the rules
def dup_invoice(invoices, minutes):
    """Same customer, till, amount and item multiset within `minutes`. A walk-in sale of a single line is too common to flag."""
    groups = {}
    for i in invoices:
        if i.get("docstatus") != 1 or i.get("is_return"):
            continue
        items = tuple(sorted((str(c), float(q)) for c, q in i.get("items") or []))
        if i.get("walk_in") and len(items) < 2:
            continue
        groups.setdefault((i.get("customer"), i.get("pos_profile"), _r2(i.get("grand_total")), items), []).append(i)
    out = []
    for rows in groups.values():
        rows.sort(key=lambda r: (r["created"], r["name"]))
        for a, b in zip(rows, rows[1:]):
            if (b["created"] - a["created"]).total_seconds() <= minutes * 60:
                names = sorted([a["name"], b["name"]])
                out.append(_finding("dup_invoice", _key("dup_invoice", *names), b.get("branch"), b.get("owner"), [a.get("owner"), b.get("owner")],
                                    [("Sales Invoice", n) for n in names], "Same customer, till, items and amount a few minutes apart.",
                                    f"{_r2(b.get('grand_total'))}"))
    return out


def high_discount(invoices, pct):
    out = []
    for i in invoices:
        if i.get("is_return") or i.get("docstatus") not in (1, 2):
            continue
        line = max([float(d or 0) for d in i.get("line_discounts") or []] or [0])
        eff = 100 * (1 - (1 - float(i.get("additional_discount_percentage") or 0) / 100) * (1 - line / 100))
        lt = float(i.get("list_total") or 0)
        if lt > 0 and i.get("after_discount") is not None:     # a flat discount (an amount on the invoice, a lower rate on a line) counts too
            eff = max(eff, 100 * (1 - float(i.get("after_discount") or 0) / lt))
        if eff > pct + 1e-9:
            out.append(_finding("high_discount", _key("high_discount", i["name"], facts=round(eff, 2)), i.get("branch"), i.get("owner"),
                                [i.get("owner"), i.get("modified_by")], [("Sales Invoice", i["name"])], "Discount above the owner's limit.",
                                f"{round(eff, 2)}%"))
    return out


def many_cancels(events, count):
    """Cancellations and returns: per user and day, and per shift (POS Opening Entry)."""
    groups = {}
    for e in events:
        groups.setdefault(("user", e.get("user"), e.get("day")), []).append(e)
        if e.get("shift"):
            groups.setdefault(("shift", e["shift"]), []).append(e)
    out, seen = [], set()
    for g, rows in sorted(groups.items(), key=lambda kv: str(kv[0])):
        if len(rows) < count:
            continue
        docs = tuple(sorted({(r["doctype"], r["name"]) for r in rows}))
        if docs in seen:
            continue
        seen.add(docs)
        users = [r.get("user") for r in rows]
        actor = g[1] if g[0] == "user" else (users[0] if len(set(users)) == 1 else None)
        branches = {r.get("branch") for r in rows}
        out.append(_finding("many_cancels", _key("many_cancels", *[str(x) for x in g], facts=docs), branches.pop() if len(branches) == 1 else None,
                            actor, users, docs, f"{len(docs)} cancellations or returns ({'one user, one day' if g[0] == 'user' else 'one shift'})."))
    return out


def return_no_original(returns):
    out = []
    for r in returns:
        if r.get("approval_used"):
            continue
        if not r.get("return_against"):
            why = "Return without an original invoice."
        elif r.get("original_branch") != r.get("branch"):
            why = "Return of an invoice of another branch."
        else:
            continue
        out.append(_finding("return_no_original", _key("return_no_original", r["name"]), r.get("branch"), r.get("owner"), [r.get("owner")],
                            [("Sales Invoice", r["name"])] + ([("Sales Invoice", r["return_against"])] if r.get("return_against") else []), why))
    return out


def _by_invoice(lines, test):
    groups = {}
    for ln in lines:
        if not ln.get("is_return") and test(ln):
            groups.setdefault(ln["invoice"], []).append(ln)
    return groups


def below_cost(lines, pct):
    def low(ln):
        cost = float(ln.get("incoming_rate") or 0)
        return not ln.get("is_free") and cost > 0 and float(ln.get("net_rate") or 0) < cost * (1 - pct / 100) - 1e-9
    out = []
    for name, rows in sorted(_by_invoice(lines, low).items()):
        figs = "; ".join(f"{r.get('item_code')}: {_r2(r.get('net_rate'))} < {_r2(r.get('incoming_rate'))}" for r in rows)
        out.append(_finding("below_cost", _key("below_cost", name, facts=figs), rows[0].get("branch"), rows[0].get("owner"),
                            [rows[0].get("owner"), rows[0].get("modified_by")], [("Sales Invoice", name)],
                            f"Items sold below cost: {', '.join(sorted({str(r.get('item_code')) for r in rows}))}.", figs))
    return out


def price_edited(lines, pct):
    def edited(ln):
        plr = float(ln.get("price_list_rate") or 0)
        if plr <= 0:
            return False
        expected = plr * (1 - float(ln.get("discount_percentage") or 0) / 100)
        return abs(float(ln.get("rate") or 0) - expected) > max(expected * pct / 100, 0.01)
    out = []
    for name, rows in sorted(_by_invoice(lines, edited).items()):
        figs = "; ".join(f"{r.get('item_code')}: {_r2(r.get('rate'))} / {_r2(r.get('price_list_rate'))}" for r in rows)
        out.append(_finding("price_edited", _key("price_edited", name, facts=figs), rows[0].get("branch"), rows[0].get("owner"),
                            [rows[0].get("owner"), rows[0].get("modified_by")], [("Sales Invoice", name)],
                            f"Price differs from the price list: {', '.join(sorted({str(r.get('item_code')) for r in rows}))}.", figs))
    return out


def _date(v):
    import datetime as _dt
    return v if isinstance(v, _dt.date) and not isinstance(v, _dt.datetime) else _dt.date.fromisoformat(str(v)[:10])


def cash_diff_repeat(closings, count, today):
    import datetime as _dt
    start = _date(today) - _dt.timedelta(days=REPEAT_DAYS)
    per_user = {}
    for c in closings:
        if abs(float(c.get("difference") or 0)) > 0.01 and _date(c["day"]) > start:
            per_user.setdefault(c.get("user"), []).append(c)
    out = []
    for user, rows in sorted(per_user.items(), key=lambda kv: str(kv[0])):
        if len(rows) < count:
            continue
        rows.sort(key=lambda r: (str(r["day"]), r["name"]))
        last = rows[-1]
        branches = {r.get("branch") for r in rows}
        out.append(_finding("cash_diff_repeat", _key("cash_diff_repeat", user, last["name"]), branches.pop() if len(branches) == 1 else None, user, [user],
                            [("POS Closing Entry", r["name"]) for r in rows], f"{len(rows)} shift closings with a cash difference in {REPEAT_DAYS} days.",
                            "; ".join(f"{r['name']}: {_r2(r.get('difference'))}" for r in rows)))
    return out


def stock_adjust(docs, min_value):
    """No stocktake document exists yet, so every stock adjustment is listed (opening stock and the setup load excepted)."""
    out = []
    for d in docs:
        if d.get("is_opening") or d.get("during_setup") or abs(float(d.get("value") or 0)) < min_value:
            continue
        out.append(_finding("stock_adjust", _key("stock_adjust", d["doctype"], d["name"]), d.get("branch"), d.get("owner"), [d.get("owner"), d.get("modified_by")],
                            [(d["doctype"], d["name"])], f"{d['doctype']} outside a stocktake.", f"{_r2(d.get('value'))}"))
    return out


def after_close(events, closings):
    out = []
    for e in events:
        for c in closings:
            if c.get("pos_profile") == e.get("pos_profile") and c["period_start"] <= e["posted"] <= c["period_end"] and e["at"] > c["closed_at"]:
                out.append(_finding("after_close", _key("after_close", e["doctype"], e["name"], e.get("kind")), e.get("branch"), e.get("user"),
                                    [e.get("user")], [(e["doctype"], e["name"]), ("POS Closing Entry", c["name"])],
                                    f"{e.get('kind', 'change').capitalize()} after the day was closed."))
                break
    return out


def _inside(minute, start, end):
    return start <= minute < end if start < end else (minute >= start or minute < end)


def outside_hours(acts, start, end):
    groups = {}
    for a in acts:
        if str(a.get("user") or "") in NOT_PEOPLE:
            continue
        m = a["at"].hour * 60 + a["at"].minute
        if not _inside(m, start, end):
            groups.setdefault((a["user"], a["at"].date().isoformat(), a.get("branch")), []).append(a)
    out = []
    for (user, day, branch), rows in sorted(groups.items(), key=lambda kv: (str(kv[0][0]), kv[0][1], str(kv[0][2]))):
        docs = sorted({(r["doctype"], r["name"]) for r in rows})
        out.append(_finding("outside_hours", _key("outside_hours", user, day, branch or "-", facts=docs), branch, user, [user], docs,
                            f"{len(docs)} documents made outside working hours."))
    return out


# ---------------------------------------------------------------- running and reading
def run_rules(data, s, today):
    r = s["rules"]
    out = []
    if r["dup_invoice"]["on"]:
        out += dup_invoice(data.get("invoices", []), r["dup_invoice"]["threshold"])
    if r["high_discount"]["on"]:
        out += high_discount(data.get("invoices", []), r["high_discount"]["threshold"])
    if r["many_cancels"]["on"]:
        out += many_cancels(data.get("cancel_events", []), r["many_cancels"]["threshold"])
    if r["return_no_original"]["on"]:
        out += return_no_original(data.get("returns", []))
    if r["below_cost"]["on"]:
        out += below_cost(data.get("lines", []), r["below_cost"]["threshold"])
    if r["price_edited"]["on"]:
        out += price_edited(data.get("lines", []), r["price_edited"]["threshold"])
    if r["cash_diff_repeat"]["on"]:
        out += cash_diff_repeat(data.get("closings", []), r["cash_diff_repeat"]["threshold"], today)
    if r["stock_adjust"]["on"]:
        out += stock_adjust(data.get("stock_docs", []), r["stock_adjust"]["threshold"])
    if r["after_close"]["on"]:
        out += after_close(data.get("change_events", []), data.get("closing_periods", []))
    if r["outside_hours"]["on"]:
        out += outside_hours(data.get("acts", []), s["work_start"], s["work_end"])
    return out


def visible(f, v):
    """v: {user, owner, may_view, chain, branches, sees_cost}. The fixed guards (D-097: never configurable) come before the per-person rule:
    nobody but the owner sees an item about himself; cost items only for who sees cost; a branch user only his branches."""
    if v.get("owner"):
        return True
    if not v.get("may_view"):
        return False
    me = str(v.get("user") or "").strip().casefold()
    if me in {str(p).strip().casefold() for p in f.get("people") or []}:
        return False
    if f.get("cost") and not v.get("sees_cost"):
        return False
    if v.get("chain"):
        return True
    return bool(f.get("branch")) and f["branch"] in set(v.get("branches") or ())


def owner_message(count, day):
    """The queued WhatsApp summary: a count only (other staff can read pending messages), the details are in the app."""
    if not count:
        return None
    return f"PARIS: {count} حاجة غريبة اتسجلت لحد {day}. التفاصيل في التطبيق: شاشة الحاجات الغريبة."
