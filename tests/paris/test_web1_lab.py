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
