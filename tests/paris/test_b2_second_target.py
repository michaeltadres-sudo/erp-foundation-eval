"""B2 / D-103 + D-104 unit tests (pure Python, no network, no real account):  python3 -m pytest -q tests/paris/test_b2_second_target.py
Covers: the S3 request signer (AWS published example), the S3 adapter against a local fake S3 server, the second-target retention (7/4/6), the 2-day intra-day retention,
the quota guard (80% alert), the 6-hour schedule and the after-the-last-shift trigger, drill alternation, and that credentials never reach an error text."""
import datetime
import hashlib
import http.server
import pathlib
import sys
import threading
import urllib.parse

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"))
from paris_erp import backup_logic as L  # noqa: E402
from paris_erp import backup_s3 as S3  # noqa: E402

D = datetime.datetime
FAKE_ACCESS, FAKE_SECRET = "FAKEACCESSKEY0001", "fakeSecretKeyValue/for+tests/0002"


# ---------------------------------------------------------------------------------------------------------------- signer
def test_sigv4_matches_the_aws_published_example():
    # AWS docs "Signature Calculations for the Authorization Header", GET Object with a Range header
    h = {"host": "examplebucket.s3.amazonaws.com", "range": "bytes=0-9", "x-amz-content-sha256": hashlib.sha256(b"").hexdigest(), "x-amz-date": "20130524T000000Z"}
    out = S3.sign_v4("GET", "/test.txt", {}, h, hashlib.sha256(b"").hexdigest(), "AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "us-east-1", "20130524T000000Z")
    assert "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41" in out["Authorization"]
    assert "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date" in out["Authorization"]


# ---------------------------------------------------------------------------------------------------------------- a fake S3 server (local, no network beyond loopback)
class FakeS3(http.server.BaseHTTPRequestHandler):
    store = {}
    bad_auth = 0

    def log_message(self, *a):
        pass

    def _auth_ok(self, body_hash):
        a = self.headers.get("Authorization", "")
        if "Credential=" + FAKE_ACCESS + "/" not in a:
            return False
        u = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(u.query, keep_blank_values=True))
        signed = a.split("SignedHeaders=")[1].split(",")[0].split(";")
        hdrs = {k: self.headers.get(k) for k in signed}
        want = S3.sign_v4(self.command, urllib.parse.unquote(u.path), q, hdrs, body_hash, FAKE_ACCESS, FAKE_SECRET, "auto", self.headers["x-amz-date"])
        return want["Authorization"] == a and self.headers.get("x-amz-content-sha256") == body_hash

    def _read(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _send(self, code, body=b"", headers=None):
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _go(self):
        body = self._read()
        if not self._auth_ok(hashlib.sha256(body).hexdigest()):
            FakeS3.bad_auth += 1
            return self._send(403, b"<Error><Code>SignatureDoesNotMatch</Code></Error>")
        u = urllib.parse.urlsplit(self.path)
        parts = urllib.parse.unquote(u.path).lstrip("/").split("/", 1)
        key = parts[1] if len(parts) > 1 else ""
        if self.command == "PUT":
            FakeS3.store[key] = body
            return self._send(200, b"", {"ETag": '"' + hashlib.md5(body).hexdigest() + '"'})
        if self.command == "DELETE":
            FakeS3.store.pop(key, None)
            return self._send(204)
        if self.command in ("GET", "HEAD") and key:
            if key not in FakeS3.store:
                return self._send(404, b"<Error><Code>NoSuchKey</Code></Error>")
            v = FakeS3.store[key]
            return self._send(200, v, {"ETag": '"' + hashlib.md5(v).hexdigest() + '"'})
        q = dict(urllib.parse.parse_qsl(u.query))
        keys = sorted(k for k in FakeS3.store if k.startswith(q.get("prefix", "")))
        start = int(q.get("continuation-token") or 0)
        page, more = keys[start:start + 2], start + 2 < len(keys)           # tiny pages: the client must follow the continuation token
        xml = "<ListBucketResult xmlns='http://s3.amazonaws.com/doc/2006-03-01/'>" + "".join(f"<Contents><Key>{k}</Key><Size>{len(FakeS3.store[k])}</Size></Contents>" for k in page)
        xml += f"<IsTruncated>{'true' if more else 'false'}</IsTruncated>" + (f"<NextContinuationToken>{start + 2}</NextContinuationToken>" if more else "") + "</ListBucketResult>"
        return self._send(200, xml.encode())

    do_GET = do_PUT = do_DELETE = do_HEAD = _go


@pytest.fixture()
def s3(tmp_path):
    FakeS3.store.clear()
    FakeS3.bad_auth = 0
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeS3)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    c = S3.S3Client(f"http://127.0.0.1:{srv.server_port}", "paris-bk", "auto", FAKE_ACCESS, FAKE_SECRET, prefix="site1/")
    yield c, tmp_path
    srv.shutdown()


def test_s3_adapter_put_get_list_size_delete_fingerprint(s3):
    c, tmp = s3
    src = tmp / "a.enc"
    src.write_bytes(b"sealed bytes " * 1000)
    for n in ("a.enc", "b.enc", "c.enc"):
        c.put(str(src), n)
    assert c.names() == ["a.enc", "b.enc", "c.enc"]                         # three keys, pages of two: the continuation token is followed
    assert c.sizes() == {"a.enc": 13000, "b.enc": 13000, "c.enc": 13000}
    assert c.size("a.enc") == 13000 and c.size("missing.enc") == 0
    assert c.fingerprint("a.enc") == hashlib.md5(src.read_bytes()).hexdigest()
    dest = tmp / "back.enc"
    c.get("b.enc", str(dest))
    assert dest.read_bytes() == src.read_bytes()
    c.delete("a.enc")
    assert "a.enc" not in c.names()
    assert FakeS3.bad_auth == 0
    assert all(k.startswith("site1/") for k in FakeS3.store)                  # the prefix is applied


def test_s3_wrong_secret_is_refused_and_the_error_does_not_show_the_secret(s3, tmp_path):
    c, tmp = s3
    bad = S3.S3Client(c.endpoint, "paris-bk", "auto", FAKE_ACCESS, "another-wrong-secret-9999", prefix="site1/")
    src = tmp / "a.enc"
    src.write_bytes(b"x")
    with pytest.raises(S3.S3Error) as e:
        bad.put(str(src), "a.enc")
    msg = str(e.value)
    assert "403" in msg and "another-wrong-secret-9999" not in msg and FAKE_ACCESS not in msg and "Authorization" not in msg


def test_s3_endpoint_must_be_https_unless_loopback():
    with pytest.raises(ValueError):
        S3.S3Client("http://s3.example.com", "paris-bk", "auto", "a", "b")
    S3.S3Client("https://s3.us-west-004.backblazeb2.com", "paris-bk", "us-west-004", "a", "b")
    S3.S3Client("https://abc123.r2.cloudflarestorage.com", "paris-bk", "auto", "a", "b")


def test_s3_object_names_cannot_escape_the_prefix(s3):
    c, tmp = s3
    for bad in ("../x", "a/b", ".hidden", ""):
        with pytest.raises(ValueError):
            c.delete(bad)


def test_scrub_removes_credentials_from_any_text():
    t = f"failed with {FAKE_SECRET} and {FAKE_ACCESS} in it"
    out = L.scrub(t, [FAKE_SECRET, FAKE_ACCESS, "", None])
    assert FAKE_SECRET not in out and FAKE_ACCESS not in out and "[redacted]" in out
    assert L.scrub("nothing here", [FAKE_SECRET]) == "nothing here"


# ---------------------------------------------------------------------------------------------------------------- retention of the second target (7 / 4 / 6)
def _daily(n, start=D(2026, 12, 12, 2, 0)):
    return [(f"b{i:03d}", start - datetime.timedelta(days=i)) for i in range(n)]


def test_second_target_defaults_are_7_4_6_and_fewer_than_the_first():
    assert (L.SECOND_DEFAULTS["daily"], L.SECOND_DEFAULTS["weekly"], L.SECOND_DEFAULTS["monthly"]) == (7, 4, 6)
    assert L.SECOND_DEFAULTS["quota_gb"] == 8 and L.SECOND_DEFAULTS["warn_pct"] == 80


def test_second_target_retention_keeps_7_4_6_and_the_newest():
    now = D(2026, 12, 12, 3, 0)
    items = _daily(300)
    gone = set(L.to_prune_intraday(items, now, 7, 4, 6, intraday_hours=0))
    kept = [n for n, _d in items if n not in gone]
    assert "b000" in kept and len(kept) <= 7 + 4 + 6 and len(kept) >= 7
    assert all(f"b{i:03d}" in kept for i in range(7))


# ---------------------------------------------------------------------------------------------------------------- D-104: intra-day backups kept 2 days
def test_intraday_backups_are_kept_for_two_days_then_only_the_newest_of_each_day():
    now = D(2026, 12, 12, 21, 0)
    items = []
    for day in range(6):                                                       # 6 days, four backups a day (02, 08, 14, 20)
        for h in (2, 8, 14, 20):
            t = D(2026, 12, 12 - day, h, 0)
            items.append((f"n-{t:%Y%m%d-%H%M%S}", t))
    gone = set(L.to_prune_intraday(items, now, daily=14, weekly=8, monthly=12, intraday_hours=48))
    kept = {n for n, _t in items if n not in gone}
    for n, t in items:
        if t >= now - datetime.timedelta(hours=48):
            assert n in kept                                                  # every backup of the last 2 days
    old = [(n, t) for n, t in items if t < now - datetime.timedelta(hours=48)]
    per_day = {}
    for n, t in old:
        if n in kept:
            per_day.setdefault(t.date(), []).append(n)
    assert per_day and all(len(v) == 1 for v in per_day.values())             # older days: exactly one (the newest) per day
    newest = max(items, key=lambda x: x[1])[0]
    assert newest in kept


def test_intraday_is_the_same_as_b1_when_nothing_is_recent():
    now = D(2027, 6, 1)
    items = _daily(40, start=D(2026, 12, 12, 2, 0))
    assert L.to_prune_intraday(items, now, 14, 8, 12, intraday_hours=48) == L.to_prune(items, 14, 8, 12)


def test_the_newest_backup_is_never_pruned_even_with_odd_settings():
    now = D(2026, 12, 12, 3, 0)
    items = _daily(10)
    assert "b000" not in L.to_prune_intraday(items, now, 1, 0, 0, intraday_hours=0)


# ---------------------------------------------------------------------------------------------------------------- quota guard
def test_quota_state_alert_at_80_percent():
    gb = 10 ** 9
    assert L.quota_state(0, 8 * gb) == "ok"
    assert L.quota_state(6.39 * gb, 8 * gb) == "ok"
    assert L.quota_state(6.4 * gb, 8 * gb) == "warn"
    assert L.quota_state(8 * gb, 8 * gb) == "warn"
    assert L.quota_state(8 * gb + 1, 8 * gb) == "over"
    assert L.quota_state(5, 0) == "over"                                       # a zero quota never lets anything in


def test_upload_that_would_pass_the_quota_is_refused_before_it_is_sent():
    gb = 10 ** 9
    assert L.quota_allows(7 * gb, 0.5 * gb, 8 * gb) is True
    assert L.quota_allows(7.6 * gb, 0.5 * gb, 8 * gb) is False
    assert L.quota_allows(0, 8 * gb, 8 * gb) is True and L.quota_allows(0, 8 * gb + 1, 8 * gb) is False


# ---------------------------------------------------------------------------------------------------------------- D-104: the schedule
def test_slots_every_6_hours_from_the_owner_time():
    now = D(2026, 12, 12, 9, 30)
    assert L.last_slot(now, "02:00", 6) == D(2026, 12, 12, 8, 0)
    assert L.last_slot(D(2026, 12, 12, 1, 0), "02:00", 6) == D(2026, 12, 11, 20, 0)
    assert L.last_slot(now, "02:00", 24) == D(2026, 12, 12, 2, 0)


def test_slot_due_once_per_slot():
    now = D(2026, 12, 12, 9, 30)
    assert L.slot_due(now, "02:00", 6, None) is True
    assert L.slot_due(now, "02:00", 6, D(2026, 12, 12, 8, 1)) is False      # this slot already attempted
    assert L.slot_due(now, "02:00", 6, D(2026, 12, 12, 2, 5)) is True        # the 08:00 slot is still due
    assert L.slot_due(D(2026, 12, 12, 7, 59), "02:00", 6, D(2026, 12, 12, 2, 5)) is False


def test_late_after_interval_plus_two_hours_and_24_stays_26():
    assert L.late_hours(24) == 26 and L.late_hours(6) == 8
    assert L.is_late(D(2026, 12, 12, 0, 0), D(2026, 12, 12, 7, 0), hours=L.late_hours(6)) is False
    assert L.is_late(D(2026, 12, 12, 0, 0), D(2026, 12, 12, 8, 1), hours=L.late_hours(6)) is True


def test_after_last_shift_backup_only_when_no_shift_is_open_and_a_new_close_exists():
    c1, c2 = D(2026, 12, 12, 22, 0), D(2026, 12, 12, 23, 0)
    assert L.after_shift_due(open_shifts=0, last_close=c1, covered_close=None) is True
    assert L.after_shift_due(open_shifts=2, last_close=c1, covered_close=None) is False     # another branch still has an open shift
    assert L.after_shift_due(open_shifts=0, last_close=c1, covered_close=c1) is False       # already backed up after this close
    assert L.after_shift_due(open_shifts=0, last_close=c2, covered_close=c1) is True        # a later shift closed since
    assert L.after_shift_due(open_shifts=0, last_close=None, covered_close=None) is False   # no shift ever closed


def test_interval_setting_is_validated():
    assert L.valid_interval(6) and L.valid_interval(24) and L.valid_interval(1)
    assert not L.valid_interval(0) and not L.valid_interval(25) and not L.valid_interval("x")


# ---------------------------------------------------------------------------------------------------------------- drill alternation
def test_drill_alternates_between_the_targets_and_stays_on_the_first_without_a_second():
    assert L.next_drill_slot(None, True) == 1
    assert L.next_drill_slot(1, True) == 2
    assert L.next_drill_slot(2, True) == 1
    assert L.next_drill_slot(2, False) == 1 and L.next_drill_slot(1, False) == 1


def test_fingerprint_tamper_rule():
    assert L.fingerprint_problem("aa" * 16, "aa" * 16) is None
    assert L.fingerprint_problem("aa" * 16, "bb" * 16) is not None
    assert L.fingerprint_problem("aa" * 16, None) is None                     # the target gives none: only size and the drill can tell
    assert L.fingerprint_problem(None, "bb" * 16) is None


# ---------------------------------------------------------------------------------------------------------------- XB2_1 (RB2 m1): a failed drill is retried on the same target
def test_after_a_failed_drill_the_same_target_is_tried_again():
    assert L.next_drill_slot(1, True, last_ok=False) == 1                     # target 1 failed: target 1 again (a pass on target 2 must not reset its clock)
    assert L.next_drill_slot(2, True, last_ok=False) == 2
    assert L.next_drill_slot(2, False, last_ok=False) == 1                    # no second target any more: always the first
    assert L.next_drill_slot(None, True, last_ok=False) == 1
    assert L.next_drill_slot(1, True, last_ok=True) == 2 and L.next_drill_slot(2, True, last_ok=True) == 1      # after a pass: alternation as before


def test_per_target_drill_late_after_70_days_with_a_first_month_grace():
    now = D(2026, 12, 20, 12, 0)
    first = now - datetime.timedelta(days=100)
    assert L.slot_drill_late(first, None, now) is True                                            # never a passing drill from this target
    assert L.slot_drill_late(first, now - datetime.timedelta(days=71), now) is True
    assert L.slot_drill_late(first, now - datetime.timedelta(days=69), now) is False
    assert L.slot_drill_late(now - datetime.timedelta(days=20), None, now) is False                # grace: judged only after its first month
    assert L.slot_drill_late(None, None, now) is False                                            # nothing on this target yet


# ---------------------------------------------------------------------------------------------------------------- XB2_1 (RB2 m2): which settings changes alert the owner
def test_second_location_and_first_path_changes_alert_the_owner():
    for k, old, new in (("target2_path", "/a", "/b"), ("s3_prefix", "p/", "q/"), ("s3_region", "auto", "eu-central-003"), ("quota2_gb", 8.0, 9.5), ("quota2_gb", 8.0, 1.0),
                        ("target_path", "/x", "/y"), ("target_type", "Local", "Google Drive"), ("target2_type", "Local", "S3"), ("s3_endpoint", "https://a", "https://b"),
                        ("s3_bucket", "a", "b"), ("interval_hours", 6, 24), ("after_last_shift", 1, 0), ("owner_public_key", "k1", "k2")):
        assert L.settings_change_alerts({k: [old, new]}) is True, k


def test_a_lower_intraday_hours_is_a_shrink_and_alerts_a_higher_one_does_not():
    assert L.settings_change_alerts({"intraday_hours": [48, 24]}) is True
    assert L.settings_change_alerts({"intraday_hours": [48, 0]}) is True
    assert L.settings_change_alerts({"intraday_hours": [24, 48]}) is False
    assert L.settings_change_alerts({"keep2_daily": [7, 3]}) is True and L.settings_change_alerts({"keep_monthly": [12, 13]}) is False
    assert L.settings_change_alerts({"enabled": [1, 0]}) is True and L.settings_change_alerts({"enabled": [0, 1]}) is False
    assert L.settings_change_alerts({"run_time": ["02:00", "03:00"]}) is False and L.settings_change_alerts({}) is False


# ---------------------------------------------------------------------------------------------------------------- XB2_1 (RB2 m3): the second location must be another place
def test_the_same_folder_or_bucket_is_the_same_location(tmp_path):
    a = str(tmp_path / "bk")
    assert L.same_location({"type": "Local", "path": a}, {"type": "Local", "path": a})
    assert L.same_location({"type": "Local", "path": a}, {"type": "Local", "path": a + "/"})
    assert L.same_location({"type": "Local", "path": a}, {"type": "Local", "path": str(tmp_path / "x" / ".." / "bk")})
    assert not L.same_location({"type": "Local", "path": a}, {"type": "Local", "path": a + "2"})
    s3 = {"type": "S3", "endpoint": "https://s3.eu-central-003.backblazeb2.com", "bucket": "paris-bk", "prefix": "site1/"}
    assert L.same_location(s3, dict(s3, endpoint="https://S3.EU-CENTRAL-003.backblazeb2.com/", prefix="/site1"))
    assert not L.same_location(s3, dict(s3, bucket="paris-bk2")) and not L.same_location(s3, dict(s3, prefix="site2/"))
    assert not L.same_location({"type": "Local", "path": a}, s3)
    assert not L.same_location(None, s3) and not L.same_location({"type": "Local", "path": a}, None)
