"""D-051 / D-052 RA-5: a background job does not inherit the owner's authority from the NAME of the user it runs as.

frappe.enqueue runs the job as `frappe.session.user` of the request that enqueued it. A copy of the owner's cookie that never entered a code could therefore enqueue a job (a bulk
update of more than a few documents, a deletion, a cascade) that runs as the owner and was waved through as "owner job". Now:

  at ENQUEUE   the wrapper below (installed at app load around frappe.utils.background_jobs.enqueue and frappe.enqueue; no Frappe file is edited) stores a PROOF when, and only when, the
               enqueuing request is the owner himself in a cookie session and no code is missing (stepup.needed() is False: a fresh code, bound to his device key once he has one, or the
               owner is not asked for one). The proof is a Redis record under a random token that the wrapper appends to the job name: {user, method, session id, device key id, a
               fingerprint of his second-factor secret, valid until now + the step-up window}.
  at EXECUTION access_control._owner_job() is true only if that proof exists and still holds: same user, same method, not expired (the step-up window), the user is STILL the designated
               owner, his session still exists (logout ends it), his device key is still active (revocation ends it), his second-factor secret is unchanged (a reset ends it), and the
               job has not run before (SET NX on the token: no replay). Mode, designation and the permission rules are evaluated again by the callers, as for any request.
  A job without a valid proof is not the owner's: the rules refuse it (a row says why).

The wrapper is fail-safe: if it faults it calls the original enqueue unchanged (an ordinary job never had owner authority). `selfcheck()` is the canary for a Frappe upgrade that changes the
signature this depends on."""
import hashlib
import inspect
import re
import secrets
import time

import frappe
from frappe.utils import cstr

TOKEN_RE = re.compile(r"\{paris-proof:([0-9a-f]{32})\}")
KEY = "paris_jobproof:"
RUN = "paris_jobproof_run:"


def _secret_fp(user):
    try:
        from frappe.twofactor import get_default

        return hashlib.sha256(cstr(get_default(user + "_otpsecret")).encode()).hexdigest()[:24]
    except Exception:  # noqa: BLE001
        return ""


def capture(method):
    """The proof for a job enqueued by this request, or None."""
    from paris_erp import access_control as AC
    from paris_erp import stepup

    if not getattr(frappe.local, "request", None) or frappe.session.user in ("", "Guest") or not AC._owner_himself():
        return None
    if stepup.needed():
        return None
    rec = stepup._record("at") or {}
    kid = None
    if stepup.bound():
        # D-057 RA-5 gap: once the owner has a device, the ENQUEUING request itself must carry a valid device proof of the device that signed the code
        kid = stepup.proof_kid()
        if not kid or rec.get("kid") != kid:
            return None
    return {"user": frappe.session.user, "method": cstr(method), "sid": cstr(getattr(frappe.session, "sid", "")), "kid": kid or rec.get("kid"), "secret_fp": _secret_fp(frappe.session.user),
            "until": time.time() + stepup.window() + 5, "bound": bool(kid)}


def _wrap(original):
    def enqueue(*args, **kwargs):
        try:
            method = kwargs.get("method") if "method" in kwargs else (args[0] if args else None)
            if not kwargs.get("now"):
                proof = capture(method if isinstance(method, str) else getattr(method, "__module__", "") + "." + getattr(method, "__name__", ""))
                if proof:
                    token = secrets.token_hex(16)
                    base = cstr(kwargs.get("job_name") or (method if isinstance(method, str) else getattr(method, "__name__", "job")))
                    frappe.cache.set_value(KEY + token, proof, expires_in_sec=int(proof["until"] - time.time()) + 5)
                    kwargs["job_name"] = f"{base[:200]} {{paris-proof:{token}}}"
        except Exception:  # noqa: BLE001  (never stops an ordinary job: the job then simply has no proof)
            pass
        return original(*args, **kwargs)
    enqueue._paris_wrapped = True
    enqueue.__wrapped__ = original
    return enqueue


def install():
    import frappe.utils.background_jobs as bj

    if getattr(bj.enqueue, "_paris_wrapped", False):
        return
    original = bj.enqueue
    wrapper = _wrap(original)
    bj.enqueue = wrapper
    if getattr(frappe, "enqueue", None) is original:
        frappe.enqueue = wrapper


def selfcheck():
    """Canary: the pieces of Frappe this depends on are where it expects them. Returns {check: bool}."""
    import frappe.utils.background_jobs as bj

    original = getattr(bj.enqueue, "__wrapped__", bj.enqueue)
    params = inspect.signature(original).parameters
    # UPG-1664 (Frappe 16.68.0): execute_job wraps "_execute_job", which sets frappe.local.job; read both
    src = inspect.getsource(bj.execute_job) + (inspect.getsource(getattr(bj, "_execute_job")) if hasattr(bj, "_execute_job") else "")
    return {"enqueue has job_name": "job_name" in params, "enqueue has now": "now" in params, "execute_job sets frappe.local.job": "frappe.local.job" in src,
            "execute_job takes job_name": "job_name" in inspect.signature(bj.execute_job).parameters, "installed": bool(getattr(bj.enqueue, "_paris_wrapped", False)),
            "frappe.enqueue goes through the wrapper": bool(getattr(frappe.enqueue, "_paris_wrapped", False)) or "background_jobs" in inspect.getsource(frappe.enqueue)}


def session_alive(sid):
    """The session still exists (logout and expiry remove it): in Frappe's session cache, else in the Sessions table."""
    if not sid:
        return False
    try:
        if frappe.cache.hget("session", sid):
            return True
    except Exception:  # noqa: BLE001
        pass
    for candidate in (sid, hashlib.sha256(cstr(sid).encode()).hexdigest()):
        if frappe.db.sql("select 1 from `tabSessions` where sid = %s", (candidate,)):
            return True
    return False


def evaluate(rec, method, user):
    """(ok, why) for a proof record at execution. Does not consume it."""
    from paris_erp import stepup
    from paris_erp.owner import is_designated as is_owner
    from paris_erp.owner import same_user

    if not rec:
        return False, "no proof (not enqueued by the owner with his code, or expired)"
    if not same_user(rec.get("user"), user) or rec.get("method") != cstr(method):
        return False, "the proof belongs to another user or another job"
    if time.time() > float(rec.get("until") or 0):
        return False, "expired (the step-up window passed before the job ran)"
    if not is_owner(user):
        return False, "the user is no longer the designated owner"
    if not session_alive(rec.get("sid")):
        return False, "the session that enqueued the job has ended"
    if rec.get("kid") and rec["kid"] not in stepup.devices(user):
        return False, "the device that signed the step-up was revoked"
    if not rec.get("kid") and stepup.devices(user):
        return False, "enqueued without a device proof, and the owner now has a registered device"       # D-057 RA-5: a code-only proof is not honoured once bound
    if rec.get("secret_fp") != _secret_fp(user):
        return False, "the second factor was reset after the job was enqueued"
    return True, "ok"


def valid():
    """True when the job running now carries a valid proof; the first call of a job consumes it (a second execution with the same token is refused)."""
    done = getattr(frappe.local, "paris_jobproof_ok", None)
    if done is not None:
        return done
    job = getattr(frappe.local, "job", None)
    name = cstr((job.get("job_name") if hasattr(job, "get") else getattr(job, "job_name", "")) or "")
    method = cstr((job.get("method") if hasattr(job, "get") else getattr(job, "method", "")) or "")
    m = TOKEN_RE.search(name)
    ok, why = False, "no proof token on this job"
    if m:
        token = m.group(1)
        ok, why = evaluate(frappe.cache.get_value(KEY + token, use_local_cache=False), method, frappe.session.user)
        if ok and not frappe.cache.set(frappe.cache.make_key(RUN + token), 1, nx=True, ex=3600):
            ok, why = False, "this proof was already used (replay)"
    frappe.local.paris_jobproof_ok = ok
    frappe.local.paris_jobproof_why = why
    return ok


def why():
    return getattr(frappe.local, "paris_jobproof_why", "no proof")


def selftest(sid, user, kid=None):
    """Bench only (CI): drives `evaluate` / `valid` through every case with a real session id. Returns {case: bool} (True = accepted)."""
    if getattr(frappe.local, "request", None) or getattr(frappe.local, "job", None):
        raise frappe.PermissionError("selftest is for the bench console only")
    from paris_erp import stepup

    base = {"user": user, "method": "paris.test.job", "sid": sid, "kid": kid, "secret_fp": _secret_fp(user), "until": time.time() + 100}
    out = {}
    whys = {}
    out["_why"] = whys
    try:
        whys["diag"] = {"cache hit": bool(frappe.cache.hget("session", sid)), "table hit": bool(frappe.db.sql("select 1 from `tabSessions` where sid = %s", (sid,))),
                        "table rows of the user": len(frappe.db.sql("select sid from `tabSessions` where user = %s", (user,))), "sid length": len(cstr(sid)),
                        "sha256 hit": bool(frappe.db.sql("select 1 from `tabSessions` where sid = %s", (hashlib.sha256(cstr(sid).encode()).hexdigest(),))),
                        "table sid lengths": sorted({len(r[0]) for r in frappe.db.sql("select sid from `tabSessions` limit 20")}),
                        "frappe.sessions names": sorted(n for n in dir(frappe.sessions) if "hash" in n.lower() or "sid" in n.lower())[:12],
                        "cache session keys": [cstr(k)[-70:] for k in (frappe.cache.hkeys("session") or [])][:3]}
    except Exception as e:  # noqa: BLE001
        whys["diag"] = f"fault {e!r}"[:200]
    session_user = frappe.session.user
    try:
        def run(case, rec, as_user=None, method="paris.test.job", twice=False):
            token = secrets.token_hex(16)
            if rec is not None:
                frappe.cache.set_value(KEY + token, rec, expires_in_sec=100)
            frappe.session.user = as_user or user
            results = []
            for _ in range(2 if twice else 1):
                frappe.local.paris_jobproof_ok = None
                frappe.local.job = frappe._dict(job_name=f"x {{paris-proof:{token}}}", method=method)
                results.append(valid())
            out[case] = results[-1] if not twice else results
            whys[case] = why()
        run("valid proof", dict(base))
        run("replay of the same proof", dict(base), twice=True)
        run("no proof stored", None)
        run("expired", dict(base, until=time.time() - 1))
        run("another user", dict(base), as_user="Administrator")
        run("another method", dict(base), method="paris.other.job")
        run("session ended", dict(base, sid="no-such-session"))
        run("second factor reset", dict(base, secret_fp="reset"))
        run("device revoked", dict(base, kid="0" * 32) if stepup.devices(user) is not None else dict(base))
        frappe.local.job = frappe._dict(job_name="x {paris-proof:" + "0" * 32 + "}", method="paris.test.job")
        frappe.local.paris_jobproof_ok = None
        out["unknown token"] = valid()
    except Exception:  # noqa: BLE001  (bench-only helper: the traceback is the answer; bench execute would hide it behind a NameError)
        import traceback

        out["error"] = traceback.format_exc()[-900:]
    finally:
        frappe.local.job = None
        frappe.local.paris_jobproof_ok = None
        frappe.session.user = session_user
    return out


# D-057 RA-5: the methods by which the owner starts work that runs later as him. Once he has a device, a request of his cookie session to one of these without a valid
# device proof is refused at once (the desk signs and asks; a copy of his cookie has no key), instead of a job that would be refused later, silently.
BULK_METHODS = frozenset({
    "frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs", "frappe.desk.reportview.delete_items",
    "frappe.core.doctype.data_import.data_import.form_start_import", "frappe.model.rename_doc.bulk_rename",
    # UPG-1664 (Frappe 16.68.0): more than 20 users go to a background job (each User.save is checked there by the access guard)
    "frappe.core.doctype.user.user.bulk_add_roles", "frappe.core.doctype.user.user.bulk_remove_roles",
})


def request_rule(user, method):
    from paris_erp import access_control as AC
    from paris_erp import stepup

    if method not in BULK_METHODS or not user or user == "Guest" or not AC._owner_himself() or AC.mode() != "enforce" or not stepup.bound():
        return
    if not stepup.proof_kid():
        AC._refuse_direct("AC-JOB-PROOF", method, None, why="step-up required: a job of the owner is started only by a request signed by his device")
