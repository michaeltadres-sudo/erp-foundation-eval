"""F3: tests/paris/f3_runtime_attacks.py (piped into bench console) must carry exactly tests/paris/f3_labels_checks.src, and that source must be valid Python."""
import base64
import pathlib
import re

HERE = pathlib.Path(__file__).resolve().parent


def test_stub_matches_source_and_compiles():
    stub = (HERE / "f3_runtime_attacks.py").read_text()
    m = re.search(r'b64decode\("([A-Za-z0-9+/=]+)"\)', stub)
    assert m
    src = base64.b64decode(m.group(1))
    assert src == (HERE / "f3_labels_checks.src").read_bytes()
    compile(src, "f3_labels_checks", "exec")
    assert b"CHECK {SUITE}" in src and b"attack_" in src
