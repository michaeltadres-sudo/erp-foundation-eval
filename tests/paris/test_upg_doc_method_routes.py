"""UPG-1664 (Frappe v16.68.0): a document method can now be run by the HTTP method QUERY on the v1 REST route
/api/resource/<doctype>/<name>/ (form field run_method), with READ permission only (frappe/api/v1.py: POST needed write, QUERY needs read).
The PARIS refusal of the document methods that reveal other parties' money to a blind cashier (review 8 R8-3: set_advances,
add_timesheet_data) and the valuation document methods (cost_guard) knew run_doc_method and /api/v2/document/.../method/<m>, not this route.
Both recognisers must name the method on this route too, whatever the HTTP method. (The functions are run here from their own source.)"""
import ast
import pathlib
import types
from urllib.parse import unquote

APP = pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp"


def _fn(file, name, extra=None):
    src = (APP / file).read_text(encoding="utf-8")
    node = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == name)
    ns = {"unquote": unquote, **(extra or {})}
    exec(compile(ast.Module([node], []), file, "exec"), ns)
    return ns[name]


def test_blind_names_the_method_on_the_v1_resource_route():
    f = _fn("blind.py", "doc_method_of")
    assert f("/api/resource/Sales Invoice/SINV-1", "", {"run_method": "set_advances"}) == "set_advances"
    assert f("/api/v1/resource/Sales%20Invoice/SINV-1/", "", {"run_method": "add_timesheet_data"}) == "add_timesheet_data"
    # unchanged: the routes already known
    assert f("/api/method/run_doc_method", "run_doc_method", {"method": "set_advances"}) == "set_advances"
    assert f("/api/v2/document/Sales Invoice/SINV-1/method/set_advances", "", {}) == "set_advances"
    # a list or a plain read names no method
    assert f("/api/resource/Sales Invoice", "", {"run_method": "set_advances"}) == ""
    assert f("/api/resource/Sales Invoice/SINV-1", "", {}) == ""


def test_cost_guard_names_the_method_and_doctype_on_the_v1_resource_route():
    def fake(path):
        req = types.SimpleNamespace(path=path)
        return types.SimpleNamespace(local=types.SimpleNamespace(request=req))
    for path, fd, want in (("/api/resource/Sales Invoice/SINV-1", {"run_method": "set_advances"}, ("set_advances", "Sales Invoice")),
                           ("/api/v1/resource/Stock%20Entry/STE-1/", {"run_method": "get_items"}, ("get_items", "Stock Entry")),
                           ("/api/resource/Sales Invoice", {"run_method": "x"}, (None, None))):
        f = _fn("cost_guard.py", "_doc_method", {"frappe": fake(path), "cstr": lambda v: "" if v is None else str(v), "json": __import__("json")})
        assert f("", fd) == want, path
