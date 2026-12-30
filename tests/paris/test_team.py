"""TEAM-1 «فريقك» build step 1 (server): the cards, their history and runs (owner only, also for Administrator once an owner is
designated, D-036), the master switch (off by default: the program behaves as today), the morning round at the owner's time (choice 3:
10:00), the first checks of the executive (EX1 approvals waiting, EX2 an old shift still open), stock (ST1 any stocktake difference, ST4
negative stock) and risk (RI3 big or many returns, RI4 an open sync issue) managers, each from the calculator that feeds its own screen,
and the owner's actions on a card. Nothing is sent in this step (no WhatsApp row, no push). Runtime: tests/paris/team_runtime_attacks.py."""
import json
import pathlib

APP = pathlib.Path(__file__).resolve().parents[2] / "apps/paris_erp/paris_erp"
DTS = APP / "paris_erp/doctype"
PY = (APP / "team.py").read_text(encoding="utf-8") if (APP / "team.py").exists() else ""
CH = (APP / "team_checks.py").read_text(encoding="utf-8") if (APP / "team_checks.py").exists() else ""
HOOKS = (APP / "hooks.py").read_text(encoding="utf-8")


def _dt(name):
    return json.loads((DTS / name / f"{name}.json").read_text(encoding="utf-8"))


def _fn(src, name):
    s = src[src.index(f"def {name}("):]
    return s[:s.index("\n\n\n")] if "\n\n\n" in s else s


def test_the_card():
    d = _dt("paris_team_card")
    f = {x["fieldname"]: x for x in d["fields"]}
    for k in ("check_id", "manager", "company", "branch", "kind", "card_key", "open_key", "severity", "amount", "quantity", "headline", "steps",
              "evidence", "route", "state", "owner_seen_on", "sent_severity", "sent_amount", "sent_quantity", "first_seen", "last_seen",
              "occurrences", "snooze_until", "closed_on", "closed_by", "close_reason", "people", "always_show", "complete", "as_of", "source_action"):
        assert k in f, k
    assert f["open_key"].get("unique") == 1 and f["kind"]["options"].split("\n") == ["O", "S"]
    assert f["state"]["options"].split("\n") == ["new", "seen", "mine", "snoozed", "dismissed", "wrong", "closed"]
    assert {r["role"] for r in d["permissions"]} == {"System Manager"} and d.get("track_changes", 0) == 0
    for dt in ("paris_team_card_event", "paris_team_run"):
        e = _dt(dt)
        assert {r["role"] for r in e["permissions"]} == {"System Manager"}


def test_owner_only_at_every_route():
    for dt in ("PARIS Team Card", "PARIS Team Card Event", "PARIS Team Run"):
        assert f'"{dt}"' in HOOKS[HOOKS.index("# TEAM-1"):]
    t = HOOKS[HOOKS.index("# TEAM-1"):]
    assert "paris_erp.team.team_permission" in t and "paris_erp.team.team_query" in t
    # D-072: the guard is inserted before the simple screens' check (which stays last, f36), not appended
    assert '"paris_erp.team.before_request")' in t and 'auth_hooks.append("paris_erp.team.after_auth")' in t
    assert '"*/15 * * * *"' in t and "paris_erp.team.scheduled" in t
    rr = _fn(PY, "refuse_request")
    assert "blind.owner_only_figures(user)" in rr and "COMPANY_FIGURES" in rr and '"paris_erp.team."' in rr


def test_the_switch_and_the_round_time():
    st = _dt("paris_settings")
    f = {x["fieldname"]: x for x in st["fields"]}
    assert str(f["team_enabled"].get("default")) == "0" and f["team_enabled"].get("permlevel") == 1
    assert f["team_round_time"].get("default") == "10:00" and f["team_round_time"].get("permlevel") == 1
    lim = (APP / "limits.py").read_text(encoding="utf-8")
    assert '"team_enabled"' in lim[lim.index("OWNER_SETTINGS_FIELDS += "):]
    s = _fn(PY, "scheduled")
    assert "enabled()" in s and "round_due(" in s and '"team_enabled"' in _fn(PY, "enabled")


def test_the_checks_use_their_screens_calculators():
    assert "approvals.collect(" in CH and "owner_mode=True" in CH
    assert '"POS Opening Entry"' in CH and "period_start_date" in CH
    st1 = _fn(CH, "st1")
    assert "submitted_on" in st1 and "diff_lines" in st1 and '"status"' not in st1.split("filters=")[1].split(")")[0]     # whatever its status
    assert "month_close.c_negative(" in CH and '"PARIS Sync Issue"' in CH and "is_return" in CH


def test_one_round_at_a_time_and_one_failing_check_hides_nothing():
    r = _fn(PY, "run_round") + _fn(PY, "_run_check")
    assert "get_lock" in r and "savepoint" in r and "not_installed" in PY and '"failed"' in r
    up = _fn(PY, "_upsert")
    assert "for update" in up and "open_key" in up
    c = _fn(PY, "_close_gone")
    assert 'outcome == "ok"' in c and "complete" in c                # only a complete ok closes a standing card


def test_the_owners_actions():
    for m in ("overview",):
        assert f'@frappe.whitelist(methods=["GET"])\ndef {m}(' in PY
    for m in ("act", "run_now"):
        assert f'@frappe.whitelist(methods=["POST"])\ndef {m}(' in PY
    a = _fn(PY, "act")
    assert "_owner_only(" in a and "for update" in a and "expected_state" in a and "L.can_change(" in a and "Event" in a
    assert "stocktake_closes(" in PY                                   # ST1: decided and seen by him


def test_nothing_is_sent_in_this_step():
    for bad in ("PARIS WhatsApp Message", "webpush", "sendmail("):
        assert bad not in PY and bad not in CH, bad


def test_review_1_fixes():
    ov = _fn(PY, "overview")
    assert "per_manager=None" in ov                                       # 1: every open card on the screen
    assert "now_datetime()" in _fn(PY, "_ctx") and "now_datetime()" in _fn(PY, "validate_settings")      # 2: the documents' own clock
    vs = _fn(PY, "validate_settings")
    assert "team_started_on" in vs and "before" in vs and ("get_single_value" in vs or "_setting(" in vs)     # 3: never moved by hand
    ex1 = _fn(CH, "ex1")
    assert '!= "ok"' in ex1 and "LIMIT" in ex1                                    # 4: any source not read fully is incomplete
    assert "_visible(" in ov and "snooze_until" in _fn(PY, "_visible") and "_wake_snoozed(" in _fn(PY, "run_round")                              # 5: a snooze hides the card until its end
    rr = _fn(PY, "run_round")
    assert "round_key" in rr and "UniqueValidationError" in rr and rr.index("frappe.db.commit()") < rr.index("_done_today(")   # 7: one round a day
    run = _dt("paris_team_run")
    assert {x["fieldname"]: x for x in run["fields"]}["round_key"].get("unique") == 1
    assert "DRL.sales_block(" in CH and "_drawer_amount(" in CH                                           # 8: the daily report's figures
    assert 'queue="long"' in _fn(PY, "scheduled")                                                        # 10
    assert '"select"' in _fn(PY, "team_permission")


def test_review_1_the_runtime_designates_an_owner():
    rt = (pathlib.Path(__file__).resolve().parent / "team_runtime_attacks.py").read_text(encoding="utf-8")
    assert "OW.owner_account = lambda" in rt and "if OW.owner_account():" not in rt
    for route in ("frappe.client.get_list", "frappe.desk.reportview.get", "frappe.desk.reportview.export_query"):
        assert route in rt, route


def test_review_2_fixes():
    act = _fn(PY, "act")
    assert '"muted_on"' in act                                                     # 1: a mute counts from when he muted it
    assert "muted_on" in _fn(PY, "_close_gone")
    rr = _fn(PY, "run_round")
    assert 'all(r["complete"] and r["outcome"] in ("ok", "cards") for r in results)' in rr     # 2: the round row says what really ran
    assert "QueryDeadlockError" in _fn(PY, "_run_check")                          # 3: a deadlock ends the round (the job retries it)
    assert "pymysql" not in PY and "except frappe.UniqueValidationError" in rr     # 4
    f = {x["fieldname"] for x in _dt("paris_team_card")["fields"]}
    assert "muted_on" in f


def test_ci_role_screens_stays_the_last_before_request():
    # paris-features 52593427086, f36 hook_before_request_last: the simple screens' check must run last; the team's guard goes before it
    blk = HOOKS[HOOKS.index("# TEAM-1"):]
    assert 'before_request.append("paris_erp.team.before_request")' not in blk
    assert 'before_request.insert(before_request.index("paris_erp.role_screens.before_request")' in blk


def test_ci_52613577460_fixes():
    # the screen's cards are read as attributes (_card_out), so the ranked rows stay frappe._dict
    assert "L.rank([frappe._dict(r) for r in open_rows]" in _fn(PY, "overview")
    # a round he asks for has its own key: Frappe stores an empty Data as "", so two "now" rounds with no key were one unique value
    rr = _fn(PY, "run_round")
    assert 'key = f"{kind}|{ctx[\'today\']}" if kind == "morning" else f"{kind}|{ctx[\'as_of\']}|{frappe.generate_hash(length=8)}"' in rr


def test_ci_52624335499_a_closed_standing_card_frees_its_key_as_null():
    # every closed standing card gave up its open_key; written through set_value the empty key collided on the unique index, so a second
    # close (and the check around it) failed with IntegrityError: the key is now set to NULL in SQL
    cl = _fn(PY, "_close")
    assert "set `open_key` = NULL" in cl and '"open_key"' not in cl.split("_set(")[1].split(")")[0]


def test_ci_52635514593_an_updated_card_never_writes_a_null_figure():
    # a card with no amount (a shift, a sync issue) was inserted as 0 but updated through set_value as NULL: the NOT NULL column refused it
    # (IntegrityError 1048), so EX2 and RI4 failed from the second round on and their cards never closed; the figures are now numbers
    up = _fn(PY, "_upsert")
    assert '"amount": flt(c["amount"])' in up and '"quantity": flt(c["quantity"])' in up
