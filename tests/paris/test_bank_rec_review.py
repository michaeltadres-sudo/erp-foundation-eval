"""F9 (D-083): tests for the findings of the independent review of 11 Dec (pure, no Frappe, standard library only):
  python3 -m pytest -v tests/paris/test_bank_rec_review.py
B1  a voucher already reconciled by another reviewed statement (or cleared outside it) never matches a second statement
    test: real control for a missing voucher (the parts adding up is an identity, not a control)
S1  hand edits of the lines and balances are counted (a fingerprint of what was extracted)
S2  rows of the statement outside the period and rows with an amount but no readable date are shown and counted, never dropped
S4  clearance: a voucher touching two bank / cash accounts is flagged, not cleared; a clearance date before the posting date is refused
S7  matching is indexed by amount: 2,000 lines x 2,000 vouchers in a few seconds, and the same answer as the reference matcher
T4  PDF decompression bomb: inflated size, stream count, page count and text size capped
Plus the wiring (track_changes off, Version / child list guards, the claim doctype, create_entry's lock and session check)."""
import datetime as dt
import json
import pathlib
import random
import sys
import time
import zlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps" / "paris_erp"
PKG = APP / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import bank_rec_logic as B  # noqa: E402
from paris_erp import reconcile_logic as R  # noqa: E402


def T(line, date, amount, ref="", desc="", kind=None):
    return {"line": line, "date": date, "ref": ref, "description": desc, "amount": amount, "kind": kind or B.guess_kind(desc, ref, amount)}


def V(no, date, amount, refs=(), vt="Payment Entry", in_period=True, **kw):
    return dict({"voucher_type": vt, "voucher_no": no, "date": dt.date.fromisoformat(date), "amount": amount, "refs": list(refs),
                 "in_period": in_period}, **kw)


# ================================================================ B1: one voucher, one statement
def test_claimed_voucher_never_matches_a_second_statement():
    # January: the 5,000 deposit of 31 Jan is matched and the January statement is reviewed (its claims are recorded)
    jan = B.match([T(1, "2026-01-31", 5000.0)], [V("PE-JAN", "2026-01-31", 5000.0)])
    assert len(jan["matched"]) == 1
    claims = B.claims_of(jan)
    assert claims == [("Payment Entry", "PE-JAN")]
    # February: the bank shows an unrecorded deposit of 5,000 on 2 Feb; the January voucher is within the window of 3 days
    feb_ours = [V("PE-JAN", "2026-01-31", 5000.0, in_period=False, claimed_by="BNK-JAN")]
    theirs = [T(1, "2026-02-02", 5000.0)]
    naive = B.match(theirs, feb_ours)
    assert len(naive["matched"]) == 1               # the finding: without the claims the January voucher is used twice
    kept, excluded = B.split_reconciled(feb_ours, "BNK-FEB")
    assert kept == [] and [o["voucher_no"] for o in excluded] == ["PE-JAN"] and excluded[0]["excluded_because"] == "claimed"
    feb = B.match(theirs, kept)
    assert len(feb["only_statement"]) == 1 and not feb["matched"] and B.counts(feb)["only_statement"] == 1


def test_own_claim_and_unclaimed_vouchers_stay():
    ours = [V("PE-1", "2026-02-01", 10.0, claimed_by="BNK-FEB"), V("PE-2", "2026-02-01", 20.0), V("PE-3", "2026-02-01", 30.0, claimed_by="")]
    kept, excluded = B.split_reconciled(ours, "BNK-FEB")
    assert [o["voucher_no"] for o in kept] == ["PE-1", "PE-2", "PE-3"] and excluded == []


def test_cleared_outside_this_statement_is_excluded_and_explained():
    # a voucher whose clearance date was set by ERPNext's Bank Clearance (or another statement) is not matched again; inside the period it is
    # its own part of the closing difference, so nothing is silently unexplained
    ours = [V("PE-1", "2026-02-03", 100.0), V("PE-CLR", "2026-02-04", 250.0, clearance_date="2026-02-05")]
    kept, excluded = B.split_reconciled(ours, "BNK-FEB")
    assert [o["voucher_no"] for o in kept] == ["PE-1"] and excluded[0]["excluded_because"] == "cleared"
    r = B.match([T(1, "2026-02-03", 100.0), T(2, "2026-02-05", 250.0)], kept)
    r["already_reconciled"] = excluded
    b = B.balances(r, 1000.0, 1350.0, 1000.0, 1350.0)
    assert b["explained_by"]["already_reconciled"] == 250.0 and b["unexplained"] == 0.0 and b["closing_difference"] == 0.0
    assert B.counts(r)["already_reconciled"] == 1
    rows = B.export_rows({"account": "Bank"}, r, b)
    assert any(str(c).startswith(B.SECTION_LABELS["already_reconciled"]) for row in rows for c in row)


def test_claims_of_every_pair_once():
    r = B.match([T(1, "2026-02-01", 10.0), T(2, "2026-02-02", -20.0), T(3, "2026-02-03", 30.0, ref="REF-777")],
                [V("PE-1", "2026-02-01", 10.0), V("JV-1", "2026-02-02", 20.0, vt="Journal Entry"), V("PE-3", "2026-02-03", 31.0, refs=["REF777"])])
    assert B.claims_of(r) == [("Journal Entry", "JV-1"), ("Payment Entry", "PE-1"), ("Payment Entry", "PE-3")]


def test_periods_overlap():
    assert B.periods_overlap("2026-01-01", "2026-01-31", "2026-01-31", "2026-02-28")
    assert not B.periods_overlap("2026-01-01", "2026-01-31", "2026-02-01", "2026-02-28")
    assert B.periods_overlap("2026-01-10", "2026-01-12", "2026-01-01", "2026-01-31")


# ================================================================ test gap: a real control for a missing voucher
def test_missing_voucher_shows_as_unexplained():
    # the ledger (our closing) has 3 vouchers in the period; the voucher list given to the matcher lost one: the difference is NOT explained
    ours = [V("PE-1", "2026-02-01", 100.0), V("PE-2", "2026-02-02", 200.0), V("PE-3", "2026-02-03", 300.0)]
    theirs = [T(1, "2026-02-01", 100.0), T(2, "2026-02-02", 200.0), T(3, "2026-02-03", 300.0)]
    full = B.balances(B.match(theirs, ours), 0.0, 600.0, 0.0, 600.0)
    assert full["unexplained"] == 0.0
    lost = B.balances(B.match(theirs, ours[:2]), 0.0, 600.0, 0.0, 600.0)
    assert lost["unexplained"] == 300.0 and lost["closing_difference"] == 0.0


# ================================================================ S1: hand edits
def _lines():
    return [T(1, "2026-02-01", 100.0, ref="A1"), T(2, "2026-02-02", -50.0), T(3, "2026-02-03", -5.0, desc="bank fee")]


def test_fingerprint_unchanged_is_no_edit():
    fp = B.fingerprint(_lines(), 1000.0, 1045.0)
    assert B.hand_edits(fp, B.fingerprint(_lines(), 1000.0, 1045.0)) == {"lines": 0, "opening": False, "closing": False, "balances": False, "typed": False}
    assert json.loads(json.dumps(fp)) == fp                       # stored as JSON


def test_hand_edits_counted():
    fp = B.fingerprint(_lines(), 1000.0, 1045.0)
    now = _lines()
    now[1]["amount"] = -55.0                                      # one amount
    now[2]["date"] = "2026-02-04"                                 # one date
    now.append(T(4, "2026-02-05", 7.0))                           # one line added
    e = B.hand_edits(fp, B.fingerprint(now, 1000.0, 1045.0))
    assert e["lines"] == 3 and not e["balances"]
    e = B.hand_edits(fp, B.fingerprint(_lines()[:2], 1000.0, 999.0))   # one removed, the closing edited
    assert e["lines"] == 1 and e["closing"] and e["balances"] and not e["opening"]
    e = B.hand_edits(fp, B.fingerprint(_lines(), None, 1045.0))        # the opening taken away is an edit too
    assert e["opening"] and e["balances"]


def test_description_and_check_box_are_not_edits_of_the_figures():
    fp = B.fingerprint(_lines(), None, None)
    now = _lines()
    now[0]["description"], now[0]["check"] = "typo fixed", True
    assert B.hand_edits(fp, B.fingerprint(now, None, None))["lines"] == 0


def test_typed_without_extraction_counts_every_line():
    e = B.hand_edits(None, B.fingerprint(_lines(), 5.0, None))
    assert e["typed"] and e["lines"] == 3 and e["opening"] and e["balances"]


def test_hand_edits_shown_in_the_report():
    r = B.match(_lines(), [])
    r["hand_edits"] = {"lines": 2, "opening": False, "closing": True, "balances": True, "typed": False}
    b = B.balances(r, None, None, 0.0, 0.0)
    h = B.export_html({"account": "Bank"}, r, b)
    assert B.HAND_LABEL in h and "2" in h
    rows = B.export_rows({"account": "Bank"}, r, b)
    assert [B.HAND_LABEL, 2] in rows and [B.HAND_BALANCES_LABEL, "نعم"] in rows


# ================================================================ S2: rows outside the period / without a date
def test_rows_with_an_amount_but_no_date_are_kept_apart():
    rows = [["Date", "Ref", "Description", "Withdrawal", "Deposit", "Balance"],
            ["", "", "Opening balance", "", "", "1,000.00"],
            ["01/12/2026", "T1", "in", "", "500", "1,500.00"],
            ["31/13/2026", "T2", "a date nobody can read", "", "80", "1,580.00"],
            ["", "", "Total", "0", "580", ""],
            ["", "", "a title row", "", "", ""]]
    st = B.apply_mapping(rows, 0, B.guess_mapping(rows[0]))
    assert [x["amount"] for x in st["lines"]] == [500.0] and st["opening"] == 1000.0
    assert [(u["row"], u["amount"]) for u in st["undated"]] == [(4, 80.0), (5, 580.0)]
    assert "nobody" in st["undated"][0]["text"]


def test_outside_period_and_undated_counted_and_exported():
    inside, outside = B.split_period([T(1, "2026-02-01", 10.0), T(2, "2026-03-01", 20.0), T(3, "", 30.0)], "2026-02-01", "2026-02-28")
    r = B.match(inside, [])
    r["outside_period"], r["undated"] = outside, [{"row": 7, "text": "Total", "amount": 30.0}]
    c = B.counts(r)
    assert c["outside_period"] == 2 and c["undated"] == 1
    b = B.balances(r, None, None, 0.0, 0.0)
    rows = B.export_rows({"account": "Bank"}, r, b)
    heads = [row[0] for row in rows if row and isinstance(row[0], str)]
    assert f"{B.SECTION_LABELS['outside_period']} (2)" in heads and f"{B.SECTION_LABELS['undated']} (1)" in heads
    h = B.export_html({"account": "Bank"}, r, b)
    assert B.SECTION_LABELS["undated"] in h and "Total" in h


def test_counts_of_a_plain_match_unchanged():
    # the six lists of match() keep their counts; the extra lists are counted only when the result has them
    assert set(B.counts(B.match([], []))) == {"matched", "amount_differences", "reversed_sign", "only_statement", "fees", "only_erp"}


# ================================================================ S4: clearance
def test_clearance_checks():
    plan = [{"voucher_type": "Payment Entry", "voucher_no": "PE-1", "clearance_date": "2026-02-03"},
            {"voucher_type": "Journal Entry", "voucher_no": "JV-T", "clearance_date": "2026-02-03"},
            {"voucher_type": "Payment Entry", "voucher_no": "PE-EARLY", "clearance_date": "2026-02-01"},
            {"voucher_type": "Payment Entry", "voucher_no": "PE-GONE", "clearance_date": "2026-02-01"}]
    info = {("Payment Entry", "PE-1"): {"posting_date": "2026-02-02", "bank_accounts": ["Bank X"]},
            ("Journal Entry", "JV-T"): {"posting_date": "2026-02-02", "bank_accounts": ["Bank X", "Cash Y"]},
            ("Payment Entry", "PE-EARLY"): {"posting_date": "2026-02-02", "bank_accounts": ["Bank X"]}}
    out = B.clearance_checks(plan, info, "Bank X")
    assert [p["voucher_no"] for p in out["clear"]] == ["PE-1"]
    assert [(f["voucher_no"], f["why"]) for f in out["flagged"]] == [("JV-T", "two_bank_accounts"), ("PE-EARLY", "before_posting"),
                                                                    ("PE-GONE", "not_found")]


def test_ledger_unchanged():
    assert B.ledger_unchanged(100.0, 100.004) and not B.ledger_unchanged(100.0, 100.02) and not B.ledger_unchanged(100.0, None)


# ================================================================ S7: matching performance, the same answer as before
def _reference_match(theirs, ours, window=B.DEFAULT_WINDOW, fee_tol=0.0):
    """The matcher as it was at 2c874f9 (every pair compared), kept here to prove the indexed one gives the same answer."""
    _d, _sign, EPS = B._d, B._sign, B.EPS
    window = min(max(int(window or 0), 0), B.MAX_WINDOW)
    fee_tol = min(max(float(fee_tol or 0), 0.0), B.MAX_FEE_TOL)
    theirs = [dict(t) for t in sorted(theirs, key=lambda t: t["line"])]
    ours = [dict(o, in_period=o.get("in_period", True)) for o in sorted(ours, key=lambda o: (_d(o["date"]), o.get("voucher_type") or "", o["voucher_no"]))]
    used_t, used_o = set(), set()
    out = {"matched": [], "amount_differences": [], "reversed_sign": []}

    def pair(i, j, by, bucket):
        t, o = theirs[i], ours[j]
        used_t.add(i)
        used_o.add(j)
        out[bucket].append({"statement": t, "erp": o, "by": by, "date_gap": abs((_d(o["date"]) - _d(t["date"])).days),
                            "difference": round(o["amount"] - t["amount"], 2)})
    index = {}
    for j, o in enumerate(ours):
        for r in B._refs(o):
            index.setdefault(r, set()).add(j)
    for i, t in enumerate(theirs):
        r = R.normalize_ref(t.get("ref"))
        if len(r) < B.MIN_REF:
            continue
        cands = [j for j in sorted(index.get(r, ())) if j not in used_o]
        if len(cands) != 1:
            continue
        j = cands[0]
        if abs(ours[j]["amount"] - t["amount"]) < EPS:
            pair(i, j, "ref", "matched")
        elif abs(ours[j]["amount"] + t["amount"]) < EPS:
            pair(i, j, "ref", "reversed_sign")
        else:
            pair(i, j, "ref", "amount_differences")

    def window_pass(test, by, bucket):
        cands = []
        for i, t in enumerate(theirs):
            if i in used_t:
                continue
            for j, o in enumerate(ours):
                if j in used_o:
                    continue
                gap = abs((_d(o["date"]) - _d(t["date"])).days)
                if gap <= window and test(t["amount"], o["amount"]):
                    cands.append((gap, round(abs(o["amount"] - t["amount"]), 2), t["line"], _d(o["date"]), o.get("voucher_type") or "", o["voucher_no"], i, j))
        for c in sorted(cands):
            i, j = c[-2], c[-1]
            if i not in used_t and j not in used_o:
                pair(i, j, by, bucket)
    window_pass(lambda a, b: abs(a - b) < EPS and _sign(a) == _sign(b), "amount_date", "matched")
    window_pass(lambda a, b: abs(a + b) < EPS and a != 0, "reversed", "reversed_sign")
    if fee_tol > 0:
        window_pass(lambda a, b: _sign(a) == _sign(b) and EPS <= b - a <= fee_tol + 1e-9, "fee", "amount_differences")
    for k in out:
        out[k].sort(key=lambda p: p["statement"]["line"])
    rest_t = [t for i, t in enumerate(theirs) if i not in used_t]
    rest_o = [o for j, o in enumerate(ours) if j not in used_o and o["in_period"]]
    key_t = lambda t: (t["date"], round(t["amount"], 2), R.normalize_ref(t.get("ref")))  # noqa: E731
    key_o = lambda o: (str(_d(o["date"])), round(o["amount"], 2), tuple(sorted(B._refs(o) - {R.normalize_ref(o["voucher_no"])})))  # noqa: E731
    for t in rest_t:
        t["possible_duplicate"] = any(key_t(u) == key_t(t) and u["line"] != t["line"] for u in theirs)
    for o in rest_o:
        o["possible_duplicate"] = any(key_o(p) == key_o(o) and p["voucher_no"] != o["voucher_no"] for p in ours)
    out["only_statement"] = [t for t in rest_t if t.get("kind") != "fee"]
    out["fees"] = [t for t in rest_t if t.get("kind") == "fee"]
    out["only_erp"] = rest_o
    return out


def _random_case(seed, n_t, n_o, amounts):
    rnd = random.Random(seed)
    day = lambda: f"2026-02-{rnd.randint(1, 28):02d}"  # noqa: E731
    theirs = [T(i, day(), rnd.choice(amounts) * rnd.choice((1, 1, 1, -1)), ref=rnd.choice(["", "", f"R{rnd.randint(1, 40)}"]),
                desc=rnd.choice(["", "fee"])) for i in range(1, n_t + 1)]
    ours = [V(f"PE-{j:05d}", day(), rnd.choice(amounts) * rnd.choice((1, 1, -1)), refs=[rnd.choice(["", f"R{rnd.randint(1, 40)}"])],
              in_period=rnd.random() > 0.1) for j in range(1, n_o + 1)]
    return theirs, ours


@pytest.mark.parametrize("seed", range(6))
def test_indexed_matcher_gives_the_reference_answer(seed):
    amounts = [5.0, 10.0, 99.99, 100.0, 100.01, 250.0, 500.0, 995.0, 1000.0, 0.0]
    theirs, ours = _random_case(seed, 120, 110, amounts)
    for window, tol in ((3, 0), (0, 0), (7, 10.0), (15, 1000.0)):
        a = json.dumps(B.match(theirs, ours, window=window, fee_tol=tol), default=str, sort_keys=True)
        b = json.dumps(_reference_match(theirs, ours, window=window, fee_tol=tol), default=str, sort_keys=True)
        assert a == b, (seed, window, tol)


def test_matching_2000_lines_by_2000_vouchers_is_fast():
    rnd = random.Random(7)
    amounts = [round(rnd.uniform(1, 50000), 2) for _ in range(1500)]
    theirs, ours = _random_case(11, 2000, 2000, amounts)
    t0 = time.perf_counter()
    r = B.match(theirs, ours, window=3, fee_tol=5.0)
    took = time.perf_counter() - t0
    assert took < 4.0, f"{took:.2f}s"
    assert sum(len(r[k]) for k in ("matched", "amount_differences", "reversed_sign", "only_statement", "fees")) == 2000


# ================================================================ T4: PDF decompression bomb
def _pdf(streams):
    body = b"%PDF-1.4\n"
    for i, (data, filt) in enumerate(streams, start=1):
        body += f"{i} 0 obj\n<< /Length {len(data)} /Filter {filt} >>\nstream\n".encode() + data + b"\nendstream\nendobj\n"
    return body + b"trailer\n<< >>\n%%EOF\n"


def test_normal_pdf_passes_the_guard():
    B.pdf_guard(_pdf([(zlib.compress(b"BT (01/12/2026 TRX1 transfer in 500.00 1500.00) Tj ET"), "/FlateDecode")]))


def test_flate_bomb_refused():
    bomb = zlib.compress(b"\0" * (B.MAX_PDF_INFLATED + 1024 * 1024), 9)
    assert len(bomb) < 200 * 1024
    with pytest.raises(ValueError):
        B.pdf_guard(_pdf([(bomb, "/FlateDecode")]))


def test_many_small_streams_add_up():
    part = zlib.compress(b"\0" * (B.MAX_PDF_INFLATED // 4 + 10), 9)
    with pytest.raises(ValueError):
        B.pdf_guard(_pdf([(part, "/FlateDecode")] * 5))


def test_double_flate_and_ascii85_bombs_refused():
    import base64

    inner = zlib.compress(b"\0" * (B.MAX_PDF_INFLATED + 1024 * 1024), 9)
    with pytest.raises(ValueError):
        B.pdf_guard(_pdf([(zlib.compress(inner, 9), "[/FlateDecode /FlateDecode]")]))
    with pytest.raises(ValueError):
        B.pdf_guard(_pdf([(base64.a85encode(inner, adobe=True), "[/ASCII85Decode /FlateDecode]")]))


def test_too_many_streams_refused():
    with pytest.raises(ValueError):
        B.pdf_guard(_pdf([(b"x", "/Other")] * (B.MAX_PDF_STREAMS + 1)))


class _Page:
    def __init__(self, text):
        self.text = text

    def extract_text(self):
        return self.text


def test_pdf_text_page_and_size_caps():
    assert B.pdf_text([_Page("a\n b \n"), _Page(None), _Page("c")]) == ["a", "b", "c"]
    with pytest.raises(ValueError):
        B.pdf_text([_Page("x")] * (B.MAX_PDF_PAGES + 1))           # refused, never cut silently
    with pytest.raises(ValueError):
        B.pdf_text([_Page("y" * (B.MAX_PDF_TEXT // 2 + 1))] * 2)


# ================================================================ wiring
def _json(rel):
    return json.loads((PKG / rel).read_text(encoding="utf-8"))


def test_statement_track_changes_off():
    # each save wrote a Version row with the raw rows, the result and the lines (readable by a System Manager); the PARIS audit log records the actions
    assert _json("paris_erp/doctype/paris_bank_statement/paris_bank_statement.json").get("track_changes") in (0, None)
    c = _json("paris_erp/doctype/paris_bank_voucher_claim/paris_bank_voucher_claim.json")
    assert not c.get("track_changes") and not c.get("istable") and not any(p.get("read") for p in c.get("permissions") or [])
    st = {f["fieldname"] for f in _json("paris_erp/doctype/paris_bank_statement/paris_bank_statement.json")["fields"]}
    assert {"extracted_fingerprint", "skipped_rows", "hand_edited_lines", "balances_hand_edited", "outside_period_count", "undated_count"} <= st


def test_version_child_and_claim_guards_wired():
    # paris-lab merge (D-072 reason): several features guard the shared doctypes File / Version / PARIS WhatsApp Message, so hooks.py now sets
    # them once as full lists (Frappe runs every hook of a list). The test checks the EVALUATED hooks, which is what Frappe uses.
    import sys
    sys.path.insert(0, str(PKG.parent))
    g = {}
    exec(compile((PKG / "hooks.py").read_text(encoding="utf-8"), "hooks.py", "exec"), g)

    def lst(v):
        return [v] if isinstance(v, str) else list(v or [])

    assert "paris_erp.bank_rec.q_version" in lst(g["permission_query_conditions"]["Version"])
    assert "paris_erp.bank_rec.version_permission" in lst(g["has_permission"]["Version"])
    h = (PKG / "hooks.py").read_text(encoding="utf-8")
    for s in ('permission_query_conditions["PARIS Bank Statement Line"] = "paris_erp.bank_rec.q_line"',
              'permission_query_conditions["PARIS Bank Voucher Claim"]', 'has_permission["PARIS Bank Voucher Claim"]'):
        assert s in h, s


def test_server_side_rules_present():
    src = (PKG / "bank_rec.py").read_text(encoding="utf-8")
    for s in ("BANK_PERIOD_OVERLAP", "BANK_VOUCHER_CLAIMED", "BANK_LEDGER_CHANGED", "BANK_CURRENCY", "INTERACTIVE_ONLY", "for_update=True",
              "split_reconciled", "clearance_checks", "pdf_guard", '"files"', "bank_statement_hand_edit"):
        assert s in src, s
