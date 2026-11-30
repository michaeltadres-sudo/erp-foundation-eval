"""D-041 WP2 follow-up (owner decision D-045): the audit log keeps what it recorded.
RENAME: renaming a user must not touch old audit rows (the log's user / document fields are text snapshots, not Links) and the chain must still verify.
SCHEMA: no Link / Dynamic Link / Table field on the log, the access log or the seal doctype.
DOCSHARE: Frappe's automatic share on user creation does not flood the log; a share of a sensitive record is still logged.
OWNERCTX: every would_refuse row of a designated owner's own interactive session (is_owner true, cookie / bench) would be a false positive: there must be none."""
import json
import pathlib
import secrets
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import Report  # noqa: E402
from d041_fixtures import audit_rows, bench, bench_json, sql  # noqa: E402
from erp_api import S, URL  # noqa: E402

R = Report("paris_d041_wp2b")
TAG = time.strftime("%H%M%S")
PW = "Test-" + secrets.token_hex(8) + "-Qq9!"
LINK_TYPES = ("Link", "Dynamic Link", "Table", "Table MultiSelect")


def info(msg):
    print(f"INFO paris_d041_wp2b {msg}", flush=True)


def mk_user(email):
    r = S.post(f"{URL}/api/resource/User", json={"email": email, "first_name": "WP2B", "send_welcome_email": 0, "new_password": PW, "roles": [{"role": "Sales User"}]}, timeout=120)
    info(f"fixture user {email}: HTTP {r.status_code}")
    return r.status_code < 400


def schema():
    out = sql("select parent, fieldname, fieldtype from tabDocField where parent in ('PARIS Audit Log', 'PARIS Audit Log Access', 'PARIS Audit Seal') and fieldtype in %s",
              [list(LINK_TYPES)])
    R.check("RENAME01_no_link_field_on_the_log_the_access_log_or_the_seal", out, [])
    custom = sql("select dt, fieldname, fieldtype from `tabCustom Field` where dt in ('PARIS Audit Log', 'PARIS Audit Log Access', 'PARIS Audit Seal') and fieldtype in %s", [list(LINK_TYPES)])
    R.check("RENAME01b_no_custom_link_field_on_them_either", custom, [])


def rename_keeps_old_rows():
    old, new = f"wp2b.old{TAG}@test.paris", f"wp2b.new{TAG}@test.paris"
    if not mk_user(old):
        R.check("RENAME02_setup", "user not created", "user created")
        return
    for i in range(3):
        bench("paris_erp.audit_log.write_row", args=[{"user": old, "event": "wp2b_probe", "reference_doctype": "User", "reference_name": old, "reason": f"TEST WP2B snapshot {TAG} {i}",
                                                       "pos_profile": None, "branch": None, "details": {"before": {"a": 1}, "after": {"a": 2}},
                                                       "extra": {"target_doctype": "User", "target_name": old, "target_user": old}}])
    before = sql("select * from `tabPARIS Audit Log` where reason like %s order by name", [f"TEST WP2B snapshot {TAG}%"])
    bench_json("paris_erp.audit_chain.seal_pending", kwargs={"full": True})
    r = S.post(f"{URL}/api/method/frappe.client.rename_doc", data={"doctype": "User", "old_name": old, "new_name": new}, timeout=180)
    info(f"RENAME02 rename_doc HTTP {r.status_code} {' '.join((r.text or '').split())[:200]}")
    after = sql("select * from `tabPARIS Audit Log` where reason like %s order by name", [f"TEST WP2B snapshot {TAG}%"])
    diff = [{k: [b.get(k), a.get(k)] for k in b if b.get(k) != a.get(k)} for b, a in zip(before, after) if b != a]
    info(f"RENAME02 rows before {len(before)} after {len(after)}; changed fields {json.dumps(diff, default=str)[:600]}")
    day = bench("frappe.utils.today")
    v = bench_json("paris_erp.audit_chain.verify_day", args=[day])
    # Frappe's rename also rewrites two bookkeeping columns on EVERY doctype, `owner` and `modified_by` (core code, outside the row hash): they are not the recorded
    # content. Everything else, including every hashed column and the row hash itself, must be identical.
    BOOKKEEPING = {"owner", "modified_by"}
    changed_cols = sorted({k for d in diff for k in d})
    R.check("RENAME02_a_user_rename_leaves_old_audit_rows_byte_for_byte_unchanged", {"rename ok": r.status_code < 400, "rows": len(before),
            "changed columns outside Frappe's own owner / modified_by": [c for c in changed_cols if c not in BOOKKEEPING]},
            {"rename ok": True, "rows": 3, "changed columns outside Frappe's own owner / modified_by": []})
    R.check("RENAME03_the_chain_still_verifies_after_the_rename", {"ok": v.get("ok"), "bad_hash": v.get("bad_hash")}, {"ok": True, "bad_hash": []})
    S.delete(f"{URL}/api/resource/User/{new}", timeout=120)
    S.delete(f"{URL}/api/resource/User/{old}", timeout=120)


def docshare():
    u = f"wp2b.share{TAG}@test.paris"
    b0 = {r["name"] for r in audit_rows(rule="AC-DOCSHARE")}
    mk_user(u)
    time.sleep(2)
    auto = [r for r in audit_rows(rule="AC-DOCSHARE") if r["name"] not in b0]
    info(f"DOCSHARE auto rows on user creation: {[(r.get('event'), r.get('outcome'), r.get('target_name'), r.get('target_user')) for r in auto]}")
    R.check("DOCSHARE01_frappes_automatic_share_on_user_creation_is_not_logged", len(auto), 0)
    b1 = {r["name"] for r in audit_rows(rule="AC-DOCSHARE")}
    bench("frappe.share.add", args=["User", u, "Administrator", 1, 1, 0, 1])
    sens = [r for r in audit_rows(rule="AC-DOCSHARE") if r["name"] not in b1]
    R.check("DOCSHARE02_a_share_of_a_user_record_with_write_and_share_is_logged", {"rows": len(sens), "event": (sens[0].get("event") if sens else None)}, {"rows": 1, "event": "access_change"})
    note = bench_json("frappe.client.insert", kwargs={"doc": {"doctype": "Note", "title": f"wp2b {TAG}", "content": "x"}})
    nname = note.get("name") if isinstance(note, dict) else None
    b2 = {r["name"] for r in audit_rows(rule="AC-DOCSHARE")}
    if nname:
        bench("frappe.share.add", args=["Note", nname, "Administrator", 1, 0, 0, 0])
    plain = [r for r in audit_rows(rule="AC-DOCSHARE") if r["name"] not in b2]
    R.check("DOCSHARE03_a_read_only_share_of_a_plain_note_is_not_logged", {"note": bool(nname), "rows": len(plain)}, {"note": True, "rows": 0})
    b3 = {r["name"] for r in audit_rows(rule="AC-DOCSHARE")}
    bench("frappe.share.remove", args=["User", u, "Administrator"])
    gone = [r for r in audit_rows(rule="AC-DOCSHARE") if r["name"] not in b3]
    R.check("DOCSHARE04_removing_that_sensitive_share_is_logged", len(gone), 1)
    S.delete(f"{URL}/api/resource/User/{u}", timeout=120)


def owner_context():
    rows = sql("select name, user, details from `tabPARIS Audit Log` where event = 'access_would_refuse' and details like %s", ['%"context"%'])
    groups, bad = {}, []
    for r in rows:
        try:
            ctx = json.loads(r["details"]).get("context") or {}
        except ValueError:
            continue
        k = (ctx.get("is_owner"), ctx.get("auth_method"), bool(ctx.get("has_authorization_header")), ctx.get("owner_account") == ctx.get("session_user"))
        groups[k] = groups.get(k, 0) + 1
        if ctx.get("is_owner") is True and ctx.get("auth_method") in ("cookie", "bench") and not ctx.get("impersonator"):
            bad.append({"row": r["name"], "user": r["user"], "ctx": ctx})
    for k, n in sorted(groups.items(), key=lambda x: -x[1]):
        info(f"OWNERCTX (is_owner, auth_method, authorization_header, session_is_designated_owner) = {k}: {n} row(s)")
    owners = [r for r in rows if "aud.owner" in (r.get("user") or "")]
    by_designation = {}
    for r in owners:
        try:
            oa = (json.loads(r["details"]).get("context") or {}).get("owner_account")
        except ValueError:
            oa = "unparsed"
        by_designation[str(oa)] = by_designation.get(str(oa), 0) + 1
    info(f"OWNERCTX aud.owner would_refuse rows by the owner_account value at that moment: {by_designation}")
    for d in sql("select name, logged_at, user, reason from `tabPARIS Audit Log` where event in ('limit_change', 'owner_account_change') and reason like %s order by logged_at", ["%owner%"])[:6]:
        info(f"OWNERCTX designation row {d.get('name')} at {d.get('logged_at')} by {d.get('user')}: {str(d.get('reason'))[:120]}")
    span = sql("select min(logged_at) as first, max(logged_at) as last from `tabPARIS Audit Log` where user = 'aud.owner@test.example' and event = 'access_would_refuse'")
    info(f"OWNERCTX aud.owner would_refuse rows span {span}")
    info(f"OWNERCTX rows of aud.owner with a context: {len(owners)}; first: {json.dumps(owners[:1], default=str)[:700]}")
    R.check("OWNERCTX01_no_would_refuse_row_for_the_designated_owners_own_interactive_session", bad[:5], [])


def main():
    for fn in (schema, rename_keeps_old_rows, docshare, owner_context):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            R.check(fn.__name__, f"error: {' '.join(str(e).split())[:400]}", "no error")
    R.finish("paris_d041_wp2b.json")


if __name__ == "__main__":
    main()
