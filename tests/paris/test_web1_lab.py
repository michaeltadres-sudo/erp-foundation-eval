"""WEB-1 (Michael, 1 Jan 2027: «3 اه»): Frappe's Payments and Webshop apps in the LAB run only (a branch holding lab/webshop.on)."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_webshop_added_only_when_the_lab_flag_is_there():
    sh = (ROOT / "scripts/app_runtime.sh").read_text(encoding="utf-8")
    assert '[ -f lab/webshop.on ]' in sh and 'bash scripts/webshop_runtime.sh' in sh and '"$APP" = paris_erp' in sh


def test_webshop_comes_from_frappe_only():
    sh = (ROOT / "scripts/webshop_runtime.sh").read_text(encoding="utf-8")
    assert set(re.findall(r"https://github\.com/([\w-]+)/", sh)) == {"frappe"}
    assert 'APPS="payments webshop"' in sh
    assert "trial" not in sh.split("set -uo pipefail", 1)[1]          # nothing in it touches the trial copy


def test_the_trial_scripts_do_not_add_webshop():
    for f in (ROOT / "deploy/trial").rglob("*.sh"):
        assert "webshop_runtime" not in f.read_text(encoding="utf-8"), f


def test_store_pictures_keep_the_fake_password_out_of_logs_and_command_lines():
    s = (ROOT / "lab/store_pictures.py").read_text(encoding="utf-8")
    assert "sys.stdin.read()" in s and "input=pw" in s and "{pw}" not in s
    assert not re.search(r"print\([^)]*\bpw\b", s)
    assert 'viewport={"width": 390, "height": 844}' in s and 'locale="ar-EG"' in s


def test_store_pictures_only_on_a_store_branch():
    lc = (ROOT / "lab/lab_check.py").read_text(encoding="utf-8")
    assert 'os.path.exists(os.path.join(HERE, "webshop.on"))' in lc and "store_pictures_check()" in lc


def test_store_screen_files_are_built_and_reach_the_web_server():
    # run 53298493979: the store page asked for "web.bundle.js" and got nothing, so the product list stayed empty
    sh = (ROOT / "scripts/webshop_runtime.sh").read_text(encoding="utf-8")
    build, copy, publish = sh.index("bench build --app $app"), sh.index("copy the two apps into the other containers\""), sh.index("tar -czf - assets.json")
    assert build < copy < publish, "built before the apps are copied, and the files list sent after"
    assert "for svc in frontend queue-short queue-long scheduler; do" in sh[publish:]
    assert "ln -sfn" in sh[publish:] and '"web.bundle.js"' in sh
