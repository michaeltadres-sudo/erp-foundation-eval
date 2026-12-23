"""TEAM-1 T1 (D-139; design 2.4): the checks of the first managers. One small function per check: check(ctx) -> result dict.

Each check calls the calculator or reads the table that feeds the feature's own screen, so a card and its screen show the same number (no figure
is recomputed). A missing feature is the state `not_installed`, never an error and never «كله تمام». No check calls a gated function as
Administrator or switches the session to the owner (2.4): only the ungated reading cores are used.
T1: EX1, EX2 (executive), ST1 to ST4 (stock), RI1, RI2, RI5 (risk)."""
import datetime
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
                                                                                         "evidence", "documents", "creation"], limit_page_length=0)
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
        c = card("RI1", _company_of(br, cache), br, f"{rule}|{day}", L.anomaly_severity(rule, no_inv),
                 f"{group[0].rule_label or rule}: {len(group)} مرة يوم {day}", quantity=len(group), unit="case", figures=[("مرات", len(group))],
                 evidence=[(ANOMALY, g.name) for g in group], route="anomalies", people=who,
                 fact_on=min(get_datetime(g.creation) for g in group), is_cost=cost)
        docs = set()
        for g in group:
            try:
                docs |= {tuple(d) for d in json.loads(g.documents or "[]") if isinstance(d, (list, tuple)) and len(d) == 2}
            except ValueError:
                pass
        c["docs"] = sorted(docs)         # the documents behind it: «one problem, one card» (team._drop_covered); not stored
        c["rule"], c["day"] = rule, day
        cards.append(c)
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


TRANSFER_DAYS = 3          # ST5
DAMAGED_DAYS = 7           # ST6
DRAFT_PO_DAYS = 2          # PU4


def fi2(ctx):
    """A cash handover not confirmed within the owner's hours, or confirmed with a difference nobody booked yet (F25 PARIS Cash Handover)."""
    if not present("cash_handover", "PARIS Cash Handover"):
        return result("not_installed")
    from paris_erp import cash_handover as HO

    late = HO.settings().late_hours
    rows = frappe.get_all("PARIS Cash Handover", filters={"status": ["in", ["Pending", "Confirmed with Difference"]]},
                          fields=["name", "branch", "company", "amount", "status", "sent_on", "from_user", "to_user", "difference", "difference_status",
                                  "confirmed_on"], limit_page_length=0)
    cards = []
    for r in rows:
        x = L.handover_problem(r, ctx["now"], late)
        if not x:
            continue
        cards.append(card("FI2", r.company, r.branch, x["identity"], x["severity"], x["headline"], amount=x["amount"], quantity=x["hours"],
                          unit="hour" if x["hours"] is not None else None, figures=[("المبلغ" if x["hours"] is not None else "الفرق", x["amount"])],
                          evidence=[("PARIS Cash Handover", r.name)], route="handover", people=[r.from_user, r.to_user],
                          fact_on=get_datetime(r.confirmed_on or r.sent_on)))
    return done(cards)


def st5(ctx):
    """A branch transfer sent and not confirmed by the receiving branch after 3 days (Stock Entry Material Transfer, paris_receipt_status Pending)."""
    if not frappe.db.has_column("Stock Entry", "paris_receipt_status"):
        return result("not_installed")
    rows = frappe.db.sql("""select se.`name`, se.`company`, se.`posting_date`, se.`owner`,
                                   (select sed.`t_warehouse` from `tabStock Entry Detail` sed where sed.`parent` = se.`name` order by sed.`idx` limit 1) as `target`
                            from `tabStock Entry` se
                            where se.`docstatus` = 1 and se.`purpose` = 'Material Transfer' and se.`paris_receipt_status` = 'Pending'""", as_dict=True)
    cards = []
    for r in rows:
        if not L.late_after(r.posting_date, ctx["sysday"], TRANSFER_DAYS):
            continue
        days = L.days_waiting(r.posting_date, ctx["sysday"])
        cards.append(card("ST5", r.company, r.target, r.name, "Medium", f"تحويل وصل الفرع وما اتأكدش من {days} يوم", quantity=days, unit="day",
                          figures=[("مستني من كام يوم", days)], evidence=[("Stock Entry", r.name)], route="transfers_in", people=[r.owner],
                          fact_on=get_datetime(r.posting_date)))
    return done(cards)


def st6(ctx):
    """Damaged lots still waiting for the owner's decision after 7 days, by branch (F31 PARIS Damaged Lot, Recorded; the value is cost)."""
    if not present("damaged", "PARIS Damaged Lot"):
        return result("not_installed")
    from paris_erp import damaged_logic as DL

    rows = frappe.get_all("PARIS Damaged Lot", filters={"status": DL.OPEN}, fields=["name", "company", "branch", "qty", "value", "recorded_on"],
                          limit_page_length=0)
    cards, cache = [], {}
    for g in L.damaged_groups(rows, ctx["now"], DAMAGED_DAYS):
        cards.append(card("ST6", _company_of(g["branch"], cache) if g["branch"] else None, g["branch"], g["identity"], "Medium",
                          f"{g['lots']} بضاعة تالفة مستنية قرارك، أقدمها من {g['days']} يوم", quantity=g["qty"], unit="piece",
                          figures=[("عدد الدفعات", g["lots"]), ("القطع", g["qty"]), ("القيمة", g["value"], True)],
                          evidence=[("PARIS Damaged Lot", n) for n in g["names"]], route="damaged"))
    return done(cards)


def fi9(ctx):
    """A month not closed yet for a company that sells (F17's own PARIS lock, month_close.is_locked): the months since the team was switched on,
    at most the 3 before this one; the month just ended from day 5 (review High: an older open month keeps its card on days 1 to 4)."""
    if not present("month_close"):
        return result("not_installed")
    from paris_erp import month_close as MC

    spans = L.months_to_check(ctx["day"], ctx.get("started_on"), 3)
    companies = sorted({c for c in frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="company") if c})     # companies that sell (review)
    cards = []
    for first, last in spans:
        month = first.strftime("%Y-%m")
        for co in companies:
            if MC.is_locked(co, last):
                continue
            cards.append(card("FI9", co, None, month, "Medium", f"شهر {month} لسه ما اتقفلش", figures=[("الشهر", month)], route="month_close",
                              fact_on=get_datetime(last)))
    return done(cards)


def pu2(ctx):
    """A supplier's price went up (F30 PARIS Supplier Alert, Price Change / Landed Cost, Open): the owner's alone; every figure is cost."""
    if not present("supplier_watch", "PARIS Supplier Alert"):
        return result("not_installed")
    from paris_erp import supplier_watch_logic as SW

    rows = frappe.get_all("PARIS Supplier Alert", filters={"kind": ["in", list(SW.COST_KINDS)], "status": "Open"},
                          fields=["name", "kind", "supplier", "item_code", "branch", "old_rate", "new_rate", "difference_percent", "creation"],
                          limit_page_length=0)
    cards, cache = [], {}
    for r in rows:
        what = "تكلفة الوصول" if r.kind == "Landed Cost" else "سعر الشرا"
        cards.append(card("PU2", _company_of(r.branch, cache) if r.branch else None, r.branch, r.name, "Medium",
                          f"{what} زاد للصنف {r.item_code} عند {r.supplier}",
                          figures=[("السعر القديم", flt(r.old_rate), True), ("السعر الجديد", flt(r.new_rate), True), ("نسبة الزيادة", flt(r.difference_percent), True)],
                          evidence=[("PARIS Supplier Alert", r.name)], route="supplier_alerts", fact_on=get_datetime(r.creation), is_cost=True))
    return done(cards)


def pu3(ctx):
    """A return to a supplier waiting for its credit note (F30 PARIS Supplier Alert, Awaiting Credit Note, Open); the value is cost."""
    if not present("supplier_watch", "PARIS Supplier Alert"):
        return result("not_installed")
    from paris_erp import supplier_watch_logic as SW

    rows = frappe.get_all("PARIS Supplier Alert", filters={"kind": SW.RETURN_KIND, "status": "Open"},
                          fields=["name", "supplier", "branch", "return_receipt", "return_date", "age_days", "value", "remaining"], limit_page_length=0)
    cards, cache = [], {}
    for r in rows:
        cards.append(card("PU3", _company_of(r.branch, cache) if r.branch else None, r.branch, r.name, "Medium",
                          f"مرتجع للمورد {r.supplier} مستني إشعار خصم من {cint(r.age_days)} يوم", quantity=cint(r.age_days), unit="day",
                          figures=[("أيام الانتظار", cint(r.age_days)), ("القيمة", flt(r.value), True), ("الباقي", flt(r.remaining), True)],
                          evidence=[("PARIS Supplier Alert", r.name)] + ([("Purchase Receipt", r.return_receipt)] if r.return_receipt else []),
                          route="supplier_alerts", fact_on=get_datetime(r.return_date) if r.return_date else None))
    return done(cards)


def pu4(ctx):
    """A PARIS draft purchase order not approved after 2 days (F22 drafts, Purchase Order docstatus 0 with its mark); the total is cost."""
    if not present("auto_po"):
        return result("not_installed")
    from paris_erp import auto_po as AP

    if not frappe.db.has_column("Purchase Order", AP.MARK_FIELD):
        return result("not_installed")
    rows = frappe.get_all("Purchase Order", filters={"docstatus": 0, AP.MARK_FIELD: ["is", "set"]},
                          fields=["name", "company", "supplier", "set_warehouse", "grand_total", "creation", "owner"], limit_page_length=0)
    cards = []
    for r in rows:
        if not L.waiting_over(r.creation, ctx["now"], DRAFT_PO_DAYS):
            continue
        days = (ctx["now"] - get_datetime(r.creation)).days
        cards.append(card("PU4", r.company, r.set_warehouse, r.name, "Medium", f"طلب شرا للمورد {r.supplier} مستني موافقتك من {days} يوم",
                          quantity=days, unit="day", figures=[("أيام الانتظار", days), ("الإجمالي", flt(r.grand_total), True)],
                          evidence=[("Purchase Order", r.name)], route="purchase_orders", fact_on=get_datetime(r.creation)))
    return done(cards)


def fi1(ctx):
    """A drawer difference at a shift's closing (POS Closing Entry, counted - expected, the daily report's own reading of its trusted rows), with
    the 28 Nov limits; «تاني عجز الأسبوع ده» when the same cashier was short once more in the 7 days before."""
    from paris_erp import branch as B

    if not present("daily_report"):
        return result("not_installed")
    from paris_erp import daily_report as DR

    read = frappe.get_all("POS Closing Entry", filters={"docstatus": ["in", [1, 2]], "modified": [">=", ctx["since"]]},       # the sweep: its cursor - 10 min
                          fields=["name", "status", "docstatus", "company", "pos_profile", "user", "posting_date", "modified"], limit_page_length=0)
    heads = [h for h in read if h.docstatus == 1 and (h.status or "") != "Failed"]
    checked = {h.name for h in read}               # a cancelled or failed closing read again corrects its card (review Low)
    if not heads:
        return done([], checked=checked)
    per = {}
    for r in DR._trusted_children("POS Closing Entry Detail", "POS Closing Entry", [h.name for h in heads], ["expected_amount", "closing_amount"]):
        per[r.parent] = per.get(r.parent, 0.0) + flt(r.closing_amount) - flt(r.expected_amount)
    cards = []
    for h in heads:
        diff = round(per.get(h.name, 0.0), 2)
        sev = L.drawer_severity(diff)
        if not sev:
            continue
        repeated = False
        if diff < 0:
            before = frappe.get_all("POS Closing Entry", filters={"docstatus": 1, "user": h.user, "name": ["!=", h.name],
                                                                  "posting_date": ["between", [add_days(h.posting_date, -7), h.posting_date]]}, pluck="name")
            if before:
                prev = {}
                for r in DR._trusted_children("POS Closing Entry Detail", "POS Closing Entry", before, ["expected_amount", "closing_amount"]):
                    prev[r.parent] = prev.get(r.parent, 0.0) + flt(r.closing_amount) - flt(r.expected_amount)
                repeated = any(v <= -20 for v in prev.values())
        cards.append(card("FI1", h.company, B.branch_of_profile(h.pos_profile), h.name, sev, L.drawer_headline(diff, repeated), amount=abs(diff),
                          figures=[("العجز" if diff < 0 else "الزيادة", abs(diff))], evidence=[("POS Closing Entry", h.name)], route="closings",
                          people=[h.user], fact_on=get_datetime(h.modified)))
    return done(cards, checked=checked)


def fi5(ctx):
    """The 30-day cash forecast goes under the owner's limit (F26 cashflow.company_forecast, the same numbers as its screen); the owner's alone."""
    if not present("cashflow"):
        return result("not_installed")
    from frappe.utils import nowdate

    from paris_erp import cashflow as CF

    today = getdate(nowdate())
    notes = [] if today == getdate(ctx["day"]) else ["the forecast follows the system date, which differs from the PARIS date today"]
    limit = CF.threshold()
    cards = []
    for co in frappe.get_all("Company", pluck="name"):
        f = CF.company_forecast(co, today, limit)
        sev = L.forecast_severity(f, today)
        if not sev:
            continue
        low = f.get("lowest") or {}
        cards.append(card("FI5", co, None, co, sev, f"الفلوس المتوقعة هتقل عن حدك يوم {f['first_below']}", amount=flt(low.get("balance")),
                          figures=[("أول يوم تحت الحد", f["first_below"]), ("أقل رصيد متوقع", flt(low.get("balance"))), ("يومه", low.get("date")),
                                   ("الحد بتاعك", flt(limit))], route="cashflow"))
    return done(cards, complete=not notes, notes=notes)


def pu1(ctx):
    """Items that run out before new goods can arrive, per supplier (F22 auto_po.compute, the lines of its own screen, at their reorder point);
    the order value is cost."""
    if not present("auto_po"):
        return result("not_installed")
    from paris_erp import auto_po as AP

    lines, notes = AP.compute(AP.settings())
    cards = []
    for g in L.reorder_groups(lines, AP.open_drafts()):
        days = g["min_days"]
        head = (f"{g['items']} صنف هيخلصوا قبل ما البضاعة توصل" + (f" (أقربهم بعد {days} يوم)" if days is not None else "")
                + (f"، وفيه {g['drafts']} طلب مسودة مستني" if g["drafts"] else ""))
        cards.append(card("PU1", None, None, g["identity"], g["severity"], head + (f": {g['supplier']}" if g["supplier"] else ": من غير مورد"),
                          quantity=g["items"], unit="item", figures=[("الأصناف", g["items"]), ("أقرب نفاد بالأيام", days if days is not None else "-"),
                                                                     ("طلبات مسودة", g["drafts"]), ("قيمة طلب الأصناف دي", g["value"], True)],
                          evidence=[("Item", c) for c in g["codes"]], route="auto_po"))
    return done(cards, notes=notes)


def fi7(ctx):
    """Last week's flagged margins (F24 margin.build, the same report as its screen, chain-wide): items sold at a loss or under the owner's lowest
    margin. The owner's alone; every figure but the count is cost."""
    if not present("margin"):
        return result("not_installed")
    from paris_erp import margin as MG
    from paris_erp import margin_logic as ML

    rep = MG.build(None, "last_week", getdate(ctx["day"]), "item")
    flagged = rep.get("flagged") or []
    week = str(ML.week_start(L.last_week_ref(ctx["day"])))
    notes = list(rep.get("notes") or [])
    if not flagged:      # review Medium: with sales of unknown cost an empty list proves nothing, so it closes nothing
        return done([], checked={week}, complete="UNCOSTED_SALES" not in notes, notes=notes)
    worst = flagged[0]
    c = card("FI7", None, None, week, "Medium", f"{len(flagged)} صنف بهامش ربح ملحوظ في أسبوع {week}", quantity=len(flagged), unit="item",
             figures=[("الأصناف", len(flagged)), ("أسوأ هامش", flt(worst.get("margin")), True), ("نسبته", flt(worst.get("margin_pct")), True)],
             evidence=[("Item", f["item_code"]) for f in flagged], route="margin", fact_on=get_datetime(ctx["day"]), is_cost=True)
    return done([c], checked={week}, complete="UNCOSTED_SALES" not in notes, notes=notes)


def _expense_totals(start, end):
    rows = frappe.db.sql("""select `branch`, sum(`amount`) as `total` from `tabPARIS Branch Expense`
                            where `status` = 'Posted' and `expense_date` between %(s)s and %(e)s group by `branch`""",
                         {"s": start, "e": end}, as_dict=True)
    return {r.branch: flt(r.total) for r in rows}


def fi8(ctx):
    """A branch spent more than 125% of last month by the same day (F12 PARIS Branch Expense, Posted, by expense date: the rows of its monthly
    report, here month to date against the same days of last month)."""
    if not present("expenses", "PARIS Branch Expense"):
        return result("not_installed")
    s1, e1 = L.month_to_date(ctx["day"])
    s0, e0 = L.same_days_last_month(ctx["day"])
    cur, prev = _expense_totals(s1, e1), _expense_totals(s0, e0)
    month = s1.strftime("%Y-%m")
    cards, cache = [], {}
    for b in sorted(set(cur) | set(prev), key=lambda x: x or ""):
        pct = L.expense_rise(cur.get(b), prev.get(b))
        if pct is None:
            continue
        cards.append(card("FI8", _company_of(b, cache) if b else None, b, f"{b or '-'}|{month}", "Medium",
                          f"مصروفات الفرع زادت {pct:g}% عن نفس الأيام من الشهر اللي فات", amount=cur.get(b),
                          figures=[("الشهر ده لحد النهارده", flt(cur.get(b))), ("نفس الأيام الشهر اللي فات", flt(prev.get(b))), ("الزيادة %", pct)],
                          route="expenses"))
    return done(cards)


# ---------------------------------------------------------------- T6 step 1: sales, staff, risk
def _sales_branches(day):
    """(branches to read [(warehouse, profiles)], branches not checked): a branch with no closing that day (a failed one does not count), or
    with an open sync issue on its tills, may still miss sales (C-SA1, design 2.5)."""
    from paris_erp import branch as B

    ok, skipped = [], []
    sync = frappe.db.exists("DocType", "PARIS Sync Issue")
    for wh in sorted({w for w in frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="warehouse") if w}):
        profiles = B.profiles_of_branches([wh])
        if not profiles:
            continue
        if not frappe.db.exists("POS Closing Entry", {"docstatus": 1, "status": ["!=", "Failed"], "posting_date": day, "pos_profile": ["in", profiles]}) or (
                sync and frappe.db.exists("PARIS Sync Issue", {"status": "Open", "pos_profile": ["in", profiles]})):
            skipped.append(wh)
            continue
        ok.append((wh, profiles))
    return ok, skipped


def sa2(ctx):
    """A branch's discounts yesterday 15% or more of the list value, with sales of 2,000 or more (the daily report's discount and sales blocks on
    the same invoices and trusted lines). A branch not fully known that day is named as not checked, as in SA1."""
    if not present("daily_report"):
        return result("not_installed")
    from paris_erp import daily_report as DR
    from paris_erp import daily_report_logic as DL

    day = add_days(getdate(ctx["day"]), -1)
    ok, skipped = _sales_branches(day)
    cards, cache, checked = [], {}, set()
    for wh, profiles in ok:
        checked.add(f"{wh}|{day}")
        inv = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "posting_date": day, "pos_profile": ["in", profiles]},
                             fields=["name", "is_return", "grand_total", "rounded_total", "discount_amount"], limit_page_length=0)
        items = DR._trusted_children("Sales Invoice Item", "Sales Invoice", [i.name for i in inv], ["price_list_rate", "rate", "qty"])
        disc = DL.discount_block(inv, items)["total"]
        sales = DL.sales_block(inv)["total"]
        if not L.discount_flag(disc, sales):
            continue
        pct = L.discount_share(disc, sales)
        cards.append(card("SA2", _company_of(wh, cache), wh, f"{wh}|{day}", "Medium", L.discount_headline(pct, disc), amount=disc,
                          figures=[("الخصم %", pct), ("الخصومات", disc), ("المبيعات", sales)], route="daily_report",
                          fact_on=get_datetime(f"{day} 23:59:59")))
    return done(cards, checked=checked, complete=not skipped, notes=[f"{w}: not checked" for w in skipped])


def ri3(ctx):
    """Returns: a single return of 1,000 or more (High, about its cashier; the sweep sees it at once), and a FINISHED branch-day (before the round's
    day, the branch rule of SA1: a closing and no open sync issue, else named as not checked) with 5 returns or more or returns of 20% of the
    sales or more (Medium); the drawer amounts of the daily report (sales_block). A cancelled return read again corrects. The fact time is the
    return's creation (a later save does not pass the switch-on rule)."""
    from paris_erp import branch as B

    if not present("daily_report_logic"):
        return result("not_installed")
    from paris_erp import daily_report_logic as DL

    rets = frappe.get_all("Sales Invoice", filters={"is_return": 1, "docstatus": ["in", [1, 2]], "modified": [">=", ctx["since"]],
                                                    "pos_profile": ["is", "set"]},
                          fields=["name", "docstatus", "pos_profile", "company", "posting_date", "grand_total", "rounded_total", "owner", "creation"],
                          limit_page_length=0)
    checked = {r.name for r in rets}
    cards, touched, skipped = [], set(), []
    today = getdate(ctx["day"])
    for r in rets:
        wh = B.branch_of_profile(r.pos_profile)
        if getdate(r.posting_date) < today:
            touched.add(getdate(r.posting_date))
        amt = DL.sales_block([r])["returns_total"]
        if r.docstatus == 1 and L.return_single(amt):
            cards.append(card("RI3", r.company, wh, r.name, "High", L.return_single_headline(amt), amount=amt, figures=[("المرتجع", amt)],
                              evidence=[("Sales Invoice", r.name)], route="returns", people=[r.owner], fact_on=get_datetime(r.creation)))
    for d in sorted(touched):
        ok, skip = _sales_branches(d)
        skipped += [f"{w}|{d}" for w in skip]
        for wh, profiles in ok:
            checked.add(f"day|{wh}|{d}")
            inv = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "posting_date": d, "pos_profile": ["in", profiles]},
                                 fields=["name", "is_return", "grand_total", "rounded_total", "owner", "creation", "company"], limit_page_length=0)
            sb = DL.sales_block(inv)
            if not L.return_day(sb["returns_count"], sb["returns_total"], sb["total"]):
                continue
            pct = round(100 * sb["returns_total"] / sb["total"], 1) if sb["total"] else 100.0
            rows = [i for i in inv if i.is_return]
            cards.append(card("RI3", rows[0].company if rows else None, wh, f"day|{wh}|{d}", "Medium",
                              L.return_day_headline(sb["returns_count"], sb["returns_total"], pct), amount=sb["returns_total"],
                              quantity=sb["returns_count"], unit="return",
                              figures=[("عدد المرتجعات", sb["returns_count"]), ("قيمتها", sb["returns_total"]), ("من البيع %", pct)],
                              evidence=[("Sales Invoice", i.name) for i in rows], route="returns", people=[i.owner for i in rows],
                              fact_on=max(get_datetime(i.creation) for i in rows) if rows else None))
    return done(cards, checked=checked, complete=not skipped, notes=[f"{x}: not checked" for x in skipped])


def sa1(ctx):
    """A branch's net sales yesterday under 60% / 40% of its 4 same weekdays before (the daily report's own sales block on the same invoices), with an
    average of 2,000 or more over at least 3 such days. A branch with no closing that day, or with an open sync issue on its tills, makes no card
    and is named as not checked (C-SA1, design 2.5): its day may still be missing sales. A past weekday with no sale at all (a holiday) is left out
    of the average. The day is the Cairo day before the round."""
    if not present("daily_report_logic"):
        return result("not_installed")
    from paris_erp import daily_report_logic as DL

    day = add_days(getdate(ctx["day"]), -1)
    days = [day] + L.same_weekdays(day)
    ok, skipped = _sales_branches(day)
    cards, cache, checked = [], {}, set()
    for wh, profiles in ok:
        checked.add(f"{wh}|{day}")
        inv = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "posting_date": ["in", days], "pos_profile": ["in", profiles]},
                             fields=["posting_date", "is_return", "grand_total", "rounded_total"], limit_page_length=0)
        by = {}
        for i in inv:
            by.setdefault(getdate(i.posting_date), []).append(i)
        net = DL.sales_block(by.get(day, []))["net_total"]
        past = [DL.sales_block(by[d])["net_total"] if by.get(d) else None for d in days[1:]]
        got = L.sales_drop(net, past)
        if not got:
            continue
        sev, avg, pct = got
        cards.append(card("SA1", _company_of(wh, cache), wh, f"{wh}|{day}", sev, L.sales_drop_headline(net, avg, pct), amount=net,
                          figures=[("مبيعات امبارح", net), ("متوسط نفس اليوم", avg), ("أقل بـ %", pct)], route="daily_report",
                          fact_on=get_datetime(f"{day} 23:59:59")))
    return done(cards, checked=checked, complete=not skipped, notes=[f"{w}: not checked" for w in skipped])


def hr1(ctx):
    """A branch's attendance this month under 85% (F32 attendance.branch_month_rates, the rate F33 ranks with)."""
    if not present("attendance", "PARIS Attendance"):
        return result("not_installed")
    from paris_erp import attendance as ATT

    d = getdate(ctx["day"])
    brs = sorted({w for w in frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="warehouse") if w})
    rates = ATT.branch_month_rates(brs, d.replace(day=1), d)
    month, cards, cache = d.strftime("%Y-%m"), [], {}
    for b in brs:
        r = rates.get(b)
        if not L.attendance_low(r):
            continue
        cards.append(card("HR1", _company_of(b, cache), b, f"{b}|{month}", "Medium", L.attendance_headline(r), figures=[("الحضور %", r)], route="attendance"))
    return done(cards)


def hr2(ctx):
    """From day 3 of the month, the active salespeople with no PARIS Sales Target this month (F5): one card, a count."""
    if not present("sales_team", "PARIS Sales Target"):
        return result("not_installed")
    d = getdate(ctx["day"])
    month = d.strftime("%Y-%m")
    people = set(frappe.get_all("Sales Person", filters={"enabled": 1, "is_group": 0, "paris_branch": ["is", "set"]}, pluck="name"))   # F5's own
    with_target = set(frappe.get_all("PARIS Sales Target", filters={"month": month}, pluck="sales_person"))
    n = len(people - with_target)
    if not L.targets_missing(d, n):
        return done([])
    return done([card("HR2", None, None, month, "Low", L.targets_headline(n), quantity=n, unit="person", figures=[("من غير هدف", n)],
                      route="sales_targets")])


def ri4(ctx):
    """Open PARIS Sync Issues after a till reconnects, one standing card per till (POS Profile); a silent till is not seen here (design 2.4)."""
    if not frappe.db.exists("DocType", "PARIS Sync Issue"):
        return result("not_installed")
    from paris_erp import branch as B

    rows = frappe.get_all("PARIS Sync Issue", filters={"status": "Open"}, fields=["name", "pos_profile", "creation"], limit_page_length=0)
    by = {}
    for r in rows:
        if r.pos_profile:
            by.setdefault(r.pos_profile, []).append(r)
    cards = []
    for p, group in sorted(by.items()):
        cards.append(card("RI4", frappe.db.get_value("POS Profile", p, "company"), B.branch_of_profile(p), p, "High", L.sync_headline(len(group)),
                          quantity=len(group), unit="issue", figures=[("مشاكل مفتوحة", len(group))],
                          evidence=[("PARIS Sync Issue", g.name) for g in group], route="sync_issues"))
    return done(cards)


def ri6(ctx):
    """Yesterday's exceptions and refused attempts (the owner's exceptions report, exceptions_report.collect): one card for the day, a count, the
    people of the rows; the owner's alone."""
    if not present("exceptions_report"):
        return result("not_installed")
    from paris_erp import exceptions_report as XR

    from paris_erp.owner import is_owner

    y = add_days(getdate(ctx["day"]), -1)
    rows = [r for r in XR.collect(y) if not (r.get("employee") and is_owner(r.get("employee")))]      # his own rows are left out (review)
    ex, ref = L.exception_counts(rows, set(XR.LABELS))
    if not ex and not ref:
        return done([], checked={str(y)})
    keep = [r for r in rows if str(r.get("event") or "") not in L.RI6_ROUTINE
            and (str(r.get("event") or "").endswith("_refused") or r.get("event") in XR.LABELS)]
    return done([card("RI6", None, None, str(y), "Medium", L.exceptions_headline(ex, ref), quantity=ex + ref, unit="row",
                      figures=[("استثناءات غير العادية", ex), ("محاولات اترفضت", ref)], route="exceptions",
                      people=[r.get("employee") for r in keep], fact_on=max(get_datetime(r["timestamp"]) for r in keep))], checked={str(y)})


# ---------------------------------------------------------------- T7 step 1: customers, strategy
def cu1(ctx):
    """Open reservations (F21) past their pickup date, one standing card per branch: the count and the deposits held, no customer name."""
    if not present("deposits", "PARIS Deposit"):
        return result("not_installed")
    rows = frappe.get_all("PARIS Deposit", filters={"status": "Open"}, fields=["name", "branch", "pickup_date", "deposit_amount", "company"],
                          limit_page_length=0)
    comp = {r.branch: r.company for r in rows}
    cards = []
    for g in L.late_reservations(rows, ctx["day"]):
        cards.append(card("CU1", comp.get(g["branch"]), g["branch"], g["branch"], "Medium", L.reservations_headline(g["count"], g["deposits"]),
                          amount=g["deposits"], quantity=g["count"], unit="reservation",
                          figures=[("حجوزات متأخرة", g["count"]), ("العربون", g["deposits"]), ("أقدم معاد", str(g["oldest"]))],
                          evidence=[("PARIS Deposit", n) for n in g["names"]], route="deposits"))
    return done(cards)


def sg1(ctx):
    """The monthly branch ranking (F33 branch_rank.build for last month): who rose and who fell against the month before; the owner's alone
    (its scores hold cost). No card when the month before had no sales to compare."""
    if not present("branch_rank"):
        return result("not_installed")
    from paris_erp import branch_rank as BR

    d = getdate(ctx["day"])
    last = (d.replace(day=1) - datetime.timedelta(days=1))
    data = BR.build(last.year, last.month, d)
    if not any(c.get("invoices") for c in (data.get("prev_cards") or {}).values()):
        return done([], notes=["no month before to compare"])
    up, down = L.rank_moves(data["rank"], data["prev_rank"])
    month = last.strftime("%Y-%m")
    notes = [n for n in (data.get("notes") or ()) if n == "UNCOSTED_SALES"]       # shown as a note, as on the ranking screen; positions stand
    if not up and not down:
        return done([], checked={month}, notes=notes)              # nobody moved: no card (review)
    return done([card("SG1", None, None, month, "Low", L.rank_headline(len(up), len(down), month), quantity=len(up) + len(down), unit="branch",
                      figures=[("طلعوا", len(up)), ("نزلوا", len(down))], route="branch_rank", fact_on=get_datetime(f"{d} 00:00:00"),
                      is_cost=True)], checked={month}, notes=notes)


CHECK_FUNCS = {"EX1": ex1, "EX2": ex2, "ST1": st1, "ST2": st2, "ST3": st3, "ST4": st4, "RI1": ri1, "RI2": ri2, "RI5": ri5,
               "FI3": fi3, "FI4": fi4, "FI6": fi6, "FI2": fi2, "ST5": st5, "ST6": st6, "FI9": fi9, "PU2": pu2, "PU3": pu3, "PU4": pu4,
               "FI1": fi1, "FI5": fi5, "PU1": pu1, "FI7": fi7, "FI8": fi8,
               "SA1": sa1, "HR1": hr1, "HR2": hr2, "RI4": ri4, "RI6": ri6,
               "SA2": sa2, "RI3": ri3, "CU1": cu1, "SG1": sg1}
