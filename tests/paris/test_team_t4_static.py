"""TEAM-1 T4 (D-139, design 2.9): static checks of the message layer (queued only; no WhatsApp line, so no queue row; nothing is sent)."""
import ast
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp" / "paris_erp"
MSG = ROOT / "paris_erp" / "doctype" / "paris_team_message"


def test_the_message_doctype_is_server_written_and_owner_read():
    j = json.loads((MSG / "paris_team_message.json").read_text(encoding="utf-8"))
    assert j["name"] == "PARIS Team Message" and j.get("in_create") == 1 and j.get("read_only") == 1 and not j.get("track_changes")
    for p in j.get("permissions") or []:
        assert not any(p.get(k) for k in ("write", "create", "delete", "submit", "cancel", "amend", "share", "export", "print", "email",
                                          "import", "set_user_permissions")), p
    assert [f["fieldname"] for f in j["fields"] if f.get("unique")] == ["dedup"]
    names = {f["fieldname"] for f in j["fields"]}
    assert {"kind", "dedup", "day", "recipient", "text", "notice_only", "notice_reason", "level", "push_text", "push_state", "wa_state",
            "expires_at", "count", "cards"} <= names
    src = (MSG / "paris_team_message.py").read_text(encoding="utf-8")
    assert "team.validate_row(self)" in src and "team.refuse_change(self)" in src and "before_rename" in src


def test_the_message_doctype_has_the_teams_guards():
    t = ast.parse((ROOT / "team.py").read_text(encoding="utf-8"))
    consts = {n.targets[0].id: n.value for n in t.body if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)}
    names = [e.id for e in consts["DOCTYPES"].elts]
    assert "MESSAGE" in names and ast.literal_eval(consts["MESSAGE"]) == "PARIS Team Message"
    hooks = (ROOT / "hooks.py").read_text(encoding="utf-8")
    block = hooks[hooks.index("# TEAM-1 (D-139"):]
    assert '"PARIS Team Message"' in block.split("permission_query_conditions[_dt]")[0]


def test_team_send_writes_no_queue_row_and_calls_no_network():
    src = (ROOT / "team_send.py").read_text(encoding="utf-8")
    for bad in ("PARIS WhatsApp Message", "sendmail", "requests", "urllib", "http", "make_post_request", "make_get_request", "Notification Log",
                "set_user(", "session.user ="):
        assert bad not in src, bad
    assert "WA_LINE_LINKED = False" in src


def test_the_round_writes_the_morning_message_and_the_sweep_the_urgent_ones():
    t = ast.parse((ROOT / "team.py").read_text(encoding="utf-8"))
    f = {n.name: ast.unparse(n) for n in ast.walk(t) if isinstance(n, ast.FunctionDef)}
    assert "S.morning(" in f["morning_round"] and "if not force" in f["morning_round"]
    assert "S.urgent(" in f["sweep"]
    assert "S.morning(" not in f["run_now"] and "S.urgent(" not in f["run_now"]


def test_a_message_layer_error_never_undoes_the_round_or_the_sweep():
    t = ast.parse((ROOT / "team.py").read_text(encoding="utf-8"))
    f = {n.name: n for n in ast.walk(t) if isinstance(n, ast.FunctionDef)}
    assert "_send_safely" in ast.unparse(f["morning_round"]) and "_send_safely" in ast.unparse(f["sweep"])
    src = ast.unparse(f["_send_safely"])
    assert "savepoint" in src and "except Exception" in src and "type(exc).__name__" in src
