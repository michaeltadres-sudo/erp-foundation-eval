"""TEAM-1 T1 (D-139; design 2.4): the checks of the first managers. One small function per check: check(ctx) -> result dict.

Each check calls the calculator or reads the table that feeds the feature's own screen, so a card and its screen show the same number (no figure
is recomputed). A missing feature is the state `not_installed`, never an error and never «كله تمام». No check calls a gated function as
Administrator or switches the session to the owner (2.4): only the ungated reading cores are used.
T1: EX1, EX2 (executive), ST1 to ST4 (stock), RI1, RI2, RI5 (risk)."""
import importlib.util
import json

import frappe
from frappe.utils import add_days, cint, cstr, flt, get_datetime, getdate

from paris_erp import team_logic as L

STOCKTAKE = "PARIS Stocktake"
ANOMALY = "PARIS Anomaly"
EX1_SKIP = ("stocktake", "transfer", "purchase_order", "month_close")     # ST1, ST3, PU4 and FI9 cover them


def result(outcome, cards=(), complete=True, notes=(), checked=None):
    return {"outcome": outcome, "cards": list(cards), "complete": bool(complete), "notes": list(notes), "checked": checked}


def done(cards, checked=None, complete=True, notes=()):
    return result("cards" if cards else "ok", cards, complete=complete, notes=notes, checked=checked)


def card(check_id, company, branch, identity, severity, headline, amount=None, quantity=None, unit=None, figures=(), evidence=(), route=None,
         people=(), fact_on=None, status=None, is_cost=False):
    return {"check_id": check_id, "company": company or None, "branch": branch or None, "identity": cstr(identity), "severity": severity,
            "headline": L.clean_text(headline), "amount": None if amount is None else flt(amount, 2), "quantity": None if quantity is None else flt(quantity, 2),
            "unit": unit, "figures": [{"label": L.clean_text(f[0], 60), "value": f[1], "cost": bool(f[2]) if len(f) > 2 else False} for f in figures],
            "evidence": [{"doctype": d, "name": n} for d, n in evidence][:20], "route": route if L.route(route) else None,
            "people": sorted({cstr(p).strip() for p in people if cstr(p).strip() and p not in ("Administrator", "Guest")}),
            "fact_on": fact_on, "status": status, "is_cost": bool(is_cost)}


def present(module, doctype=None):
    try:
        if importlib.util.find_spec(f"paris_erp.{module}") is None:
            return False
    except (ImportError, ValueError):
        return False
    return not doctype or bool(frappe.db.exists("DocType", doctype))


def _company_of(warehouse, cache):
    if not warehouse:
        return None
    if warehouse not in cache:
        cache[warehouse] = frappe.db.get_value("Warehouse", warehouse, "company")
    return cache[warehouse]


# ---------------------------------------------------------------- executive
def ex1(ctx):
    """Approvals waiting over 24 h (Medium) / 72 h (High), one standing card per inbox source; the stocktake, transfer, purchase order and
    month close sources are other checks' (F29 approvals.collect in owner mode: the inbox's own reading core)."""
    if not present("approvals"):
        return result("not_installed")
    from paris_erp import approvals as A

    items, states = A.collect(None, owner_mode=True)
    by = {}
    for x in items:
        if x.get("source") in EX1_SKIP or L.approval_severity(x.get("age_hours")) is None:
            continue
        by.setdefault(x["source"], []).append(x)
    cards = []
    for src, rows in sorted(by.items()):
        oldest = max(flt(r.get("age_hours")) for r in rows)
        known = [flt(r["amount"]) for r in rows if r.get("amount") is not None]
        cards.append(card("EX1", None, None, src, L.approval_severity(oldest), f"{rows[0].get('label') or src}: {len(rows)} مستنية موافقتك",
                          amount=sum(known) if known else None, quantity=len(rows), unit="item",
                          figures=[("مستنية", len(rows)), ("أقدم واحدة بالساعات", round(oldest))], route="approvals"))
    bad = [s["key"] for s in states if s.get("state") in ("error",)]
    return done(cards, complete=not bad, notes=[f"source {k}: error" for k in bad])


def ex2(ctx):
    """A shift opened before today and still open: one standing card per opening entry (the cashier is in its people)."""
    from paris_erp import branch as B

    rows = frappe.get_all("POS Opening Entry", filters={"docstatus": 1, "status": "Open", "period_start_date": ["<", f"{ctx['sysday']} 00:00:00"]},
                          fields=["name", "company", "pos_profile", "user", "period_start_date"], limit_page_length=0)
    cards = []
    for r in rows:
        days = max(1, (getdate(ctx["sysday"]) - getdate(r.period_start_date)).days)      # the opening's own time is the System Settings time
        cards.append(card("EX2", r.company, B.branch_of_profile(r.pos_profile), r.name, "High", f"وردية مفتوحة من {days} يوم",
                          quantity=days, unit="day", figures=[("مفتوحة من كام يوم", days)], evidence=[("POS Opening Entry", r.name)],
                          route="pos_opening", people=[r.user], fact_on=get_datetime(r.period_start_date)))
    return done(cards)


# ---------------------------------------------------------------- stock
def _stocktake_rows(ctx, names=None):
    flt_ = {"diff_lines": [">", 0], "submitted_on": ["is", "set"]}
    if names is not None:
        if not names:
            return []
        flt_["name"] = ["in", list(names)]
    else:
        flt_["submitted_on"] = [">=", ctx["since"]]
    return frappe.get_all(STOCKTAKE, filters=flt_, fields=["name", "company", "branch", "status", "tier", "submitted_on", "decided_on", "short_pieces",
                                                              "over_pieces", "diff_lines", "short_value", "over_value", "opened_by",
                                                              "submitted_by", "decided_by", "counters"], limit_page_length=0)


def _counters(text):
    try:
        v = json.loads(text or "[]")
        return [cstr(x) for x in v] if isinstance(v, list) else []
    except ValueError:
        return []


def st1(ctx):
    """ANY stocktake difference, one piece or more, whatever its status (Submitted, Posted, Rejected, Recount, Cancelled; Michael, 11 Dec: any
    difference must show to him, even one piece). One one-off card per stocktake; it closes only when the stocktake is decided AND the owner saw it."""
    if not present("stocktake", STOCKTAKE):
        return result("not_installed")
    names = set(ctx.get("touched_stocktakes") or ())
    rows = _stocktake_rows(ctx)
    if names:
        have = {r.name for r in rows}
        rows += _stocktake_rows(ctx, names - have)
    cards = []
    for r in rows:
        short, over = flt(r.short_pieces), flt(r.over_pieces)
        status_ar = {"Submitted": "مستني قرار", "Posted": "اتعتمد", "Rejected": "اترفض", "Recount": "إعادة عد", "Cancelled": "اتلغى"}.get(r.status, r.status)
        cards.append(card("ST1", r.company, r.branch, r.name, L.stocktake_severity(r.tier), f"فرق جرد: {int(short)} ناقص و{int(over)} زيادة ({status_ar})",
                          quantity=short + over, unit="piece",
                          figures=[("ناقص", short), ("زيادة", over), ("أصناف فيها فرق", cint(r.diff_lines)), ("قيمة الناقص", flt(r.short_value), True),
                                   ("قيمة الزيادة", flt(r.over_value), True)],
                          evidence=[(STOCKTAKE, r.name)], route="stocktake",
                          people=[r.opened_by, r.submitted_by, r.decided_by] + _counters(r.counters), fact_on=get_datetime(r.submitted_on),
                          status=r.status))
    return done(cards, checked={c["identity"] for c in cards})


def st2(ctx):
    """Dead or slow stock per branch, the top five with the ready plan (F19 dead_stock.compute; the value is cost and stays the owner's)."""
    if not present("dead_stock"):
        return result("not_installed")
    from paris_erp import dead_stock as DS

    scope = DS.branches()
    if not scope:
        return result("ok")
    rows, notes = DS.compute(scope, DS.settings(), chain=False, want_value=True)
    by, cache = {}, {}
    for r in rows:
        by.setdefault(r["branch"], []).append(r)
    cards = []
    for br, items in sorted(by.items()):
        items.sort(key=lambda r: (-flt(r.get("qty")), cstr(r.get("item_code"))))
        known = [flt(r["fifo_value"]) for r in items if r.get("fifo_value") is not None]
        whole = all(r.get("fifo_value") is not None and r.get("cost_complete") for r in items)
        top = ", ".join(L.clean_text(r.get("model") or r.get("item_code"), 30) for r in items[:5])
        # the value is purchase cost: it lives only in a cost-marked figure, never in the plain amount (review M3)
        cards.append(card("ST2", _company_of(br, cache), br, br, "Medium", f"{len(items)} صنف راكد أو بطيء: {top}",
                          quantity=sum(flt(r.get("qty")) for r in items), unit="piece",
                          figures=[("أصناف", len(items)), ("قطع", sum(flt(r.get("qty")) for r in items)),
                                   ("قيمتها بالتكلفة" if whole else "قيمتها بالتكلفة (ناقصة)", sum(known), True)],
                          route="dead_stock", is_cost=False))
    return done(cards, notes=notes)


def st3(ctx):
    """Open transfer suggestions (F18): one chain card with the count."""
    if not present("transfer_suggest", "PARIS Transfer Suggestion"):
        return result("not_installed")
    n = frappe.db.count("PARIS Transfer Suggestion", {"status": "Open"})
    if not n:
        return result("ok")
    return done([card("ST3", None, None, "open", "Medium", f"{n} اقتراح نقل بضاعة مستني قرارك", quantity=n, unit="item", figures=[("اقتراحات", n)],
                      route="transfers")])


def st4(ctx):
    """Negative stock today (F17 month_close.c_negative's reading: a Bin holds no history): one standing card per branch."""
    if not present("month_close"):
        return result("not_installed")
    from paris_erp import month_close as MC

    companies = frappe.get_all("Company", pluck="name")
    groups = MC.c_negative(companies, ctx["day"], ctx["day"]) if companies else []
    cards = [card("ST4", g["company"], g["branch"], g["branch"] or "-", "High", f"{g['count']} صنف رصيده بالسالب", quantity=g["count"], unit="item",
                  figures=[("أصناف بالسالب", g["count"])], route="stock_balance") for g in groups]
    return done(cards)


# ---------------------------------------------------------------- risk
def ri1(ctx):
    """F15 unusual cases, by branch, rule and day (PARIS Anomaly rows of the window): one one-off card each; the people of the rows are the
    card's people. A cost rule (below cost, stock adjustment) makes a cost card."""
    if not present("anomaly", ANOMALY):
        return result("not_installed")
    rows = frappe.get_all(ANOMALY, filters={"day": [">=", getdate(ctx["since"])]}, fields=["name", "rule", "rule_label", "day", "branch", "cost_rule",
                                                                                         "evidence", "creation"], limit_page_length=0)
    if not rows:
        return result("ok")
    people = {}
    for p in frappe.get_all("PARIS Anomaly Person", filters={"parent": ["in", [r.name for r in rows]], "parenttype": ANOMALY}, fields=["parent", "user"],
                            limit_page_length=0):
        people.setdefault(p.parent, set()).add(p.user)
    by, cache = {}, {}
    for r in rows:
        by.setdefault((r.branch, r.rule, str(r.day)), []).append(r)
    cards = []
    for (br, rule, day), group in sorted(by.items(), key=lambda kv: (cstr(kv[0][0]), kv[0][1], kv[0][2])):
        no_inv = any(cstr(g.evidence).startswith("Return without an original") for g in group)
        cost = any(cint(g.cost_rule) for g in group)
        who = set().union(*(people.get(g.name, set()) for g in group))
        cards.append(card("RI1", _company_of(br, cache), br, f"{rule}|{day}", L.anomaly_severity(rule, no_inv),
                          f"{group[0].rule_label or rule}: {len(group)} مرة يوم {day}", quantity=len(group), unit="case", figures=[("مرات", len(group))],
                          evidence=[(ANOMALY, g.name) for g in group], route="anomalies", people=who,
                          fact_on=min(get_datetime(g.creation) for g in group), is_cost=cost))
    return done(cards)


def ri2(ctx):
    """AI-2's comparison of each cashier with the others of his branch (ai_cashier.collect + ai_cashier_logic.leads, no model call); the owner's
    alone, about a person (pseudonym on the card; the person is in the card's people and never sees it)."""
    if not present("ai_cashier") or not present("ai_cashier_logic"):
        return result("not_installed")
    from paris_erp import ai_cashier as A
    from paris_erp import ai_cashier_logic as AL

    end = getdate(ctx["day"])
    start = add_days(end, -(cint(getattr(AL, "DEFAULT_DAYS", 28)) - 1))
    found = AL.leads(A.collect(start, end))
    cache, cards = {}, []
    by_branch = {}
    for f in found:
        by_branch.setdefault(f["branch"], []).append(f)
    for br, fs in by_branch.items():
        for n, f in enumerate(sorted(fs, key=lambda x: cstr(x["user"])), 1):
            sigs = len(f.get("signals") or ())
            cards.append(card("RI2", _company_of(br, cache), br, L.person_identity(f["user"], br), "Medium",
                              f"كاشير {n} في الفرع مختلف عن زمايله في {sigs} حاجة", quantity=sigs, unit="signal",
                              figures=[(cstr(s[0]), s[1]) for s in (f.get("signals") or ())][:5] + [("فواتير", f.get("invoices"))],
                              route="cashier_watch", people=[f["user"]]))
    return done(cards)


def ri5(ctx):
    """MON-1's open program health problems (the alerted codes of the health job's state): one Critical standing card per problem."""
    if not present("health", "PARIS Health Settings"):
        return result("not_installed")
    from paris_erp import health as H

    s = H.settings()
    if not s.get("enabled"):
        return result("incomplete", complete=False, notes=["health job off"])
    codes = sorted((s.get("state") or {}).get("alerted") or {})
    return done([card("RI5", None, None, c, "Critical", f"مشكلة في البرنامج: {c}", figures=[("المشكلة", L.clean_text(c, 40))], route="health")
                 for c in codes])


# ---------------------------------------------------------------- finance (T3)
def fi3(ctx):
    """Cheques due inside the owner's window (F10 cheques._open_rows + cheque_logic.due, the same rows as its due list), by direction and branch."""
    if not present("cheques", "PARIS Cheque"):
        return result("not_installed")
    from paris_erp import cheque_logic as Q
    from paris_erp import cheques as CQ

    rows = Q.due(CQ._open_rows(None), ctx["day"], CQ.settings().days_ahead)
    cards, cache = [], {}
    for g in L.cheque_groups(rows, ctx["day"]):
        cards.append(card("FI3", _company_of(g["branch"], cache) if g["branch"] else None, g["branch"], g["identity"], g["severity"],
                          L.cheque_headline(g), amount=g["amount"], quantity=g["count"], unit="cheque",
                          figures=[("عدد الشيكات", g["count"]), ("المبلغ", g["amount"]), ("فات ميعادهم", g["late"])],
                          evidence=[("PARIS Cheque", n) for n in g["names"]], route="cheques", fact_on=g["first"]))
    return done(cards)


def fi4(ctx):
    """Overdue customers by branch (F7 overdue.overdue_rows, the rows of its own list): how many, the amount, the oldest days; no customer name."""
    if not present("overdue"):
        return result("not_installed")
    from paris_erp import overdue as OV

    cards, cache = [], {}
    for g in L.overdue_groups(OV.overdue_rows(today=ctx["day"])):
        cards.append(card("FI4", _company_of(g["branch"], cache) if g["branch"] else None, g["branch"], g["identity"], "Medium", L.overdue_headline(g),
                          amount=g["amount"], quantity=g["customers"], unit="customer",
                          figures=[("عدد العملاء", g["customers"]), ("المبلغ المتأخر", g["amount"]), ("أقدم تأخير بالأيام", g["max_days"])],
                          evidence=[("Sales Invoice", n) for n in g["invoices"]], route="overdue"))
    return done(cards)


def fi6(ctx):
    """Rent, tax or another fixed obligation due inside its reminder days or late (F34 PARIS Obligation, Open)."""
    if not present("obligations", "PARIS Obligation"):
        return result("not_installed")
    from paris_erp import obligations as OB

    default = OB.default_days()
    rows = frappe.get_all("PARIS Obligation", filters={"status": "Open", "due_date": ["is", "set"]},
                          fields=["name", "title", "kind", "company", "branch", "due_date", "amount", "reminder_days"], limit_page_length=0)
    cards = []
    for r in rows:
        x = L.obligation_due(r, ctx["day"], default)
        if not x:
            continue
        cards.append(card("FI6", x["company"], x["branch"], x["identity"], x["severity"], L.obligation_headline(x), amount=x["amount"],
                          quantity=x["days_left"], unit="day", figures=[("المبلغ", x["amount"]), ("الأيام الباقية", x["days_left"])],
                          evidence=[("PARIS Obligation", x["name"])], route="obligations", fact_on=x["due"]))
    return done(cards)


CHECK_FUNCS = {"EX1": ex1, "EX2": ex2, "ST1": st1, "ST2": st2, "ST3": st3, "ST4": st4, "RI1": ri1, "RI2": ri2, "RI5": ri5,
               "FI3": fi3, "FI4": fi4, "FI6": fi6}
