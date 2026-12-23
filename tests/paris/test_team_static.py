"""TEAM-1 T1 (D-139): static checks of the management team's code and doctypes (no site needed)."""
import ast
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp"
DOCTYPES = ("paris_team_card", "paris_team_card_person", "paris_team_card_event", "paris_team_run")
MODULES = ("team.py", "team_checks.py", "team_logic.py")
sys.path.insert(0, str(ROOT.parent))
from paris_erp import team_logic as L  # noqa: E402


def _tree(name):
    return ast.parse((ROOT / name).read_text(encoding="utf-8"))


def _funcs(tree):
    return {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}


def _whitelist(fn):
    for d in fn.decorator_list:
        if isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "whitelist":
            for k in d.keywords:
                if k.arg == "methods":
                    return [e.value for e in k.value.elts]
            return ["ANY"]
    return None


def test_every_endpoint_is_the_owners_first_and_has_its_method():
    f = _funcs(_tree("team.py"))
    want = {"overview": ["GET"], "my_cards": ["GET"], "act": ["POST"], "run_now": ["POST"]}
    got = {n: _whitelist(fn) for n, fn in f.items() if _whitelist(fn) is not None}
    assert got == want
    for n in want:
        first = f[n].body[1] if isinstance(f[n].body[0], ast.Expr) and isinstance(f[n].body[0].value, ast.Constant) else f[n].body[0]
        src = ast.unparse(first)
        # D-072 (T6 step 3, design 2.7 / 2.8): my_cards opens to TEAM-VIEW holders through its own gate; the others stay the owner's
        assert ("_require_viewer(" if n == "my_cards" else "_require_reader(") in src, (n, src)
        if want[n] == ["POST"]:
            assert "_require_reader(himself=True)" in src, (n, src)


def test_no_session_switch_and_no_gated_call_in_the_team():
    for m in MODULES:
        src = (ROOT / m).read_text(encoding="utf-8")
        for bad in ("set_user(", "session.user =", "impersonate", "approvals.inbox", "get_alerts(", "ai_cashier.watch", "allow_guest"):
            assert bad not in src, (m, bad)


def test_nothing_is_sent_or_queued_in_piece_one():
    for m in MODULES:
        src = (ROOT / m).read_text(encoding="utf-8")
        assert "PARIS WhatsApp Message" not in src and "sendmail" not in src and "Notification Log" not in src, m


def test_doctypes_have_no_write_right_and_one_unique_open_key():
    for d in DOCTYPES:
        j = json.loads((ROOT / "paris_erp" / "doctype" / d / f"{d}.json").read_text(encoding="utf-8"))
        for p in j.get("permissions") or []:
            assert not any(p.get(k) for k in ("write", "create", "delete", "submit", "cancel", "amend", "share", "export", "print", "email",
                                              "import", "set_user_permissions")), (d, p)
        if d == "paris_team_card":
            uniq = [f["fieldname"] for f in j["fields"] if f.get("unique")]
            assert uniq == ["open_key"]
            assert {"people"} <= {f["fieldname"] for f in j["fields"] if f["fieldtype"] == "Table"}
        if d == "paris_team_run":
            assert [f["fieldname"] for f in j["fields"] if f.get("unique")] == ["run_key"]


def test_controllers_refuse_writes_outside_the_team():
    for d in ("paris_team_card", "paris_team_card_event", "paris_team_run"):
        src = (ROOT / "paris_erp" / "doctype" / d / f"{d}.py").read_text(encoding="utf-8")
        assert "team.validate_row(self)" in src and "team.refuse_change(self)" in src and "before_rename" in src


def test_hooks_register_the_guards_and_the_jobs():
    src = (ROOT / "hooks.py").read_text(encoding="utf-8")
    block = src[src.index("# TEAM-1 (D-139"):]
    for s in ('"paris_erp.team.query_conditions"', '"paris_erp.team.has_permission"', 'before_request.append("paris_erp.team.before_request")',
              'auth_hooks.append("paris_erp.team.after_auth")', '"paris_erp.team.scheduled_round"', '"paris_erp.team.scheduled_sweep"',
              '"paris_erp.team.validate_settings"', '"paris_erp.team.on_update_settings"', '"paris_erp.team.guard_linked"'):
        assert s in block, s


def test_settings_fields_owner_only_and_off_by_default():
    j = json.loads((ROOT / "paris_erp" / "doctype" / "paris_settings" / "paris_settings.json").read_text(encoding="utf-8"))
    f = {x["fieldname"]: x for x in j["fields"]}
    for k in L.SETTINGS_FIELDS + ("team_started_on", "team_sweep_cursor", "team_last_run_now"):
        assert f[k].get("permlevel") == 1, k
    assert f["team_enabled"]["default"] == "0"
    for k in ("team_started_on", "team_sweep_cursor", "team_last_run_now"):
        assert f[k].get("read_only") == 1
    assert all(k in j["field_order"] for k in L.SETTINGS_FIELDS)


def test_limits_makes_the_team_settings_the_owners():
    src = (ROOT / "limits.py").read_text(encoding="utf-8")
    assert "SETTINGS_FIELDS += _TEAM.SETTINGS_FIELDS" in src and "OWNER_SETTINGS_FIELDS += _TEAM.SETTINGS_FIELDS" in src


def test_sql_in_the_team_is_constant_text():
    for m in MODULES:
        for n in ast.walk(_tree(m)):
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "sql" and n.args:
                assert isinstance(n.args[0], ast.Constant), (m, n.lineno)


def test_every_t1_check_has_a_function():
    # D-072 (T3, T6 and T7 are built in steps): every T1 check keeps its function, and every function is of a check of the pieces built so far (up to 7)
    t = _tree("team_checks.py")
    d = [n.value for n in t.body if isinstance(n, ast.Assign) and n.targets[0].id == "CHECK_FUNCS"][0]
    funcs = {k.value for k in d.keys}
    assert set(L.built_checks(1)) <= funcs <= set(L.built_checks(7))


def test_t6_sa1_skips_and_names_incomplete_branches_and_hr2_counts_branch_salespeople():
    f = _funcs(_tree("team_checks.py"))
    sa1 = ast.unparse(f["sa1"]) + ast.unparse(f["_sales_branches"])        # D-072: the branch rule moved to a helper SA1 and SA2 share (step 2)
    assert "PARIS Sync Issue" in sa1 and "complete=" in sa1 and "checked=" in sa1 and "'Failed'" in sa1
    assert "paris_branch" in ast.unparse(f["hr2"])


def test_t6_one_problem_one_card_in_the_runs():
    f = _funcs(_tree("team.py"))
    src = ast.unparse(f["run_checks"])
    assert "ownership_order(" in src and "_drop_covered(" in src
    assert "L.holder_of(" in ast.unparse(f["_drop_covered"]) and "_absorb(" in ast.unparse(f["_drop_covered"])     # D-072: review of step 2
    assert "held" in ast.unparse(f["run_checks"])
    ri3 = ast.unparse(_funcs(_tree("team_checks.py"))["ri3"])
    assert "_sales_branches(" in ri3 and "creation" in ri3
    ri1 = ast.unparse(_funcs(_tree("team_checks.py"))["ri1"])
    assert "documents" in ri1


def test_t6_staff_view_gate():
    f = _funcs(_tree("team.py"))
    g = ast.unparse(f["_require_viewer"])
    assert "owner_only_figures" in g and "is_blind" in g and "TEAM-VIEW" in g and "is_restricted" in g
    s = ast.unparse(f["_staff_cards"])
    assert "staff_may_see(" in s and "decide(" in s and "staff_card(" in s and "PERSON" in s


def test_t6_staff_view_review_fixes():
    f = _funcs(_tree("team.py"))
    g = ast.unparse(f["_require_viewer"])
    assert g.index("TEAM-VIEW") < g.index("is_blind") and "PR.require" not in g            # decided before the blind rule; a GET queues no ask
    s = ast.unparse(f["_staff_cards"])
    assert "blind_warehouse" in s and "STAFF_STOCK" in s and "OPEN_STATES" in s


def test_r32_a_failed_sweep_keeps_the_cursor():
    """Gemini team review R32 claim 3: the sweep moves its cursor only when every urgent check finished; a held cursor reads one day back at most."""
    s = (ROOT / "team.py").read_text(encoding="utf-8")
    body = s.split("def sweep(", 1)[1].split("\ndef ", 1)[0]
    assert 'r["outcome"] != "failed" and r.get("complete", True)' in body
    assert body.index("if all(") < body.index("_set_server(team_sweep_cursor=str(stamp))")
    assert "add_days(stamp, -1))" in body
