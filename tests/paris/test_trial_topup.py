"""TRIAL (review of f2c11d2, L1-L4): the fake-sales top-up (lab/lab_seed.py topup, deploy/trial/topup.sh) and the lab reset.
L1 it never makes fake sales for today (only up to yesterday), so his own sales today as the BR1 cashier are not mixed with made-up ones;
L2 one top-up at a time (a lock) and its own temp names per run; L3 it refuses, writing nothing, on any site that is not the lab or the trial copy;
L4 a lab reset lets the owner's and the cashier's pages be opened again (it removes their done marks, old and new places).
lab_seed.py is imported with a fake `frappe` (no site needed)."""
import datetime
import fcntl
import importlib.util
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import types

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
TODAY = datetime.date(2026, 12, 24)


class _DB:
    def __init__(self, company=True, owner="lab.owner@test.example", history=True, last=None, have_days=()):
        self.company, self.history, self.last, self.have_days, self.calls = company, history, last, set(have_days), []
        self.owner = owner

    def exists(self, doctype, filters=None):
        self.calls.append(("exists", doctype, filters))
        if doctype == "Company":
            return self.company
        if doctype == "Sales Invoice":
            r = filters.get("remarks")
            if isinstance(r, list):
                return self.history
            return any(r == f"LAB FAKE HISTORY: sale of {d}" for d in self.have_days)
        raise AssertionError(doctype)

    def sql(self, q, args=None):
        self.calls.append(("sql", q))
        assert q.strip().lower().startswith("select max(posting_date)"), q
        return [[self.last]]

    def get_value(self, *a, **k):
        return "TEST Walk-in Customer"

    def commit(self):
        self.calls.append(("commit",))


def _seed(monkeypatch, db):
    fr = types.ModuleType("frappe")
    fr.db = db
    fr.written = []
    fr.get_doc = lambda *a, **k: fr.written.append(a) or (_ for _ in ()).throw(AssertionError("a document was written"))
    fr.get_all = lambda doctype, **k: ([types.SimpleNamespace(item_code="TEST-1", price_list_rate=100.0)] if doctype == "Item Price"
                                       else ["TEST Customer 01"] if doctype == "Customer" else [])
    fr.utils = types.SimpleNamespace(getdate=lambda d: d if isinstance(d, datetime.date) else datetime.date.fromisoformat(str(d)))
    pe = types.ModuleType("paris_erp")
    pe.__path__ = []
    clock = types.ModuleType("paris_erp.clock")
    clock.today = lambda: TODAY
    owner = types.ModuleType("paris_erp.owner")
    owner.owner_account = lambda: db.owner
    pe.clock, pe.owner = clock, owner
    for k, v in (("frappe", fr), ("paris_erp", pe), ("paris_erp.clock", clock), ("paris_erp.owner", owner)):
        monkeypatch.setitem(sys.modules, k, v)
    spec = importlib.util.spec_from_file_location("lab_seed_under_test", ROOT / "lab/lab_seed.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    made = []
    monkeypatch.setattr(m, "sale", lambda branch, cashier, posting, ptime, lines, cust, card, disc: made.append((posting, cashier, ptime)) or object())
    monkeypatch.setattr(m, "sale_return", lambda si, posting, owner, rows: made.append((posting, owner, "return")))
    monkeypatch.setattr(m, "stock_map", lambda: {(m.wh(b[1]), "TEST-1"): 100000 for b in m.BRANCHES})
    monkeypatch.delenv("LAB_TOPUP_FROM_DAYS_AGO", raising=False)
    return m, made, fr


# ------------------------------------------------------------------------------------------------ L1: up to yesterday, never today
def test_l1_the_topup_stops_at_yesterday(monkeypatch, capsys):
    m, made, fr = _seed(monkeypatch, _DB(last=TODAY - datetime.timedelta(days=3)))
    m.topup()
    days = sorted({p for p, *_ in made})
    assert days == [(TODAY - datetime.timedelta(days=2)).isoformat(), (TODAY - datetime.timedelta(days=1)).isoformat()]
    assert TODAY.isoformat() not in days
    assert '"days": 2' in capsys.readouterr().out


def test_l1_nothing_when_the_history_already_reaches_yesterday(monkeypatch, capsys):
    m, made, fr = _seed(monkeypatch, _DB(last=TODAY - datetime.timedelta(days=1)))
    m.topup()
    assert made == [] and '"days": 0' in capsys.readouterr().out


def test_l1_the_lab_checks_start_early_but_still_stop_at_yesterday(monkeypatch):
    m, made, fr = _seed(monkeypatch, _DB(last=TODAY - datetime.timedelta(days=1), have_days=[TODAY - datetime.timedelta(days=i) for i in (1, 2)]))
    monkeypatch.setenv("LAB_TOPUP_FROM_DAYS_AGO", "3")
    m.topup()
    assert sorted({p for p, *_ in made}) == [(TODAY - datetime.timedelta(days=3)).isoformat()]


# ------------------------------------------------------------------------------------------------ L3: refused, nothing written, on any other site
@pytest.mark.parametrize("db", [_DB(company=False), _DB(owner="someone.real@example.com"), _DB(owner=None), _DB(history=False)],
                         ids=["no fake company", "another owner", "no owner", "no lab history"])
def test_l3_the_topup_refuses_on_a_site_that_is_not_the_lab(monkeypatch, db):
    m, made, fr = _seed(monkeypatch, db)
    with pytest.raises(SystemExit) as e:
        m.topup()
    assert str(e.value).startswith("REFUSED")
    assert made == [] and fr.written == [] and not [c for c in db.calls if c[0] in ("sql", "commit")]


# ------------------------------------------------------------------------------------------------ L2: a lock and per-run temp names
def _topup_repo():
    r = pathlib.Path(tempfile.mkdtemp())
    for d in ("deploy/trial", "lab", "lab_state", "bin"):
        (r / d).mkdir(parents=True)
    shutil.copy(ROOT / "deploy/trial/topup.sh", r / "deploy/trial/topup.sh")
    (r / "lab/lab_seed.py").write_text("# fake\n")
    (r / "bin/docker").write_text(f'#!/bin/bash\necho "ARGV $*" >> {r}/docker.log\ncat > /dev/null\n[[ "$*" == *" topup;"* ]] && echo \'LAB_TOPUP {{"days": 0}}\'\nexit 0\n')
    (r / "bin/docker").chmod(0o755)
    return r


def _topup(r):
    env = dict(os.environ, PATH=f"{r}/bin:" + os.environ["PATH"])
    return subprocess.run(["bash", str(r / "deploy/trial/topup.sh")], cwd=r, env=env, capture_output=True, text=True, timeout=60)


def test_l2_a_second_topup_while_one_runs_is_refused():
    r = _topup_repo()
    p = _topup(r)
    assert p.returncode == 0 and p.stdout.startswith("DONE"), p.stdout
    lock = r / "lab_state/topup.lock"
    assert lock.exists()
    (r / "docker.log").unlink()
    with open(lock, "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        p = _topup(r)
    assert p.returncode == 1 and "another top-up is running" in p.stdout and not (r / "docker.log").exists()


def test_l2_each_run_has_its_own_temp_names():
    r = _topup_repo()
    _topup(r)
    _topup(r)
    log = (r / "docker.log").read_text()
    import re
    names = re.findall(r"/tmp/lab_seed_topup_(\d+)\.py", log)
    assert len(set(names)) == 2 and len(names) >= 4, log           # written and run under the same name; another name for the next run
    assert "/tmp/lab_seed_topup.py" not in log and re.search(r"/tmp/lab_none_\d+\.json", log)


# ------------------------------------------------------------------------------------------------ L4: a reset lets the pages be opened again
def _reset_repo(t):
    r = t / "repo"
    for d in ("lab", "lab_state", "scripts", "trial", "bin"):
        (r / d).mkdir(parents=True)
    shutil.copy(ROOT / "lab/reset.sh", r / "lab/reset.sh")
    (r / ".demo_ready").write_text("lab@9\n")
    (r / "trial/EXTRA_APPS").write_text("paris_erp\n")
    fp = '{"access_guard_mode": "enforce", "owner_account": "lab.owner@test.example", "setup_load_mode": 0}'
    (r / "lab/snapshot.sh").write_text(f"#!/bin/bash\n[ \"$1\" = fingerprint ] && echo '{fp}'\nexit 0\n")
    (r / "lab_state/clean_fingerprint.json").write_text(fp)
    (r / "lab_state/users.json").write_text('{"owner": {"user": "lab.owner@test.example"}}')
    (r / "scripts/app_runtime.sh").write_text("#!/bin/bash\nexit 0\n")
    (r / "bin/docker").write_text("#!/bin/bash\nexit 0\n")
    (r / "bin/docker").chmod(0o755)
    st = t / "state"
    for d in ("fp", "fp-used"):
        (st / d).mkdir(parents=True)
    for f in ("fp/password-set", "fp/cashier-password-set", "fp-used/owner", "fp-used/owner-" + "a" * 64, "fp-used/cashier-" + "b" * 64):
        (st / f).write_text("")
    return r, st


def _reset(r, st, *args):
    env = dict(os.environ, PATH=f"{r}/bin:" + os.environ["PATH"], PARIS_TRIAL_STATE=str(st))
    return subprocess.run(["bash", str(r / "lab/reset.sh"), *args], cwd=r, env=env, capture_output=True, text=True, timeout=60)


def test_l4_a_reset_removes_the_done_marks_so_the_pages_can_be_opened_again(tmp_path):
    r, st = _reset_repo(tmp_path)
    p = _reset(r, st)
    assert p.returncode == 0 and "RESET OK" in p.stdout, p.stdout
    assert not (st / "fp/password-set").exists() and not (st / "fp/cashier-password-set").exists() and not (st / "fp-used/owner").exists()
    assert (st / ("fp-used/owner-" + "a" * 64)).exists() and (st / ("fp-used/cashier-" + "b" * 64)).exists()   # an old opening stays used
    assert "first-password" in p.stdout


def test_l4_verify_only_removes_nothing(tmp_path):
    r, st = _reset_repo(tmp_path)
    p = _reset(r, st, "--verify")
    assert p.returncode == 0 and (st / "fp/password-set").exists() and (st / "fp-used/owner").exists()


def test_l4_a_failed_restore_removes_nothing(tmp_path):
    r, st = _reset_repo(tmp_path)
    (r / "lab/snapshot.sh").write_text("#!/bin/bash\nexit 1\n")
    p = _reset(r, st)
    assert p.returncode == 1 and (st / "fp/password-set").exists() and (st / "fp-used/owner").exists()
