"""F14 SEASON-END SETTLEMENT PACK PER SUPPLIER (owner decision D-083): the pure rules, no Frappe (unit-tested in
tests/paris/test_season_pack_logic.py). The Frappe side (reading the ledgers, the record, the files, who may see it) is season_pack.py.

For ONE supplier, ONE season (PARIS Season, the `paris_season` of the purchase lines) and ONE company, the pack shows:

  purchases      the supplier's submitted (docstatus 1) Purchase Receipt and Purchase Invoice lines of that season and company
                   received qty  = stock qty of Purchase Receipt lines + Purchase Invoice lines with "Update Stock" (the documents that move stock)
                   billed value  = base_net_amount of Purchase Invoice lines (not returns)
                   unbilled      = the part of a receipt line no submitted invoice line bills (Purchase Invoice Item.pr_detail = the receipt line),
                                   valued at the receipt line's own net rate per stock unit
                   purchases value = billed value + unbilled value
  returns        the supplier's submitted return documents of that season and company
                   returned qty  = Purchase Receipt returns + Purchase Invoice returns with "Update Stock"
                   credited value = |base_net_amount| of Purchase Invoice returns (debit notes = the supplier's credit notes to us)
                   AWAITING A CREDIT NOTE: a returned receipt line (Purchase Receipt, is_return) minus the qty of the submitted debit-note lines
                   that credit it: linked to it directly (pr_detail = the return line: made from the return receipt), or linked to the ORIGINAL
                   receipt line (pr_detail copied from the invoice line when the debit note is made from the Purchase Invoice) and allocated to
                   that line's returns oldest first (see purchases()). Only the unmatched remainder is listed, at the return line's net rate per
                   stock unit. A debit note with "Update Stock" is its own credit (never awaiting). A debit note line linked to nothing, or the
                   part of one beyond the returns, counts as credit (an allowance) and is listed apart. No matching by amount, date or guess.
                 Season of a line: a return line takes the season of the receipt line it returns; an invoice / debit-note line linked to a
                 receipt line takes that line's season; any other line its own `paris_season` (never the item's).
  sold / stock   from the PARIS Lot Ledger (lot_ledger.py, the SUP-PL FIFO replay of the Stock Ledger; not Item.valuation_rate): the
                 lots of this supplier, season and company (a lot = one stock-moving purchase line; company = the company of its document)
                   sold qty / sold value = external sales of those lots (customer returns netted, internal sales are moves, not sales),
                                           value at the sale's net rate per stock unit; sold cost = the same pieces at their lot price (FIFO)
                   remaining qty / remaining stock at FIFO cost = the pieces of those lots still in stock, at their lot price
  SUP-PL claim   lot_ledger's supplier-version claim lines of those lots (sold at or below their price) and their total
  payments       GL Entry of the supplier (party) in that company, not cancelled, dated in the stated window: Payment Entry = payments,
                 Journal Entry = journal entries against the supplier's payable; each voucher's amount = debit - credit (a refund is negative)
  open balance   the supplier's party balance in that company from GL Entry (not a sum of documents): credit - debit of every row not
                 cancelled, as of the pack's date (positive = PARIS owes the supplier). This is the WHOLE balance, every season.

PROPOSED SETTLEMENT (a proposal only; nothing is posted):
    P = B + U - A - K
    B = open balance (GL), U = received not yet billed (this season), A = returned and awaiting a credit note (this season),
    K = SUP-PL claim total (this season). The owner can leave U, A or K out (PARIS Settings, owner only); a term left out shows as 0.
    P > 0: PARIS pays the supplier P.  P < 0: the supplier owes PARIS -P.  Remaining stock at FIFO cost is shown for the talk with the
    supplier, never in P. Values are before tax (net), the GL balance is what was posted (with tax when the documents carry tax).

Controls (each one can fail; the pack is still made and says "check needed", and P is marked "needs review"): kind "ledger": received qty
of the documents = qty of the ledger lots; returned qty of the documents = qty the ledger took back out of those lots; no ledger problem on
these vouchers or items; no stock revaluation running. Kind "settlement" (review 11 Dec): K deducted while an unlinked credit or a supplier
journal exists in scope (the claim may be credited already); U added while an invoice of the season has no receipt link; a taxed document
in scope while U, A or K (net) is counted against B (with tax). U and A with tax are shown (estimate, the document's gross / net ratio)."""
import datetime as _dt
import hashlib
import html as _html
import io
import json
import posixpath
import re
from urllib.parse import unquote

PACK = "PARIS Season Pack"
VERSION = 1
# D-097: the actions of this feature and their DEFAULT roles. No role by default: the owner only. The owner may Grant / Ask / Block per person.
# SPK-SETTINGS is the owner's alone and is not delegable (not listed here).
ACTIONS = {"SPK-VIEW": (), "SPK-GENERATE": (), "SPK-APPROVE": ()}
DEFAULTS = {"spk_add_unbilled": 1, "spk_deduct_awaiting": 1, "spk_deduct_claims": 1}
SETTING_FIELDS = tuple(DEFAULTS)
MAX_WINDOW_DAYS = 731
FILE_PREFIX = "season-pack-"
FILE_RE = re.compile(r"^season-pack-[a-z0-9-]+-[0-9a-f]{32}\.(pdf|xlsx|csv)$")
PAYMENT = "Payment Entry"
JOURNAL = "Journal Entry"
STATUSES = ("Draft", "Approved")
HASH_SKIP = ("generated",)          # who / when made it: not part of the figures
# the totals stored as fields of the pack record (the full pack is in its data_json)
SUMMARY_FIELDS = ("received_qty", "billed_value", "unbilled_value", "purchases_value", "returned_qty", "credited_value", "awaiting_qty", "awaiting_value",
                  "sold_qty", "sold_value", "sold_cost", "remaining_qty", "remaining_cost", "claim_total", "payments_total", "journal_total",
                  "open_balance", "proposed_settlement")

LABELS_AR = {
    "title": "ملف تسوية نهاية الموسم للمورد", "supplier": "المورد", "season": "الموسم", "company": "الشركة", "as_of": "حتى تاريخ",
    "window": "فترة المدفوعات", "purchases": "المشتريات", "received_qty": "الكمية المستلمة", "billed_value": "قيمة الفواتير",
    "unbilled_value": "مستلم بدون فاتورة", "purchases_value": "قيمة المشتريات", "returns": "المرتجعات للمورد", "returned_qty": "الكمية المرتجعة",
    "credited_value": "إشعارات دائنة مستلمة", "awaiting": "مرتجعات بانتظار إشعار دائن", "awaiting_value": "قيمة المرتجع بانتظار إشعار دائن",
    "sold_qty": "الكمية المباعة", "sold_value": "قيمة المبيعات", "sold_cost": "تكلفة المباع (FIFO)", "remaining_qty": "المخزون المتبقي",
    "remaining_cost": "قيمة المخزون المتبقي بالتكلفة (FIFO)", "claims": "مطالبات فرق السعر (SUP-PL)", "claim_total": "إجمالي المطالبات",
    "payments": "المدفوعات", "payments_total": "مدفوعات (سندات صرف)", "journal_total": "قيود يومية على حساب المورد",
    "open_balance": "الرصيد المفتوح (من دفتر الأستاذ)", "settlement": "مبلغ التسوية المقترح", "formula": "طريقة الحساب",
    "controls": "مراجعات", "proposal_only": "اقتراح فقط: لا يتم تسجيل أي قيد", "pay_supplier": "تدفع PARIS للمورد",
    "supplier_owes": "المورد مدين لـ PARIS", "check_needed": "يحتاج مراجعة", "generate": "إنشاء الملف", "approve": "اعتماد",
    "preview": "معاينة", "status": "الحالة", "Draft": "مسودة", "Approved": "معتمد",
    "estimate_note": "تقدير — الرصيد شامل الضريبة وكل المواسم", "unbilled_value_with_tax": "مستلم بدون فاتورة (شامل الضريبة، تقدير)",
    "awaiting_value_with_tax": "مرتجع بانتظار إشعار دائن (شامل الضريبة، تقدير)",
    "shortage": "مطالبات البضاعة الناقصة", "shortage_claim_value": "قيمة مطالبات البضاعة الناقصة",
    "shortage_settled_value": "المخصوم من المورد عن البضاعة الناقصة (داخل الرصيد)",
    "shortage_open_value": "مطالبات ناقص معتمدة لم تخصم بعد (S، غير محسوبة)", "shortage_open": "مطالبات ناقص معتمدة لم تخصم بعد",
}
TERM_AR = {"B": "الرصيد المفتوح", "U": "مستلم بدون فاتورة", "A": "مرتجع بانتظار إشعار دائن", "K": "مطالبات فرق السعر"}
FORMULA = "P = B + U - A - K"
FORMULA_AR = "المبلغ المقترح = الرصيد المفتوح + المستلم بدون فاتورة - المرتجع بانتظار إشعار دائن - مطالبات فرق السعر"


# ---------------------------------------------------------------- numbers and dates
def _f(v):
    if v in (None, ""):
        return 0.0
    if isinstance(v, bool):
        return float(int(v))
    return float(v)


def _m(v):
    x = round(_f(v) + 0.0, 2)
    return 0.0 if x == 0 else x


def _q(v):
    x = round(_f(v), 6)
    return 0.0 if x == 0 else x


def _d(v):
    if v in (None, ""):
        return None
    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, _dt.date):
        return v
    return _dt.date.fromisoformat(str(v)[:10])


def _ds(v):
    d = _d(v)
    return d.isoformat() if d else None


def unit_rate(line):
    """Net value per stock unit of a document line: |base_net_amount| / |stock_qty| (0 when the line has no quantity)."""
    q = abs(_f(line.get("stock_qty")))
    return abs(_f(line.get("base_net_amount"))) / q if q else 0.0


# ---------------------------------------------------------------- settings (owner only)
def norm_settings(raw):
    """{field: 0/1}. A missing / blank value is the default; anything other than 0 / 1 raises ValueError (a damaged setting stops the pack)."""
    out = {}
    for f, dflt in DEFAULTS.items():
        v = (raw or {}).get(f)
        if v in (None, ""):
            out[f] = dflt
            continue
        s = str(v).strip()
        if s in ("0", "0.0", "False", "false"):
            out[f] = 0
        elif s in ("1", "1.0", "True", "true"):
            out[f] = 1
        else:
            raise ValueError(f"{f} must be 0 or 1")
    return out


def settings_changes(before, after):
    b, a = norm_settings(before), norm_settings(after)
    return {f: [b[f], a[f]] for f in SETTING_FIELDS if b[f] != a[f]}


# ---------------------------------------------------------------- the payments window
def payments_window(season_start, today, payments_from=None, payments_to=None):
    """(from, to) of the payments window: the given dates, else the season's start (or today when the season has none) to today. The end is
    never after today; at most MAX_WINDOW_DAYS. ValueError otherwise."""
    today = _d(today)
    start = _d(payments_from) or _d(season_start) or today
    end = _d(payments_to) or today
    if end > today:
        raise ValueError("the payments window cannot end after today")
    if start > end:
        raise ValueError("the payments window must start before it ends")
    if (end - start).days > MAX_WINDOW_DAYS:
        raise ValueError(f"the payments window is at most {MAX_WINDOW_DAYS} days")
    return start, end


def company_allowed(company, default, allowed, owner):
    """The owner makes a pack for any company; a person he allowed for the default company or a company of his User Permissions only."""
    c = str(company or "").strip().casefold()
    if not c:
        return False
    if owner:
        return True
    return c == str(default or "").strip().casefold() or c in {str(a or "").strip().casefold() for a in (allowed or [])}


# ---------------------------------------------------------------- purchases and returns (documents)
def _in_scope(r, supplier, company):
    """A document line counts only when its document is submitted (docstatus 1: not a draft, not cancelled; an amended copy counts once,
    as the submitted document it is, and the cancelled original never), of this supplier and of this company."""
    return int(_f(r.get("docstatus"))) == 1 and r.get("supplier") == supplier and r.get("company") == company


def _is_ret(r):
    return bool(int(_f(r.get("is_return"))))


def _order(r):
    return (str(_ds(r.get("posting_date"))), str(r.get("parent")), str(r.get("name")))


def tax_ratio(r):
    """Gross / net of the line's document (base_grand_total / base_net_total), 1 when the document carries no tax or no figures."""
    net, grand = _f(r.get("base_net_total")), _f(r.get("base_grand_total"))
    return grand / net if net and grand else 1.0


def is_taxed(r):
    return abs(_f(r.get("base_total_taxes_and_charges"))) > 0.005


def _shortage(r):
    """A debit-note line that settles a D-100 shortage claim (not the credit of a return)."""
    return _is_ret(r) and bool(r.get("paris_shortage_claim")) and not int(_f(r.get("update_stock")))


def purchases(pr_lines, pi_lines, supplier, company, season, claim_links=None):
    """Purchases and returns of one supplier / company / season from Purchase Receipt Item and Purchase Invoice Item rows (each row carries
    its document's docstatus, supplier, company, posting_date, is_return, return_against, the tax totals and, for invoices, update_stock;
    receipt return lines their purchase_receipt_item, invoice lines their pr_detail and purchase_invoice_item). Returns the lists and totals.

    Matching of a return to its credit note (review 11 Dec, BLOCKER): a debit-note line credits a returned receipt line
      1. directly, when its pr_detail is that return line (made from the return receipt), then
      2. through the ORIGINAL receipt line, when its pr_detail is the original line (made from the Purchase Invoice: ERPNext's return mapper
         copies the invoice line's pr_detail; a line without pr_detail follows its purchase_invoice_item to the invoice line's pr_detail):
         its qty is allocated to the returns of that original line, oldest first, up to what each still awaits. The rest of such a debit
         note (more than was returned) is an unlinked credit, like a debit note linked to nothing.
    A return receipt line's original line is its purchase_receipt_item, else the line of the same item on the receipt it returns against.
    Season: a return line takes the season of the receipt line it returns (the document line, never the item); an invoice / debit-note line
    linked to a receipt line takes that line's season; a debit note of an invoice line without receipt takes that invoice line's season.

    D-100 supplier shortage claims (shortage_claim.py): claim_links = {invoice line: receipt line} pairs an invoice line entered without its
    receipt link with the receipt line its claim names (that invoice line then bills that receipt line). A debit-note line carrying
    paris_shortage_claim is the deduction of a shortage, not the credit of a return: it is kept out of the return matching, the credits and
    the unlinked credits, and listed in "shortage_credits" (its value is inside B like any posted document). A receipt line carrying
    paris_shortage_claim brings goods the invoice already billed (the short goods arriving late): received, never unbilled."""
    claim_links = dict(claim_links or {})
    prs = [r for r in pr_lines if _in_scope(r, supplier, company)]
    pis = [r for r in pi_lines if _in_scope(r, supplier, company)]
    pr_by = {r["name"]: r for r in prs}
    pi_by = {r["name"]: r for r in pis}
    by_doc_item = {}
    for r in sorted(prs, key=lambda x: str(x.get("name"))):
        if not _is_ret(r):
            by_doc_item.setdefault((r.get("parent"), r.get("item_code")), r["name"])

    def origin(r):
        """The original (not return) receipt line a return receipt line gives back, or None."""
        o = r.get("purchase_receipt_item")
        if o and o in pr_by and not _is_ret(pr_by[o]):
            return o
        return by_doc_item.get((r.get("return_against"), r.get("item_code")))

    def pr_season(r):
        o = origin(r) if _is_ret(r) else None
        return pr_by[o].get("paris_season") if o else r.get("paris_season")

    def receipt_line_of(r):
        """The receipt line an invoice / debit-note line points at: its pr_detail, else its invoice line's pr_detail (or its claim's pair)."""
        t = r.get("pr_detail")
        if t and t in pr_by:
            return t
        if not _is_ret(r):
            t = claim_links.get(r.get("name"))
            return t if t and t in pr_by else None
        src = pi_by.get(r.get("purchase_invoice_item")) if _is_ret(r) else None
        t = src.get("pr_detail") if src else None
        return t if t and t in pr_by else None

    def pi_season(r):
        t = receipt_line_of(r)
        if t:
            return pr_season(pr_by[t])
        src = pi_by.get(r.get("purchase_invoice_item")) if _is_ret(r) else None
        if src is not None and not _is_ret(src):
            return src.get("paris_season")
        return r.get("paris_season")

    # billing of receipt lines, and the credits of return lines (direct first, then through the original line, oldest return first)
    billed_qty, direct, pool, alloc, leftover = {}, {}, {}, {}, {}
    for r in sorted(pis, key=_order):
        t = receipt_line_of(r)
        q = abs(_f(r.get("stock_qty")))
        if not _is_ret(r):
            if t:
                billed_qty[t] = billed_qty.get(t, 0.0) + q
            continue
        if _shortage(r) or int(_f(r.get("update_stock"))) or not t:
            continue
        if _is_ret(pr_by[t]):
            direct[t] = direct.get(t, 0.0) + q
            alloc[r["name"]] = [[t, _q(q)]]
        else:
            pool.setdefault(t, []).append(r)
    credited_qty = dict(direct)
    returns_of = {}
    for r in sorted(prs, key=_order):
        if _is_ret(r) and origin(r):
            returns_of.setdefault(origin(r), []).append(r)
    for t, dns in pool.items():
        need = {r["name"]: max(0.0, abs(_f(r.get("stock_qty"))) - direct.get(r["name"], 0.0)) for r in returns_of.get(t, [])}
        for d in dns:
            left = abs(_f(d.get("stock_qty")))
            got = []
            for r in returns_of.get(t, []):
                take = min(need[r["name"]], left)
                if take > 1e-9:
                    need[r["name"]] -= take
                    left -= take
                    credited_qty[r["name"]] = credited_qty.get(r["name"], 0.0) + take
                    got.append([r["name"], _q(take)])
            alloc[d["name"]] = got
            leftover[d["name"]] = left

    out = {"received": [], "billed": [], "unbilled": [], "billed_without_receipt": [], "returned": [], "credits": [], "awaiting": [],
           "unlinked_credits": [], "shortage_credits": []}
    taxed, with_tax = set(), {"unbilled": 0.0, "awaiting": 0.0}

    def ln(r, **kw):
        d = {"document": r.get("parent"), "line": r.get("name"), "date": _ds(r.get("posting_date")), "item": r.get("item_code"),
             "qty": _q(abs(_f(r.get("stock_qty")))), "rate": _m(unit_rate(r)), "value": _m(abs(_f(r.get("base_net_amount"))))}
        d.update(kw)
        return d

    for r in sorted(prs, key=_order):
        if pr_season(r) != season:
            continue
        if is_taxed(r):
            taxed.add(r.get("parent"))
        if _is_ret(r):
            q = abs(_f(r.get("stock_qty")))
            out["returned"].append(ln(r, against=r.get("return_against")))
            left = q - min(q, credited_qty.get(r["name"], 0.0))
            if left > 1e-9:
                out["awaiting"].append(ln(r, qty=_q(left), value=_m(left * unit_rate(r)), against=r.get("return_against"),
                                          credited_qty=_q(q - left)))
                with_tax["awaiting"] += left * unit_rate(r) * tax_ratio(r)
        else:
            q = _f(r.get("stock_qty"))
            out["received"].append(ln(r, shortage_claim=r.get("paris_shortage_claim")) if r.get("paris_shortage_claim") else ln(r))
            left = 0.0 if r.get("paris_shortage_claim") else q - min(q, billed_qty.get(r["name"], 0.0))
            if left > 1e-9:
                out["unbilled"].append(ln(r, qty=_q(left), value=_m(left * unit_rate(r)), billed_qty=_q(q - left)))
                with_tax["unbilled"] += left * unit_rate(r) * tax_ratio(r)
    for r in sorted(pis, key=_order):
        if pi_season(r) != season:
            continue
        if is_taxed(r):
            taxed.add(r.get("parent"))
        t = receipt_line_of(r)
        stock = int(_f(r.get("update_stock")))
        if _is_ret(r) and _shortage(r):
            out["shortage_credits"].append(ln(r, claim=r.get("paris_shortage_claim"), linked_to=t))
            continue
        if _is_ret(r):
            out["credits"].append(ln(r, linked_to=t, matched=alloc.get(r["name"], [])))
            if stock:
                out["returned"].append(ln(r, against=r.get("return_against")))
            elif not t:
                out["unlinked_credits"].append(ln(r))
            elif leftover.get(r["name"], 0.0) > 1e-9:
                k = leftover[r["name"]]
                out["unlinked_credits"].append(ln(r, qty=_q(k), value=_m(k * unit_rate(r)), part_of_qty=_q(abs(_f(r.get("stock_qty"))))))
        else:
            out["billed"].append(ln(r, linked_to=t))
            if stock:
                out["received"].append(ln(r))
            elif not t:
                out["billed_without_receipt"].append(ln(r))
    t = {
        "received_qty": _q(sum(x["qty"] for x in out["received"])),
        "billed_value": _m(sum(x["value"] for x in out["billed"])),
        "unbilled_qty": _q(sum(x["qty"] for x in out["unbilled"])),
        "unbilled_value": _m(sum(x["value"] for x in out["unbilled"])),
        "billed_without_receipt_qty": _q(sum(x["qty"] for x in out["billed_without_receipt"])),
        "returned_qty": _q(sum(x["qty"] for x in out["returned"])),
        "credited_value": _m(sum(x["value"] for x in out["credits"])),
        "awaiting_qty": _q(sum(x["qty"] for x in out["awaiting"])),
        "awaiting_value": _m(sum(x["value"] for x in out["awaiting"])),
        "unbilled_value_with_tax": _m(with_tax["unbilled"]),
        "awaiting_value_with_tax": _m(with_tax["awaiting"]),
    }
    t["purchases_value"] = _m(t["billed_value"] + t["unbilled_value"])
    out["totals"] = t
    out["stock_vouchers"] = sorted({x["document"] for x in out["received"]})
    out["taxed_documents"] = sorted(str(x) for x in taxed)
    return out


# ---------------------------------------------------------------- sold, stock and claims (the PARIS Lot Ledger, FIFO)
def ledger_figures(led, supplier, season, vouchers):
    """From a replayed lot_ledger.Ledger: the lots of this supplier and season whose purchase document is one of `vouchers` (the company's
    stock-moving purchase documents of this supplier). Sold (external sales, returns netted), remaining stock at the lot price (FIFO), the
    qty the ledger took back to the supplier, the supplier-version claim lines, and the ledger problems on these vouchers / items."""
    vouchers = set(vouchers or ())
    lots = {lid: m for lid, m in led.lots.items() if m.get("supplier") == supplier and m.get("season") == season and m.get("invoice") in vouchers}
    left = {}
    for slots in led.queues.values():
        for lid, n in slots:
            if lid in lots:
                left[lid] = left.get(lid, 0) + n
    sold = [r for r in led.cons if r.get("lot") in lots and r["qty"] > 0 and not r.get("internal")]
    by_item = {}
    for r in sold:
        b = by_item.setdefault(r["item"], {"item": r["item"], "qty": 0.0, "value": 0.0, "cost": 0.0})
        b["qty"] += r["qty"]
        b["value"] += r["qty"] * _f(r["sale_price"])
        b["cost"] += r["qty"] * _f(r["effective"])
    lot_rows = []
    for lid in sorted(lots):
        m = lots[lid]
        n = left.get(lid, 0)
        lot_rows.append({"lot": lid, "document": m.get("invoice"), "date": m.get("date"), "item": m.get("item"), "qty": _q(m.get("qty")),
                         "price": _m(m.get("price")), "remaining_qty": _q(n), "remaining_cost": _m(n * _f(m.get("price"))),
                         "returned_qty": _q(sum(k for _s, k in led.returned_to_supplier.get(lid, []))), "warehouse": m.get("wh")})
    claims = [c for c in led.claim_rows("supplier", season=season, supplier=supplier) if c.get("invoice") in vouchers]
    items = {m.get("item") for m in lots.values()}
    no_lot_lines = {r.get("line") for r in led.cons if r.get("lot") is None and r.get("item") in items}
    problems = [{"what": p[0], "ref": p[1], "qty": p[2]} for p in led.problems if p[1] in vouchers or p[1] in no_lot_lines]
    return {
        "lots": lot_rows,
        "sold_by_item": [{"item": b["item"], "qty": _q(b["qty"]), "value": _m(b["value"]), "cost": _m(b["cost"])} for _k, b in sorted(by_item.items())],
        "sold_qty": _q(sum(r["qty"] for r in sold)),
        "sold_value": _m(sum(r["qty"] * _f(r["sale_price"]) for r in sold)),
        "sold_cost": _m(sum(r["qty"] * _f(r["effective"]) for r in sold)),
        "remaining_qty": _q(sum(left.values())),
        "remaining_cost": _m(sum(n * _f(lots[lid].get("price")) for lid, n in left.items())),
        "ledger_qty": _q(sum(_f(m.get("qty")) for m in lots.values())),
        "ledger_returned_qty": _q(sum(k for lid in lots for _s, k in led.returned_to_supplier.get(lid, []))),
        "claims": [dict(c, claim=_m(c.get("claim"))) for c in claims],
        "claim_total": _m(sum(_f(c.get("claim")) for c in claims)),
        "problems": problems,
    }


# ---------------------------------------------------------------- the GL: payments in the window and the open balance
def _gl_in_scope(r, supplier, company):
    return (r.get("party_type") == "Supplier" and r.get("party") == supplier and r.get("company") == company
            and not int(_f(r.get("is_cancelled"))))


def payments(gl_rows, supplier, company, start, end):
    """Payment Entry and Journal Entry GL rows of the supplier dated in [start, end]: one line per voucher, amount = debit - credit."""
    start, end = _d(start), _d(end)
    by = {}
    for r in gl_rows:
        if not _gl_in_scope(r, supplier, company) or r.get("voucher_type") not in (PAYMENT, JOURNAL):
            continue
        d = _d(r.get("posting_date"))
        if d is None or d < start or d > end:
            continue
        k = (r["voucher_type"], r.get("voucher_no"))
        v = by.setdefault(k, {"voucher_type": k[0], "voucher_no": k[1], "date": d.isoformat(), "amount": 0.0})
        v["amount"] += _f(r.get("debit")) - _f(r.get("credit"))
    lines = sorted(({**v, "amount": _m(v["amount"])} for v in by.values()), key=lambda x: (x["date"], x["voucher_type"], str(x["voucher_no"])))
    return {"lines": lines, "from": start.isoformat(), "to": end.isoformat(),
            "payments_total": _m(sum(x["amount"] for x in lines if x["voucher_type"] == PAYMENT)),
            "journal_total": _m(sum(x["amount"] for x in lines if x["voucher_type"] == JOURNAL))}


def open_balance(gl_rows, supplier, company, as_of):
    """The supplier's party balance from GL Entry: credit - debit of every row not cancelled, posted on or before as_of."""
    as_of = _d(as_of)
    return _m(sum(_f(r.get("credit")) - _f(r.get("debit")) for r in gl_rows
                  if _gl_in_scope(r, supplier, company) and _d(r.get("posting_date")) is not None and _d(r.get("posting_date")) <= as_of))


# ---------------------------------------------------------------- PILOT-GATE (F14): the settlement state of the SUP-PL claims (K)
CLAIM_KEY_FIELDS = ("invoice", "item", "size", "colour", "purchase_price", "sale_price")


def claim_key(c):
    """One supplier-version claim line: the invoice, the item / size / colour and the two prices (lot_ledger.claim_rows merges by the same)."""
    return "|".join(f"{_m(c.get(k)):.2f}" if k in ("purchase_price", "sale_price") else str(c.get(k) or "") for k in CLAIM_KEY_FIELDS)


def settled_claims_index(approved_packs):
    """approved_packs: [{name, claims: {lines}}] of the APPROVED packs of one supplier / season / company. Each approved pack deducted the claim
    lines it listed (only the lines still open when it was made), so their sum per line is what is already settled.
    Returns {claim_key: {claim, qty, packs}}."""
    idx = {}
    for p in approved_packs or ():
        for c in (p.get("claims") or {}).get("lines") or ():
            e = idx.setdefault(claim_key(c), {"claim": 0.0, "qty": 0.0, "packs": []})
            e["claim"] = _m(e["claim"] + _f(c.get("claim")))
            e["qty"] = round(e["qty"] + _f(c.get("qty")), 6)
            if p.get("name") not in e["packs"]:
                e["packs"].append(p.get("name"))
    return idx


def apply_settled_claims(ledger, settled):
    """The ledger figures with every SUP-PL claim line split into its open part (state "open", counted in K) and the part an approved pack
    already deducted (state "settled", named packs, never deducted again). claim_total becomes the open total; claim_gross_total and
    claim_settled_total show the rest, so nothing is silently dropped."""
    out = dict(ledger)
    left = {k: dict(v) for k, v in (settled or {}).items()}
    open_, done = [], []
    for c in ledger.get("claims") or ():
        e = left.get(claim_key(c))
        claim, qty = _f(c.get("claim")), _f(c.get("qty"))
        s_claim = min(claim, _f(e["claim"])) if e else 0.0
        s_qty = min(qty, _f(e["qty"])) if e else 0.0
        if e:
            e["claim"], e["qty"] = e["claim"] - s_claim, e["qty"] - s_qty
        if s_claim > 0.005:
            done.append(dict(c, claim=_m(s_claim), qty=round(s_qty, 6), state="settled", packs=list(e["packs"])))
        rest = _m(claim - s_claim)
        if rest > 0.005:
            open_.append(dict(c, claim=rest, qty=round(qty - s_qty, 6), state="open"))
    out["claims"], out["claims_settled"] = open_, done
    out["claim_gross_total"] = _m(sum(_f(c.get("claim")) for c in ledger.get("claims") or ()))
    out["claim_settled_total"] = _m(sum(x["claim"] for x in done))
    out["claim_total"] = _m(sum(x["claim"] for x in open_))
    return out


# ---------------------------------------------------------------- the proposal
def settlement(balance, unbilled, awaiting, claims, cfg):
    cfg = norm_settings(cfg)
    terms = [("B", "open balance (GL)", 1, balance, True),
             ("U", "received, not yet billed", 1, unbilled, bool(cfg["spk_add_unbilled"])),
             ("A", "returned, awaiting a credit note", -1, awaiting, bool(cfg["spk_deduct_awaiting"])),
             ("K", "SUP-PL claims", -1, claims, bool(cfg["spk_deduct_claims"]))]
    value = _m(sum(sign * _f(amount) for _k, _l, sign, amount, inc in terms if inc))
    out_terms = [{"key": k, "label": lbl, "label_ar": TERM_AR[k], "sign": "+" if sign > 0 else "-", "amount": _m(amount),
                  "included": inc, "counted": _m(sign * _f(amount)) if inc else 0.0} for k, lbl, sign, amount, inc in terms]
    used = " ".join(f"{t['sign']} {t['key']}" for t in out_terms if t["included"])
    return {"value": value, "terms": out_terms, "formula": FORMULA, "formula_ar": FORMULA_AR,
            "formula_used": used.lstrip("+ ").strip() if used else "0",
            "direction": "pay_supplier" if value > 0 else ("supplier_owes" if value < 0 else "even"),
            "proposal_only": True}


def controls(purch, ledger, pending_reposts=0):
    """Checks that compare two different sources (documents vs the stock-ledger replay); each can fail. Kind "ledger"."""
    t = purch["totals"]
    out = [
        {"name": "received_qty_documents_vs_ledger", "ok": abs(t["received_qty"] - ledger["ledger_qty"]) < 1e-6,
         "detail": f"documents {t['received_qty']} / ledger lots {ledger['ledger_qty']}"},
        {"name": "returned_qty_documents_vs_ledger", "ok": abs(t["returned_qty"] - ledger["ledger_returned_qty"]) < 1e-6,
         "detail": f"documents {t['returned_qty']} / ledger {ledger['ledger_returned_qty']}"},
        {"name": "no_ledger_problems", "ok": not ledger["problems"], "detail": f"{len(ledger['problems'])} problem(s)"},
        {"name": "no_stock_revaluation_running", "ok": not int(_f(pending_reposts)), "detail": f"{int(_f(pending_reposts))} queued"},
    ]
    return [dict(c, kind="ledger") for c in out]


def settlement_controls(purch, pay, st, shortage=None):
    """Checks on the proposal itself (kind "settlement", review 11 Dec): each one marks P "needs review" when a term may be counted twice.
    - claims_not_already_credited: K is deducted while a credit the supplier may have given for those claims exists in scope (an unlinked
      debit note / allowance of the season, or a journal entry on the supplier in the payments window); nothing records a SUP-PL claim as
      settled, so the claim may already be inside B.
    - no_invoice_without_receipt_link: U is added while a season invoice was entered without its receipt link (update stock off, no
      pr_detail); the receipt then shows as unbilled although B already holds the invoice.
    - no_tax_mixing: a document of the season carries tax while U, A or K (net of tax) is counted against B (with tax).
    D-100 (shortage claims, `shortage` = shortage_claim_logic.pack_section):
    - claims_not_already_credited ignores the debit notes / journal entries that settle a shortage claim (they credit the shortage, not K).
    - shortage_claims_resolved: no claim of the season is still open (draft, sent, approved or partly settled): S is shown apart, not in P.
    - no_goods_after_credited_shortage: no receipt of the claim's item from this supplier came after its value was deducted without being
      linked to the claim (the short goods may have arrived and been paid for twice)."""
    sh = shortage or {}
    sdocs = set(sh.get("settlement_docs") or [])
    terms = {x["key"]: x for x in st["terms"]}

    def counted(k):
        return terms[k]["included"] and _f(terms[k]["amount"]) > 0.005

    unl = purch.get("unlinked_credits") or []
    jl = [x for x in pay.get("lines") or [] if x.get("voucher_type") == JOURNAL and x.get("voucher_no") not in sdocs]
    bwr = purch.get("billed_without_receipt") or []
    taxed = purch.get("taxed_documents") or []
    out = [
        {"name": "claims_not_already_credited", "ok": not (counted("K") and (unl or jl)),
         "detail": f"K {terms['K']['amount']}; unlinked credits {[x['document'] for x in unl][:10]}; journals {[x['voucher_no'] for x in jl][:10]}"},
        {"name": "no_invoice_without_receipt_link", "ok": not (counted("U") and bwr),
         "detail": f"U {terms['U']['amount']}; invoices without receipt link {[x['document'] for x in bwr][:10]}"},
        {"name": "no_tax_mixing", "ok": not (taxed and any(counted(k) for k in ("U", "A", "K"))),
         "detail": f"taxed documents {taxed[:10]}; U with tax {purch['totals'].get('unbilled_value_with_tax')}, "
                   f"A with tax {purch['totals'].get('awaiting_value_with_tax')}"},
        {"name": "shortage_claims_resolved", "ok": not sh.get("open_claims"),
         "detail": f"S {_m(sh.get('open_value'))}; open shortage claims {list(sh.get('open_claims') or [])[:10]}"},
        {"name": "no_goods_after_credited_shortage", "ok": not sh.get("suspects"),
         "detail": f"receipts after a credited shortage {[x.get('document') for x in sh.get('suspects') or []][:10]}"},
    ]
    return [dict(c, kind="settlement") for c in out]


# ---------------------------------------------------------------- the pack
def build_pack(header, purch, ledger, pay, balance, cfg, pending_reposts=0, shortage=None):
    """The whole pack as a JSON-able dict (what the PDF and the Excel show, and what the record stores). Deterministic.
    shortage: the D-100 shortage claims of the season (shortage_claim_logic.pack_section); a settled claim's debit note / journal entry is
    already inside B and is never deducted again; S (approved, not yet settled) is shown apart and is not in P."""
    t = purch["totals"]
    sh = dict(shortage or {})
    sh.setdefault("lines", [])
    for k in ("claim_value", "settled_value", "open_value", "unapproved_value"):
        sh[k] = _m(sh.get(k))
    sh.setdefault("settlement_docs", [])
    sh.setdefault("open_claims", [])
    sh.setdefault("suspects", [])
    sh["credits"] = list(purch.get("shortage_credits") or [])
    st = settlement(balance, t["unbilled_value"], t["awaiting_value"], ledger["claim_total"], cfg)
    st["S"] = {"label": "shortage claims approved, not yet settled", "label_ar": LABELS_AR["shortage_open"], "amount": sh["open_value"],
               "included": False, "after_s": _m(st["value"] - sh["open_value"])}
    ctl = controls(purch, ledger, pending_reposts) + settlement_controls(purch, pay, st, sh)
    st["needs_review"] = not all(c["ok"] for c in ctl)
    st["review"] = [c["name"] for c in ctl if not c["ok"]]
    st["estimate_note_ar"] = LABELS_AR["estimate_note"]
    totals = {
        "received_qty": t["received_qty"], "billed_value": t["billed_value"], "unbilled_value": t["unbilled_value"],
        "purchases_value": t["purchases_value"], "returned_qty": t["returned_qty"], "credited_value": t["credited_value"],
        "awaiting_qty": t["awaiting_qty"], "awaiting_value": t["awaiting_value"], "sold_qty": ledger["sold_qty"], "sold_value": ledger["sold_value"],
        "sold_cost": ledger["sold_cost"], "remaining_qty": ledger["remaining_qty"], "remaining_cost": ledger["remaining_cost"],
        "claim_total": ledger["claim_total"], "claim_settled_total": _m(ledger.get("claim_settled_total")), "payments_total": pay["payments_total"], "journal_total": pay["journal_total"],
        "open_balance": _m(balance), "proposed_settlement": st["value"],
        "unbilled_value_with_tax": t.get("unbilled_value_with_tax", 0.0), "awaiting_value_with_tax": t.get("awaiting_value_with_tax", 0.0),
        "shortage_claim_value": sh["claim_value"], "shortage_settled_value": sh["settled_value"], "shortage_open_value": sh["open_value"],
    }
    return {
        "version": VERSION, "header": dict(header),
        "purchases": {k: purch[k] for k in ("received", "billed", "unbilled", "billed_without_receipt")},
        "returns": {k: purch[k] for k in ("returned", "credits", "awaiting", "unlinked_credits")},
        "taxed_documents": purch.get("taxed_documents", []),
        "sales": {"by_item": ledger["sold_by_item"], "sold_qty": ledger["sold_qty"], "sold_value": ledger["sold_value"], "sold_cost": ledger["sold_cost"]},
        "stock": {"lots": ledger["lots"], "remaining_qty": ledger["remaining_qty"], "remaining_cost": ledger["remaining_cost"]},
        "claims": {"lines": ledger["claims"], "total": ledger["claim_total"],
                   # PILOT-GATE (F14): what approved packs already deducted, by line and pack (never deducted again)
                   "settled_lines": ledger.get("claims_settled", []), "settled_total": _m(ledger.get("claim_settled_total")),
                   "gross_total": _m(ledger.get("claim_gross_total", ledger["claim_total"]))},
        "payments": pay, "balance": {"open_balance": _m(balance), "as_of": header.get("as_of")},
        "shortage": sh, "settlement": st, "controls": ctl, "check_needed": not all(c["ok"] for c in ctl), "problems": ledger["problems"], "totals": totals,
        "settings": norm_settings(cfg),
    }


def pack_hash(pack):
    """SHA-256 of the figures (the canonical JSON of the pack without who / when made it)."""
    body = {k: v for k, v in pack.items() if k not in HASH_SKIP}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def approval_problem(status, seen_hash, stored_hash, now_hash, as_of=None, today=None, later_entries=0):
    """Why an approval is refused, or None. SPK_DONE: approved already; SPK_STALE: not the pack the owner saw, the ledgers moved since, the pack
    is not of today (review 11 Dec: a recomputation at an old date cannot see later entries), or a GL / payment entry of the supplier was posted
    after the pack was made (even one dated after the pack's date)."""
    if status != "Draft":
        return "SPK_DONE"
    if approval_why(as_of, today, later_entries):
        return "SPK_STALE"
    if not isinstance(seen_hash, str) or seen_hash != stored_hash:
        return "SPK_STALE"
    if now_hash != stored_hash:
        return "SPK_STALE"
    return None


def approval_why(as_of=None, today=None, later_entries=0):
    """The date / later-entry reason of a refused approval (text), or None."""
    if today is not None and _d(as_of) != _d(today):
        return f"the pack is dated {_ds(as_of)}, not today ({_ds(today)})"
    if int(_f(later_entries)):
        return f"{int(_f(later_entries))} GL / payment entr(y/ies) of the supplier posted after the pack was made"
    return None


# ---------------------------------------------------------------- files
def file_name(pack_name, token, ext):
    if ext not in ("pdf", "xlsx", "csv"):
        raise ValueError("ext")
    if not re.fullmatch(r"[0-9a-f]{32}", str(token or "")):
        raise ValueError("token must be 32 hex characters")
    slug = re.sub(r"[^a-z0-9-]+", "-", str(pack_name or "").lower()).strip("-") or "pack"
    return f"{FILE_PREFIX}{slug}-{token}.{ext}"


def norm_file_path(v):
    """A file address as the server resolves it: no query, decoded (twice), slashes collapsed, '.' and '..' resolved, lower case."""
    s = unquote(unquote(str(v or ""))).split("?", 1)[0].split("#", 1)[0].replace("\\", "/")
    s = re.sub(r"/+", "/", s.strip())
    return posixpath.normpath(s).lower() if s else ""


def file_basename(v):
    n = norm_file_path(v)
    return posixpath.basename(n) if n not in ("", ".", "/") else ""


def looks_like_pack_file(v):
    """Any address / name whose file name is a pack file's (season-pack-<name>-<32 hex>.pdf / .xlsx / .csv), however it is written."""
    return bool(FILE_RE.match(file_basename(v)))


# ---------------------------------------------------------------- rendering (Arabic PDF through HTML, Excel / CSV rows)
def _money(v):
    return f"{_f(v):,.2f}"


def _qty(v):
    x = _f(v)
    return str(int(x)) if x == int(x) else f"{x:g}"


SUMMARY = (("received_qty", "q"), ("purchases_value", "m"), ("unbilled_value", "m"), ("returned_qty", "q"), ("credited_value", "m"),
           ("awaiting_value", "m"), ("sold_qty", "q"), ("sold_value", "m"), ("sold_cost", "m"), ("remaining_qty", "q"), ("remaining_cost", "m"),
           ("claim_total", "m"), ("payments_total", "m"), ("journal_total", "m"), ("open_balance", "m"),
           ("unbilled_value_with_tax", "m"), ("awaiting_value_with_tax", "m"), ("shortage_claim_value", "m"), ("shortage_settled_value", "m"),
           ("shortage_open_value", "m"))


def summary_rows(pack):
    t = pack["totals"]
    return [(LABELS_AR[k], k, (_qty(t.get(k, 0)) if kind == "q" else _money(t.get(k, 0)))) for k, kind in SUMMARY]


def render_html(pack, name=None, status="Draft"):
    e = lambda v: _html.escape(str(v if v is not None else ""))    # noqa: E731
    h, st = pack["header"], pack["settlement"]

    def table(title, cols, rows):
        if not rows:
            return f"<h2>{e(title)}</h2><div class='muted'>لا يوجد</div>"
        head = "".join(f"<th>{e(c)}</th>" for c, _k in cols)
        body = "".join("<tr>" + "".join(f"<td class='n'>{e(r.get(k))}</td>" for _c, k in cols) + "</tr>" for r in rows)
        return f"<h2>{e(title)}</h2><table><tr>{head}</tr>{body}</table>"

    doc_cols = [("المستند", "document"), ("التاريخ", "date"), ("الصنف", "item"), ("الكمية", "qty"), ("السعر", "rate"), ("القيمة", "value")]
    srows = "".join(f"<tr><th>{e(lbl)}</th><td class='n'>{e(v)}</td></tr>" for lbl, _k, v in summary_rows(pack))
    terms = "".join(f"<tr><th>{e(x['key'])} {e(x['label_ar'])}</th><td class='n'>{e(x['sign'])} {_money(x['amount'])}"
                    f"{'' if x['included'] else ' (غير محسوب)'}</td></tr>" for x in st["terms"])
    s = st.get("S") or {}
    s_row = (f"<tr><th>S {e(LABELS_AR['shortage_open'])}</th><td class='n'>{_money(s.get('amount'))} (غير محسوب؛ بعد خصمه: {_money(s.get('after_s'))})</td></tr>"
             if s else "")
    shortage = pack.get("shortage") or {}
    direction = LABELS_AR["pay_supplier"] if st["value"] > 0 else (LABELS_AR["supplier_owes"] if st["value"] < 0 else "")
    ctl = "".join(f"<li>{'✔' if c['ok'] else '✖'} {e(c['name'])}: {e(c['detail'])}</li>" for c in pack["controls"])
    warn = f"<div class='warn'>{e(LABELS_AR['check_needed'])}</div>" if pack.get("check_needed") else ""
    review = (f" &nbsp; <span class='warn'>{e(LABELS_AR['check_needed'])}: {e(', '.join(st.get('review') or []))}</span>"
              if st.get("needs_review") else "")
    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>{e(LABELS_AR['title'])}</title>
<style>
body {{ font-family: 'Noto Naskh Arabic', 'Noto Sans Arabic', 'DejaVu Sans', Arial, sans-serif; direction: rtl; text-align: right; font-size: 11px; }}
h1 {{ font-size: 18px; margin: 0 0 6px 0; }} h2 {{ font-size: 13px; margin: 12px 0 2px 0; }}
table {{ border-collapse: collapse; width: 100%; margin-top: 4px; }} th, td {{ border: 1px solid #999; padding: 3px 5px; }}
th {{ background: #eee; }} td.n {{ direction: ltr; text-align: left; }} .muted {{ color: #555; font-size: 10px; }}
.big {{ font-size: 16px; font-weight: bold; }} .warn {{ color: #a00; font-weight: bold; }}
</style></head><body>
<h1>{e(LABELS_AR['title'])}</h1>
<div>{e(LABELS_AR['supplier'])}: <b>{e(h.get('supplier_name'))}</b> ({e(h.get('supplier'))}) &nbsp; {e(LABELS_AR['season'])}: <b>{e(h.get('season_label') or h.get('season'))}</b></div>
<div>{e(LABELS_AR['company'])}: {e(h.get('company'))} &nbsp; {e(LABELS_AR['as_of'])}: {e(h.get('as_of'))} &nbsp; العملة: {e(h.get('currency'))}</div>
<div>{e(LABELS_AR['window'])}: من {e(pack['payments']['from'])} إلى {e(pack['payments']['to'])} &nbsp; {e(name or '')} &nbsp; {e(LABELS_AR['status'])}: {e(LABELS_AR.get(status, status))}</div>
{warn}
<h2>{e(LABELS_AR['settlement'])}</h2>
<div class="big">{_money(st['value'])} &nbsp; {e(direction)} &nbsp; <span class="muted">{e(LABELS_AR['estimate_note'])}</span>{review}</div>
<div>{e(LABELS_AR['formula'])}: {e(FORMULA_AR)} ({e(FORMULA)})</div>
<table class="sum">{terms}{s_row}</table>
<div class="muted">{e(LABELS_AR['proposal_only'])}. القيم قبل الضريبة؛ الرصيد المفتوح هو كل رصيد المورد من دفتر الأستاذ (كل المواسم). المخزون المتبقي لا يدخل في المبلغ.</div>
<h2>الملخص</h2><table>{srows}</table>
{table(LABELS_AR['purchases'], doc_cols, pack['purchases']['received'] + pack['purchases']['billed_without_receipt'])}
{table('فواتير المورد', doc_cols, pack['purchases']['billed'])}
{table(LABELS_AR['unbilled_value'], doc_cols, pack['purchases']['unbilled'])}
{table(LABELS_AR['returns'], doc_cols + [('مقابل', 'against')], pack['returns']['returned'])}
{table(LABELS_AR['credited_value'], doc_cols, pack['returns']['credits'])}
{table(LABELS_AR['awaiting'], doc_cols + [('مقابل', 'against')], pack['returns']['awaiting'])}
{table('المبيعات حسب الصنف', [('الصنف', 'item'), ('الكمية', 'qty'), ('القيمة', 'value'), ('التكلفة', 'cost')], pack['sales']['by_item'])}
{table(LABELS_AR['remaining_cost'], [('الدفعة', 'lot'), ('المستند', 'document'), ('الصنف', 'item'), ('الكمية', 'qty'), ('السعر', 'price'), ('المتبقي', 'remaining_qty'), ('القيمة', 'remaining_cost')], pack['stock']['lots'])}
{table(LABELS_AR['claims'], [('المستند', 'invoice'), ('الصنف', 'item'), ('الكمية', 'qty'), ('سعر الشراء', 'purchase_price'), ('سعر البيع', 'sale_price'), ('المطالبة', 'claim')], pack['claims']['lines'])}
{table(LABELS_AR['payments'], [('النوع', 'voucher_type'), ('المستند', 'voucher_no'), ('التاريخ', 'date'), ('المبلغ', 'amount')], pack['payments']['lines'])}
{table(LABELS_AR['shortage'], [('المطالبة', 'name'), ('الحالة', 'status'), ('الصنف', 'item'), ('الفاتورة', 'purchase_invoice'), ('الاستلام', 'purchase_receipt'), ('الكمية الناقصة', 'short_qty'), ('القيمة', 'claim_value'), ('المخصوم', 'settled_value'), ('المتبقي', 'remaining_value'), ('مستند الخصم', 'settlement_docs')], shortage.get('lines') or [])}
<div class="muted">المخصوم بإشعار مدين أو قيد مرتبط بالمطالبة داخل الرصيد المفتوح ولا يخصم مرة أخرى؛ المطالبات المعتمدة غير المخصومة (S) معروضة فقط ولا تدخل في المبلغ.</div>
<h2>{e(LABELS_AR['controls'])}</h2><ul>{ctl}</ul>
</body></html>"""


def sheets(pack):
    """[(sheet title, rows)] of the Excel file (first row = headers). Titles at most 31 characters."""
    st = pack["settlement"]
    summary = [["البند", "field", "القيمة"]] + [[lbl, k, v] for lbl, k, v in summary_rows(pack)]
    summary += [[], [LABELS_AR["settlement"], "proposed_settlement", _money(st["value"])],
                [LABELS_AR["estimate_note"], "estimate_note", LABELS_AR["check_needed"] + ": " + ", ".join(st.get("review") or []) if st.get("needs_review") else ""],
                [LABELS_AR["formula"], "formula", f"{FORMULA_AR} ({FORMULA})"]]
    summary += [[f"{x['key']} {x['label_ar']}", x["label"], f"{x['sign']} {_money(x['amount'])}" + ("" if x["included"] else " (not counted)")] for x in st["terms"]]
    if st.get("S"):
        summary += [[f"S {st['S']['label_ar']}", st["S"]["label"], f"{_money(st['S']['amount'])} (not counted; P - S = {_money(st['S']['after_s'])})"]]
    summary += [[LABELS_AR["proposal_only"], "", ""]]
    dcols = ["document", "date", "item", "qty", "rate", "value"]

    def rows(lst, cols):
        return [cols] + [[r.get(c) for c in cols] for r in lst]

    return [
        ("الملخص Summary", summary),
        ("المشتريات Purchases", rows(pack["purchases"]["received"] + pack["purchases"]["billed_without_receipt"], dcols)),
        ("الفواتير Invoices", rows(pack["purchases"]["billed"], dcols + ["linked_to"])),
        ("بدون فاتورة Unbilled", rows(pack["purchases"]["unbilled"], dcols + ["billed_qty"])),
        ("المرتجعات Returns", rows(pack["returns"]["returned"], dcols + ["against"])),
        ("إشعارات دائنة Credits", rows(pack["returns"]["credits"], dcols + ["linked_to"])),
        ("بانتظار إشعار Awaiting", rows(pack["returns"]["awaiting"], dcols + ["against", "credited_qty"])),
        ("المبيعات Sales", rows(pack["sales"]["by_item"], ["item", "qty", "value", "cost"])),
        ("المخزون Stock", rows(pack["stock"]["lots"], ["lot", "document", "date", "item", "qty", "price", "remaining_qty", "remaining_cost", "returned_qty"])),
        ("المطالبات Claims", rows(pack["claims"]["lines"], ["invoice", "invoice_date", "model", "item", "qty", "purchase_price", "sale_price", "difference", "claim"])),
        ("المدفوعات Payments", rows(pack["payments"]["lines"], ["voucher_type", "voucher_no", "date", "amount"])),
        ("البضاعة الناقصة Shortage", rows([dict(x, claim=x.get("name")) for x in (pack.get("shortage") or {}).get("lines") or []],
                                           ["claim", "status", "item", "purchase_invoice", "purchase_receipt", "short_qty", "rate", "claim_value",
                                            "approved_value", "settled_value", "remaining_value", "received_later_qty", "settlement_docs", "reason"])),
        ("المراجعات Controls", [["name", "ok", "detail", "kind"]] + [[c["name"], "PASS" if c["ok"] else "CHECK", c["detail"], c.get("kind")]
                                                                     for c in pack["controls"]]),
    ]


def csv_bytes(pack):
    """One CSV (UTF-8 with BOM, so Excel shows Arabic) of every sheet one after the other: the fallback when openpyxl is missing."""
    import csv

    buf = io.StringIO()
    w = csv.writer(buf)
    for title, rows in sheets(pack):
        w.writerow([f"## {title}"])
        for r in rows:
            w.writerow(["" if v is None else v for v in r])
        w.writerow([])
    return ("﻿" + buf.getvalue()).encode("utf-8")
