"""Diagnostic only (no expectation): for every row the day's chain verification reports as sealed twice ("double"), print its event, creation, logged_at and the
seals that list it (seq, sealed_at). Used by the workflow before review D (RD_E4 investigation, review E RE-1 follow-up)."""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from d041_fixtures import bench, bench_json, sql  # noqa: E402

v = bench_json("paris_erp.audit_chain.verify_day")
print(f"INFO paris_a2 chain_diag now {bench('frappe.utils.now')} ok {v.get('ok') if isinstance(v, dict) else v}")
for n in (v.get("double") or []) if isinstance(v, dict) else []:
    r = (sql("select name, event, creation, logged_at, user, reason from `tabPARIS Audit Log` where name=%s", [n]) or [{}])[0]
    seals = [(s.get("seq"), str(s.get("sealed_at"))) for s in sql("select seq, sealed_at from `tabPARIS Audit Seal` where `rows` like %s order by seq", [f'%"{n}"%'])]
    print("INFO paris_a2 chain_diag double " + json.dumps({"row": {k: str(r.get(k))[:120] for k in ("name", "event", "creation", "logged_at", "user", "reason")}, "seals": seals}))
