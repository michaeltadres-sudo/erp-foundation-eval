"""PILOT-GATE (D-134 (1): offline exchange stays ON, so the fix is a pilot blocker): offline, the returned piece is valued at the price the
customer PAID on the original line (from a basis the till downloads while online), never at the cached list price; an invoice the till
does not know is refused offline (online only). Pure Python, no Frappe."""
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "..", "apps", "paris_erp")
sys.path.insert(0, APP)
from paris_erp import exchange_logic as X  # noqa: E402


def src(rel):
    with open(os.path.join(APP, "paris_erp", rel), encoding="utf-8") as f:
        return f.read()


SOLD = [{"row": "r1", "item_code": "A", "qty": 2, "rate": 100, "net_rate": 80, "amount": 200, "net_amount": 160},
        {"row": "r2", "item_code": "B", "qty": 1, "rate": 50, "net_rate": 50, "amount": 50, "net_amount": 50}]


def test_basis_carries_the_paid_piece_not_the_list_price():
    b = X.offline_basis([{"invoice": "SI-1", "posting_date": "2026-12-20", "lines": SOLD}], {"r2": 1})
    lines = b["SI-1"]["lines"]
    assert lines == [{"row": "r1", "item_code": "A", "piece": 80.0, "returnable_qty": 2.0}]      # r2 fully returned: left out


def test_offline_piece_uses_the_basis_and_refuses_an_unknown_invoice():
    b = X.offline_basis([{"invoice": "SI-1", "posting_date": "2026-12-20", "lines": SOLD}], {})
    assert X.offline_piece(b, "SI-1", "A") == ("r1", 80.0)
    with pytest.raises(X.ExchangeError) as e:
        X.offline_piece(b, "SI-9", "A")
    assert e.value.code == "EXCHANGE_OFFLINE_UNKNOWN"
    with pytest.raises(X.ExchangeError) as e:
        X.offline_piece(b, "SI-1", "Z")
    assert e.value.code == "ITEM_NOT_ON_INVOICE"


def test_page_uses_the_basis_and_never_the_list_price_offline():
    s = src("paris_erp/page/paris_pos/paris_pos.js")
    assert "piece: Number(it.price" not in s
    assert "exchange_basis" in s and "EXCHANGE_OFFLINE_UNKNOWN" in s


def test_basis_api_is_get_inside_the_branch_and_excludes_today():
    s = src("exchange.py")
    assert re.search(r'@frappe\.whitelist\(methods=\["GET"\]\)\ndef exchange_basis\(pos_profile: str\)', s)
    body = re.search(r"def exchange_basis\(pos_profile: str\):(.*?)\n\n\n", s, re.S).group(1)
    assert "posting_date < %(today)s" in body            # D-035: today's sales (the open shift) never leave the server in bulk
    assert "pos_profile in %(profiles)s" in body         # the caller's own branch only (D-025 #2)


def test_page_calls_the_exchange_module_not_the_pos_api():
    """Found by PILOT-GATE: the page called paris_erp.api.pos.<exchange method>, which does not exist (the methods are in
    paris_erp.exchange): every online exchange from the cashier screen failed. Each exchange call goes to paris_erp.exchange."""
    s = src("paris_erp/page/paris_pos/paris_pos.js")
    for m in ("submit_exchange", "exchange_lookup", "store_credit_balance", "request_exchange_cash_approval"):
        assert f'pos("{m}"' not in s, m
    assert 'const API_EXCH = "paris_erp.exchange."' in s
    for m in ("submit_exchange", "exchange_lookup", "request_exchange_cash_approval"):
        assert f'exch("{m}"' in s, m
