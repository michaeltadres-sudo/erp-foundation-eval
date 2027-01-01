"""Logic tests of service.py with a fake server, GitHub and program: python3 -m unittest -v test_service (no Docker, no network, no root).
They do NOT prove the heavy steps (dump, bootstrap, going back): those need the lab."""
import datetime, json, os, pathlib, subprocess, tempfile, time, unittest
import service as S

OLD, NEW, OTHER = "a" * 40, "b" * 40, "c" * 40


class Fake(S.Host):
    def __init__(self, tmp):
        t = pathlib.Path(tmp)
        (t / "app/lab_state").mkdir(parents=True)
        super().__init__(t / "state", t / "app", t / "open")
        (self.app / ".trial_commit").write_text(OLD)
        self.flag.touch()
        self.steps, self.told, self.avail = [], [], []
        self.gh_head, self.status, self.silent, self.up, self.busy = NEW, "ahead", False, True, False
        self.runs = {w: [self.r(1)] for w in S.WORKFLOWS}
        self.row = {"request": "r1", "commit": NEW, "requested_at": S.now().isoformat()}
        self.dpkg, self.jobs, self.timers, self.scripts, self.nopause = False, True, "start", b"PARIS_GOING_BACK APP_COPY_ONLY", False
        self.boot, self.goback, self.dump_ok, self.notes = "good", True, True, "hello"

    def r(self, n, conclusion="success", status="completed", sha=NEW, repo=S.REPO):
        return dict(run_number=n, conclusion=conclusion, status=status, head_sha=sha, head_repository={"full_name": repo})

    def git(self, *a): return self.scripts if a[0] == "show" else b""
    def open(self): self.steps.append("open"); self.flag.touch()
    def close(self): self.steps.append("close"); self.flag.unlink(missing_ok=True)

    def github(self, path, raw=False):
        if self.silent: raise S.Stop("GITHUB_NO_ANSWER")
        if raw: return self.notes
        if path.startswith("/branches/"): return {"commit": {"sha": self.gh_head}}
        if path.startswith("/compare/"): return {"status": self.status}
        return {"workflow_runs": self.runs[path.split("/")[3]]}

    def program(self, name, arg=None):
        if not self.up: return None
        if name == "pending": return self.row or {"request": None}
        (self.told if name == "report" else self.avail).append(arg)
        return {"ok": True}

    def bootstrap_lock(self, wait=0):
        import contextlib
        return contextlib.nullcontext(not self.busy)

    def dump(self, req):
        assert not self.is_open(), "dump while open"
        self.steps.append("dump"); self.pause(True)
        if not self.dump_ok: raise RuntimeError("full")
        return {"db": "x", "file": "y"}

    def bootstrap(self, commit, old, log):
        self.steps.append("boot")
        if self.boot == "crash": raise KeyboardInterrupt      # the power goes: nothing after this line runs
        if self.boot == "good":
            (self.app / ".trial_commit").write_text(commit); self.flag.touch(); return 0
        (self.app / "lab_state/update_incomplete").touch()
        pathlib.Path(log).write_text("x\nSTOP: the update failed\n")
        return 1

    def apt_timers(self, what): self.timers = what
    def packages_busy(self): return self.dpkg
    def quiet_apt(self, wait): self.timers = "stop"; return not self.dpkg
    def pause(self, on):
        if self.nopause and not on: raise RuntimeError("docker")
        self.jobs = not on
    def prepare(self):
        assert self.is_open()
        if self.boot == "nonet": raise S.Stop("GITHUB_NO_ANSWER", "x")

    def start(self, log, back=False):
        assert back, "a start after a cut must not hang on the internet"
        self.steps.append("start")
        if self.boot == "nostart": raise RuntimeError("no start")
        self.flag.touch()

    def go_back(self, old, dump, log):
        assert not self.is_open()
        self.steps.append("back")
        if not self.goback: raise RuntimeError("no")
        (self.app / "lab_state/update_incomplete").unlink(missing_ok=True)
        (self.app / ".trial_commit").write_text(old); self.flag.touch()


class T(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        self.h = Fake(d.name); self.s = S.Service(self.h)

    def tearDown(self):
        if self.h.told and self.h.told[-1]["state"] not in ("running", "stuck"): self.assertTrue(self.h.jobs, "scheduled jobs left paused")
        if self.h.told and self.h.told[-1]["state"] != "running": self.assertEqual(self.h.timers, "start")

    def last(self): return (self.h.told[-1]["state"], self.h.told[-1]["code"]) if self.h.told else None

    def refused(self, code):
        self.s.tick()
        self.assertEqual(self.last(), ("refused", code)); self.assertNotIn("boot", self.h.steps); self.assertTrue(self.h.is_open())

    def test_good(self):
        self.s.tick()
        self.assertEqual(self.h.steps, ["close", "dump", "boot"])
        self.assertEqual([t["state"] for t in self.h.told], ["running", "done"]); self.assertEqual(self.h.told[-1]["installed"], NEW)
        self.assertIsNone(self.s.read("current.json"))

    def test_row_comes_back_after_restore(self):
        self.h.boot = "bad"; self.s.tick(); n = len(self.h.steps); self.s.tick(); self.s.tick()
        self.assertEqual(self.last(), ("returned", "INSTALL_FAILED_RETURNED")); self.assertEqual(len(self.h.steps), n)
        self.assertIn("STOP: the update failed", self.h.told[-1]["detail"]); self.assertTrue(self.h.is_open()); self.assertEqual(self.h.installed(), OLD)

    def test_head_moved(self): self.h.gh_head = OTHER; self.refused("NOT_HEAD")
    def test_older(self): self.h.status = "behind"; self.refused("NOT_NEWER")
    def test_diverged(self): self.h.status = "diverged"; self.refused("NOT_NEWER")
    def test_same(self): self.h.gh_head = self.h.row["commit"] = OLD; self.refused("NOT_NEWER")
    def test_red(self): self.h.runs["owner-lab.yml"] = [self.h.r(1, "failure")]; self.refused("CHECKS_NOT_GREEN")
    def test_later_red(self): self.h.runs["owner-lab.yml"] = [self.h.r(1), self.h.r(2, "failure")]; self.refused("CHECKS_NOT_GREEN")
    def test_later_running(self): self.h.runs["owner-lab.yml"] = [self.h.r(2, None, "in_progress"), self.h.r(1)]; self.refused("CHECKS_NOT_GREEN")
    def test_no_run(self): self.h.runs["paris-features.yml"] = []; self.refused("CHECKS_NOT_GREEN")
    def test_fork_run(self): self.h.runs["owner-lab.yml"] = [self.h.r(1, repo="x/y")]; self.refused("CHECKS_NOT_GREEN")
    def test_silent(self): self.h.silent = True; self.refused("GITHUB_NO_ANSWER")
    def test_odd_answer(self): self.h.runs["owner-lab.yml"] = None; self.refused("GITHUB_NO_ANSWER")
    def test_half(self): (self.h.app / "lab_state/update_incomplete").touch(); self.refused("HALF_UPDATED")

    def test_old_request(self):
        for v in ((S.now() - datetime.timedelta(minutes=16)).isoformat(), (S.now() + datetime.timedelta(hours=1)).isoformat(), "2026-12-29 16:12:44", "x", None):
            with self.subTest(v): self.h.row["requested_at"] = v; self.h.row["request"] += "1"; self.refused("EXPIRED")

    def test_backup_failed(self):
        self.h.dump_ok = False; self.s.tick()
        self.assertEqual(self.last(), ("refused", "BACKUP_FAILED")); self.assertNotIn("boot", self.h.steps); self.assertTrue(self.h.is_open())

    def test_stuck_stays_closed(self):
        self.h.boot, self.h.goback = "bad", False; self.s.tick()
        self.assertEqual(self.last(), ("stuck", "INSTALL_FAILED_STUCK")); self.assertFalse(self.h.is_open())
        self.h.flag.touch(); self.h.row["request"] = "r2"; self.s.tick()          # a reboot opened it, and a new request came
        self.assertFalse(self.h.is_open()); self.assertEqual(self.h.steps.count("boot"), 1)
        (self.h.app / "lab_state/update_incomplete").unlink(); m = self.h.app / ".trial_commit"; m.write_text(OLD); os.utime(m, (time.time() + 5,) * 2)
        self.h.flag.touch(); self.h.row = None; self.s.tick(); self.assertTrue(self.h.is_open() and self.h.jobs)     # repaired by hand

    def crash(self):
        self.h.boot = "crash"
        with self.assertRaises(KeyboardInterrupt): self.s.tick()

    def test_cut_in_install(self):
        self.crash(); self.h.flag.touch(); self.s.tick()
        self.assertEqual(self.last(), ("returned", "INSTALL_FAILED_RETURNED")); self.assertEqual(self.h.steps.count("boot"), 1)

    def test_cut_after_it_finished(self):
        self.crash(); (self.h.app / ".trial_commit").write_text(NEW); self.h.flag.touch(); self.s.tick()
        self.assertEqual(self.last(), ("done", "OK")); self.assertNotIn("back", self.h.steps)

    def test_cut_in_backup(self):
        for boot, want, opened in (("good", ("refused", "BACKUP_FAILED"), True), ("nostart", ("stuck", "INSTALL_FAILED_STUCK"), False)):
            with self.subTest(boot):
                self.h.close(); self.h.boot = boot; self.h.row = None
                self.s.write("current.json", {"request": "r", "commit": NEW, "old": OLD, "log": "x", "phase": "dump", "dump": None}); self.s.tick()
                self.assertEqual(self.last(), want); self.assertEqual(self.h.is_open(), opened); self.assertNotIn("back", self.h.steps)

    def test_cut_while_going_back(self):
        self.crash(); self.s.write("current.json", {**self.s.read("current.json"), "phase": "back"}); self.s.tick()
        self.assertEqual(self.last(), ("stuck", "INSTALL_FAILED_STUCK")); self.assertFalse(self.h.is_open())

    def test_cut_after_going_back(self):
        self.crash(); self.s.write("current.json", {**self.s.read("current.json"), "phase": "back"}); self.h.flag.touch(); self.s.tick()
        self.assertEqual(self.last(), ("returned", "INSTALL_FAILED_RETURNED")); self.assertTrue(self.h.is_open()); self.assertNotIn("back", self.h.steps)
        self.assertEqual(self.s.failures(NEW), 1)

    def test_no_internet_before_the_start(self): self.h.boot = "nonet"; self.refused("GITHUB_NO_ANSWER"); self.assertEqual(self.h.steps, [])
    def test_server_updates_first(self):
        self.h.dpkg = True; self.s.tick(); self.assertEqual(self.h.steps, []); self.h.dpkg = False; self.s.tick(); self.assertEqual(self.last(), ("done", "OK"))

    def test_jobs_come_back_later(self):
        real = self.h.bootstrap
        def b(*a): self.h.nopause = True; return real(*a)
        self.h.bootstrap = b; self.s.tick(); self.assertEqual(self.last(), ("done", "OK")); self.assertFalse(self.h.jobs); self.s.tick(); self.assertFalse(self.h.jobs)
        self.h.nopause = False; self.s.tick(); self.assertTrue(self.h.jobs); self.assertFalse((self.h.root / "unpause").exists())

    def test_installed_version_without_the_way_back(self): self.h.scripts = b"PARIS_GOING_BACK"; self.refused("REBUILD_REFUSED"); self.assertEqual(self.h.steps, [])
    def test_updates_start_between(self):
        n = iter([False]); self.h.packages_busy = lambda: next(n, True); self.h.quiet_apt = lambda w: False; self.refused("BUSY"); self.assertEqual(self.h.steps, [])

    def test_the_new_service_waits(self):
        lib = pathlib.Path(self.h.root) / "lib.py"; nxt = lib.with_name("service.py.next"); real, S.LIB = S.LIB, lib; self.addCleanup(setattr, S, "LIB", real)
        boot = self.h.bootstrap
        def b(*a): nxt.write_text(self.text); return boot(*a)
        self.h.bootstrap = b
        for n, (mode, text, want) in enumerate((("good", "x = 2", "x = 2"), ("good", "x = (", "x = 1"), ("bad", "x = 3", "x = 1"))):
            with self.subTest(mode + text):
                lib.write_text("x = 1"); self.text, self.h.boot = text, mode; (self.h.app / ".trial_commit").write_text(OLD)
                self.h.row = {"request": f"n{n}", "commit": NEW, "requested_at": S.now().isoformat()}; self.s.tick()
                self.assertEqual(lib.read_text(), want); self.assertFalse(nxt.exists())

    def test_result_told_later(self):
        real = self.h.bootstrap
        def b(*a): self.h.up = False; return real(*a)
        self.h.bootstrap = b; self.s.tick(); self.assertEqual(self.last(), ("running", "OK"))
        self.h.up = True; self.s.tick(); self.assertEqual(self.last(), ("done", "OK")); n = len(self.h.told); self.s.tick(); self.assertEqual(len(self.h.told), n)

    def test_bad_ids(self):
        for r, c in (("../x", NEW), ("r1\n", NEW), ("r1", "b" * 39), ("r1", NEW + "\n"), ("r1", NEW.upper()), (1, NEW), ("r1", [NEW])):
            with self.subTest((r, c)): self.h.row = {"request": r, "commit": c, "requested_at": S.now().isoformat()}; self.s.tick(); self.assertEqual(self.h.steps, [])

    def test_hand_update_going_on(self): self.h.busy = True; self.s.tick(); self.assertEqual((self.h.steps, self.h.told), ([], []))
    def test_closed_site(self): self.h.flag.unlink(); self.s.tick(); self.assertEqual(self.h.steps, [])
    def test_no_page(self): self.h.up = False; self.s.tick(); self.assertEqual(self.h.steps, [])

    def test_look(self):
        self.h.row = None; self.h.notes = "n" * 9000; self.s.tick(); self.s.tick()
        self.assertEqual(len(self.h.avail), 1); d = self.h.avail[0]; self.assertEqual((d["state"], d["candidate"], len(d["notes"])), ("ready", NEW, 2000))

    def test_look_waiting_none_silent(self):
        self.h.row = None
        def look(): (self.h.root / "looked").unlink(missing_ok=True); self.s.tick(); d = self.h.avail[-1]; return d["state"], d["candidate"], d["code"]
        self.h.runs["owner-lab.yml"] = []; self.assertEqual(look(), ("waiting", NEW, "CHECKS_NOT_GREEN"))
        self.h.gh_head = OLD; self.assertEqual(look(), ("none", "", "OK")); self.h.silent = True; self.assertEqual(look(), ("none", "", "GITHUB_NO_ANSWER"))

    def test_failed_twice_is_not_offered_again(self):
        self.h.boot = "bad"
        for n, state in ((1, "ready"), (2, "none")):
            self.h.row = {"request": f"f{n}", "commit": NEW, "requested_at": S.now().isoformat()}; self.s.tick(); self.h.row = None; self.s.tick()
            with self.subTest(n): self.assertEqual(self.h.avail[-1]["state"], state)
        self.h.row = {"request": "f3", "commit": NEW, "requested_at": S.now().isoformat()}; self.s.tick()      # pressed before the page knew
        self.assertEqual(self.last(), ("refused", "INSTALL_FAILED_RETURNED")); self.assertEqual(self.h.steps.count("boot"), 2); self.h.row = None
        self.h.gh_head = OTHER; self.h.runs = {w: [self.h.r(1, sha=OTHER)] for w in S.WORKFLOWS}; (self.h.root / "looked").unlink(); self.s.tick()
        self.assertEqual((self.h.avail[-1]["state"], self.h.avail[-1]["candidate"]), ("ready", OTHER))

    def test_detail_is_clean(self):
        c = S.clean("كلمة\n" + "A" * 60 + " x" * 200); self.assertTrue(c.isascii()); self.assertLessEqual(len(c), 200); self.assertNotIn("A" * 41, c); self.assertNotIn("\n", c)
        self.assertEqual(S.clean("at https://1-2-3-4.sslip.io/login 1.2.3.4 ok"), "at https://(server)/login (server) ok")

    def test_run_time_limit_and_umask(self):
        t = time.time(); self.assertEqual(self.h.run(["sleep", "20"], 1), 124); self.assertLess(time.time() - t, 5)
        old = os.umask(0o077)
        try: self.h.run(["sh", "-c", f": > {self.h.root}/f"], 5)
        finally: os.umask(old)
        self.assertEqual((self.h.root / "f").stat().st_mode & 0o777, 0o644)


class Small(unittest.TestCase):
    def test_paused(self):
        c = {"frontend/site_config.json": {"text": '{"a": 1, "pause_scheduler": 0}', "uid": 1000, "gid": 1000, "mode": 0o644}, "common_site_config.json": {"text": "{}", "uid": 1, "gid": 1, "mode": 1}}
        keep = json.dumps(c); on, off = S.Host.paused(None, c, True), S.Host.paused(None, c, False)
        self.assertEqual(json.loads(on["frontend/site_config.json"]["text"]), {"a": 1, "pause_scheduler": 1}); self.assertEqual(json.loads(off["frontend/site_config.json"]["text"]), {"a": 1})
        self.assertEqual(on["common_site_config.json"], c["common_site_config.json"]); self.assertEqual(json.dumps(c), keep)

    def test_wheel_checksum(self):
        import io, urllib.request
        with tempfile.TemporaryDirectory() as d:
            h = S.Host(d + "/s", d, d + "/open"); real, got = S.urllib.request.urlopen, []
            def fake(url, timeout): got.append(url); return io.BytesIO(b"other")
            S.urllib.request.urlopen = fake; self.addCleanup(setattr, S.urllib.request, "urlopen", real)
            with self.assertRaises(RuntimeError): h.wheel()
            self.assertEqual(list((h.root / "wheels").iterdir()), []); self.assertEqual(len(got), 1)

    def test_package_present_needs_no_file(self):
        with tempfile.TemporaryDirectory() as d:
            h = S.Host(d + "/s", d, d + "/open"); cmds = []
            def no(): raise AssertionError("the file was asked for")
            h.wheel = no; h.run = lambda cmd, *a, **k: cmds.append(cmd) or 0; h.build_package(); self.assertEqual(len(cmds), len(S.WEB))
            h.run = lambda cmd, *a, **k: 1
            with self.assertRaises(RuntimeError): h.build_package()
            n = iter([1, 1]); h.run = lambda cmd, *a, **k: next(n, 0); real, S.time.sleep = S.time.sleep, lambda x: None; self.addCleanup(setattr, S.time, "sleep", real)
            h.build_package(tries=3)                      # still starting twice, no file, no internet: found at the third look

    def test_environment_is_clean(self):
        with tempfile.TemporaryDirectory() as d:
            h = S.Host(d + "/s", d, d + "/open"); os.environ["APP_COPY_ONLY"] = "1"; self.addCleanup(os.environ.pop, "APP_COPY_ONLY", None)
            self.assertEqual(h.run(["sh", "-c", 'test -z "$APP_COPY_ONLY"'], 5), 0); self.assertEqual(h.run(["sh", "-c", 'test "$X" = 1'], 5, env={"X": "1"}), 0)

    def test_clean_addresses(self):
        self.assertEqual(S.clean("[trial 07:35:54] STOP at 2603:c020:4:9100::1 and fe80::1"), "[trial 07:35:54] STOP at (server) and (server)")


class Dump(unittest.TestCase):
    """The real dump() and check_dump(): complete, cut, failed, empty, another database, damaged file."""
    def test_dump(self):
        good = "-- Host: localhost    Database: x\n" + "\nCREATE TABLE `t` (a int);" * 120 + "\n-- Dump completed on x\n"
        with tempfile.TemporaryDirectory() as d:
            h = S.Host(d + "/s", d, d + "/open"); h.dbname = lambda: "x"; h.images = lambda: {"a": "1"}; h.conf_read = lambda: {}; h.pause = lambda on: None
            for name, text, rc in (("good", good, 0), ("cut", good.replace("-- Dump completed", ""), 0), ("tool failed", good, 1),
                                   ("few tables", good.replace("CREATE TABLE", "x", 60), 0), ("another database", good.replace(": x", ": y"), 0), ("empty", "", 0)):
                h.db = lambda *a, **k: subprocess.Popen(["sh", "-c", 'printf "%s" "$1"; exit $2', "sh", text, str(rc)], **k)
                with self.subTest(name):
                    if name == "good": keep = h.dump("q")
                    else:
                        with self.assertRaises(RuntimeError): h.dump("p")
            h.check_dump(keep); f = pathlib.Path(keep["file"]); raw = f.read_bytes()
            for name, data in (("cut file", raw[:-20]), ("damaged", raw[:60] + b"\0\0\0\0" + raw[64:])):
                f.write_bytes(data)
                with self.subTest(name), self.assertRaises(Exception): h.check_dump(keep)
            h.db = lambda *a, **k: subprocess.Popen(["sleep", "30"], **k); real, h.limit = h.limit, lambda p, n: real(p, 1); t = time.time()
            with self.assertRaises(RuntimeError): h.dump("slow")
            self.assertLess(time.time() - t, 5)
            for bad in (None, {"db": "x`; DROP", "file": str(f)}):
                with self.subTest(str(bad)), self.assertRaises(RuntimeError): h.check_dump(bad)


if __name__ == "__main__":
    unittest.main()
