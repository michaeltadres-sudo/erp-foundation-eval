"""PARIS Audit Log tamper evidence (D-041 WP1, plan sections D.1-D.4 and 5.2).

Each audit row carries its own content hash (row_hash, computed by audit_log.log before the insert, with no lock). A sealer then
appends PARIS Audit Seal rows that chain those hashes: seal_hash = sha256(prev_hash || seq || the sorted [doctype, name, row_hash] list).
Why not a lock on a chain head inside the insert: audit_log.log() runs inside sale, return and cash-move transactions, so a head lock would
serialise every branch's sales on one row and add deadlock paths. Here the sealer is outside those transactions (its own commit), is
serialised by a named database lock (GET_LOCK, as exceptions_report.build_digest does) and NEVER WAITS when it runs after a request: if the
lock is taken it returns "busy" and the five-minute job (or the holder) seals the rows. A row committed late (a long transaction) is
caught by the next seal; the nightly full sweep catches anything older than the one-hour window.

verify_day(day) recomputes every row hash and every seal link and reports: rows whose content no longer matches (bad_hash), rows a seal
lists that are gone (missing), rows in no seal (unsealed), rows in two seals (double), seals that are missing, edited or mis-linked (chain)."""
import hashlib
import json

import frappe
from frappe.utils import add_to_date, cstr, get_datetime, getdate, now_datetime

LOG, ACCESS, SEAL = "PARIS Audit Log", "PARIS Audit Log Access", "PARIS Audit Seal"
GENESIS_PREV = "0" * 64
NEW_FIELDS = ("actor", "acting_as", "auth_method", "route", "target_doctype", "target_name", "target_user", "sensitivity", "outcome", "ip", "request_id")
# the fields every row hash covers, per doctype (never row_hash itself, never the name, which the seal list ties to the hash)
HASHED = {
    LOG: ("event", "user", "roles", "logged_at", "reference_doctype", "reference_name", "pos_profile", "branch", "reason", "details") + NEW_FIELDS + ("rule", "derived_from"),
    ACCESS: ("user", "roles", "accessed_at", "access_type", "reference_name", "method", "path", "filters") + NEW_FIELDS,
}
LOG_COLS = ", ".join(f"`{f}`" for f in HASHED[LOG] + ("row_hash", "creation"))
ACCESS_COLS = ", ".join(f"`{f}`" for f in HASHED[ACCESS] + ("row_hash", "creation"))
EARLIEST, LATEST = "1900-01-01 00:00:00", "9999-12-31 23:59:59"
WINDOW_HOURS, FULL_HOURS = 1, 48
UNSEALED_GRACE_MINUTES = 10      # a row younger than this and in no seal yet is pending, not a failure


def _norm(v):
    if v is None:
        return ""
    try:
        import datetime

        if isinstance(v, (datetime.datetime, datetime.date)):
            return str(get_datetime(v))
    except Exception:  # noqa: BLE001
        pass
    return cstr(v)


def content_hash(doctype, values):
    """sha256 of the canonical JSON of the hashed fields of one row (values: a dict or a document)."""
    get = values.get if hasattr(values, "get") else (lambda k: getattr(values, k, None))
    body = {f: _norm(get(f)) for f in HASHED[doctype]}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def check_row_hash(doc):
    """Controller side: a row whose row_hash is not the hash of its own content is a forged or garbled insert."""
    if (doc.get("row_hash") or "") != content_hash(doc.doctype, doc):
        frappe.throw(frappe._("[AUDIT_LOG_READ_ONLY] {0} rows are written by the server only: the row hash does not match the row.").format(doc.doctype),
                     frappe.PermissionError)


def _lock_key():
    return f"paris_audit_chain:{frappe.local.site}"[:64]


def _seal_hash(prev_hash, seq, rows):
    return hashlib.sha256((prev_hash + "|" + str(seq) + "|" + json.dumps(rows, ensure_ascii=False, separators=(",", ":"))).encode("utf-8")).hexdigest()


def _order(entry):
    return (entry[0], len(entry[1]), entry[1])


def rows_between(start, end):
    """Every audit row (both doctypes, with doctype and name) created in [start, end); None = open end. The SQL is fixed text, per doctype."""
    start, end = start or EARLIEST, end or LATEST
    out = []
    for r in frappe.db.sql("select name, {0} from `tabPARIS Audit Log` where creation >= %s and creation < %s".format(LOG_COLS), (start, end), as_dict=True):
        r["doctype"] = LOG
        out.append(r)
    for r in frappe.db.sql("select name, {0} from `tabPARIS Audit Log Access` where creation >= %s and creation < %s".format(ACCESS_COLS), (start, end), as_dict=True):
        r["doctype"] = ACCESS
        out.append(r)
    return out


def _sealed_names(since):
    """{(doctype, name) -> seal seq} for the seals made since `since` (all seals when None)."""
    seen = {}
    for s in frappe.db.sql("select seq, `rows` from `tabPARIS Audit Seal` where sealed_at >= %s", (since or EARLIEST,), as_dict=True):
        for dt, name, _h in json.loads(s["rows"] or "[]"):
            seen.setdefault((dt, name), []).append(s["seq"])
    return seen


def _sealed_earlier(r):
    """A row whose creation time lies in the future (written while the site's time zone was set ahead, then put back: review E RE-1) stays inside the sealing window
    after its seal has left it; such a row is looked up in every seal, so it is never sealed twice. Rows of normal time cost nothing here."""
    try:
        if get_datetime(r["creation"]) <= add_to_date(now_datetime(), hours=-WINDOW_HOURS):
            return False
    except Exception:  # noqa: BLE001
        return False
    if get_datetime(r["creation"]) <= now_datetime():
        return False
    return bool(frappe.db.sql("select seq from `tabPARIS Audit Seal` where `rows` like %s limit 1", (f'%"{r["name"]}"%',)))


def seal_pending(response=None, request=None, full=False):
    """Seal every committed audit row that no seal lists yet. Never waits for the lock; returns {"status": sealed|nothing|busy, ...}.
    Hooked to after_request (a request that logged something), to the five-minute cron, and to the nightly sweep (full=True)."""
    if not frappe.db.exists("DocType", SEAL):
        return {"status": "nothing", "reason": "no seal doctype yet"}
    if not getattr(frappe.local, "request", None):
        try:
            from paris_erp import emergency

            emergency.check_drift()           # D-066 (RD_E6): the sealer job also compares the protections with their expected values
        except Exception:  # noqa: BLE001
            frappe.log_error(title="paris_erp drift check in the sealer")
    got = frappe.db.sql("select get_lock(%s, 0)", (_lock_key(),))[0][0]
    if not got:
        return {"status": "busy"}
    try:
        frappe.db.commit()  # nosemgrep: end this request's read snapshot: the sealer must see every committed row
        last = frappe.db.sql("select seq, seal_hash from `tabPARIS Audit Seal` order by seq desc limit 1", as_dict=True)
        if last:
            hours = FULL_HOURS if full else WINDOW_HOURS
            cutoff = add_to_date(now_datetime(), hours=-hours)
            sealed = _sealed_names(cutoff)
            rows = [r for r in rows_between(cutoff, None) if (r["doctype"], r["name"]) not in sealed and not _sealed_earlier(r)]
            seq, prev = last[0]["seq"] + 1, last[0]["seal_hash"]
        else:
            rows, seq, prev = rows_between(None, None), 0, GENESIS_PREV
        if not rows and last:
            return {"status": "nothing"}
        entries = sorted(([r["doctype"], r["name"], r.get("row_hash") or content_hash(r["doctype"], r)] for r in rows), key=_order)
        # a row without a stored hash (a row from before WP1) is sealed with the hash of its content as it is now: the seal is what protects it from here on
        doc = frappe.get_doc({"doctype": SEAL, "seq": seq, "prev_hash": prev, "seal_hash": _seal_hash(prev, seq, entries), "rows": json.dumps(entries, ensure_ascii=False),
                              "sealed_at": now_datetime(), "row_count": len(entries)})
        doc.flags.paris_audit_seal = True
        doc.flags.ignore_permissions = True
        doc.insert()
        frappe.db.commit()  # nosemgrep: the sealer is outside every sale transaction and commits only the seal
        return {"status": "sealed", "seq": seq, "rows": len(entries)}
    except Exception:
        frappe.db.rollback()
        frappe.log_error(title="PARIS Audit Seal: sealing failed")
        return {"status": "error"}
    finally:
        frappe.db.sql("select release_lock(%s)", (_lock_key(),))


def after_request(response=None, request=None):
    """Seal after a request that wrote audit rows (audit_log.log marks the request); a request that wrote none costs nothing."""
    if getattr(frappe.local, "paris_audit_wrote", False):
        frappe.local.paris_audit_wrote = False
        seal_pending()


def nightly_sweep():
    """00:05: a full sweep (rows up to 48 hours old, whatever their transaction length), then verify the day that ended and publish its head."""
    seal_pending(full=True)
    day = add_to_date(getdate(), days=-1)
    result = verify_day(day, record=True)
    publish_head(day)
    return result


def verify_day(day=None, record=False):
    """Recompute every row hash of the day and every seal link; see the module docstring for the fields of the result."""
    day = getdate(day) if day else getdate()
    start, end = get_datetime(f"{day} 00:00:00"), add_to_date(get_datetime(f"{day} 00:00:00"), days=1)
    seals = frappe.db.sql("select seq, prev_hash, seal_hash, `rows`, row_count, sealed_at from `tabPARIS Audit Seal` order by seq", as_dict=True)
    chain = []
    prev, expect = GENESIS_PREV, 0
    for s in seals:
        rows = json.loads(s["rows"] or "[]")
        if s["seq"] != expect:
            chain.append(f"seal {expect} is missing (found {s['seq']})")
            expect = s["seq"]
        if s["prev_hash"] != prev:
            chain.append(f"seal {s['seq']} does not link to the seal before it")
        if s["seal_hash"] != _seal_hash(s["prev_hash"], s["seq"], rows):
            chain.append(f"seal {s['seq']} was edited")
        if s["row_count"] != len(rows):
            chain.append(f"seal {s['seq']} row count differs from its list")
        prev, expect = s["seal_hash"], s["seq"] + 1
    listed = {}
    for s in seals:
        if s["sealed_at"] and get_datetime(s["sealed_at"]) >= start:
            for dt, name, h in json.loads(s["rows"] or "[]"):
                listed.setdefault((dt, name), []).append((s["seq"], h))
    bad, missing, unsealed, double, pending = [], [], [], [], []
    current = {}
    for r in rows_between(start, end):
        key = (r["doctype"], r["name"])
        current[key] = True
        h = content_hash(r["doctype"], r)
        seen = listed.get(key, [])
        if not seen:
            (pending if get_datetime(r["creation"]) > add_to_date(now_datetime(), minutes=-UNSEALED_GRACE_MINUTES) else unsealed).append(r["name"])
            if r.get("row_hash") and r["row_hash"] != h:
                bad.append(r["name"])
            continue
        if len(seen) > 1:
            double.append(r["name"])
        if h != seen[0][1] or (r.get("row_hash") and r["row_hash"] != h):
            bad.append(r["name"])
    for key, seen in listed.items():
        if key not in current and frappe.db.get_value(key[0], key[1], "name") is None:       # listed by a seal made today, and gone
            missing.append(key[1])
    ok = not (bad or missing or unsealed or double or chain)
    out = {"ok": ok, "day": str(day), "rows": len(current), "seals": len(seals), "bad_hash": sorted(set(bad)), "missing": sorted(set(missing)),
           "unsealed": sorted(set(unsealed)), "double": sorted(set(double)), "chain": chain, "pending": len(pending)}
    if record:
        from paris_erp import audit_log

        audit_log.log("chain_check", LOG, str(day), reason="daily chain verification", branch="(audit chain)",
                      outcome="allowed" if ok else "error", sensitivity="owner" if not ok else "normal", details=dict(out, before={"day": str(day)}, after={"ok": ok}))
        frappe.db.commit()  # nosemgrep: the verification result is a record of its own
    return out


def head_file():
    return frappe.get_site_path("private", "paris-audit-heads.jsonl")


def publish_head(day=None):
    """The day's head for off-box storage: row count, the last seal's hash and its sequence number. This is the stub channel of the plan
    (no mail / WhatsApp channel exists before WP8): one JSON line appended to the site's private file, which the CI workflow uploads as
    artifact paris-audit-heads. A restored older backup shows as a head that does not continue the last published one."""
    day = getdate(day) if day else getdate()
    last = frappe.db.sql("select seq, seal_hash from `tabPARIS Audit Seal` order by seq desc limit 1", as_dict=True)
    start = get_datetime(f"{day} 00:00:00")
    rows = len(rows_between(start, add_to_date(start, days=1)))
    head = {"day": str(day), "row_count": int(rows), "seq": last[0]["seq"] if last else None, "last_seal_hash": last[0]["seal_hash"] if last else None,
            "published_at": str(now_datetime()), "site": frappe.local.site}
    with open(head_file(), "a", encoding="utf-8") as f:
        f.write(json.dumps(head, ensure_ascii=False) + "\n")
    return head
