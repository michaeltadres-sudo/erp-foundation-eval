"""TEAM-1 «فريقك» build step 2 (design 2.8 and 2.13 T2): the owner's phone screen /desk/paris-team, its actions, and the badge on /paris-home.
Opening the page changes nothing (A9: GET only; «شفته» and every answer is a POST from a visible card, Frappe's CSRF on each), two taps on
one card answer once (K3: the button is held while the answer is on its way and the server compares the state the owner saw), no figure
is kept in the phone's storage (P3) and a failed load shows the time of the last good one with no figures (P4). The screen is the owner's
alone in this step: branch managers and the rest get their own view in step T6. The phone layout (P1, 390 px) is checked by the Owner Lab's
pages_phone_e2e.py, which opens every screen the owner's home and menu reach. Runtime: tests/paris/team_runtime_attacks.py."""
import json
import os
import pathlib
import shutil
import subprocess
import tempfile

import pytest

APP = pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp"
PAGE = APP / "paris_erp/page/paris_team"
JSF = PAGE / "paris_team.js"
JS = JSF.read_text(encoding="utf-8") if JSF.exists() else ""
PY = (APP / "team.py").read_text(encoding="utf-8")
HOME = (APP / "owner_home.py").read_text(encoding="utf-8")
HTML = (APP / "public/html/owner_home.html").read_text(encoding="utf-8")
BEGIN, END = "// TEAM pure begin", "// TEAM pure end"
NODE = shutil.which("node")


def _fn(src, name):
    s = src[src.index(f"def {name}("):]
    return s[:s.index("\n\n\n")] if "\n\n\n" in s else s


def run(expr):
    if NODE is None:
        pytest.fail("node is needed to run the «فريقك» screen's pure checks")
    assert BEGIN in JS and END in JS
    prog = JS.split(BEGIN, 1)[1].split(END, 1)[0] + "\nprocess.stdout.write(JSON.stringify((() => { return " + expr + "; })()));\n"
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.js")
        open(p, "w", encoding="utf-8").write(prog)
        return json.loads(subprocess.run([NODE, p], capture_output=True, text=True, check=True, timeout=30).stdout)


def test_the_page():
    d = json.loads((PAGE / "paris_team.json").read_text(encoding="utf-8"))
    assert d["name"] == d["page_name"] == "paris-team" and d["title"] == "فريقك" and d["module"] == "PARIS ERP"
    assert {r["role"] for r in d["roles"]} == {"System Manager"}          # the owner's gate is the server's (overview: _owner_only)
    assert (PAGE / "__init__.py").exists()
    assert 'frappe.pages["paris-team"].on_page_load' in JS and 'dir="rtl"' in JS


def test_opening_changes_nothing_and_every_answer_is_a_post():
    assert 'frappe.xcall("paris_erp.team.overview", {}, "GET"' in JS
    assert JS.count('"paris_erp.team.act"') == 1 and JS.count('"paris_erp.team.run_now"') == 1
    act = JS[JS.index("async function answer("):]
    act = act[:act.index("\n\t}\n")]
    assert '"paris_erp.team.act"' in act and '"POST"' in act and "expected_state: card.state" in act
    run_now = JS[JS.index("async function runNow("):]
    assert '"POST"' in run_now[:run_now.index("\n\t}\n")]
    load = JS[JS.index("async function load("):]
    load = load[:load.index("\n\t}\n")]
    assert "team.act" not in load and "run_now" not in load                 # A9: loading the screen never answers a card
    for w in ("localStorage", "sessionStorage", "indexedDB", "caches.open", "document.cookie"):     # P3
        assert w not in JS, w


def test_two_taps_answer_once():
    act = JS[JS.index("async function answer("):]
    act = act[:act.index("\n\t}\n")]
    assert "if (busy.has(card.name)) return" in act and "busy.add(card.name)" in act and "busy.delete(card.name)" in act
    assert "r.changed === false" in act                                     # the second tap shows the card as it is now


def test_what_the_owner_reads_is_escaped():
    assert "frappe.utils.escape_html" in JS and "esc(c.headline)" in JS and "esc(s)" in JS
    assert "eval(" not in JS and "new Function" not in JS and "outerHTML" not in JS
    assert "safeRoute(" in JS                                               # a route or a document link is followed only when it is ours


def test_pure_parts():
    assert run('headerText(0, 0)') == "مفيش حاجة مستنياك"
    assert run('headerText(4, 1)') == "محتاجينك في 4، منهم 1 عاجل"
    assert run('headerText(3, 0)') == "محتاجينك في 3"
    cards = '[{"name":"a","branch":"B1","manager":"executive"},{"name":"b","branch":"B2","manager":"stock"},{"name":"c","branch":null,"manager":"stock"}]'
    assert run(f'filterCards({cards}, "", "").map(c => c.name)') == ["a", "b", "c"]
    assert run(f'filterCards({cards}, "B2", "").map(c => c.name)') == ["b"]
    assert run(f'filterCards({cards}, "", "stock").map(c => c.name)') == ["b", "c"]
    assert run('sinceText("2026-12-29 09:00:00", "2026-12-29 18:00:00")') == "من النهارده"
    assert run('sinceText("2026-12-28 23:00:00", "2026-12-29 01:00:00")') == "من امبارح"
    assert run('sinceText("2026-12-20 10:00:00", "2026-12-29 10:00:00")') == "من 9 يوم"
    assert run('safeRoute("/app/sales-invoice/X")') is True and run('safeRoute("/desk/paris-approvals")') is True
    for bad in ("//evil.example/x", "https://evil.example", "javascript:alert(1)", "/\\\\evil", "", None, "/login?redirect-to=//x"):
        assert run(f'safeRoute({json.dumps(bad)})') is False, bad
    assert run('statusText("failed")') == "ما قدرتش أراجع" and run('statusText("incomplete")') == "بياناتي ناقصة"
    assert run('statusText("ok")') == "كله تمام" and run('statusText("cards")') == "عنده حاجة ليك"
    assert run('statusText("learning")') == "تحت التدريب" and run('statusText("waiting")') == "مستني ميزة تتبني"
    assert run('statusText("not_run")') == "لسه ما راجعش" and run('statusText("not_built")') == "لسه ما اتبناش"
    # the buttons follow what the server allows on the card (its "can" list), in his words
    assert run('buttonsFor({"can": ["seen", "mine", "snooze", "dismiss", "wrong", "close"]}).map(b => b.label)') == [
        "شفته", "هتابعه بنفسي", "أجّله", "مش مشكلة", "التنبيه ده غلط", "اقفله"]
    assert run('buttonsFor({"can": ["mine", "snooze"]}).map(b => b.action)') == ["mine", "snooze"]
    assert run('buttonsFor({"can": ["dismiss"]})[0].reason') is True and run('buttonsFor({"can": ["snooze"]})[0].days') is True


def test_the_card_carries_its_evidence_as_our_links():
    out = _fn(PY, "_card_out")
    assert '"evidence": _evidence_links(' in out
    ev = _fn(PY, "_evidence_links")
    assert "EVIDENCE_DOCTYPES" in ev and '"/app/"' in ev and "frappe.scrub" in ev and "L.safe_name" in ev
    assert "EVIDENCE_DOCTYPES = (" in PY
    for dt in ("Sales Invoice", "PARIS Stocktake", "PARIS Sync Issue", "POS Opening Entry"):
        assert f'"{dt}"' in PY[PY.index("EVIDENCE_DOCTYPES = ("):].split(")")[0], dt


def test_the_owner_home_badge():
    assert '("paris_erp.team",)' in HOME and '"team": ' in HOME
    card = _fn(PY, "owner_home_card")
    assert "_owner_only()" in card and '"n"' in card and '"urgent"' in card and '"on"' in card
    assert "amount" not in card                                          # a count only, no figure on the home
    assert "function teamCard(" in HTML and 'actionOf(d.actions, "my_team")' in HTML and "teamCard(d.team" in HTML


def test_the_menu_entry():
    import importlib.util
    spec = importlib.util.spec_from_file_location("menu_logic", APP / "menu_logic.py")
    M = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(M)
    e = next(x for x in M.ENTRIES if x["key"] == "my_team")
    assert e["door"] == M.DIRECT and e["kind"] == "page" and e["target"] == "paris-team" and e["label"] == "فريقك"
    assert e["menu"] == frozenset({M.OWNER}) and not e["staff"]           # the owner's alone in this step
    assert M.OWNER_HOME.index("my_team") == M.OWNER_HOME.index("approvals") + 1


def test_review_1_fixes():
    assert "if (!t.error && !t.on)" in HTML                                  # 2: a failed badge does not say the team is off
    assert "withTimeout(" in JS and "Promise.race" in JS                     # 3: a call Frappe never ends frees the card
    assert "overflow-wrap:anywhere" in JS and "white-space:normal" in JS     # 4: long words wrap at 360 px
    assert "MIN_REASON = 5" in JS and "اكتب السبب في كلمتين على الأقل" in JS  # 5: the reason's length checked in his words
    assert "running" in JS[JS.index("async function runNow("):]               # 6: one round per tap


def test_step_10_the_morning_preview_on_the_screen():
    # the owner can read the morning message as it would read now, on his tap only (GET, never on opening), escaped, with "nothing is sent"
    assert JS.count('"paris_erp.team.morning_preview"') == 1
    pv = JS[JS.index("async function showMorning("):]
    pv = pv[:pv.index("\n\t}\n")]
    assert '"GET"' in pv and "esc(" in pv and "withTimeout(" in pv and "white-space:pre-wrap" in pv
    assert "معاينة بس" in pv and "مش بتتبعت" in pv
    load = JS[JS.index("async function load("):]
    load = load[:load.index("\n\t}\n")]
    assert "morning_preview" not in load                                    # opening the screen does not build it
    assert 'data-morning="1"' in JS and '$main.on("click", "[data-morning]"' in JS
