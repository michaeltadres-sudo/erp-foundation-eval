"""F2 SUP-PL: the PARIS Lot Ledger (docs/PARIS_FIFO_SUPPLIER_CLAIM_STUDY.md 6.1-6.5, P-09). Pure Python, no Frappe.
ERPNext keeps the books at FIFO but its queues carry no lot identity (study 1.5). This module replays the stock movements in order, applying the same FIFO rule per
(item, warehouse) with tagged lots, and writes one consumption row per lot a sale touched. Rules R-1..R-9 of the study:
  R-1 purchase -> new lot at the end of the queue, never merged        R-2 sale -> consume oldest first, one row per lot (and per compensated portion)
  R-3 transfer -> the same lot slots move, in order                   R-4 sales return -> reverse that line's rows pro rata (D-F5), pieces go back to their lots
  R-5 purchase return -> leaves its own lot                           R-6 internal sale -> rows marked internal; the buyer's slots keep the supplier lot
  R-7 count -> shortage is shrinkage, surplus is a lot with no supplier R-9 agreed compensation -> the next pieces of that lot carry the new price
Events (dicts with "type"): purchase, sale, transfer, sale_return, purchase_return, count, agree_compensation, reject_compensation.
The report is a replay on demand (the ledger is not stored): the same events always give the same rows (snapshot_hash). Cost visibility: every figure here is a
purchase cost; the callers (report) allow the owner with PUR-VIEW only."""
import hashlib
import json

CONVENTION_LINE = "Pieces are matched to your invoices oldest first (FIFO)."
UNKNOWN = "UNKNOWN"
INTERNAL_SUPPLIER = "INTERNAL"
SURPLUS = "COUNT-SURPLUS"
NO_SEASON = "(no season)"
OWNER = "owner"
SUPPLIER = "supplier"
SUPPLIER_KEYS = ("model", "item", "size", "colour", "season", "invoice", "invoice_date", "qty", "purchase_price", "sale_price", "difference", "claim")


def _need_qty(e, key="qty"):
    q = e.get(key)
    if not isinstance(q, (int, float)) or q <= 0:
        raise ValueError(f"{e.get('type')}: quantity must be positive")
    return q


def _split_pro_rata(total, rows_qty):
    """Allocate `total` over quantities pro rata (whole pieces, largest remainder, ties in order). Sum of the result == total."""
    s = sum(rows_qty)
    if s <= 0:
        return [0] * len(rows_qty)
    raw = [total * q / s for q in rows_qty]
    base = [int(x) for x in raw]
    left = int(round(total - sum(base)))
    order = sorted(range(len(raw)), key=lambda i: (-(raw[i] - base[i]), i))
    for i in order[:left]:
        base[i] += 1
    return base


class Ledger:
    def __init__(self):
        self.lots = {}                 # lot id -> meta
        self.queues = {}               # (item, wh) -> [[lot id, qty], ...]
        self.cons = []                 # consumption rows
        self.drops = []                # price-drop rows
        self.shrinkage = []            # [(invoice, qty)]
        self.problems = []             # [(what, line, qty)]
        self.consumed_by_sale = {}     # sale id -> [(lot id, qty)]
        self.sale_target = {}          # internal sale id -> the target warehouse its lots were moved to
        self.returned_to_supplier = {}  # lot id -> [(seq, qty)]
        self.seq = 0
        self._n = 0

    # ------------------------------------------------------------------ queue helpers
    def _q(self, item, wh):
        return self.queues.setdefault((item, wh), [])

    def _push(self, item, wh, lot, qty):
        if qty > 0:
            self._q(item, wh).append([lot, qty])

    def _take(self, item, wh, qty):
        """Oldest first. Returns ([(lot, qty)], shortage)."""
        out, q = [], self._q(item, wh)
        while qty > 0 and q:
            lot, have = q[0]
            n = min(have, qty)
            out.append((lot, n))
            qty -= n
            if n == have:
                q.pop(0)
            else:
                q[0][1] = have - n
        return out, qty

    def _new_lot(self, **meta):
        self._n += 1
        lid = f"LOT-{self._n:04d}"
        meta.setdefault("model", meta.get("item"))
        meta.update(id=lid, seq=self.seq, comp_qty=0, comp_price=None)
        self.lots[lid] = meta
        return lid

    def remaining(self, lot):
        return sum(s[1] for q in self.queues.values() for s in q if s[0] == lot)

    def stock(self, wh, item):
        """[(invoice, qty)] oldest first (merged consecutive slots of one lot are not merged: one tuple per slot)."""
        return [(self.lots[lot]["invoice"], n) for lot, n in self._q(item, wh)]

    # ------------------------------------------------------------------ replay
    def apply(self, events):
        for e in events:
            self.seq += 1
            fn = getattr(self, "_on_" + str(e.get("type")), None)
            if fn is None:
                raise ValueError(f"unknown event type {e.get('type')!r}")
            fn(e)
        return self

    def _on_purchase(self, e):                                              # R-1 (and R-6 buying side)
        qty = _need_qty(e)
        src = e.get("from_sale")
        if src and src in self.consumed_by_sale:
            via = self.sale_target.get(src)
            if via:                                                         # the delivery already moved the lots to a (transit) warehouse
                if via != e["wh"]:
                    took, short = self._take(e["item"], via, qty)
                    for lot, n in took:
                        self._push(e["item"], e["wh"], lot, n)
                    if short:
                        self.problems.append(("internal receipt beyond delivered stock", e["invoice"], short))
                return
            for lot, n in self.consumed_by_sale[src]:
                self._push(e["item"], e["wh"], lot, n)
            return
        supplier = INTERNAL_SUPPLIER if src else e.get("supplier") or UNKNOWN
        lid = self._new_lot(item=e["item"], wh=e["wh"], qty=qty, price=e["price"], supplier=supplier, invoice=e["invoice"], date=e.get("date"),
                            season=e.get("season") or NO_SEASON, model=e.get("model") or e["item"], size=e.get("size"), colour=e.get("colour"))
        self._push(e["item"], e["wh"], lid, qty)
        self._price_drop_check(lid)

    def _price_drop_check(self, new):                                       # 6.4
        n = self.lots[new]
        if n["supplier"] in (UNKNOWN, INTERNAL_SUPPLIER):
            return
        for old in self.lots.values():
            if old["id"] == new or old["supplier"] != n["supplier"] or old["model"] != n["model"] or old["price"] <= n["price"]:
                continue
            rem = self.remaining(old["id"])
            if rem > 0:
                diff = old["price"] - n["price"]
                self.drops.append(dict(seq=self.seq, old_lot=old["id"], new_lot=new, supplier=n["supplier"], model=n["model"], item=old["item"], size=old["size"], colour=old["colour"],
                                       season=old["season"], old_invoice=old["invoice"], old_date=old["date"], old_price=old["price"], new_invoice=n["invoice"], new_date=n["date"],
                                       new_price=n["price"], remaining_qty=rem, difference=diff, compensation=rem * diff, status="Proposed", agreed_amount=None))

    def _on_sale(self, e):                                                  # R-2 (and R-6 selling side)
        qty = _need_qty(e)
        took, short = self._take(e["item"], e["wh"], qty)
        taken = []
        for lot, n in took:
            taken.append((lot, n))
            m = self.lots[lot]
            for portion, eff in self._portions(m, n):
                self.cons.append(dict(seq=self.seq, sale=e["id"], line=e.get("line") or e["id"], lot=lot, item=e["item"], wh=e["wh"], qty=portion, sale_price=e["price"], effective=eff,
                                      customer=e.get("customer"), internal=bool(e.get("internal"))))
        if short:
            self.problems.append(("negative stock", e.get("line") or e["id"], short))
            self.cons.append(dict(seq=self.seq, sale=e["id"], line=e.get("line") or e["id"], lot=None, item=e["item"], wh=e["wh"], qty=short, sale_price=e["price"], effective=None,
                                  customer=e.get("customer"), internal=bool(e.get("internal"))))
        self.consumed_by_sale.setdefault(e["id"], []).extend(taken)
        if e.get("internal") and e.get("to_wh"):
            self.sale_target[e["id"]] = e["to_wh"]
            for lot, n in taken:
                self._push(e["item"], e["to_wh"], lot, n)

    def _portions(self, lot, n):
        """R-9: the first comp_qty pieces of a compensated lot carry the agreed price; the rest the invoice price."""
        out = []
        c = min(lot["comp_qty"], n)
        if c > 0:
            out.append((c, lot["comp_price"]))
            lot["comp_qty"] -= c
        if n - c > 0:
            out.append((n - c, lot["price"]))
        return out

    def _on_transfer(self, e):                                              # R-3
        qty = _need_qty(e)
        took, short = self._take(e["item"], e["frm"], qty)
        if short:
            self.problems.append(("transfer beyond stock", e.get("ref"), short))
        for lot, n in took:
            self._push(e["item"], e["to"], lot, n)

    def _on_sale_return(self, e):                                           # R-4, D-F5
        qty = _need_qty(e)
        rows = [r for r in self.cons if r["line"] == e.get("against_line") and r["qty"] > 0 and r["lot"]] if e.get("against_line") else []
        oldest_first = False
        if not rows and e.get("against_sale"):                                # RF2 M2: no line link -> match by voucher and item, oldest sold first
            rows = [r for r in self.cons if r["sale"] == e["against_sale"] and r["item"] == e.get("item") and r["qty"] > 0 and r["lot"]]
            oldest_first = True
        total = sum(r["qty"] for r in rows)
        if qty > total:
            self.problems.append(("return beyond sold", e.get("against_line") or e.get("against_sale"), qty - total))
            qty = total
        if oldest_first:
            alloc, left = [], qty
            for r in rows:
                n = min(r["qty"], left)
                alloc.append(n)
                left -= n
        else:
            alloc = _split_pro_rata(qty, [r["qty"] for r in rows])
        back = {}
        for r, n in zip(rows, alloc):
            r["qty"] -= n
            if n:
                back[r["lot"]] = back.get(r["lot"], 0) + n
        item = e.get("item") or (rows[0]["item"] if rows else None)
        for lot, n in back.items():
            self._push(item, e["wh"], lot, n)

    def _on_purchase_return(self, e):                                       # R-5
        qty = _need_qty(e)
        q = self._q(e["item"], e["wh"])
        for slot in list(q):
            if qty <= 0:
                break
            if self.lots[slot[0]]["invoice"] != e["invoice"]:
                continue
            n = min(slot[1], qty)
            slot[1] -= n
            qty -= n
            self.returned_to_supplier.setdefault(slot[0], []).append((self.seq, n))
            if slot[1] == 0:
                q.remove(slot)
        if qty:
            self.problems.append(("purchase return without lot stock", e["invoice"], qty))

    def _on_count(self, e):                                                 # R-7
        n = e.get("qty")
        if not n:
            raise ValueError("count: quantity must not be zero")
        if n > 0:
            lid = self._new_lot(item=e["item"], wh=e["wh"], qty=n, price=0, supplier=SURPLUS, invoice=SURPLUS, date=None, season=NO_SEASON, size=None, colour=None)
            self._push(e["item"], e["wh"], lid, n)
            return
        took, short = self._take(e["item"], e["wh"], -n)
        for lot, k in took:
            self.shrinkage.append((self.lots[lot]["invoice"], k))
        if short:
            self.problems.append(("count shortage beyond stock", e.get("ref"), short))

    def _on_count_to(self, e):                                              # RF2 B2: Stock Reconciliation gives the counted balance, not a delta
        diff = e["qty_after"] - sum(n for _, n in self._q(e["item"], e["wh"]))
        if diff == 0:
            return
        if e.get("opening") and diff > 0:                                   # purpose "Opening Stock": opening lots of unknown supplier (D-F10)
            lid = self._new_lot(item=e["item"], wh=e["wh"], qty=diff, price=e.get("price") or 0, supplier=UNKNOWN, invoice=e.get("invoice") or "OPENING-" + str(e.get("ref")),
                                date=e.get("date"), season=e.get("season") or NO_SEASON, model=e.get("model") or e["item"], size=None, colour=None)
            self._push(e["item"], e["wh"], lid, diff)
            return
        self._on_count(dict(e, qty=diff))

    def _on_unsupported(self, e):                                           # RF2 M2: never silent
        self.problems.append(("unsupported movement", e["ref"], e.get("qty")))

    def _on_agree_compensation(self, e):                                    # R-9, D-F13
        d = self._open_drop(e)
        lot = self.lots[d["old_lot"]]
        k = min(_need_qty(e), self.remaining(lot["id"]))
        lot["comp_qty"], lot["comp_price"] = k, e["new_price"]
        d["status"], d["agreed_amount"] = "Agreed", k * (lot["price"] - e["new_price"])

    def _on_reject_compensation(self, e):
        self._open_drop(e)["status"] = "Rejected"

    def _open_drop(self, e):
        for d in reversed(self.drops):
            if d["old_invoice"] == e["old_invoice"] and d["item"] == e["item"] and d["status"] == "Proposed":
                return d
        raise ValueError("no proposed price-drop row for that invoice and item")

    # ------------------------------------------------------------------ reading
    def _reason(self, r):
        lot = self.lots.get(r["lot"]) if r["lot"] else None
        if lot is None:
            return "no lot (negative stock)"
        if r["internal"]:
            return "internal customer"
        if lot["supplier"] == SURPLUS:
            return "count surplus (no supplier)"
        if lot["supplier"] == UNKNOWN:
            return "unknown supplier (opening lot)"
        if lot["supplier"] == INTERNAL_SUPPLIER:
            return "internal supplier lot"
        if r["sale_price"] <= 0:
            return "zero price (gift)"                                       # D-F4 assumed: excluded and listed
        return None

    def excluded_rows(self):
        return [dict(r, reason=x) for r in self.cons if r["qty"] > 0 for x in [self._reason(r)] if x]

    def last_purchase_price(self, lot):
        m = self.lots[lot]
        same = [x for x in self.lots.values() if x["supplier"] == m["supplier"] and x["model"] == m["model"]]
        return max(same, key=lambda x: (x["date"] or "", x["seq"]))["price"]

    def claim_rows(self, version, season=None, supplier=None):
        """P-09: sales to customers at or below the lot's effective price, external only, returns netted. owner / supplier version (6.5)."""
        if version not in (OWNER, SUPPLIER):
            raise ValueError("version must be 'owner' or 'supplier'")
        out = []
        for r in self.cons:
            if r["qty"] <= 0 or self._reason(r) or r["sale_price"] > r["effective"]:
                continue
            m = self.lots[r["lot"]]
            if (season and m["season"] != season) or (supplier and m["supplier"] != supplier):
                continue
            diff = r["effective"] - r["sale_price"]
            if version == OWNER:
                out.append(dict(supplier=m["supplier"], model=m["model"], item=r["item"], size=m["size"], colour=m["colour"], season=m["season"], invoice=m["invoice"],
                                invoice_date=m["date"], qty=r["qty"], lot_cost=m["price"], last_purchase_price=self.last_purchase_price(m["id"]), effective_price=r["effective"],
                                sale_price=r["sale_price"], difference=diff, claim=_m(diff * r["qty"]), revenue=_m(r["qty"] * r["sale_price"]),
                                margin=_m(r["qty"] * (r["sale_price"] - m["price"])), branch=r["wh"], customer=r["customer"], sale=r["sale"], landed_cost_share=0))
            else:
                out.append(dict(model=m["model"], item=r["item"], size=m["size"], colour=m["colour"], season=m["season"], invoice=m["invoice"], invoice_date=m["date"], qty=r["qty"],
                                purchase_price=r["effective"], sale_price=r["sale_price"], difference=diff, claim=_m(diff * r["qty"])))
        if version == SUPPLIER:                                              # one line per invoice / model / sale price, no trace of which sale or branch
            merged = {}
            for x in out:
                k = (x["invoice"], x["item"], x["size"], x["colour"], x["purchase_price"], x["sale_price"])
                if k in merged:
                    merged[k]["qty"] += x["qty"]
                    merged[k]["claim"] = _m(merged[k]["claim"] + x["claim"])
                else:
                    merged[k] = x
            out = list(merged.values())
            out.sort(key=lambda x: (str(x["model"]), str(x["size"]), str(x["colour"]), str(x["invoice_date"]), x["invoice"], x["sale_price"]))
        else:
            out.sort(key=lambda x: (x["supplier"], str(x["model"]), str(x["size"]), str(x["colour"]), str(x["invoice_date"]), x["invoice"], x["sale_price"], x["sale"]))
        return out

    def price_drops(self):
        """The price-drop compensation table with the later outcome of those pieces (owner version)."""
        res = []
        for d in self.drops:
            sold = [r for r in self.cons if r["lot"] == d["old_lot"] and r["seq"] > d["seq"] and r["qty"] > 0]
            q = sum(r["qty"] for r in sold)
            avg = round(sum(r["qty"] * r["sale_price"] for r in sold) / q, 2) if q else 0
            ret = sum(n for s, n in self.returned_to_supplier.get(d["old_lot"], []) if s > d["seq"])
            res.append(dict(d, later={"sold_qty": q, "sold_avg_price": avg if avg != int(avg) else int(avg), "returned_to_supplier": ret, "in_stock": self.remaining(d["old_lot"])}))
        return res


def _m(x):
    x = round(x, 2)
    return int(x) if x == int(x) else x


def snapshot_hash(rows):
    """6.6: a stable hash of the rows of an issued claim."""
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


TRANSFER_PURPOSES = ("Material Transfer", "Material Transfer for Manufacture", "Send to Warehouse", "Receive at Warehouse")
COUNT_PURPOSES = ("Material Issue", "Material Receipt")


def _price(r):
    """Rate per STOCK unit: the line's base_net_rate is per transaction UOM; the stock ledger quantity is in stock UOM (RF2 M1)."""
    rate = r.get("net_rate") or 0
    cf = r.get("conversion_factor") or 1
    p = rate / cf
    return int(p) if p == int(p) else p


def _yes(v):
    return v in (1, True, "1", "Yes")           # Stock Entry.is_opening is a Select "No"/"Yes" (RF2 M2)


def events_from_ledger(rows):
    """Stock ledger rows (dicts, already joined with the voucher detail by the loader, sorted by `seq`) -> events. The two legs of a transfer make one event.
    Row keys: seq, voucher_type, voucher_no, detail, item, wh, qty (actual_qty, stock UOM), qty_after (qty_after_transaction), conversion_factor, net_rate (per transaction UOM),
    purpose (Stock Entry / Stock Reconciliation purpose; se_type is only a fallback). Anything not understood becomes an `unsupported` event, listed in Ledger.problems."""
    ev, sales, ret_pos, ret_neg, pos_wh = [], {}, {}, {}, {}
    ordered = sorted(rows, key=lambda x: x["seq"])
    last_sr = {}                                                            # n2: batch/serial reconciliation writes several legs; only the last balance of (voucher, item, warehouse) counts
    for r in ordered:
        if r["voucher_type"] == "Stock Reconciliation":
            last_sr[(r["voucher_no"], r["item"], r["wh"])] = r["seq"]
    for r in ordered:
        vt, q = r["voucher_type"], r["qty"]
        d = r.get("detail") or r["voucher_no"]
        if vt in ("Purchase Receipt", "Purchase Invoice"):
            if r.get("is_return") or (q < 0 and not r.get("internal_supplier")):
                ev.append(dict(type="purchase_return", item=r["item"], wh=r["wh"], qty=-q, invoice=r.get("return_against") or r["voucher_no"]))
            elif q < 0:
                continue                                                    # internal receipt's from-warehouse leg: its lots moved with the delivery (R-6)
            else:
                ev.append(dict(type="purchase", item=r["item"], wh=r["wh"], qty=q, price=_price(r), supplier=r.get("supplier"), invoice=r["voucher_no"], date=str(r.get("posting_date")),
                               season=r.get("season"), model=r.get("model"), size=r.get("size"), colour=r.get("colour"), from_sale=r.get("inter_company_ref") if r.get("internal_supplier") else None))
        elif vt in ("Sales Invoice", "POS Invoice", "Delivery Note"):
            if r.get("is_return"):
                key = (vt, r["voucher_no"], d, r["item"])
                if q < 0:                                                   # N1: a negative return row is the target-warehouse leg of an internal return; never abs()
                    pos = ret_pos.pop(key, None)
                    if pos is not None:                                     # source leg came first: it becomes a transfer from this warehouse back to the source
                        pos.clear()
                        pos.update(type="transfer", item=r["item"], frm=r["wh"], to=pos_wh[id(pos)], qty=-q, ref=r["voucher_no"])
                    else:
                        u = dict(type="unsupported", ref=f"{vt} / {r['voucher_no']} (internal return, no source leg)", qty=q)
                        ret_neg[key] = (u, r["wh"])
                        ev.append(u)
                else:
                    neg = ret_neg.pop(key, None)
                    if neg is not None:                                     # target leg came first: transfer from its warehouse back to this one
                        neg[0].clear()
                        neg[0].update(type="transfer", item=r["item"], frm=neg[1], to=r["wh"], qty=q, ref=r["voucher_no"])
                    else:
                        e = dict(type="sale_return", item=r["item"], wh=r["wh"], qty=q, against_line=r.get("against_detail"), against_sale=r.get("return_against"))
                        ret_pos[key] = e
                        pos_wh[id(e)] = r["wh"]
                        ev.append(e)
            elif q > 0:                                                     # target-warehouse leg of an internal sale (ERPNext get_sle_for_target_warehouse)
                s = sales.get((vt, r["voucher_no"], d, r["item"]))
                if s is None:
                    ev.append(dict(type="unsupported", ref=f"{vt} / {r['voucher_no']}", qty=q))
                else:
                    s["to_wh"], s["internal"] = r["wh"], True
            else:
                s = dict(type="sale", id=r["voucher_no"], line=d, item=r["item"], wh=r["wh"], qty=-q, price=_price(r), customer=r.get("customer"), internal=bool(r.get("internal_customer")))
                sales[(vt, r["voucher_no"], d, r["item"])] = s
                ev.append(s)
        elif vt == "Stock Entry":
            t = r.get("purpose") or r.get("se_type")
            if t in TRANSFER_PURPOSES:
                if q < 0:
                    ev.append(dict(type="transfer", item=r["item"], frm=r.get("s_warehouse") or r["wh"], to=r.get("t_warehouse"), qty=-q, ref=r["voucher_no"]))
            elif t in COUNT_PURPOSES:
                if t == "Material Receipt" and _yes(r.get("is_opening")):
                    ev.append(dict(type="purchase", item=r["item"], wh=r["wh"], qty=q, price=r.get("net_rate") or 0, supplier=r.get("supplier") or UNKNOWN, invoice=r.get("opening_invoice") or "OPENING-" + r["voucher_no"],
                                   date=str(r.get("posting_date")), season=r.get("season"), model=r.get("model")))
                else:
                    ev.append(dict(type="count", item=r["item"], wh=r["wh"], qty=q, ref=r["voucher_no"]))
            else:
                ev.append(dict(type="unsupported", ref=f"{vt} / {t or '?'} / {r['voucher_no']}", qty=q))
        elif vt == "Stock Reconciliation":
            if r.get("qty_after") is not None:
                if last_sr[(r["voucher_no"], r["item"], r["wh"])] != r["seq"]:
                    continue
                ev.append(dict(type="count_to", item=r["item"], wh=r["wh"], qty_after=r["qty_after"], ref=r["voucher_no"], opening=(r.get("purpose") == "Opening Stock"), price=r.get("net_rate") or 0,
                               date=str(r.get("posting_date")), season=r.get("season"), model=r.get("model")))
            elif q:
                ev.append(dict(type="count", item=r["item"], wh=r["wh"], qty=q, ref=r["voucher_no"]))
        else:
            ev.append(dict(type="unsupported", ref=f"{vt} / {r['voucher_no']}", qty=q))
    return ev


def problem_summary(problems):
    """n1: the report note counts unsupported movements apart from the other ledger problems (negative stock, returns beyond sold, ...)."""
    n = sum(1 for p in problems if p[0] == "unsupported movement")
    return dict(unsupported=n, other=len(problems) - n)
