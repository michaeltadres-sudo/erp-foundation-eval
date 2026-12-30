"""TEAM-1 build step 9 (design 2.4): the accounts manager's FI7 (weekly: last week's flagged margins, from the margin screen's own report;
cost, the owner's alone; one one-off card per week with a count only, never an item's margin on the card).
Runtime: tests/paris/team_runtime_attacks.py."""
import importlib.util
import pathlib

APP = pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp"
CH = (APP / "team_checks.py").read_text(encoding="utf-8")


def L():
    spec = importlib.util.spec_from_file_location("team_logic", APP / "team_logic.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _fn(src, name):
    s = src[src.index(f"def {name}("):]
    return s[:s.index("\n\n\n")] if "\n\n\n" in s else s


def test_the_manager():
    t = L()
    by = {m["id"]: m["checks"] for m in t.MANAGERS}
    assert by["accounts"] == ("FI1", "FI2", "FI3", "FI4", "FI6", "FI7", "FI9")
    assert t.WEEKLY == {"ST2", "ST3", "HR1", "FI7"}
    assert '"FI7": fi7' in CH and '"FI7":' in CH.split("NEEDS =")[1]


def test_from_the_margin_screens_report():
    fi7 = _fn(CH, "fi7")
    assert 'MG.build(None, "last_week", ' in fi7 and '"item"' in fi7 and 'rep["flagged"]' in fi7
    assert '"O"' in fi7 and 'rep["current"][0]' in fi7                # one card per week, kept as a one-off fact
    assert "margin_pct" not in fi7 and "amount=" not in fi7 and "people=" not in fi7     # a count only: no cost figure on the card
    assert 'rep["notes"]' in fi7                                        # review 9 #3: uncosted sales go along as a note


def _safe_route(u):
    # the page's own rule (paris_team.js safeRoute), so every card's link is shown
    if not isinstance(u, str) or not u.startswith("/") or "//" in u or "\\" in u:
        return False
    return u.startswith("/app/") or u.startswith("/desk/") or u.startswith("/paris-")


def test_review_9_every_route_passes_the_pages_rule():
    JS = (APP / "paris_erp/page/paris_team/paris_team.js").read_text(encoding="utf-8")
    assert 'u.indexOf("/app/") === 0 || u.indexOf("/desk/") === 0 || u.indexOf("/paris-") === 0' in JS      # the rule replicated above
    block = CH[CH.index("ROUTES = {"):CH.index("}", CH.index("ROUTES = {")) + 1]
    import ast
    routes = ast.literal_eval(block.split("=", 1)[1].strip())
    bad = [k for k, v in routes.items() if not _safe_route(v)]
    assert not bad, bad
    assert routes["margin"] == "/app/query-report/Gross Profit"


def test_review_9_uncosted_sales_is_a_note_not_an_incomplete_week():
    fi7 = _fn(CH, "fi7")
    assert "UNCOSTED_SALES" not in fi7.split("complete=")[1].split(",")[0] if "complete=" in fi7 else True
    assert 'notes=rep["notes"]' in fi7 and "اسأل باريس" not in fi7 and "تقرير الربح" in fi7
