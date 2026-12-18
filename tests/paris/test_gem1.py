"""GEM-1 (18 Dec 2026), pure Python: the static side of the three points of Gemini's FDEL-FIX review. The runtime proof is
tests/paris/gem1_runtime_attacks.py (CHECK paris_gem1 ...).

G1: a refusal of the owner's missing-files list / restore never commits the caller's transaction. The record of the refusal is kept by
audit_log.defer (the request path writes it after the rollback, in its own commit; outside a request a worker writes it), never by a
frappe.db.commit() inside _gate() or refuse().

G4: deleting a File row never removes the bytes while another File row still points at the same file_url (Frappe decides by content_hash
alone; the runtime test proved the loss with a twin whose content_hash differs). G2 (no doubled rows) was disproven by the runtime test:
nothing to change."""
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
    return [ast.unparse(n.func) for n in sorted((n for n in ast.walk(node) if isinstance(n, ast.Call)), key=lambda n: (n.lineno, n.col_offset))]


def _call_args(node, func):
    return [[ast.unparse(a) for a in n.args] for n in ast.walk(node) if isinstance(n, ast.Call) and ast.unparse(n.func) == func]


def test_g1_gate_never_commits_and_defers_the_refusal_row():
    calls = _calls(_fn("_gate"))
    assert "frappe.db.commit" not in calls, "a commit in _gate also commits the caller's pending writes (GEM-1 G1)"
    assert "_defer_refusal" in calls
    assert calls.index("_defer_refusal") < calls.index("frappe.throw")          # recorded before the refusal is raised
    assert all(a[0] == "G.EVENT_REFUSED" for a in _call_args(_fn("_gate"), "_defer_refusal"))


def test_g1_restore_refuse_never_commits_and_defers_the_refusal_row():
    refuse = _fn("refuse", _fn("restore_missing_file"))
    calls = _calls(refuse)
    assert "frappe.db.commit" not in calls, "a commit in refuse() also commits the caller's pending writes (GEM-1 G1)"
    assert "_defer_refusal" in calls and calls.index("_defer_refusal") < calls.index("frappe.throw")
    assert all(a[0] == "G.EVENT_REFUSED" for a in _call_args(refuse, "_defer_refusal"))


def test_g1_the_refusal_row_is_deferred_with_the_same_fields_as_before():
    body = ast.unparse(_fn("_defer_refusal"))
    assert "audit_log.defer(event, 'File', target" in body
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


def _method(cls, name):
    for node in _fn_cls(cls).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{cls}.{name} not found")


def _fn_cls(name):
    for node in ast.walk(TREE):
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    raise AssertionError(f"class {name} not found")


def test_g4_parisfile_keeps_the_bytes_while_another_row_shares_the_file_url():
    m = _method("PARISFile", "_delete_file_on_disk")
    body = ast.unparse(m)
    assert "'file_url': self.file_url" in body and "'name': ['!=', self.name]" in body
    calls = _calls(m)
    assert "frappe.get_all" in calls and "self.delete_file_from_filesystem" in calls and "super()._delete_file_on_disk" in calls
    assert calls.index("frappe.get_all") < calls.index("self.delete_file_from_filesystem") < calls.index("super()._delete_file_on_disk")
    shared = [n for n in ast.walk(m) if isinstance(n, ast.Call) and ast.unparse(n.func) == "self.delete_file_from_filesystem"]
    assert shared and all(any(k.arg == "only_thumbnail" and ast.unparse(k.value) == "True" for k in n.keywords) for n in shared)
    # the shared branch returns before Frappe's own content_hash decision runs
    ifs = [n for n in m.body if isinstance(n, ast.If)]
    assert ifs and isinstance(ifs[0].body[-1], ast.Return)


def test_g4_the_on_trash_order_is_unchanged():
    calls = _calls(_method("PARISFile", "on_trash"))
    assert "run_paris_guards" in calls and "super().on_trash" in calls
    assert calls.index("run_paris_guards") < calls.index("super().on_trash")          # FDEL-FIX A: the guards still run first
