"""Group D, D-145 item 7: THE OWNER'S PERMISSIONS SCREEN ON THE PHONE («صلاحيات الناس», /desk/paris-permissions).

The rules themselves are D-097's PARIS Permission Rule (Grant / Ask / Block per person and action, a branch or every branch, an end date), and
their checks stay where they are: the screen is only an editor (design PERM-UI G3). What it adds, owner only (OWNER_ONLY for everyone else,
on the server):
- one catalogue of every action the program checks, in Arabic, grouped (G12: a test fails when a module adds an action with no Arabic name);
- the list of people (job, branches, how many of his own rules, the nearest end);
- one person: each action with what his job gives him, his own rule and what holds now;
- a change: allow / ask you / block / back to his job's default, for every branch or one he works in, for a week, a month, three months, a
  date or no end (D-060), with a reason; saved through the document (its owner-only check, reason, one rule per action and branch, log);
- «إيقاف كل صلاحياته»: every action blocked for the person at once (an employee who leaves), with a reason.
Runtime: tests/paris/permissions_screen_runtime_attacks.py."""
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP = ROOT / "apps/paris_erp/paris_erp"
PS = (APP / "permissions_screen.py").read_text(encoding="utf-8") if (APP / "permissions_screen.py").exists() else ""
LOGIC = (APP / "permissions_screen_logic.py").read_text(encoding="utf-8") if (APP / "permissions_screen_logic.py").exists() else ""
PAGE = APP / "paris_erp/page/paris_permissions"
AR = re.compile(r"[\u0600-\u06ff]")
LATIN = re.compile(r"[A-Za-z]")


def _logic():
    import importlib.util
    s = importlib.util.spec_from_file_location("psl", APP / "permissions_screen_logic.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def _module_actions():
    """Every action id named in a module's ACTIONS table (the same ids the modules check through permission_rules.require)."""
    out = {}
    for f in sorted(APP.glob("*.py")):
        s = f.read_text(encoding="utf-8")
        m = re.search(r"^ACTIONS = \{(.*?)\n\}|^ACTIONS = \{(.*?)\}", s, re.S | re.M)
        if not m:
            continue
        body = m.group(1) or m.group(2)
        keys = re.findall(r'"([A-Z]{2,6}(?:-[A-Z0-9]+)+)"\s*:', body)
        for c in re.findall(r"([A-Z_]+)\s*:", body):
            mm = re.search(rf'^{c} = "([^"]+)"', s, re.M)
            if mm:
                keys.append(mm.group(1))
        out[f.stem] = keys
    return out


def test_every_action_the_program_checks_has_an_arabic_name_and_a_group():
    L = _logic()
    mods = _module_actions()
    every = {a for keys in mods.values() for a in keys}
    assert len(every) > 100
    missing = sorted(every - set(L.LABELS))
    assert not missing, f"actions with no Arabic name on the owner's screen: {missing}"
    for a, label in L.LABELS.items():
        assert AR.search(label) and not LATIN.search(label), (a, label)
        assert L.group_of(a) in L.GROUPS, a
    for g, name in L.GROUPS.items():
        assert AR.search(name) and not LATIN.search(name), g
    # the modules the screen reads its defaults from are the ones that name the actions
    assert set(mods) <= set(L.MODULES), sorted(set(mods) - set(L.MODULES))


def test_the_durations_are_the_owners_d060_choices():
    L = _logic()
    assert L.DURATIONS == {"week": 7, "month": 30, "three_months": 90, "none": None}
    assert L.until("2027-01-01", "week") == "2027-01-08" and L.until("2027-01-01", "none") is None
    assert L.until("2027-01-01", "2027-03-05") == "2027-03-05"
    for bad in ("2026-12-31", "tomorrow", "", None, "99"):
        try:
            L.until("2027-01-01", bad)
        except ValueError:
            continue
        raise AssertionError(bad)
    assert L.DECISIONS == ("Grant", "Ask", "Block", "Default")
    assert L.SAY == {"Grant": "مسموح", "Ask": "يستأذنك", "Block": "ممنوع"}


def test_the_server_is_the_owners_and_saves_through_the_document():
    for fn in ("catalogue", "people", "person"):
        assert f'@frappe.whitelist(methods=["GET"])\ndef {fn}(' in PS, fn
    for fn in ("set_rule", "stop_all"):
        assert f'@frappe.whitelist(methods=["POST"])\ndef {fn}(' in PS, fn
    for fn in ("catalogue", "people", "person", "set_rule", "stop_all"):
        body = PS[PS.index(f"def {fn}("):]
        body = body[:body.index("\n\n\n")] if "\n\n\n" in body else body
        assert "_owner_only()" in body.split("\n", 3)[1] + body.split("\n", 3)[2], fn       # the first thing each one does
    sr = PS[PS.index("def set_rule("):]
    assert ".insert()" in sr and ".save()" in sr and ".delete()" in sr or "delete_doc(" in sr
    assert "ignore_permissions" not in PS and "db_insert" not in PS and "db.set_value" not in PS     # the document's own checks run
    assert "decide(" in PS and "works_in_branch(" in PS and "BAD_PAYLOAD" in PS and "OWNER_ONLY" in PS


def test_the_page_and_the_menu():
    meta = json.loads((PAGE / "paris_permissions.json").read_text(encoding="utf-8"))
    assert meta["name"] == "paris-permissions" and {r["role"] for r in meta["roles"]} == {"System Manager"}
    js = (PAGE / "paris_permissions.js").read_text(encoding="utf-8")
    for m in ("people", "person", "set_rule", "stop_all"):         # the person's page carries the catalogue's names itself
        assert f'"paris_erp.permissions_screen.{m}"' in js, m
    assert '"GET"' in js and '"POST"' in js
    assert "escape_html" in js and "innerHTML" in js
    for word in ("أسبوع", "شهر", "3 شهور", "من غير نهاية", "السبب", "إيقاف كل صلاحياته", "قبل", "بعد"):
        assert word in js, word
    menu = (APP / "menu_logic.py").read_text(encoding="utf-8")
    line = [x for x in menu.splitlines() if '"permissions"' in x][0]
    assert '"page", "paris-permissions"' in line and "(O,)" in line


def test_review_fixes_stop_all_and_defaults():
    """Review 29 Dec (group D, findings 1, 2, 3, 9, 10): «إيقاف كل صلاحياته» also blocks every branch rule (a branch rule beats the rule for
    every branch) and goes over the whole catalogue, not only the modules that loaded; an action that takes everyone's roles as its default
    (exchange) shows them; a module's own default function (transfer suggestions) is asked; an action no rule can change (the owner's
    morning summary) is not offered; Default may remove a rule of a branch the person left; a rule left from a deleted user with the same id
    is replaced; expired rules are not counted."""
    L = _logic()
    assert "MSUM-OWNER" in L.FIXED and set(L.EVERYONE) == {"EXC-EXCHANGE", "EXC-CASH-BACK"}
    sa = PS[PS.index("def stop_all("):]
    assert "L.LABELS" in sa and "L.FIXED" in sa and '"branch": ["is", "set"]' in sa
    sr = PS[PS.index("def set_rule("):PS.index("def stop_all(")]
    assert sr.index('decision != "Default"') < sr.index("works_in_branch(")
    assert "user_creation" in PS[PS.index("def _rule_of("):PS.index("def _rule_of(") + 900]
    assert "_defaults(user, action)" in PS or "mod_default" in PS
    pe = PS[PS.index("def people("):PS.index("def person(")]
    assert "_live(" in pe and "getdate()" in pe
    pp = PS[PS.index("def person("):PS.index("def _rule_of(")]
    assert "PR.decide(" not in pp and "_now(" in pp            # worked out once from his rules (finding 8), the same order as decide()
    js = (PAGE / "paris_permissions.js").read_text(encoding="utf-8")
    assert "mandatory_depends_on" in js and "doc.duration=='date'" in js
