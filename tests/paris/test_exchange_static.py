"""EXCH-1 (D-130 / D-131): static checks of the exchange code (no Frappe): the server entry points, the locks, the guard, the offline
queue route, the owner settings, the review list and the cashier page."""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "..", "apps", "paris_erp", "paris_erp")


def src(rel):
    with open(os.path.join(APP, rel), encoding="utf-8") as f:
        return f.read()


def test_entry_points_are_post_and_inside_the_cashier_guard():
    s = src("exchange.py")
    for name in ("submit_exchange", "request_exchange_cash_approval"):
        m = re.search(r'@frappe\.whitelist\(methods=\["POST"\]\)\ndef ' + name + r"\(", s)
        assert m, name
    for name in ("exchange_lookup", "store_credit_balance"):
        assert re.search(r"@frappe\.whitelist\(methods=\[\"POST\", \"GET\"\]\)\ndef " + name + r"\(", s), name
    assert s.count("with cashier_api():") >= 2           # the D-025 #1 guard around every write
    assert "allow_guest" not in s


def test_row_locks_against_double_use():
    s = src("exchange.py")
    assert "from `tabSales Invoice` where name=%s for update" in s          # the original sale, serialised (two devices, sync twice)
    assert "_returned_qty(" in s and "lock=True" in s                        # returns and exchanges of every branch, locking read
    assert "from `tabCustomer` where name=%s for update" in s                # one store-credit card per customer


def test_no_permission_bypass_on_invoices():
    s = src("exchange.py")
    # ignore_permissions only on the generated store-credit card (the ledger is gift_card.add_entry's) and the approval / issue rows
    for m in re.finditer(r"(\w+)\.flags\.ignore_permissions = True", s):
        assert m.group(1) in ("card", "doc"), m.group(0)
    assert "ret.flags.ignore_permissions" not in s and "sale.flags.ignore_permissions" not in s
    assert "frappe.set_user" not in s and "add_roles" not in s and "Has Role" not in s


def test_offline_sync_routes_exchanges_and_never_drops_one():
    p = src("api/pos.py")
    assert 'entry.get("kind") == "exchange"' in p and "exchange.sync_one(entry)" in p
    s = src("exchange.py")
    assert "def sync_one(" in s and "_issue(" in s and "_review_draft(" in s and "exchange_sync_flagged" in s


def test_owner_settings_are_owner_only_and_logged():
    d = json.load(open(os.path.join(APP, "paris_erp", "doctype", "paris_settings", "paris_settings.json"), encoding="utf-8"))
    names = {f["fieldname"]: f for f in d["fields"]}
    for f in ("exchange_window_days", "exchange_offline_limit", "exchange_cash_limit"):
        assert f in names and f in d["field_order"], f
    lim = src("limits.py")
    assert "EXCHANGE_OWNER_FIELDS" in lim and "OWNER_SETTINGS_FIELDS = (\"discount_floor_cost_percent\",) + EXCHANGE_OWNER_FIELDS" in lim
    assert "SETTINGS_FIELDS += EXCHANGE_OWNER_FIELDS" in lim


def test_sync_issue_has_an_exchange_type_and_the_reviews_name_the_events():
    d = json.load(open(os.path.join(APP, "paris_erp", "doctype", "paris_sync_issue", "paris_sync_issue.json"), encoding="utf-8"))
    kinds = [f for f in d["fields"] if f["fieldname"] == "issue_type"][0]["options"].split("\n")
    assert "Exchange" in kinds and kinds[: len(kinds) - 1] == ["Stock", "Price", "Payment", "Offline Redemption", "Credit", "credit_limit_exceeded",
                                                                "Session", "Timestamp", "Item", "Error"]
    assert "exchange_sync_flagged" in src("daily_report_logic.py") and "exchange_cash_back" in src("daily_report_logic.py")
    e = src("exceptions_report.py")
    for ev in ("exchange", "exchange_cash_back", "exchange_sync_flagged"):
        assert f'"{ev}":' in e, ev


def test_store_credit_card_is_bound_to_its_customer():
    p = src("api/pos.py")
    assert "STORE_CREDIT_PREFIX" in p and "STORE_CREDIT_OTHER_CUSTOMER" in p


def test_cashier_page_has_the_exchange_button_and_queue_entry():
    js = src(os.path.join("paris_erp", "page", "paris_pos", "paris_pos.js"))
    assert "استبدال" in js and "function openExchange(" in js
    assert 'kind: "exchange"' in js and "submit_exchange" in js
    # offline the page sends no settle / cash back: the payload builder leaves them out when offline
    m = re.search(r"function exchangePayload\(([^)]*)\) \{(.*?)\n\t\}", js, re.S)
    assert m and "offline" in m.group(1) and "if (!offline)" in m.group(2)
    assert "EXCHANGE_OFFLINE_LIMIT" in js
