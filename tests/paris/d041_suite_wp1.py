"""D-041 WP1 (docs/PARIS_ACCESS_IMPLEMENTATION_PLAN.md): audit-log fields, row hash, seals (hash chain), head publication.
CHECK ids follow the plan's test table: AU-01 (fields), AU-08 (chain verifies), AU-09 (row edited by SQL), AU-10 (row deleted by SQL),
AU-11 (forged insert), AU-12 (rename), plus the seal doctype, the genesis seal, the head file and the secret mask.
Every tamper is repaired in the same test (the row is restored exactly) so that later steps see a clean chain."""
import json
import pathlib
import re
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import Report  # noqa: E402
from d041_fixtures import audit_rows, bench, bench_json, sql  # noqa: E402
from erp_api import S, URL  # noqa: E402

R = Report("paris_d041_wp1")
LOG = "PARIS Audit Log"
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def info(msg):
    print(f"INFO paris_d041_wp1 {msg}", flush=True)


def today():
    return bench("frappe.utils.today")


def seal_all():
    return bench_json("paris_erp.audit_chain.seal_pending", kwargs={"full": True})


def verify():
    return bench_json("paris_erp.audit_chain.verify_day", args=[today()])


def probe_row(tag):
    """One server-written row through bench (the same code path as every audit write)."""
    bench("paris_erp.audit_log.log", kwargs={"event": "wp1_probe", "reference_doctype": None, "reference_name": None, "reason": f"TEST WP1 probe {tag}"})
    return (audit_rows(event="wp1_probe", reason=f"TEST WP1 probe {tag}") or [{}])[0]


def au_01():
    """AU-01: a row written by a web request carries the new fields (actor, auth_method, route, ip, request_id, sensitivity, outcome, row_hash)."""
    tag = time.strftime("%H%M%S")
    before = {r["name"] for r in audit_rows(user="Administrator")}
    cur = S.get(f"{URL}/api/resource/PARIS Settings/PARIS Settings", timeout=60).json()["data"].get("setup_load_mode") or 0
    r1 = S.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", json={"setup_load_mode": 0 if cur else 1, "limit_change_reason": f"TEST WP1 AU-01 fixture {tag}"}, timeout=120)
    row = {}
    for _ in range(10):
        new = [r for r in audit_rows(user="Administrator") if r["name"] not in before and str(r.get("route") or "").startswith("PUT /api/resource/PARIS Settings")]
        if new:
            row = new[0]
            break
        time.sleep(2)
    if r1.status_code < 400:      # the toggle was allowed: put it back
        S.put(f"{URL}/api/resource/PARIS Settings/PARIS Settings", json={"setup_load_mode": cur, "limit_change_reason": f"TEST WP1 AU-01 fixture restored {tag}"}, timeout=120)
    info(f"AU-01 request status {r1.status_code}; row {json.dumps({k: row.get(k) for k in ('name', 'event', 'actor', 'auth_method', 'route', 'ip', 'request_id', 'sensitivity', 'outcome', 'row_hash')}, default=str)}")
    got = {"a row was written by the request": bool(row), "actor": row.get("actor"), "auth_method": row.get("auth_method"),
           "route starts with the method and path": str(row.get("route") or "").startswith("PUT /api/resource/PARIS Settings"),
           "ip is filled": bool(row.get("ip")), "request_id is filled": bool(row.get("request_id")),
           "sensitivity is one of the three": row.get("sensitivity") in ("owner", "sensitive", "normal"),
           "outcome is filled": row.get("outcome") in ("allowed", "refused", "would_refuse", "error"),
           "row_hash is a sha256": bool(HEX64.match(row.get("row_hash") or ""))}
    R.check("AU01_a_web_request_row_has_the_new_fields", got, {"a row was written by the request": True, "actor": "Administrator", "auth_method": "cookie",
            "route starts with the method and path": True, "ip is filled": True, "request_id is filled": True, "sensitivity is one of the three": True,
            "outcome is filled": True, "row_hash is a sha256": True})
    b = probe_row(tag)
    R.check("AU01b_a_bench_row_says_bench", {"auth_method": b.get("auth_method"), "route": b.get("route"), "row_hash": bool(HEX64.match(b.get("row_hash") or ""))},
            {"auth_method": "bench", "route": "bench", "row_hash": True})


def schema():
    meta = sql("select allow_import, allow_rename, track_changes from tabDocType where name = %s", [LOG])
    R.check("AU03_log_doctype_is_not_importable_renamable_or_tracked", meta[0] if meta else meta, {"allow_import": 0, "allow_rename": 0, "track_changes": 0})
    cols = {c["Field"] for c in sql("show columns from `tabPARIS Audit Log`")}
    want = {"actor", "acting_as", "auth_method", "route", "target_doctype", "target_name", "target_user", "sensitivity", "outcome", "rule", "derived_from", "ip", "request_id", "row_hash"}
    R.check("AU02_new_columns_exist", sorted(want - cols), [])
    acols = {c["Field"] for c in sql("show columns from `tabPARIS Audit Log Access`")}
    R.check("AU02b_new_columns_exist_on_the_access_log", sorted((want - {"rule", "derived_from"}) - acols), [])


def au_08():
    s = seal_all()
    v = verify()
    info(f"AU-08 seal {s}; verify {json.dumps({k: (x[:12] if isinstance(x, list) else x) for k, x in v.items()}, default=str)}")
    for name in (v.get("bad_hash") or [])[:5]:
        info(f"AU-08 bad row {name}: {json.dumps(sql('select * from `tabPARIS Audit Log` where name = %s', [name]), default=str)[:1500]}")
    R.check("AU08_the_chain_verifies_on_a_clean_day", {"ok": v.get("ok"), "bad_hash": v.get("bad_hash"), "missing": v.get("missing"), "unsealed": v.get("unsealed"),
                                                        "double": v.get("double"), "chain": v.get("chain")},
            {"ok": True, "bad_hash": [], "missing": [], "unsealed": [], "double": [], "chain": []})
    seal0 = sql("select seq, prev_hash from `tabPARIS Audit Seal` where seq = 0")
    R.check("AU08b_genesis_seal_exists", seal0, [{"seq": 0, "prev_hash": "0" * 64}])


def au_09():
    tag = time.strftime("%H%M%S") + "b"
    row = probe_row(tag)
    seal_all()
    name = row.get("name")
    orig = row.get("reason")
    sql("update `tabPARIS Audit Log` set reason = %s where name = %s", ["tampered by SQL", name])
    v = verify()
    sql("update `tabPARIS Audit Log` set reason = %s where name = %s", [orig, name])
    v2 = verify()
    R.check("AU09_an_sql_edit_of_one_row_is_detected", {"detected": v.get("ok") is False and name in (v.get("bad_hash") or []), "repaired_chain_verifies": v2.get("ok")},
            {"detected": True, "repaired_chain_verifies": True})


def au_10():
    tag = time.strftime("%H%M%S") + "c"
    row = probe_row(tag)
    seal_all()
    name = row.get("name")
    full = sql("select * from `tabPARIS Audit Log` where name = %s", [name])[0]
    sql("delete from `tabPARIS Audit Log` where name = %s", [name])
    v = verify()
    cols = list(full)
    sql("insert into `tabPARIS Audit Log` (" + ",".join(f"`{c}`" for c in cols) + ") values (" + ",".join(["%s"] * len(cols)) + ")", [full[c] for c in cols])
    v2 = verify()
    R.check("AU10_a_deleted_row_is_detected", {"detected": v.get("ok") is False and name in (v.get("missing") or []), "restored_chain_verifies": v2.get("ok")},
            {"detected": True, "restored_chain_verifies": True})


def au_11_12():
    tag = time.strftime("%H%M%S") + "d"
    payload = {"doctype": LOG, "event": "forged", "user": "Administrator", "reason": f"TEST WP1 forged {tag}", "row_hash": "0" * 64, "flags": {"paris_audit_log": True}}
    codes = {"REST insert": S.post(f"{URL}/api/resource/{LOG}", json=payload, timeout=60).status_code,
             "client.insert": S.post(f"{URL}/api/method/frappe.client.insert", data={"doc": json.dumps(payload)}, timeout=60).status_code,
             "Data Import": S.post(f"{URL}/api/resource/Data Import", json={"reference_doctype": LOG, "import_type": "Insert New Records"}, timeout=60).status_code}
    made = audit_rows(reason=f"TEST WP1 forged {tag}")
    R.check("AU11_a_forged_insert_is_refused", {"statuses_all_refused": all(c >= 400 for c in codes.values()), "rows_created": len(made)}, {"statuses_all_refused": True, "rows_created": 0})
    info(f"AU-11 statuses {codes}")
    row = probe_row(tag)
    name = row.get("name")
    new = name + "-X"
    rn = S.post(f"{URL}/api/method/frappe.client.rename_doc", data={"doctype": LOG, "old_name": name, "new_name": new}, timeout=60)
    rn2 = S.post(f"{URL}/api/method/frappe.model.rename_doc.update_document_title", data={"doctype": LOG, "docname": name, "new_name": new, "title": "x"}, timeout=60)
    after = {"old name still there": len(sql("select name from `tabPARIS Audit Log` where name = %s", [name])), "new name exists": len(sql("select name from `tabPARIS Audit Log` where name = %s", [new]))}
    R.check("AU12_a_rename_of_a_log_row_is_refused", {"rename_doc": rn.status_code >= 400, "update_document_title": rn2.status_code >= 400, **after},
            {"rename_doc": True, "update_document_title": True, "old name still there": 1, "new name exists": 0})


def seals_are_insert_only():
    seal = (sql("select name from `tabPARIS Audit Seal` order by seq desc limit 1") or [{}])[0].get("name")
    t = {"a seal exists": bool(seal)}
    if seal:
        t["REST update refused"] = S.put(f"{URL}/api/resource/PARIS Audit Seal/{seal}", json={"row_count": 999}, timeout=60).status_code >= 400
        t["REST delete refused"] = S.delete(f"{URL}/api/resource/PARIS Audit Seal/{seal}", timeout=60).status_code >= 400
        t["REST insert refused"] = S.post(f"{URL}/api/resource/PARIS Audit Seal", json={"seq": 999999, "prev_hash": "0", "seal_hash": "0", "rows": "[]"}, timeout=60).status_code >= 400
        t["row_count unchanged"] = sql("select row_count from `tabPARIS Audit Seal` where name = %s", [seal])[0]["row_count"] != 999
    R.check("SEAL01_seals_are_insert_only", t, {"a seal exists": True, "REST update refused": True, "REST delete refused": True, "REST insert refused": True, "row_count unchanged": True})


def head_and_mask():
    h = bench_json("paris_erp.audit_chain.publish_head", args=[today()])
    last = (sql("select seq, seal_hash from `tabPARIS Audit Seal` order by seq desc limit 1") or [{}])[0]
    info(f"head {h}; last seal {last}")
    R.check("AU05a_the_published_head_is_the_last_seal", {"seq": h.get("seq"), "last_seal_hash": h.get("last_seal_hash"), "day": h.get("day"), "row_count_is_a_number": isinstance(h.get("row_count"), int)},
            {"seq": last.get("seq"), "last_seal_hash": last.get("seal_hash"), "day": today(), "row_count_is_a_number": True})
    out = bench_json("paris_erp.audit_log.mask", args=[{"a": 1, "new_password": "hunter2", "before": {"api_secret": "xyz", "ok": "fine"}, "rows": [{"reset_password_key": "k", "n": 2}]}])
    R.check("MASK01_secrets_are_masked", out, {"a": 1, "new_password": "(secret)", "before": {"api_secret": "(secret)", "ok": "fine"}, "rows": [{"reset_password_key": "(secret)", "n": 2}]})


def main():
    for fn in (schema, au_01, au_08, au_09, au_10, au_11_12, seals_are_insert_only, head_and_mask):
        try:
            fn()
        except Exception as e:  # noqa: BLE001 - any error is a FAIL of that test
            R.check(fn.__name__, f"error: {' '.join(str(e).split())[:400]}", "no error")
    R.not_tested("AU04_AU05_AU13_AU14_AU15x_digest_backup_cases", "the digest section and the off-box comparison are WP9; the head file itself is checked in AU05a")
    R.finish("paris_d041_wp1.json")


if __name__ == "__main__":
    main()
