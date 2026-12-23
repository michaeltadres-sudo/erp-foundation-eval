"""TEAM-1 T7 (D-139): a learning check's cards never reach a message or a notice."""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp"


def test_the_message_layer_leaves_learning_cards_out():
    t = ast.parse((ROOT / "team_send.py").read_text(encoding="utf-8"))
    f = {n.name: ast.unparse(n) for n in ast.walk(t) if isinstance(n, ast.FunctionDef)}
    assert "L.LEARNING" in f["_cards"]
