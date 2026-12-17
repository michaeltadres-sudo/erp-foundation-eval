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
