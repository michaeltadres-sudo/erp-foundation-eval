"""AI-4: static checks of paris_erp/invoice_ai.py (no Frappe): the AI path never submits a document, never sets a docstatus, never runs
SQL text built from data, every whitelisted method starts with the gate, the key comes from ask_ai's config reader (site config, header only)."""
import ast
import pathlib

SRC = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp" / "invoice_ai.py"


def tree():
    return ast.parse(SRC.read_text(encoding="utf-8"))


def calls(node):
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            yield f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")


def test_never_submits():
    names = set(calls(tree()))
    assert "submit" not in names and "submit_doc" not in names and "run_method" not in names


def test_never_sets_a_docstatus():
    for n in ast.walk(tree()):
        if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            for t in targets:
                assert not (isinstance(t, ast.Attribute) and t.attr == "docstatus"), ast.dump(t)
                assert not (isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant) and t.slice.value == "docstatus")
        if isinstance(n, ast.Dict):
            for k in n.keys:
                assert not (isinstance(k, ast.Constant) and k.value == "docstatus")


def test_whitelisted_methods_start_with_the_gate():
    found = 0
    for n in ast.walk(tree()):
        if isinstance(n, ast.FunctionDef) and any("whitelist" in ast.dump(d) for d in n.decorator_list):
            found += 1
            first = [s for s in n.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))][0]
            assert "_need" in set(calls(first)), n.name
            assert not any("allow_guest" in ast.dump(d) for d in n.decorator_list), n.name
    assert found >= 3


def test_key_from_site_config_reader_only():
    text = SRC.read_text(encoding="utf-8")
    assert "paris_gemini_api_key" not in text          # read once, in ask_ai._config (site config), never here
    assert "key=" not in text.replace("key=key", "")   # never a key in a URL
    assert "print(" not in text


def test_no_sql_text():
    assert "frappe.db.sql(" not in SRC.read_text(encoding="utf-8")
