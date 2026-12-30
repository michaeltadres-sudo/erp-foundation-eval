"""TEAM-1 «فريقك» build step 1: the checks of the executive, stock and risk managers. One small function per check:
check(ctx) -> {"outcome", "complete", "cards", "notes"}. Each reads the calculator or table that feeds the feature's own screen, so a card and
its screen show the same fact; nothing here writes anything. ctx: as_of (datetime), today (date), companies, started_on (the switch-on time:
one-off facts from before it are not raised)."""
import json

import frappe
from frappe.utils import add_days, flt, get_datetime, getdate

from paris_erp import branch as B
from paris_erp import daily_report_logic as DRL
from paris_erp import team_logic as L

ROUTES = {"transfer": "/app/stock-entry", "damaged": "/app/paris-damaged", "handover": "/app/paris-cash-handover", "deposit": "/app/paris-deposit",
          "daily": "/app/paris-daily-report", "closing": "/app/pos-closing-entry", "cheques": "/app/paris-cheque", "overdue": "/app/query-report/PARIS Overdue Receivables", "obligations": "/paris-obligations",
          "purchase": "/app/purchase-order", "anomaly": "/app/paris-anomaly", "transfers": "/app/paris-transfer-suggestion", "backup": "/app/paris-backup-run", "approvals": "/app/paris-approvals", "shift": "/app/pos-opening-entry", "stocktake": "/app/paris-stocktake",
          "stock": "/app/query-report/Stock Balance", "returns": "/app/paris-daily-report", "sync": "/app/paris-sync-issue",
          "supplier_alert": "/app/paris-supplier-alert", "attendance": "/paris-attendance", "month_close": "/paris-month-close", "margin": "/app/query-report/Gross Profit"}


def _card(check_id, kind, company, branch, subject, period, severity, headline, steps, route, evidence=None, amount=None, quantity=None,
          people=None, source_action=None, always_show=False):
    return {"check_id": check_id, "manager": L.MANAGER_OF[check_id], "kind": kind, "company": company, "branch": branch or None,
            "subject": subject, "period": period or "", "severity": severity, "headline": headline, "steps": steps, "route": ROUTES[route],
            "evidence": evidence or [], "amount": None if amount is None else flt(amount, 2), "quantity": quantity,
            "people": sorted({p for p in (people or []) if p}), "source_action": source_action, "always_show": bool(always_show)}


def _done(cards, complete=True, notes=None):
    return {"outcome": "cards" if cards else "ok", "complete": complete, "cards": cards, "notes": notes or []}


def _where(b):
    """A row with no branch (a cheque or a customer not tied to a till) is said so, not called all the branches."""
    return L.safe_name(b) if b else "من غير فرع"


def _branch_name(b):
    return L.safe_name(b) if b else "كل الفروع"


# ---------------------------------------------------------------- the executive manager
SKIP_SOURCES = {"stocktake", "transfer", "purchase_order", "month_close"}       # their own managers raise them (design 2.4)
LIMIT = 200          # the approvals inbox reads at most this many rows of a source


def ex1(ctx):
    """EX1: an approval waiting over 24 h (Medium) / 72 h (High), from the approvals inbox itself (approvals.collect, owner mode)."""
    from paris_erp import approvals

    items, states = approvals.collect(None, owner_mode=True)
    # review 1 #4: a source not read fully (an error, no access, not installed, or a page cut at the inbox's LIMIT) makes the check incomplete,
    # so no card of it is closed as solved
    complete = not any(s.get("state") != "ok" or int(s.get("count") or 0) >= LIMIT for s in states if s.get("key") not in SKIP_SOURCES)
    cards = []
    for it in items:
        if it.get("source") in SKIP_SOURCES or not it.get("on"):
            continue
        sev = L.approval_severity(it.get("age_hours"))
        if not sev:
            continue
        cards.append(_card("EX1", "S", None, it.get("branch"), f"{it.get('source')}|{it.get('name')}", "", sev,
                           f"{L.safe_name(it.get('label'))}: مستني موافقتك من {L.safe_name(it.get('age_text'))}",
                           ["افتح صندوق الموافقات ووافق أو ارفض"], "approvals", evidence=[{"doctype": it.get("source"), "name": it.get("name")}],
                           amount=it.get("amount"), people=[it.get("by")], source_action="APR-VIEW"))
    return _done(cards, complete, [s["key"] for s in states if s.get("state") != "ok"])


def ex2(ctx):
    """EX2: a shift opened before today and still open (the same rows as the month close's open shifts)."""
    rows = frappe.get_all("POS Opening Entry", filters={"docstatus": 1, "status": "Open", "company": ["in", ctx["companies"] or ["-"]],
                                                        "period_start_date": ["<", f"{ctx['today']} 00:00:00"]},
                          fields=["name", "company", "pos_profile", "user", "period_start_date"], limit_page_length=0)
    cards = []
    for r in rows:
        br = B.branch_of_profile(r.pos_profile)
        cards.append(_card("EX2", "S", r.company, br, r.name, "", "High",
                           f"وردية مفتوحة من يوم {getdate(r.period_start_date)} في {_branch_name(br)}",
                           ["خلي الكاشير يقفلها من شاشة الكاشير", "أو اقفلها إنت من شاشة الكاشير"], "shift",
                           evidence=[{"doctype": "POS Opening Entry", "name": r.name}], people=[r.user]))
    return _done(cards)


# ---------------------------------------------------------------- the stock manager
def st1(ctx):
    """ST1: ANY stocktake difference, one piece or more, whatever the stocktake's status now (approved, rejected, recounted or cancelled by
    someone else still reaches the owner, his rule of 11 Dec). Counted from the switch-on, so old stocktakes are not raised."""
    since = ctx.get("started_on") or add_days(ctx["today"], -7)
    rows = frappe.get_all("PARIS Stocktake", filters={"submitted_on": [">=", since], "diff_lines": [">", 0], "company": ["in", ctx["companies"] or ["-"]]},
                          fields=["name", "company", "branch", "diff_lines", "tier", "submitted_by", "submitted_on"], limit_page_length=0)
    cards = []
    for r in rows:
        cards.append(_card("ST1", "O", r.company, r.branch, r.name, "", "High" if r.tier == "Large" else "Medium",
                           f"جرد {_branch_name(r.branch)} فيه فرق في {int(r.diff_lines)} صنف",
                           ["راجع الجرد واعتمده أو ارفضه"], "stocktake", evidence=[{"doctype": "PARIS Stocktake", "name": r.name}],
                           quantity=int(r.diff_lines), people=[r.submitted_by], source_action="STK-VIEW", always_show=True))
    return _done(cards)


def st4(ctx):
    """ST4: negative stock today (the month close's own check), one card per warehouse."""
    from paris_erp import month_close

    groups = month_close.c_negative(ctx["companies"], ctx["today"], ctx["today"])
    cards = []
    for g in groups:
        cards.append(_card("ST4", "S", g["company"], g["branch"], g["branch"], "", "High",
                           f"{g['count']} صنف رصيده بالسالب في {_branch_name(g['branch'])}",
                           ["راجع آخر استلام وآخر بيع للأصناف دي", "صحّح بجرد أو استلام ناقص"], "stock",
                           evidence=[{"doctype": "Item", "name": n} for n in g["names"]], quantity=g["count"]))
    return _done(cards)


# ---------------------------------------------------------------- the risk manager
def ri3(ctx):
    """RI3: a single return of 1,000 or more (High), or a branch day with 5 returns or more, or returns 20 % or more of its sales (Medium).
    The last 7 days; a day before the switch-on is not raised."""
    start = max(getdate(add_days(ctx["today"], -7)), getdate(ctx.get("started_on") or "2000-01-01"))
    rows = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "company": ["in", ctx["companies"] or ["-"]],
                                                    "posting_date": ["between", [start, ctx["today"]]], "pos_profile": ["is", "set"]},
                          fields=["name", "company", "pos_profile", "posting_date", "is_return", "grand_total", "rounded_total", "owner"],
                          limit_page_length=0)
    cards, days = [], {}
    for r in rows:
        br = B.branch_of_profile(r.pos_profile)
        days.setdefault((r.company, br, str(r.posting_date)), []).append(r)
        amt = abs(DRL._drawer_amount(r))          # the daily report's own figure for an invoice (review 1 #8)
        if r.is_return and L.return_severity(amt):
            cards.append(_card("RI3", "O", r.company, br, r.name, "", "High", f"مرتجع واحد بـ{amt:,.0f} في {_branch_name(br)}",
                               ["افتح المرتجع وراجع الفاتورة الأصلية", "ده يتراجع، مش اتهام"], "returns",
                               evidence=[{"doctype": "Sales Invoice", "name": r.name}], amount=amt, people=[r.owner]))
    for (co, br, day), invs in sorted(days.items()):
        b = DRL.sales_block([dict(i) for i in invs])
        if L.day_returns_severity(b["returns_count"], b["count"], b["returns_total"], b["total"]):
            cards.append(_card("RI3", "O", co, br, "day", day, "Medium",
                               f"{b['returns_count']} مرتجع يوم {day} في {_branch_name(br)} بـ{b['returns_total']:,.0f}",
                               ["راجع مرتجعات اليوم ده في التقرير اليومي"], "returns", amount=b["returns_total"], quantity=b["returns_count"],
                               people=sorted({i.owner for i in invs if i.is_return})))
    return _done(cards)


def ri4(ctx):
    """RI4: an open sync issue of a till (seen once the device reconnects), one card per till."""
    rows = frappe.get_all("PARIS Sync Issue", filters={"status": "Open"}, fields=["name", "pos_profile", "issue_type"], limit_page_length=0)
    per = {}
    for r in rows:
        per.setdefault(r.pos_profile or "", []).append(r.name)
    cards = []
    for prof, names in sorted(per.items()):
        br = B.branch_of_profile(prof) if prof else None
        co = frappe.db.get_value("POS Profile", prof, "company") if prof else None
        if co and ctx["companies"] and co not in ctx["companies"]:
            continue
        cards.append(_card("RI4", "S", co, br, prof or "-", "", "High", f"{len(names)} مشكلة في رفع مبيعات {L.safe_name(prof) or 'كاشير'}",
                           ["افتح مشاكل الرفع وحلّها مع الكاشير"], "sync", evidence=[{"doctype": "PARIS Sync Issue", "name": n} for n in names[:10]],
                           quantity=len(names)))
    return _done(cards)


def st3(ctx):
    """ST3 (weekly): the open transfer suggestions of the transfer screen, one card for all of them."""
    rows = frappe.get_all("PARIS Transfer Suggestion", filters={"status": "Open"}, fields=["name", "from_branch", "to_branch", "qty"],
                          order_by="creation desc", limit_page_length=0)
    if not rows:
        return _done([])
    pieces = sum(flt(r.qty) for r in rows)
    card = _card("ST3", "S", None, None, "open", "", "Medium", f"{len(rows)} اقتراح نقل بضاعة بين الفروع مستني قرار ({pieces:,.0f} قطعة)",
                 ["افتح اقتراحات النقل ووافق على اللي ينفع"], "transfers", evidence=[{"doctype": "PARIS Transfer Suggestion", "name": r.name} for r in rows[:10]],
                 quantity=len(rows))
    return _done([card])


def ri1(ctx):
    """RI1: the F15 unusual cases (PARIS Anomaly) since the switch-on, one card per branch, rule and day, except the rules whose own check
    is built (COVERED_BY). A cost rule (below cost, stock adjustment) carries no figure on the card. The day is the day the case was found.
    Not yet: one problem, one card by document (design 2.4): a return can still be on an RI3 card and an RI1 card; built with the
    finance checks (FI1, SA2), which share the same documents."""
    from paris_erp import anomaly_logic as AL

    start = max(getdate(add_days(ctx["today"], -7)), getdate(ctx.get("started_on") or "2000-01-01"))
    rules = L.ri1_rules([r["id"] for r in AL.RULES], CHECKS.keys())
    rows = frappe.get_all("PARIS Anomaly", filters={"day": [">=", start], "rule": ["in", rules or ["-"]]},
                          fields=["name", "rule", "day", "branch", "actor", "evidence", "documents"], order_by="day asc", limit_page_length=0)
    groups = {}
    for r in rows:
        groups.setdefault((r.branch or "", r.rule, str(r.day)), []).append(r)
    # step 5 review #2: the unusual discount of one invoice stays here, except on a branch day the sales manager already raised (SA2)
    for key in [k for k in groups if k[1] == "high_discount"]:
        co = frappe.db.get_value("Warehouse", key[0], "company") if key[0] else None
        if frappe.db.exists("PARIS Team Card", {"card_key": L.card_key("SA2", co, key[0] or None, "discount", key[2])}):
            del groups[key]
    # review 1 #4: many cancellations stay here, but a group made only of returns is RI3's (it reads every return)
    for key in [k for k in groups if k[1] == "many_cancels"]:
        docs = [d[1] for x in groups[key] for d in (json.loads(x.documents or "[]") or []) if d and d[0] == "Sales Invoice"]
        if docs and all(frappe.db.get_value("Sales Invoice", n, ["is_return", "docstatus"]) == (1, 1) for n in docs):
            del groups[key]
    cards = []
    for (br, rule, day), items in sorted(groups.items()):
        co = frappe.db.get_value("Warehouse", br, "company") if br else None
        if co and ctx["companies"] and co not in ctx["companies"]:
            continue
        r = items[0]
        cost = AL.RULE[r.rule]["cost"]          # a cost rule's figure stays on its own screen (owner only), never on the card
        cards.append(_card("RI1", "O", co, br or None, rule, day, L.ri1_severity(rule, [x.evidence for x in items]),
                           f"{AL.RULE[r.rule]['label_ar']}: {len(items)} حالة اتلقت يوم {day} في {_branch_name(br)}",
                           ["افتح الحالات وراجع المستندات", "ده يتراجع، مش اتهام"] + (["الأرقام في شاشة الحالات الغريبة"] if cost else []), "anomaly",
                           evidence=[{"doctype": "PARIS Anomaly", "name": x.name} for x in items[:10]],
                           amount=None, quantity=len(items), people=[x.actor for x in items]))
    return _done(cards)


def ri5(ctx):
    """RI5: the program's health. With PARIS backup on, its own record (review 1 #1: PARIS backups go to their target, not to the files the
    owner home lists): the newest successful backup by finished_at, late after 26 h, and the runs that failed after it (since the switch-on
    when there was never a good one); with it off, the backup files as the owner home reads them. Critical; never dismissed. The health
    events of MON-1 are not in this copy: said in the notes."""
    from paris_erp import backup as BK
    from paris_erp import owner_home as OH

    on = bool(BK.settings().get("enabled"))
    good = frappe.db.sql("select `finished_at` from `tabPARIS Backup Run` where `kind` = 'Backup' and `status` = 'Success' and `finished_at` is not null "
                         "order by `finished_at` desc limit 1")
    last = get_datetime(good[0][0]) if good else None
    since = last or get_datetime(ctx.get("started_on") or "2000-01-01")
    failed = frappe.db.sql("select count(*) from `tabPARIS Backup Run` where `kind` = 'Backup' and `status` = 'Failed' and `finished_at` > %s",
                           (since,))[0][0] if on else 0
    cards = [_card("RI5", "S", None, None, subject, "", "Critical", head, ["راجع النسخ الاحتياطي من الإعدادات"], "backup",
                   quantity=int(failed) if subject == "backup_failed" else None)
             for subject, head in L.backup_cards(on, last, get_datetime(ctx["as_of"]), failed, None if on else OH._backup())]
    return _done(cards, notes=["MON-1 health events are not in this copy"])


def st5(ctx):
    """ST5: a transfer between branches sent and not confirmed by the receiving branch 3 days later (the branch desk's own query)."""
    old = add_days(ctx["today"], -3)
    rows = frappe.db.sql("""select se.name, se.company, se.owner, se.posting_date, min(d.s_warehouse) as from_branch, min(d.t_warehouse) as to_branch, sum(d.qty) as qty
                            from `tabStock Entry` se join `tabStock Entry Detail` d on d.parent = se.name and d.parenttype = 'Stock Entry'
                            where se.docstatus = 1 and se.purpose = 'Material Transfer' and se.paris_receipt_status = 'Pending' and se.posting_date <= %s
                            group by se.name, se.company, se.owner, se.posting_date""", (old,), as_dict=True)
    cards = []
    for r in rows:
        cards.append(_card("ST5", "S", r.company, r.to_branch, r.name, "", "Medium",
                           f"نقل {flt(r.qty):,.0f} قطعة من {_where(r.from_branch)} لـ{_where(r.to_branch)} من يوم {r.posting_date} ولسه ما اتأكدش",
                           ["كلّم الفرع اللي استلم يأكّد الاستلام"], "transfer", evidence=[{"doctype": "Stock Entry", "name": r.name}], quantity=flt(r.qty),
                           people=[r.owner]))
    return _done(cards)


def st6(ctx):
    """ST6: a damaged lot still Recorded with no decision 7 days after it was recorded (the damaged goods table), one card per branch."""
    old = add_days(ctx["today"], -7)
    rows = frappe.get_all("PARIS Damaged Lot", filters={"status": "Recorded", "recorded_on": ["<", f"{old} 00:00:00"]},
                          fields=["name", "company", "branch", "qty"], limit_page_length=0)
    per = {}
    for r in rows:
        per.setdefault((r.company, r.branch or ""), []).append(r)
    cards = []
    for (co, br), items in sorted(per.items(), key=str):
        cards.append(_card("ST6", "S", co, br or None, "waiting", "", "Medium",
                           f"{len(items)} بضاعة تالفة في {_where(br)} مستنية قرار من أكتر من أسبوع ({sum(flt(x.qty) for x in items):,.0f} قطعة)",
                           ["افتح البضاعة التالفة وقرّر: ترجع للمورد، تتباع، ولا تتشطب"], "damaged",
                           evidence=[{"doctype": "PARIS Damaged Lot", "name": x.name} for x in items[:10]], quantity=len(items)))
    return _done(cards)


# ---------------------------------------------------------------- the customers manager (learning: shown, never sent)
def cu1(ctx):
    """CU1: reservations past their pickup date, a count per branch (who the customers are stays on the reservations screen)."""
    rows = frappe.get_all("PARIS Deposit", filters={"status": "Open", "pickup_date": ["<", str(ctx["today"])]}, fields=["name", "company", "branch"],
                          limit_page_length=0)
    per = {}
    for r in rows:
        per.setdefault((r.company, r.branch or ""), []).append(r.name)
    cards = []
    for (co, br), names in sorted(per.items(), key=str):
        cards.append(_card("CU1", "S", co, br or None, "late_pickup", "", "Medium", f"{len(names)} حجز في {_where(br)} عدّى ميعاد استلامه",
                           ["كلّم الزباين أو قرّر في الحجوزات"], "deposit", evidence=[{"doctype": "PARIS Deposit", "name": n} for n in names[:10]],
                           quantity=len(names)))
    return _done(cards)


# ---------------------------------------------------------------- the sales manager
INV_FIELDS = ["name", "company", "pos_profile", "posting_date", "is_return", "grand_total", "rounded_total", "discount_amount"]


def _branch_days(ctx, days):
    """{(company, branch, day): [invoices]} of the till sales of the given days (the daily report's rows)."""
    rows = frappe.get_all("Sales Invoice", filters={"docstatus": 1, "company": ["in", ctx["companies"] or ["-"]], "pos_profile": ["is", "set"],
                                                    "posting_date": ["in", [str(d) for d in days] or ["-"]]}, fields=INV_FIELDS, limit_page_length=0)
    out = {}
    for r in rows:
        out.setdefault((r.company, B.branch_of_profile(r.pos_profile), str(r.posting_date)), []).append(dict(r))
    return out


def sa1(ctx):
    """SA1: a branch's net sales yesterday against the same weekday of the 4 weeks before (DRL.sales_block's net_total). A day before the
    switch-on is not raised."""
    y = getdate(add_days(ctx["today"], -1))
    if y < getdate(ctx.get("started_on") or "2000-01-01"):
        return _done([])
    past = [getdate(add_days(y, -7 * k)) for k in range(1, 5)]
    per = _branch_days(ctx, [y] + past)
    branches = {(co, br) for (co, br, _d) in per}
    closed = {B.branch_of_profile(c.pos_profile) for c in frappe.get_all("POS Closing Entry", filters={"docstatus": 1, "posting_date": y},
                                                                          fields=["pos_profile", "status"], limit_page_length=0) if (c.status or "") != "Failed"}
    unsynced = {B.branch_of_profile(p) for p in frappe.get_all("PARIS Sync Issue", filters={"status": "Open"}, pluck="pos_profile") if p}
    cards, missing = [], []
    for co, br in sorted(branches, key=str):
        if br not in closed or br in unsynced:
            missing.append(br)              # design 2.5: no closing for the day or an unsent till: no «البيع نزل», the check says it could not see
            continue
        hist = [DRL.sales_block(per.get((co, br, str(d)), []))["net_total"] for d in past]
        now_net = DRL.sales_block(per.get((co, br, str(y)), []))["net_total"]
        sev = L.sales_drop_severity(now_net, hist)
        if sev:
            sold = [h for h in hist if h > 0]
            avg = sum(sold) / len(sold)
            cards.append(_card("SA1", "O", co, br, "drop", str(y), sev,
                               f"بيع {_branch_name(br)} امبارح {now_net:,.0f} بس، والمعتاد في اليوم ده حوالي {avg:,.0f}",
                               ["شوف التقرير اليومي للفرع", "اتأكد إن كل الورديات اتقفلت والمبيعات اترفعت"], "daily", amount=now_net))
    return _done(cards, complete=not missing, notes=[f"not closed or not synced yesterday: {L.safe_name(b) or '-'}" for b in missing])


def sa2(ctx):
    """SA2: a branch day (the last 7 days, since the switch-on) whose discounts (DRL.discount_block on the trusted invoice lines) are 15 %
    or more of what was sold before them, with sales of 2,000 or more."""
    from paris_erp import daily_report as DR

    start = max(getdate(add_days(ctx["today"], -7)), getdate(ctx.get("started_on") or "2000-01-01"))
    last = getdate(add_days(ctx["today"], -1))                    # a whole day only: today is still selling
    days = [getdate(add_days(start, k)) for k in range((last - start).days + 1)] if last >= start else []
    per = _branch_days(ctx, days)
    names = [i["name"] for invs in per.values() for i in invs if not i.get("is_return")]
    items = DR._trusted_children("Sales Invoice Item", "Sales Invoice", names, ["qty", "rate", "price_list_rate"]) if names else []
    by_parent = {}
    for it in items:
        by_parent.setdefault(it.parent, []).append(dict(it))
    cards = []
    for (co, br, day), invs in sorted(per.items(), key=str):
        sales = DRL.sales_block(invs)["total"]
        disc = DRL.discount_block(invs, [x for i in invs for x in by_parent.get(i["name"], [])])["total"]
        sev = L.discount_severity(disc, sales)
        if sev:
            cards.append(_card("SA2", "O", co, br, "discount", day, sev,
                               f"خصومات {_where(br)} يوم {day} بـ{disc:,.0f} ({L.discount_pct(disc, sales)} % من البيع قبل الخصم)",
                               ["شوف الخصومات في التقرير اليومي", "ده يتراجع، مش اتهام"], "daily", amount=disc))
    return _done(cards)


# ---------------------------------------------------------------- the accounts manager
def fi1(ctx):
    """FI1: a drawer difference at a closing (counted - expected over its payment lines, as the morning summary reads it, but per closing):
    short 20 / 200 / 500 and over 50 (D1); a branch short more than once in the last 7 days is said so. Since the switch-on."""
    from paris_erp import daily_report as DR

    start = max(getdate(add_days(ctx["today"], -7)), getdate(ctx.get("started_on") or "2000-01-01"))
    heads = [c for c in frappe.get_all("POS Closing Entry", filters={"docstatus": 1, "posting_date": [">=", start], "company": ["in", ctx["companies"] or ["-"]]},
                                       fields=["name", "company", "pos_profile", "user", "posting_date", "status"], limit_page_length=0)
             if (c.status or "") != "Failed"]
    rows = DR._trusted_children("POS Closing Entry Detail", "POS Closing Entry", [h.name for h in heads], ["expected_amount", "closing_amount"])
    diff = {}
    for r in rows:
        diff[r.parent] = diff.get(r.parent, 0.0) + flt(r.closing_amount) - flt(r.expected_amount)
    by_day = {h.name: h.posting_date for h in heads}
    shorts = {}
    for h in heads:
        if L.drawer_severity(diff.get(h.name, 0.0)) and diff.get(h.name, 0.0) < 0:
            shorts.setdefault(B.branch_of_profile(h.pos_profile), []).append(h.name)
    cards = []
    for h in heads:
        d = flt(diff.get(h.name, 0.0), 2)
        sev = L.drawer_severity(d)
        if not sev:
            continue
        br = B.branch_of_profile(h.pos_profile)
        again = d < 0 and sum(1 for n in shorts.get(br, []) if n != h.name and getdate(by_day[n]) <= getdate(h.posting_date)) >= 1
        head = (f"عجز {abs(d):,.0f} في درج {_branch_name(br)} يوم {h.posting_date}" if d < 0 else f"زيادة {d:,.0f} في درج {_branch_name(br)} يوم {h.posting_date}")
        cards.append(_card("FI1", "O", h.company, br, h.name, "", sev, head + ("، وده تاني عجز في الأسبوع ده" if again else ""),
                           ["افتح قفل الوردية وراجع العد مع الكاشير", "ده يتراجع، مش اتهام"], "closing",
                           evidence=[{"doctype": "POS Closing Entry", "name": h.name}], amount=abs(d), people=[h.user]))
    return _done(cards)


def fi3(ctx):
    """FI3: the open cheques due inside the owner's own window (the cheques screen's setting), late ones included; one card per direction and
    branch; the ones we pay are High."""
    from paris_erp import cheque_logic as CQL
    from paris_erp import cheques as CQ

    rows = CQL.due(CQ._open_rows(None), ctx["today"], CQ.settings().days_ahead)
    today = getdate(ctx["today"])
    per = {}
    for r in rows:
        per.setdefault((r["direction"], r.get("branch") or ""), []).append(r)
    cards = []
    for (direction, br), items in sorted(per.items()):
        total = sum(flt(x["amount"]) for x in items)
        word = "شيك علينا" if direction == "Issued" else "شيك لينا"
        late = sum(1 for x in items if getdate(x["cheque_date"]) < today)
        when = "مستحق قريب" + (f"، منهم {late} فات معاده" if late else "")
        cards.append(_card("FI3", "S", None, br or None, direction, "", "High" if direction == "Issued" else "Medium",
                           f"{len(items)} {word} {when} بـ{total:,.0f} ({_where(br)})",
                           ["افتح الشيكات وجهّز الرصيد أو التحصيل"], "cheques", evidence=[{"doctype": "PARIS Cheque", "name": x["name"]} for x in items[:10]],
                           amount=total, quantity=len(items)))
    return _done(cards)


def fi4(ctx):
    """FI4: the overdue customers of each branch (the overdue report's own rows, chain-wide): one standing card per branch with the count
    and total, while any customer is overdue. The design's "new or up 10 %" decides when he is TOLD again; this step sends nothing, and the
    team's general tell-again rule (L.tell_again, 25 % and 50 EGP) is replaced for FI4 in the sending step."""
    from paris_erp import overdue as OV

    rows = OV.overdue_rows(ctx["today"])
    per = {}
    for r in rows:
        per.setdefault(r.get("branch") or "", []).append(r)
    cards = []
    for br, items in sorted(per.items()):
        total = sum(flt(x["overdue_amount"]) for x in items)
        cards.append(_card("FI4", "S", None, br or None, "overdue", "", "Medium", f"{len(items)} عميل متأخر في الدفع بـ{total:,.0f} ({_where(br)})",
                           ["افتح المتأخرات وكلّم العملاء"], "overdue", amount=total, quantity=len(items)))
    return _done(cards)


def fi6(ctx):
    """FI6: an open obligation (rent, a bill, a tax) due inside the obligations screen's reminder days, or late (High)."""
    from paris_erp import obligation_logic as OBL
    from paris_erp import obligations as OB

    today = getdate(ctx["today"])
    default = OB.default_days()
    rows = frappe.get_all("PARIS Obligation", filters={"status": "Open", "due_date": ["<=", add_days(today, OBL.MAX_REMINDER_DAYS)],
                                                       "company": ["in", ctx["companies"] or ["-"]]},
                          fields=["name", "title", "company", "branch", "due_date", "amount", "reminder_days"], order_by="due_date asc", limit_page_length=0)
    cards = []
    for r in rows:
        late = getdate(r.due_date) < today
        if not late and getdate(r.due_date) > getdate(add_days(today, OBL.effective_days(r.reminder_days, default))):
            continue                    # each obligation's own reminder days, as its screen's reminders (review 1 #3)
        cards.append(_card("FI6", "S", r.company, r.branch, r.name, str(r.due_date), "High" if late else "Medium",
                           f"{L.safe_name(r.title)} {'فات معاده' if late else 'معاده'} يوم {r.due_date}", ["افتح الالتزامات وسجّل الدفع"], "obligations",
                           evidence=[{"doctype": "PARIS Obligation", "name": r.name}], amount=flt(r.amount) or None))
    return _done(cards)


def fi2(ctx):
    """FI2: a cash handover not confirmed past the owner's own late hours (the handover screen's pending list core, standing) and one
    confirmed with a difference in the last 7 days since the switch-on (a fact)."""
    from paris_erp import cash_handover as HO
    from paris_erp import handover_logic as HL

    cards = []
    raw = HO._rows({"status": "Pending"})
    company = dict(frappe.get_all("PARIS Cash Handover", filters={"name": ["in", [x.name for x in raw] or ["-"]]}, fields=["name", "company"], as_list=True))
    for r in HL.pending(raw, get_datetime(ctx["as_of"]), HO.settings().late_hours):
        if not r.get("late"):
            continue
        cards.append(_card("FI2", "S", company.get(r["name"]), r.get("branch"), f"late|{r['name']}", "", "High",
                           f"كاش متبعت من {_where(r.get('branch'))} من {int(r['age_hours'])} ساعة ولسه ما اتأكدش ({flt(r['amount']):,.0f})",
                           ["اتأكد إن الفلوس وصلت وأكّد الاستلام"], "handover", evidence=[{"doctype": "PARIS Cash Handover", "name": r["name"]}],
                           amount=flt(r["amount"]), people=[r.get("from_user")]))
    start = max(getdate(add_days(ctx["today"], -7)), getdate(ctx.get("started_on") or "2000-01-01"))
    for r in frappe.get_all("PARIS Cash Handover", filters={"status": "Confirmed with Difference", "confirmed_on": [">=", f"{start} 00:00:00"]},
                            fields=["name", "company", "branch", "difference", "from_user", "confirmed_on"], limit_page_length=0):
        cards.append(_card("FI2", "O", r.company, r.branch, f"diff|{r.name}", "", "High",
                           f"كاش وصل من {_where(r.branch)} بفرق {abs(flt(r.difference)):,.0f} يوم {getdate(r.confirmed_on)}",
                           ["راجع التسليم مع اللي بعته", "ده يتراجع، مش اتهام"], "handover", evidence=[{"doctype": "PARIS Cash Handover", "name": r.name}],
                           amount=abs(flt(r.difference)), people=[r.from_user]))
    return _done(cards, complete=not len(raw) >= 500)       # the screen's list stops at 500 rows: a list that long could not be seen whole


# ---------------------------------------------------------------- the purchasing manager
def pu4(ctx):
    """PU4: an automatic draft purchase order (the purchase screen's own drafts) waiting over 2 days for approval."""
    from paris_erp import auto_po as AP

    old = add_days(ctx["today"], -2)
    names = [n for ns in AP.open_drafts().values() for n in ns]
    rows = frappe.get_all("Purchase Order", filters={"name": ["in", names or ["-"]], "creation": ["<", f"{old} 00:00:00"]},
                          fields=["name", "supplier", "company", "grand_total", "creation"], limit_page_length=0)
    cards = []
    for r in rows:
        cards.append(_card("PU4", "S", r.company, None, r.name, "", "Medium",
                           f"طلب شراء من {L.safe_name(r.supplier)} مستني موافقتك من يوم {getdate(r.creation)}",
                           ["افتح طلب الشراء ووافق أو عدّل"], "purchase", evidence=[{"doctype": "Purchase Order", "name": r.name}], amount=flt(r.grand_total)))
    return _done(cards)


# ---------------------------------------------------------------- step 7 (design 2.4): purchasing PU2 / PU3, accounts FI9, staff HR1
def pu1(ctx):
    """PU1: items that run out before new goods can arrive (the purchase suggestions' own lines), one card per supplier; High under 7 days."""
    from paris_erp import auto_po as AP

    lines, notes = AP.compute(AP.settings())
    sups = sorted({x["supplier"] for x in lines if x.get("supplier")})
    open_keys = set(frappe.get_all("PARIS Team Card", filters={"check_id": "PU1", "state": ["!=", "closed"]}, pluck="card_key", limit_page_length=0))
    keep = {s for s in sups if L.card_key("PU1", None, None, s, "") in open_keys}         # review 8 #3: an open card keeps a week's margin
    drafted = set(AP.open_drafts(sups)) if sups else set()                                # review 8 #1: a draft waiting is PU4's card
    cards = []
    for sup, g in sorted(L.runout_by_supplier(lines, keep=keep).items()):
        if sup in drafted:
            continue
        cards.append(_card("PU1", "S", None, None, sup, "", L.runout_severity(g["min_days"]),
                           f"{g['items']} صنف من {L.safe_name(sup)} هيخلص قبل ما طلبية جديدة توصل ({L.runout_text(g['min_days'])})",
                           ["افتح اقتراحات الشراء واعمل طلبية للمورد ده"], "purchase", quantity=g["items"], amount=g["amount"]))
    return _done(cards, complete=not notes, notes=notes)          # review 8 #2: a calculator note (F19 unread) closes nothing


def st2(ctx):
    """ST2 (weekly): dead or slow stock per branch (the dead stock screen's own rows), with its top 5 models; no value on the card."""
    from paris_erp import dead_stock as DS

    rows, notes = DS.compute(DS.branches(), DS.settings(), chain=False)
    scope = {r["branch"] for r in rows}
    # review 8 #6: what he already planned this week (the screen's own marks) is left out
    marks = DS.L.mark_states(DS._marks(DS.L.week_key(getdate(ctx["today"])), set(scope)))
    cards, skipped = [], False
    for b, g in sorted(L.dead_by_branch(rows, marked=set(marks)).items()):
        co = frappe.db.get_value("Warehouse", b, "company")
        if not co or (ctx["companies"] and co not in ctx["companies"]):
            skipped = skipped or not co              # review 8 #5: a branch read but not judged closes nothing
            continue
        top = "، ".join(L.safe_name(m) for m in g["top"])
        cards.append(_card("ST2", "S", co, b, b, "", "Medium", f"{g['items']} صنف واقف في {_branch_name(b)} ({g['qty']:,.0f} قطعة)",
                           [f"أكتر موديلات واقفة: {top}", "قرّر لكل موديل: نقل لفرع بيبيعه أو عرض عليه"], "stock",
                           quantity=g["qty"]))
    return _done(cards, complete=not skipped and not notes, notes=notes)


def pu2(ctx):
    """PU2: an open supplier price rise (the supplier alerts' own Price Change / Landed Cost rows), one card per alert. Cost: the owner's."""
    rows = frappe.get_all("PARIS Supplier Alert", filters={"status": "Open", "kind": ["in", ["Price Change", "Landed Cost"]], "difference": [">", 0]},
                          fields=["name", "kind", "basis", "supplier", "item_code", "branch", "difference_percent", "qty_impact", "creation"],
                          order_by="creation desc", limit_page_length=500)
    cards = []
    for r in rows:
        co = frappe.db.get_value("Warehouse", r.branch, "company") if r.branch else None
        if co and ctx["companies"] and co not in ctx["companies"]:
            continue
        # review 7 #3: an invoice's charges row has no item, and a price from 0 has no percent: said plainly, never "0 %" or "in ..."
        if r.basis == "charges" or not r.item_code:
            head = f"مصاريف فاتورة {L.safe_name(r.supplier)} زادت عن آخر فاتورة"
        elif r.difference_percent is None or not flt(r.difference_percent):
            head = f"سعر {L.safe_name(r.item_code)} عند {L.safe_name(r.supplier)} زاد"
        else:
            what = "سعر الشراء" if r.kind == "Price Change" else "تكلفة الوصول"
            head = f"{what} عند {L.safe_name(r.supplier)} زاد {flt(r.difference_percent, 1)}% في {L.safe_name(r.item_code)}"
        cards.append(_card("PU2", "S", co, r.branch, r.name, "", "Medium", head,
                           ["افتح تنبيه المورد ووافق على السعر الجديد أو كلّم المورد"], "supplier_alert",
                           evidence=[{"doctype": "PARIS Supplier Alert", "name": r.name}], amount=flt(r.qty_impact)))
    return _done(cards, complete=len(rows) < 500)


def pu3(ctx):
    """PU3: a return to a supplier still waiting for its credit note (the supplier alerts' Awaiting Credit Note rows), one card per return."""
    rows = frappe.get_all("PARIS Supplier Alert", filters={"status": "Open", "kind": "Awaiting Credit Note"},
                          fields=["name", "supplier", "branch", "return_receipt", "return_date", "remaining", "age_days"],
                          order_by="creation desc", limit_page_length=500)
    cards = []
    for r in rows:
        co = frappe.db.get_value("Warehouse", r.branch, "company") if r.branch else None
        if co and ctx["companies"] and co not in ctx["companies"]:
            continue
        cards.append(_card("PU3", "S", co, r.branch, r.name, "", "Medium",          # review 7 #5: one alert, one card
                           f"مرتجع لـ {L.safe_name(r.supplier)} من يوم {getdate(r.return_date) if r.return_date else '-'} لسه من غير إشعار دائن",
                           ["كلّم المورد يبعت إشعار الخصم", "سجّل الإشعار لما يوصل"], "supplier_alert",
                           evidence=[{"doctype": "PARIS Supplier Alert", "name": r.name}], amount=flt(r.remaining)))
    return _done(cards, complete=len(rows) < 500)


def fi7(ctx):
    """FI7 (weekly): last week's items whose margin is a loss or under the owner's minimum (the margin screen's own report, chain-wide), one
    one-off card per week with the count only; the figures stay on his margin screen (cost, the owner's alone)."""
    from paris_erp import margin as MG

    rep = MG.build(None, "last_week", getdate(ctx["today"]), "item")
    n = len(rep["flagged"])
    cards = []
    if n:
        week = rep["current"][0]
        cards.append(_card("FI7", "O", None, None, week, "", "Medium", f"{n} صنف هامش ربحهم خسارة أو تحت الحد الأسبوع اللي فات (من {week})",
                           ["افتح تقرير الربح الإجمالي للأسبوع اللي فات وشوف الأصناف دي", "راجع سعر البيع أو تكلفة الشراء"], "margin", quantity=n))
    return _done(cards, notes=rep["notes"])          # review 9 #3: a sale with no cost is common: a note, not an incomplete week


def fi9(ctx):
    """FI9: from the 5th, last month still not closed (the month close's own lock: our Accounting Period), one card per company."""
    from paris_erp import month_close as MC

    started = ctx.get("started_on")
    months = L.months_to_close(getdate(ctx["today"]), getdate(started) if started else None)
    cards = []
    for co in ctx["companies"] or []:
        for month in months:                    # review 7 #1: an older open month keeps its card until it is closed
            if MC.is_locked(co, getdate(f"{month}-01")):
                continue
            cards.append(_card("FI9", "S", co, None, co, month, "Medium", f"شهر {month} لسه ما اتقفلش",
                               ["افتح إقفال الشهر وشوف اللي ناقص", "اقفل الشهر لما كله يخلص"], "month_close"))
    return _done(cards)


def hr1(ctx):
    """HR1 (weekly): a branch whose staff came on under 85 % of their scheduled days this month (the attendance sheet's own rate)."""
    from paris_erp import attendance as AT

    win = L.attendance_window(getdate(ctx["today"]))
    if not win:
        return _done([], complete=False)        # review 7 #2: the month's first days say nothing and close nothing
    # review 7 #4: who is active or left this month, as the sheet counts them; the card's company is its branch's
    emps = frappe.get_all("Employee", filters={"paris_branch": ["is", "set"]}, fields=["paris_branch", "status", "relieving_date"], limit_page_length=0)
    branches = sorted({e.paris_branch for e in emps if e.status == "Active" or (e.relieving_date and getdate(e.relieving_date) >= win[0])})
    rates = AT.branch_month_rates(branches, win[0], win[1]) if branches else {}
    month = str(win[0])[:7]
    prev = L.prev_month(month)
    cards, ended = [], set()
    for b, rate in sorted(rates.items()):
        co = frappe.db.get_value("Warehouse", b, "company")
        if not co or (ctx["companies"] and co not in ctx["companies"]):
            continue
        ended.add(L.card_key("HR1", co, b, b, prev))      # last month's card, if any, ends with its month (not "solved")
        sev = L.attendance_severity(rate)
        if not sev:
            continue
        cards.append(_card("HR1", "S", co, b, b, month, sev, f"حضور {_branch_name(b)} الشهر ده {flt(rate, 0):.0f}% بس",
                           ["افتح كشف الحضور وشوف مين غاب", "اتكلم مع مدير الفرع"], "attendance", quantity=flt(rate, 1)))
    out = _done(cards)
    out["ended"] = ended
    return out


CHECKS = {"EX1": ex1, "EX2": ex2, "ST1": st1, "ST3": st3, "ST4": st4, "RI1": ri1, "RI3": ri3, "RI4": ri4, "RI5": ri5,
          "FI1": fi1, "FI3": fi3, "FI4": fi4, "FI6": fi6, "PU4": pu4, "SA1": sa1, "SA2": sa2,
          "ST5": st5, "ST6": st6, "FI2": fi2, "CU1": cu1, "PU2": pu2, "PU3": pu3, "FI9": fi9, "HR1": hr1, "PU1": pu1, "ST2": st2, "FI7": fi7}
NEEDS = {"EX1": "paris_erp.approvals", "ST1": "PARIS Stocktake", "RI4": "PARIS Sync Issue", "ST4": "paris_erp.month_close",
         "ST3": "PARIS Transfer Suggestion", "RI1": "PARIS Anomaly", "RI5": "PARIS Backup Run",
         "FI1": "paris_erp.daily_report", "ST6": "PARIS Damaged Lot", "FI2": "PARIS Cash Handover", "CU1": "PARIS Deposit", "SA1": "paris_erp.daily_report", "SA2": "paris_erp.daily_report", "FI3": "PARIS Cheque", "FI4": "paris_erp.overdue", "FI6": "PARIS Obligation", "PU4": "paris_erp.auto_po",
         "PU2": "PARIS Supplier Alert", "PU3": "PARIS Supplier Alert", "FI9": "paris_erp.month_close", "HR1": "paris_erp.attendance",
         "PU1": "paris_erp.auto_po", "ST2": "paris_erp.dead_stock", "FI7": "paris_erp.margin"}


def as_of_dt(ctx):
    return get_datetime(ctx["as_of"])
