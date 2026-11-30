"""D-041 / D-042 test harness (WP0): helpers that the later work packages' suites share. Additions only; no existing test uses this file.

  totp(secret, at=None)         the 6-digit TOTP code (RFC 6238, SHA-1, 30 s); pyotp when it is installed, the same algorithm in the standard library otherwise
  new_totp_secret()             a fresh base32 secret, generated in the test and kept in the run (never a committed value)
  bench(method, args, kwargs)   `bench --site frontend execute` through the runner's compose command; returns the last output line
  bench_json(method, ...)       the same, parsed as JSON (bench execute prints lists and dicts as JSON)
  audit_rows(**filters)         PARIS Audit Log rows read through bench (the filters are field = value)
  designated_owner()            the account PARIS Settings designates as the owner (None while none is designated)
  owner_session(user, pwd, secret)  a requests.Session signed in as the TEST owner, with its TOTP code when the site asks for one
  fixture_write(doctype, name, values, session=None)
                                writes a security fixture through the designated TEST owner's session; through bench only while no owner is designated

Run as a script it checks the helpers themselves (CHECK paris_d041 H01..H07, RESULT paris_d041).
"""
import base64
import hashlib
import hmac
import json
import os
import struct
import subprocess
import sys
import time
import uuid

import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
SITE = "frontend"
SETTINGS = "PARIS Settings"


def new_totp_secret():
    return base64.b32encode(os.urandom(20)).decode().rstrip("=")


def _totp_stdlib(secret, at):
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    mac = hmac.new(key, struct.pack(">Q", int(at // 30)), hashlib.sha1).digest()
    off = mac[-1] & 0x0F
    return f"{(struct.unpack('>I', mac[off:off + 4])[0] & 0x7FFFFFFF) % 10 ** 6:06d}"


def totp(secret, at=None):
    at = time.time() if at is None else at
    try:
        import pyotp
        return pyotp.TOTP(secret).at(int(at))
    except ImportError:
        return _totp_stdlib(secret, at)


def compose(*args):
    cmd = os.environ.get("COMPOSE", "docker compose -f frappe_docker/pwd.yml").split() + list(args)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    return p.returncode, (p.stdout + p.stderr)


def hold_chain_lock(seconds):
    """A separate database connection takes the sealer's named lock and keeps it for `seconds` (a stand-in for a slow sealer); returns the process."""
    cmd = os.environ.get("COMPOSE", "docker compose -f frappe_docker/pwd.yml").split() + [
        "exec", "-T", "backend", "bench", "--site", SITE, "execute", "frappe.db.sql", "--args",
        repr(["select get_lock(%s, 0), sleep(%s)", [f"paris_audit_chain:{SITE}", seconds]])]
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def chain_lock_held():
    rows = sql("select is_used_lock(%s) as holder", [f"paris_audit_chain:{SITE}"])
    return bool(rows and rows[0].get("holder"))


def bench(method, args=None, kwargs=None):
    a = ["exec", "-T", "backend", "bench", "--site", SITE, "execute", method]
    if args is not None:
        a += ["--args", repr(args)]          # bench execute evaluates both as Python literals: None / True, not null / true
    if kwargs is not None:
        a += ["--kwargs", repr(kwargs)]
    rc, out = compose(*a)
    lines = [x for x in out.strip().splitlines() if x.strip()]
    return lines[-1].strip() if lines else f"rc={rc}"


def bench_json(method, args=None, kwargs=None):
    out = bench(method, args, kwargs)
    try:
        return json.loads(out)
    except ValueError:
        return {"unparsed": out[:300]}


def sql(query, values=None):
    """A SELECT (as dicts) or a write through bench; [] when nothing comes back (bench prints nothing for an empty result)."""
    out = bench_json("frappe.db.sql", args=[query, values or []], kwargs={"as_dict": 1})
    return out if isinstance(out, list) else []


def audit_rows(**filters):
    """PARIS Audit Log rows (newest first) read through bench, for the filters given as field=value."""
    rows = bench_json("frappe.get_all", kwargs={"doctype": "PARIS Audit Log", "filters": filters, "fields": ["*"], "order_by": "creation desc", "limit_page_length": 0})
    return rows if isinstance(rows, list) else []


def designated_owner():
    out = bench("frappe.db.get_single_value", args=[SETTINGS, "owner_account"])
    return out if out and "@" in out else None


def owner_session(user, pwd, secret=None, url="http://localhost:8080"):
    """Sign in as the TEST owner. When the site answers with a second-factor step (verification / tmp_id), send the TOTP code of `secret`."""
    s = requests.Session()
    r = s.post(f"{url}/api/method/login", data={"usr": user, "pwd": pwd}, timeout=60)
    r.raise_for_status()
    j = r.json()
    ver = j.get("verification") or {}
    if ver or j.get("tmp_id"):
        if not secret:
            raise RuntimeError("the site asks for a second factor and no TOTP secret was given")
        r = s.post(f"{url}/api/method/login", data={"cmd": "login", "tmp_id": j.get("tmp_id"), "otp": totp(secret), "usr": user, "pwd": pwd}, timeout=60)
        r.raise_for_status()
    return s


def fixture_write(doctype, name, values, session=None, url="http://localhost:8080"):
    """Write a security fixture through the designated owner's session; through bench only while no owner is designated."""
    if designated_owner():
        if session is None:
            raise RuntimeError("an owner is designated: a security fixture is written through the owner's session")
        r = session.put(f"{url}/api/resource/{doctype}/{name}", json=values, timeout=120)
        r.raise_for_status()
        return r.json().get("data")
    for k, v in values.items():
        bench("frappe.db.set_value", args=[doctype, name, k, v])
    return bench_json("frappe.get_doc", args=[doctype, name])


def selftest():
    from common import Report

    from erp_api import S as S_, URL as URL_

    R = Report("paris_d041")
    # RFC 6238 appendix B, SHA-1, secret "12345678901234567890", T = 59 s: 94287082 (8 digits) -> the 6-digit code is 287082
    rfc = base64.b32encode(b"12345678901234567890").decode()
    R.check("H01_totp_matches_rfc6238_vector", _totp_stdlib(rfc, 59), "287082")
    s = new_totp_secret()
    R.check("H02_totp_secret_is_fresh_and_code_is_six_digits", (s != new_totp_secret(), len(totp(s)), totp(s).isdigit()), (True, 6, True))
    R.check("H03_bench_runs_a_method", bench("frappe.utils.get_site_name", args=["frontend"]) != "", True)
    probe = bench("frappe.db.count", args=["User"])
    R.check("H04_bench_returns_a_number", probe.isdigit(), True)
    rows = audit_rows(event="control_change_refused")
    R.check("H05_audit_rows_read_through_bench", isinstance(rows, list) and all(isinstance(r, dict) for r in rows), True)
    own = designated_owner()
    raw = bench("frappe.db.get_single_value", args=[SETTINGS, "owner_account"])
    via_rest = (S_.get(f"{URL_}/api/resource/PARIS Settings/PARIS Settings", timeout=60).json().get("data") or {}).get("owner_account")
    print(f"INFO paris_d041 designation probe: bench raw {raw!r}, helper {own!r}, REST read as Administrator {via_rest!r}", flush=True)
    R.check("H06_designated_owner_helper_agrees_with_the_REST_read", own, via_rest or None)
    S, URL = S_, URL_

    tag = uuid.uuid4().hex[:8]
    td = S.post(f"{URL}/api/resource/ToDo", json={"description": f"d041 harness {tag}"}, timeout=60).json()["data"]["name"]
    try:
        if own:
            try:
                fixture_write("ToDo", td, {"description": "x"})
                got = "written without the owner's session"
            except RuntimeError:
                got = "refused without a session"
            R.check("H07_fixture_write_needs_the_owners_session_while_an_owner_is_designated", got, "refused without a session")
        else:
            fixture_write("ToDo", td, {"description": f"d041 harness changed {tag}"})
            R.check("H07_fixture_write_through_bench_while_no_owner_is_designated", S.get(f"{URL}/api/resource/ToDo/{td}", timeout=60).json()["data"]["description"], f"d041 harness changed {tag}")
    finally:
        S.delete(f"{URL}/api/resource/ToDo/{td}", timeout=60)
    R.not_tested("H08_owner_session_with_a_real_second_factor", "no TEST owner has a TOTP device before WP3b; first used there")
    R.finish("paris_d041.json")


if __name__ == "__main__":
    selftest()
