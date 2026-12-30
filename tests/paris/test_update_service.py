"""D-149: the server half of the owner's «ركّب التحديث» button (deploy/trial/update_service, written by the server thread, reviewed here).
Its own logic tests (fakes only) run with the rest; the trial copy's setup installs it root-only outside the checkout, a start after a reboot
opens nothing while an update is under way or stuck, and the button's switch is set on the trial copy only. Not installed anywhere by this."""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SVC = ROOT / "deploy/trial/update_service"


def test_the_service_logic_tests_pass():
    r = subprocess.run([sys.executable, "-m", "unittest", "-q", "test_service"], cwd=SVC, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    import re
    m = re.search(r"Ran (\d+) tests", r.stderr)
    assert m and int(m.group(1)) >= 42, r.stderr[-300:]        # 32 at the first version, 42 at the third


def test_the_setup_installs_it_root_only_and_the_reboot_guard():
    s = (ROOT / "deploy/trial/server_setup.sh").read_text(encoding="utf-8")
    assert "install -d -o root -g root -m 700 /var/lib/paris-update" in s
    assert 'update_service/service.py" /usr/local/lib/paris-update/service.py' in s and "enable --now paris-update.timer" in s
    unit = s[s.index("cat > /etc/systemd/system/paris-trial.service"):]
    unit = unit[:unit.index("UNIT\n", 60)]
    # review 1 #9: two plain tests (more than four arguments to test is unspecified in POSIX)
    assert "ExecStartPre=+/usr/bin/test ! -e /var/lib/paris-update/current.json" in unit and "ExecStartPre=+/usr/bin/test ! -e /var/lib/paris-update/stuck" in unit
    assert " -a " not in unit
    assert unit.index("paris-update/current.json") < unit.index("ExecStart=/usr/bin/bash")
    assert "systemctl restart paris-update" not in s and "systemctl stop paris-update" not in s
    u = (SVC / "paris-update.service").read_text(encoding="utf-8")
    assert "python3 -I /usr/local/lib/paris-update/service.py" in u and "TimeoutStartSec=6h" in u and "UMask=0077" in u


def test_the_switch_is_on_the_trial_copy_only():
    t = (ROOT / "deploy/trial/trial_up.sh").read_text(encoding="utf-8")
    assert "set-config paris_trial_update 1" in t
    for p in (ROOT / "apps").rglob("*.py"):
        assert "set-config paris_trial_update" not in p.read_text(encoding="utf-8", errors="ignore")


def test_review1_a_new_version_does_not_replace_the_service_mid_update():
    """review 1 #4: during an update (current.json there) the setup keeps the running, tested service.py and leaves the new one beside it
    (service.py.next) for the service to put in place once the update ended well."""
    s = (ROOT / "deploy/trial/server_setup.sh").read_text(encoding="utf-8")
    i = s.rindex('update_service/service.py" /usr/local/lib/paris-update/service.py')
    assert "[ -e /var/lib/paris-update/current.json ]" in s[i - 900:i] and "/usr/local/lib/paris-update/service.py.next" in s[i - 900:i]


def test_review1_going_back_works_without_the_internet():
    """review 1 #3: with PARIS_GOING_BACK=1 (set by the update service when it goes back) the setup leaves the packages as they are and a
    failed https check is a note when the program answers on the server itself; any other run is unchanged."""
    s = (ROOT / "deploy/trial/server_setup.sh").read_text(encoding="utf-8")
    i = s.index('if [ "${PARIS_GOING_BACK:-}" = 1 ]')
    assert "apt-get update" in s[i:i + 600] and s[i:i + 600].index("else") < s[i:i + 600].index("apt-get update")
    t = (ROOT / "deploy/trial/trial_up.sh").read_text(encoding="utf-8")
    assert '[ "${PARIS_GOING_BACK:-}" = 1 ] && ping_ok 1' in t
    assert t.index("PARIS_GOING_BACK") < t.index('[ "$code" = 200 ] || { say "STOP: the https page')
    svc = (SVC / "service.py").read_text(encoding="utf-8")
    assert "PARIS_GOING_BACK" in svc and "service.py.next" in svc


def test_review2_going_back_copies_every_app_first_and_the_wheel_is_pinned():
    """review 2 #10: app_runtime.sh copies an app's code and stops when APP_COPY_ONLY=1 (every app's code in, then the migrations);
    #2 #3: the build package is one exact wheel checked by its sha256; #6: an installed version without both flags is refused."""
    a = (ROOT / "scripts/app_runtime.sh").read_text(encoding="utf-8")
    i = a.index('if [ "${APP_COPY_ONLY:-}" = 1 ]')
    assert "bench --site $SITE list-apps" in a[i:] and "exit 0" in a[i:i + 200]     # before the install and migration of the app
    svc = (SVC / "service.py").read_text(encoding="utf-8")
    assert "flit_core-3.12.0-py3-none-any.whl" in svc and "hashlib.sha256(" in svc and "--no-index" in svc
    assert "REBUILD_REFUSED" in svc and "APP_COPY_ONLY" in svc
