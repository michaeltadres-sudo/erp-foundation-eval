"""Static tests for scripts/app_runtime.sh (no Docker needed): a fake `docker` on PATH records every call.
R1: the reserved app names frappe, erpnext and posawesome are refused before any container is touched
    (app_runtime.sh runs `rm -rf apps/<name>` inside every container)."""
import os
import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def fake_docker(tmp_path):
    calls = tmp_path / "docker_calls.log"
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "docker").write_text(f"#!/bin/sh\necho \"$@\" >> {calls}\nexit 0\n")
    (fake / "docker").chmod(0o755)
    return calls, dict(os.environ, PATH=f"{fake}:{os.environ['PATH']}")


def run_script(args, env):
    """A refusal is immediate; a script that goes on into its wait loops is cut off and counts as not refused."""
    try:
        r = subprocess.run(["bash", str(ROOT / "scripts/app_runtime.sh"), *args], env=env, capture_output=True, text=True, timeout=20)
        return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e:
        return "timeout", str(e.stdout or "")[-400:]


@pytest.mark.parametrize("name", ["frappe", "erpnext", "posawesome"])
def test_R1_reserved_app_names_refused(tmp_path, name):
    # A folder that looks like a valid app of that name, so only the name itself can stop the script.
    app = tmp_path / name
    (app / name).mkdir(parents=True)
    (app / "pyproject.toml").write_text("[project]\nname = 'x'\n")
    calls, env = fake_docker(tmp_path)
    rc, out = run_script([str(app), name], env)
    assert rc not in (0, "timeout"), out
    assert "refused" in out.lower(), out
    assert not calls.exists(), "docker was called: " + calls.read_text()


def test_R2_guards_mode_refuses_reserved_name(tmp_path):
    calls, env = fake_docker(tmp_path)
    rc, out = run_script(["--guards", "erpnext"], env)
    assert rc not in (0, "timeout") and "refused" in out.lower(), out
    assert not calls.exists(), "docker was called: " + calls.read_text()
