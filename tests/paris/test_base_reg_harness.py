"""BASE-REG (17 Dec 2026): unit tests of the harness rule in tests/paris/d041_fixtures.py that carries the end-of-file bench lowering of the byte-identical
reviewer files (reviewB / reviewC / reviewD, written before D-066) through the real D-066 approval path. The rule must match ONLY the listed calls of those files
(positive cases) and nothing else (negative controls): another file, another reason, another switch value, raising, a non-execute command.
Runs without Frappe or Docker:  python3 -m pytest -q tests/paris/test_base_reg_harness.py"""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import d041_fixtures as F  # noqa: E402


def call(method, kwargs):
    return ["exec", "-T", "backend", "bench", "--site", "frontend", "execute", method, "--kwargs", repr(kwargs)]


MODE, BIND, STEP = "paris_erp.access_control.set_mode", "paris_erp.stepup.set_binding_required", "paris_erp.stepup.set_stepup_required"


@pytest.mark.parametrize("script,method,kw", [
    ("tests/paris/reviewB_attacks.py", MODE, {"mode": "audit", "reason": "TEST reviewB end 1a2b3c"}),
    ("tests/paris/reviewC_attacks.py", MODE, {"mode": "audit", "reason": "TEST reviewC end 1a2b3c"}),
    ("tests/paris/reviewC_attacks.py", BIND, {"value": 0, "reason": "TEST reviewC suite end 1a2b3c"}),
    ("tests/paris/reviewD_attacks.py", MODE, {"mode": "audit", "reason": "TEST reviewD suite end 1a2b3c"}),
    ("tests/paris/reviewD_attacks.py", BIND, {"value": 0, "reason": "TEST reviewD suite end 1a2b3c"}),
    ("tests/paris/reviewD_attacks.py", MODE, {"mode": "audit", "reason": "TEST reviewD auto audit 1a2b3c"}),
])
def test_listed_lowerings_match(monkeypatch, script, method, kw):
    monkeypatch.setattr(sys, "argv", [script])
    assert F._pre_d066_lowering(call(method, kw)) == (method, kw["reason"])


@pytest.mark.parametrize("script,method,kw", [
    # another file: our own suites and the D-066 proof A2_EM01 keep the unapproved request
    ("tests/paris/d041_suite_repairA2.py", MODE, {"mode": "audit", "reason": "TEST reviewB end 1a2b3c"}),
    ("tests/paris/reviewA_attacks.py", MODE, {"mode": "audit", "reason": "TEST reviewB end 1a2b3c"}),
    ("tests/paris/emergency_harness.py", MODE, {"mode": "audit", "reason": "TEST reviewD suite end x"}),
    # the right file, any other lowering of it (review D's E4 emergency lowering, the binding off of its sections, review C's "binding off again")
    ("tests/paris/reviewD_attacks.py", MODE, {"mode": "audit", "reason": "TEST reviewD E4 emergency lowering 1a2b3c"}),
    ("tests/paris/reviewD_attacks.py", BIND, {"value": 0, "reason": "TEST reviewD fig end 1a2b3c"}),
    ("tests/paris/reviewD_attacks.py", BIND, {"value": 0, "reason": "TEST reviewD auto end 1a2b3c"}),
    ("tests/paris/reviewD_attacks.py", STEP, {"value": 0, "reason": "TEST reviewD E4 emergency lowering 1a2b3c"}),
    ("tests/paris/reviewC_attacks.py", BIND, {"value": 0, "reason": "TEST reviewC binding off again 1a2b3c"}),
    ("tests/paris/reviewB_attacks.py", BIND, {"value": 0, "reason": "TEST reviewB end 1a2b3c"}),
    # raising is never touched
    ("tests/paris/reviewB_attacks.py", MODE, {"mode": "enforce", "reason": "TEST reviewB end 1a2b3c"}),
    ("tests/paris/reviewD_attacks.py", BIND, {"value": 1, "reason": "TEST reviewD suite end 1a2b3c"}),
    # the reason must START with the file's own text (a reason that only contains it is not the file's teardown)
    ("tests/paris/reviewB_attacks.py", MODE, {"mode": "audit", "reason": "x TEST reviewB end 1a2b3c"}),
])
def test_everything_else_is_untouched(monkeypatch, script, method, kw):
    monkeypatch.setattr(sys, "argv", [script])
    assert F._pre_d066_lowering(call(method, kw)) is None


def test_not_an_execute_call(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["tests/paris/reviewB_attacks.py"])
    assert F._pre_d066_lowering(["exec", "-T", "backend", "bash", "-c", "echo TEST reviewB end"]) is None
    assert F._pre_d066_lowering(["exec", "-T", "backend", "bench", "--site", "frontend", "execute", MODE, "--args", "['audit']"]) is None


def test_compose_approves_only_a_hit(monkeypatch):
    seen = []
    monkeypatch.setattr(F, "_compose_raw", lambda *a: (0, '{"switch": "mode_audit", "request": "PER-1", "status": "Waiting"}'))
    monkeypatch.setattr(F, "_approve_pre_d066", lambda hit, out: seen.append(hit))
    monkeypatch.setattr(sys, "argv", ["tests/paris/reviewB_attacks.py"])
    assert F.compose(*call(MODE, {"mode": "audit", "reason": "TEST reviewB end z"})) == (0, '{"switch": "mode_audit", "request": "PER-1", "status": "Waiting"}')
    F.compose(*call(MODE, {"mode": "enforce", "reason": "TEST reviewB enforce z"}))
    monkeypatch.setattr(sys, "argv", ["tests/paris/d041_suite_repairA2.py"])
    F.compose(*call(MODE, {"mode": "audit", "reason": "TEST reviewB end z"}))
    assert seen == [(MODE, "TEST reviewB end z")]


def test_the_file_and_the_harness_never_send_the_same_owner_code(monkeypatch):
    """Run 50012239573: the approval inside review D's "auto audit" half failed with STEP_UP_BAD_CODE - the harness sent the owner a code of a 30-second step the
    file itself had just used (the server refuses a replayed code). The file's register of used steps (its module-level USED) and the harness's register
    (stepup_auto._used) are shared both ways around the approval, for the owner's secret only."""
    import types
    main = types.ModuleType("__main__")
    main.USED = {100, 101}
    sa = types.ModuleType("stepup_auto")
    sa._used = {("OTHER", 7)}
    eh = types.ModuleType("emergency_harness")
    seen = {}

    def approve(request, reason):
        seen["pre"] = {s for (sec, s) in sa._used if sec == "SECRET"}
        sa._used.add(("SECRET", 102))
        return {"request": request, "status": "Active"}
    eh.approve = approve
    monkeypatch.setitem(sys.modules, "__main__", main)
    monkeypatch.setitem(sys.modules, "stepup_auto", sa)
    monkeypatch.setitem(sys.modules, "emergency_harness", eh)
    monkeypatch.setattr(F, "designated_owner", lambda: "o@test.paris")
    monkeypatch.setattr(F, "sql", lambda q, v=None: [{"name": "dev1"}])
    monkeypatch.setattr(F, "bench", lambda m, args=None, kwargs=None: "'SECRET'" if m == "frappe.twofactor.get_otpsecret_for_" else "")
    F._approve_pre_d066((MODE, "TEST reviewD auto audit z"), '{"switch": "mode_audit", "request": "PER-9", "status": "Waiting"}')
    assert seen["pre"] == {100, 101}            # the harness knows the file's steps before it sends a code
    assert main.USED == {100, 101, 102}         # the file knows the harness's step afterwards
    assert ("OTHER", 7) in sa._used and 7 not in main.USED      # another secret's steps are not the file's
