"""Concurrency tests for the paris_erp cash difference, across branches (TEST data only; throwaway CI instance).
Branches: BR1 (TEST-WH-BR1) and BR2 (TEST-WH-BR2), each with its own TEST user, POS Profile and session; a third
profile on TEST-WH-MAIN stands for cashier work that must not be held up.
  CC0  the index on `tabPOS Closing Entry`.`pos_opening_entry` exists
  CC1  BR1 and BR2 closings submitted at the same moment both succeed
  CC2  exactly one cash difference Journal Entry per closing
  CC3  no lost entry: exact ledger rows and both links for each closing
  CC4  while a separate DB connection holds BR1's opening and closing rows (SELECT ... FOR UPDATE by primary key,
       then SLEEP 10 s), BR2's closing finishes in under 3 s; no deadlock error anywhere
  CC5  a sale and a cash move on the third profile succeed while both closings run
  CC6  a failing closing (tampered expected amount) next to a good one: no JE and the opening stays Open for the
       failing one, one JE for the good one; then the corrected retry posts exactly one JE
  CC7  the index patch is idempotent and survives `bench migrate`
Run from the repository root after the integration job has started ERPNext (needs docker compose access)."""
import pathlib
import secrets
import subprocess
import sys
import threading
import time

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import paris_cash_diff as H  # noqa: E402  (helpers only; its tests run under __main__)
from common import Report  # noqa: E402
from erp_api import URL, get_doc, get_list  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
COMPOSE = ["docker", "compose", "-f", str(ROOT / "frappe_docker/pwd.yml")]
R = Report("paris_cc")
# Least-privilege cashiers (as PR #1's CD11 and the audit): owner decision D-026 #5 refuses an accountant role (Accounts
# User) to a user listed on a POS Profile, so the branch users here no longer hold it.
ROLES = H.CASHIER_ROLES
BR = {  # profile: (warehouse, user)
    "TEST PARIS CC BR1": ("TEST-WH-BR1", "paris.cc.br1@test.example"),
    "TEST PARIS CC BR2": ("TEST-WH-BR2", "paris.cc.br2@test.example"),
    "TEST PARIS CC OPS": ("TEST-WH-MAIN", "paris.cc.ops@test.example"),
}
P1, P2, P3 = list(BR)
# review 11 CC6a: the error TYPE / text MariaDB and Frappe give, never bare numbers (1213 / 1205 also occur in timestamps and amounts)
DEADLOCK = ("querydeadlockerror", "deadlock found", "lock wait timeout exceeded", "querytimeouterror")


def db(sql, timeout=120):
    """Run SQL through the site's own mariadb console in the backend container."""
    r = subprocess.run(COMPOSE + ["exec", "-T", "backend", "bench", "--site", "frontend", "mariadb", "--batch", "--skip-column-names"],
                       input=sql, capture_output=True, text=True, timeout=timeout, cwd=ROOT)
    return r.returncode, (r.stdout + r.stderr).strip()


def index_count():
    rc, out = db("SELECT COUNT(*) FROM information_schema.statistics WHERE table_schema=DATABASE() "
                 "AND table_name='tabPOS Closing Entry' AND column_name='pos_opening_entry';")
    return int(out.split()[-1]) if rc == 0 and out.split() and out.split()[-1].isdigit() else f"error: {out[:200]}"


def login(user, pw):
    s = requests.Session()
    s.post(URL + "/api/method/login", data={"usr": user, "pwd": pw}, timeout=60).raise_for_status()
    return s


REASON_OUT = "TEST CC Petty Cash"


def setup():
    H.ensure_cashier_role()
    if not get_list("PARIS Cash Move Reason", ["name"], {"name": REASON_OUT}):
        H.insert_as(H.S, {"doctype": "PARIS Cash Move Reason", "reason_name": REASON_OUT, "company": H.COMPANY,
                          "account": H.ensure_ledger("TEST Cash In Out", "Indirect Expenses"), "direction": "Out", "enabled": 1})
    sess = {}
    for prof, (wh, user) in BR.items():
        pw = "T" + secrets.token_hex(10)
        if get_list("User", ["name"], {"name": user}):
            H.put(f"User/{user}", {"new_password": pw, "roles": [{"role": r} for r in ROLES]})
        else:
            H.insert_as(H.S, {"doctype": "User", "email": user, "first_name": "TEST", "last_name": prof[-3:], "send_welcome_email": 0,
                              "new_password": pw, "roles": [{"role": r} for r in ROLES]})
        H.ensure_profile(prof, wh, user=user)
        H.ensure_closed(user)
        sess[prof] = login(user, pw)
        H.ADMIN_FOR[id(sess[prof])] = H.admin_session()     # D-026 #2: the closings are submitted as the logged exception
    H.set_account(H.DIFF_ACC)
    H.set_feature(True)
    return sess


def open_and_sell(prof, sess, modes=("Cash",)):
    wh, user = BR[prof]
    op = H.open_session(prof, user=user, sess=sess[prof])
    for m in modes:
        H.sell(prof, wh, m, sess=sess[prof])
    return op


def timed_submit(doc, s):
    t = time.monotonic()
    ok, res = H.submit_closing(doc, s)
    return ok, res, round(time.monotonic() - t, 2)


def _error_texts(x):
    """Only the error of a request that FAILED: a (ok, result, seconds) tuple with ok False; a succeeded request's document is not searched."""
    if isinstance(x, tuple) and len(x) == 3 and isinstance(x[0], bool):
        return [] if x[0] else [x[1]]
    if isinstance(x, list):
        return [e for i in x for e in _error_texts(i)]
    if isinstance(x, dict) or x is None:
        return []
    return [x]


def has_deadlock(texts):
    return any(any(k in str(t).lower() for k in DEADLOCK) for t in _error_texts(list(texts)))


def je_state(closing):
    jes = [j["name"] for j in H.linked_jes(closing, 1)]
    back = get_doc("POS Closing Entry", closing).get("paris_cash_difference_je")
    return jes, (H.gl_set(jes[0]) if len(jes) == 1 else []), (len(jes) == 1 and back == jes[0])


def run(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - any error is a FAIL of that test
        R.check(name, f"error: {' '.join(str(e).split())[:400]}", "no error")


def main(sess):
    R.check("CC0_closing_opening_index_present", index_count(), 1)
    state = {}

    def cc1_2_3_5():
        op1, op2 = open_and_sell(P1, sess), open_and_sell(P2, sess)
        op3 = open_and_sell(P3, sess)   # the third shift stays open while the closings run
        d1 = H.closing_doc(op1, sess=sess[P1], counted={"Cash": -20})[0]
        d2 = H.closing_doc(op2, sess=sess[P2], counted={"Cash": 15})[0]
        def cash_move():
            # the cashier's own cash out, through the PARIS cashier API (a least-privilege cashier has no Journal Entry right)
            return H.call_as(sess[P3], "paris_erp.api.pos.cash_move", pos_profile=P3, direction="out", amount=50, reason=REASON_OUT)["journal_entry"]
        jobs = [lambda: timed_submit(d1, sess[P1]), lambda: timed_submit(d2, sess[P2]),
                lambda: H.sell(P3, BR[P3][0], "Cash", sess=sess[P3]), cash_move]
        t0 = time.monotonic()
        out = H.concurrently(4, lambda i: jobs[i]())
        print(f"INFO paris_cc CC1 results after {round(time.monotonic() - t0, 2)} s: "
              f"{[o if not isinstance(o, tuple) else (o[0], o[1]['name'] if o[0] else o[1][:200], o[2]) for o in out]}", flush=True)
        (ok1, c1, s1), (ok2, c2, s2) = out[0], out[1]
        R.check("CC1_both_branches_close_at_once", {"BR1": ok1, "BR2": ok2, "deadlock": has_deadlock(out)}, {"BR1": True, "BR2": True, "deadlock": False})
        print(f"INFO paris_cc CC1 seconds: BR1={s1} BR2={s2}", flush=True)
        if ok1 and ok2:
            j1, g1, l1 = je_state(c1["name"])
            j2, g2, l2 = je_state(c2["name"])
            R.check("CC2_one_je_per_closing", (len(j1), len(j2)), (1, 1))
            R.check("CC3_no_lost_je_exact_gl_and_links", {"BR1": (g1, l1), "BR2": (g2, l2)},
                    {"BR1": (H.shortage(20), True), "BR2": (sorted([(H.ACC["Cash"], 15.0, 0.0), (H.DIFF_ACC, 0.0, 15.0)]), True)})
            state["c1"] = c1["name"]
        else:
            R.check("CC2_one_je_per_closing", "a closing failed", "both closed")
            R.check("CC3_no_lost_je_exact_gl_and_links", "a closing failed", "both closed")
        sale_ok = isinstance(out[2], (int, float))
        move_ok = isinstance(out[3], str) and get_doc("Journal Entry", out[3])["docstatus"] == 1
        R.check("CC5_cashier_ops_unaffected", {"sale": sale_ok, "cash_move": move_ok, "ops_session": get_doc("POS Opening Entry", op3["name"])["status"]},
                {"sale": True, "cash_move": True, "ops_session": "Open"})
        H.ensure_closed(BR[P3][1])

    def cc4():
        # BR1: an earlier submitted closing (state["c1"]) and a new open session whose closing is "in progress".
        op1 = open_and_sell(P1, sess)
        op2 = open_and_sell(P2, sess)
        d2 = H.closing_doc(op2, sess=sess[P2], counted={"Cash": -20})[0]
        holder_sql = (f"SET SESSION innodb_lock_wait_timeout=60; START TRANSACTION;\n"
                      f"SELECT name FROM `tabPOS Opening Entry` WHERE name='{op1['name']}' FOR UPDATE;\n"
                      f"SELECT name FROM `tabPOS Closing Entry` WHERE name='{state['c1']}' FOR UPDATE;\n"
                      f"SELECT 'LOCKED', NOW(6);\nSELECT SLEEP(10);\nSELECT 'RELEASED', NOW(6);\nCOMMIT;\n")
        held = {}

        def holder():
            t = time.monotonic()
            held["rc"], held["out"] = db(holder_sql, timeout=90)
            held["seconds"] = round(time.monotonic() - t, 2)
        th = threading.Thread(target=holder)
        th.start()
        time.sleep(3)   # the console needs about a second to connect and take the locks; LOCKED is checked afterwards
        ok2, c2, s2 = timed_submit(d2, sess[P2])
        th.join()
        print(f"INFO paris_cc CC4 holder (rc={held.get('rc')}, {held.get('seconds')} s): {' | '.join(held.get('out', '').splitlines())[:400]}", flush=True)
        print(f"INFO paris_cc CC4 BR2 closing while BR1's rows were locked: ok={ok2} seconds={s2} "
              f"{c2['name'] if ok2 else c2[:300]}", flush=True)
        jes = je_state(c2["name"])[0] if ok2 else []
        R.check("CC4_no_waiting_behind_other_branch", {"holder_locked": "LOCKED" in held.get("out", ""), "BR2_closed": ok2,
                                                       "BR2_under_3s": s2 < 3, "BR2_jes": len(jes),
                                                       "deadlock": has_deadlock([held.get("out"), c2])},
                {"holder_locked": True, "BR2_closed": True, "BR2_under_3s": True, "BR2_jes": 1, "deadlock": False})
        H.ensure_closed(BR[P1][1])

    def cc6():
        before = H.all_je_count()
        op1, op2 = open_and_sell(P1, sess), open_and_sell(P2, sess)
        bad = H.closing_doc(op1, sess=sess[P1], counted={"Cash": -20}, expected_bump={"Cash": 100})[0]
        good = H.closing_doc(op2, sess=sess[P2], counted={"Cash": -20})[0]
        out = H.concurrently(2, lambda i: timed_submit([bad, good][i], sess[[P1, P2][i]]))
        (okb, rb, _), (okg, rg, _) = out
        print(f"INFO paris_cc CC6 bad: {'submitted' if okb else ' '.join(rb.split())[:200]} | good: {rg['name'] if okg else rg[:200]}", flush=True)
        good_jes = je_state(rg["name"])[0] if okg else []
        R.check("CC6a_failure_next_to_success", {"bad_refused": not okb, "bad_opening": get_doc("POS Opening Entry", op1["name"])["status"],
                                                 "good_closed": okg, "good_jes": len(good_jes), "all_je_delta": H.all_je_count() - before,
                                                 "deadlock": has_deadlock(out)},
                {"bad_refused": True, "bad_opening": "Open", "good_closed": True, "good_jes": 1, "all_je_delta": 1, "deadlock": False})
        fixed = H.closing_doc(get_doc("POS Opening Entry", op1["name"]), sess=sess[P1], counted={"Cash": -20})[0]
        okr, rr = H.submit_closing(fixed, sess[P1])
        jes, gl, links = je_state(rr["name"]) if okr else ([], [], False)
        R.check("CC6b_retry_after_correction_one_je", {"retry_closed": okr, "jes": len(jes), "gl": gl, "links": links,
                                                       "jes_for_session": len([j for c in get_list("POS Closing Entry", ["name"], {"pos_opening_entry": op1["name"]})
                                                                               for j in H.linked_jes(c["name"], 1)])},
                {"retry_closed": True, "jes": 1, "gl": H.shortage(20), "links": True, "jes_for_session": 1})

    def cc7():
        runs = [db("SELECT 1;")]  # warm-up
        for _ in range(2):
            r = subprocess.run(COMPOSE + ["exec", "-T", "backend", "bench", "--site", "frontend", "execute",
                                          "paris_erp.patches.add_closing_opening_index.execute"], capture_output=True, text=True, timeout=300, cwd=ROOT)
            runs.append((r.returncode, (r.stdout + r.stderr).strip()[-200:]))
        m = subprocess.run(COMPOSE + ["exec", "-T", "backend", "bench", "--site", "frontend", "migrate"], capture_output=True, text=True,
                           timeout=900, cwd=ROOT)
        print(f"INFO paris_cc CC7 patch runs: {runs[1:]} migrate rc={m.returncode}", flush=True)
        R.check("CC7_index_patch_idempotent_and_survives_migrate", {"patch_rc": [x[0] for x in runs[1:]], "migrate_rc": m.returncode,
                                                                   "index_count": index_count()},
                {"patch_rc": [0, 0], "migrate_rc": 0, "index_count": 1})

    for name, fn in (("CC1-CC3,CC5", cc1_2_3_5), ("CC4_no_waiting_behind_other_branch", cc4), ("CC6_failure_and_retry", cc6),
                     ("CC7_index_patch_idempotent_and_survives_migrate", cc7)):
        run(name, fn)
        for prof, (_, user) in BR.items():
            H.ensure_closed(user)
    R.finish("paris_concurrency.json")


if __name__ == "__main__":
    main(setup())
