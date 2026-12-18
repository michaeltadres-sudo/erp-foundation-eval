"""GEM-1 (18 Dec 2026), pure Python: the static side of the three points of Gemini's FDEL-FIX review. The runtime proof is
tests/paris/gem1_runtime_attacks.py (CHECK paris_gem1 ...).

G1: a refusal of the owner's missing-files list / restore never commits the caller's transaction. The record of the refusal is kept by
audit_log.defer (the request path writes it after the rollback, in its own commit; outside a request a worker writes it), never by a
frappe.db.commit() inside _gate() or refuse()."""
import ast
import pathlib

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
SRC = (APP / "paris_erp" / "file_guard.py").read_text(encoding="utf-8")
TREE = ast.parse(SRC)


def _fn(name, tree=TREE):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise AssertionError(f"{name} not found")


def _calls(node):
    return [ast.unparse(n.func) for n in ast.walk(node) if isinstance(n, ast.Call)]


def test_g1_gate_never_commits_and_defers_the_refusal_row():
    calls = _calls(_fn("_gate"))
    assert "frappe.db.commit" not in calls, "a commit in _gate also commits the caller's pending writes (GEM-1 G1)"
    assert "_defer_refusal" in calls
    assert calls.index("_defer_refusal") < calls.index("frappe.throw")          # recorded before the refusal is raised


def test_g1_restore_refuse_never_commits_and_defers_the_refusal_row():
    refuse = _fn("refuse", _fn("restore_missing_file"))
    calls = _calls(refuse)
    assert "frappe.db.commit" not in calls, "a commit in refuse() also commits the caller's pending writes (GEM-1 G1)"
    assert "_defer_refusal" in calls and calls.index("_defer_refusal") < calls.index("frappe.throw")


def test_g1_the_refusal_row_is_deferred_with_the_same_fields_as_before():
    body = ast.unparse(_fn("_defer_refusal"))
    assert "audit_log.defer(" in body and "G.EVENT_REFUSED" in body
    for field in ("'sensitivity': 'owner'", "'outcome': 'refused'", "'rule': 'FDEL-FIX'", "branch='(files)'"):
        assert field in body, field
    assert "frappe.db.commit" not in body and "audit_log.log(" not in body


def test_g1_no_commit_left_in_any_refusal_path_of_file_guard():
    # the only commit left in file_guard.py is the daily scheduled job's own (it is not called inside anybody's transaction)
    commits = [n for n in ast.walk(TREE) if isinstance(n, ast.Call) and ast.unparse(n.func) == "frappe.db.commit"]
    owners = set()
    for fn in [n for n in ast.walk(TREE) if isinstance(n, ast.FunctionDef)]:
        for c in commits:
            if any(c is x for x in ast.walk(fn)):
                owners.add(fn.name)
    assert owners == {"scheduled"}, owners
