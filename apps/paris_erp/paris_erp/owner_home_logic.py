"""F35 (D-089) the owner's home screen on the phone: the arithmetic and the shape of the answer, pure (no Frappe), unit-tested in
tests/paris/test_owner_home.py. paris_erp.owner_home reads the data and decides who may see it (the owner only)."""

# The keys the page knows; the server never sends a label (the Arabic labels live in the page) and never a cost.
ALERT_KEYS = ("overdue", "cheques", "anomalies", "dead_stock", "handover", "backup", "standby", "legal")
COST_WORDS = ("cost", "valuation", "margin", "profit", "incoming", "buying")
TOP = 3                      # items shown on a card: readable in ten seconds
BACKUP_LATE_HOURS = 26       # a daily backup that is more than a day (and a little) old is late


def money(v):
    try:
        return round(float(v or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def pct(now, before):
    """Change from `before` to `now` in percent, one decimal; None when there is nothing to compare with (no sale last week)."""
    now, before = money(now), money(before)
    if abs(before) < 0.005:
        return None
    return round((now - before) / abs(before) * 100.0, 1)


def sales_card(branches, today_rows, week_rows):
    """branches: [(branch, label)]; *_rows: [{"branch", "is_return", "total", "n"}] (sums per branch and kind).
    Net = sales minus returns (a return's total is negative). Count = sales only. Every branch is listed, a branch with no sale too."""
    def fold(rows):
        out = {}
        for r in rows or []:
            b = r.get("branch")
            if not b:
                continue
            o = out.setdefault(b, {"t": 0.0, "c": 0})
            o["t"] += money(r.get("total"))
            if not r.get("is_return"):
                o["c"] += int(r.get("n") or 0)
        return out

    t, w = fold(today_rows), fold(week_rows)
    labels = dict(branches)
    for b in list(t) + list(w):
        labels.setdefault(b, b)
    rows = []
    for b, label in sorted(labels.items(), key=lambda x: (x[1] or "", x[0])):
        tt, ww = money(t.get(b, {}).get("t")), money(w.get(b, {}).get("t"))
        rows.append({"b": b, "n": label, "t": tt, "w": ww, "c": int(t.get(b, {}).get("c", 0)), "p": pct(tt, ww)})
    rows.sort(key=lambda r: (-r["t"], r["n"]))
    tot, wk = money(sum(r["t"] for r in rows)), money(sum(r["w"] for r in rows))
    return {"t": tot, "w": wk, "c": sum(r["c"] for r in rows), "p": pct(tot, wk), "rows": rows}


def cash_card(balances):
    """balances: [{"company", "type": "Cash"|"Bank", "balance"}] -> totals and per company."""
    co = {}
    for r in balances or []:
        k = "cash" if r.get("type") == "Cash" else "bank" if r.get("type") == "Bank" else None
        if not k:
            continue
        c = co.setdefault(r.get("company") or "", {"c": r.get("company") or "", "cash": 0.0, "bank": 0.0})
        c[k] = money(c[k] + money(r.get("balance")))
    rows = sorted(co.values(), key=lambda x: x["c"])
    return {"cash": money(sum(x["cash"] for x in rows)), "bank": money(sum(x["bank"] for x in rows)), "co": rows}


def diff_card(rows, labels=None):
    """rows: [{"branch", "closing", "expected", "counted"}] for the CASH lines of today's submitted closings.
    A difference is counted - expected (negative = short). Returns the total, the closings with a difference and the worst ones."""
    labels = labels or {}
    per = {}
    for r in rows or []:
        d = money(money(r.get("counted")) - money(r.get("expected")))
        key = r.get("closing")
        o = per.setdefault(key, {"b": r.get("branch"), "n": labels.get(r.get("branch"), r.get("branch")), "d": 0.0})
        o["d"] = money(o["d"] + d)
    with_diff = [x for x in per.values() if abs(x["d"]) >= 0.01]
    with_diff.sort(key=lambda x: (-abs(x["d"]), x["n"] or ""))
    return {"t": money(sum(x["d"] for x in with_diff)), "closings": len(per), "n": len(with_diff),
            "short": sum(1 for x in with_diff if x["d"] < 0), "rows": with_diff[:TOP]}


def approvals_card(items, extra=None):
    """items: [{"k": kind, "t": text, "a": amount, "b": branch label, "at": when}] waiting for a decision.
    extra: the approvals inbox (F29) answer when it is present: {"n": count, "top": [...]} (its items replace ours: it already holds them)."""
    if extra and isinstance(extra, dict) and isinstance(extra.get("n"), int):
        top = [dict(x) for x in (extra.get("top") or [])][:TOP]
        return {"n": int(extra["n"]), "top": top, "src": "inbox"}
    items = list(items or [])
    items.sort(key=lambda x: (str(x.get("at") or ""), -money(x.get("a"))))
    return {"n": len(items), "top": items[:TOP], "src": "built_in"}


def level(key, n, extra=None):
    """warn / bad / ok for one alert line (bad: money leaves or protection is down)."""
    extra = extra or {}
    if key == "backup":
        return "ok" if extra.get("ok") else "bad"
    if key == "standby":
        return "ok" if extra.get("ok") else "bad"
    if not n:
        return "ok"
    if key in ("anomalies", "handover") and extra.get("late"):
        return "bad"
    return "warn"


def alert(key, n, amount=None, **extra):
    if key not in ALERT_KEYS:
        raise ValueError(f"unknown alert {key}")
    a = {"k": key, "n": int(n or 0), "lvl": level(key, n, extra)}
    if amount is not None:
        a["a"] = money(amount)
    for k, v in extra.items():
        if v is not None:
            a[k] = v
    return a


def backup_state(newest_epoch, now_epoch, late_hours=BACKUP_LATE_HOURS):
    """The newest backup file's age in whole hours, and whether it is recent enough. No backup at all is not ok."""
    if not newest_epoch:
        return {"ok": False, "age_h": None}
    age = max(0, int((float(now_epoch) - float(newest_epoch)) // 3600))
    return {"ok": age <= late_hours, "age_h": age}


def sort_alerts(alerts):
    order = {"bad": 0, "warn": 1, "ok": 2}
    return sorted(alerts, key=lambda a: (order.get(a.get("lvl"), 3), ALERT_KEYS.index(a["k"]) if a.get("k") in ALERT_KEYS else 99))


def keys_of(x, out=None):
    out = set() if out is None else out
    if isinstance(x, dict):
        for k, v in x.items():
            out.add(str(k).lower())
            keys_of(v, out)
    elif isinstance(x, (list, tuple)):
        for v in x:
            keys_of(v, out)
    return out


def assert_no_cost(payload):
    bad = sorted(k for k in keys_of(payload) if any(w in k for w in COST_WORDS))
    if bad:
        raise ValueError(f"cost keys in the owner home answer: {bad}")
    return payload
