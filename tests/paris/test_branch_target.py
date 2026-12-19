"""PBT (D-072: Michael 18-19 Dec 2026 adds the branch target): PARIS Branch Target, the owner's sales target of one branch for one period.
Pure tests (no Frappe): the rules of branch_target_logic.py, and static checks of the doctype, its controller, the hooks and the module
(the runtime attacks are in pbt_runtime_attacks.py, the Ask PARIS question in test_ask_logic.py and pai1_runtime_attacks.py)."""
import ast
import datetime
import importlib.util
import json
import os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "..", "apps", "paris_erp", "paris_erp")
DOCDIR = os.path.join(APP, "paris_erp", "doctype", "paris_branch_target")
spec = importlib.util.spec_from_file_location("branch_target_logic", os.path.join(APP, "branch_target_logic.py"))
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)

D = datetime.date


def _read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


def _good(**kw):
    v = {"branch": "WH-A", "occasion": "عيد", "from_date": "2026-12-15", "to_date": "2027-01-06", "target_value": 250000, "target_pieces": 900,
         "note": "  موسم العيد  "}
    v.update(kw)
    return v


def _code(fn):
    with pytest.raises(L.TargetError) as e:
        fn()
    return e.value.code


# ---------------------------------------------------------------- the rules
def test_check_normalizes_a_good_target():
    v = L.check(_good())
    assert v == {"branch": "WH-A", "occasion": "عيد", "from_date": D(2026, 12, 15), "to_date": D(2027, 1, 6), "target_value": 250000.0,
                 "target_pieces": 900, "note": "موسم العيد"}
    assert L.check(_good(target_pieces=None, note=""))["target_pieces"] == 0 and L.check(_good(note=None))["note"] is None
    assert L.check(_good(target_pieces=""))["target_pieces"] == 0
    assert L.check(_good(from_date=D(2026, 12, 15), to_date=datetime.datetime(2026, 12, 15, 10, 0)))["to_date"] == D(2026, 12, 15)   # one day


def test_check_refuses_bad_dates_and_a_period_longer_than_120_days():
    assert _code(lambda: L.check(_good(from_date="2027-01-07", to_date="2027-01-06"))) == "BAD_DATES"
    assert _code(lambda: L.check(_good(from_date=None))) == "BAD_DATES"
    assert _code(lambda: L.check(_good(to_date="not a day"))) == "BAD_DATES"
    assert L.MAX_DAYS == 120
    assert L.check(_good(from_date="2027-01-01", to_date="2027-04-30"))["to_date"] == D(2027, 4, 30)        # 120 days, both ends counted
    assert L.period_days("2027-01-01", "2027-04-30") == 120
    assert _code(lambda: L.check(_good(from_date="2027-01-01", to_date="2027-05-01"))) == "PERIOD_TOO_LONG"     # 121 days


@pytest.mark.parametrize("value", [0, -1, None, "", "abc", float("nan"), float("inf"), True, 0.004])
def test_check_refuses_a_target_value_that_is_not_above_zero(value):
    assert _code(lambda: L.check(_good(target_value=value))) == "BAD_TARGET"


@pytest.mark.parametrize("pieces", [-1, 1.5, "x", float("nan")])
def test_check_refuses_bad_pieces(pieces):
    assert _code(lambda: L.check(_good(target_pieces=pieces))) == "BAD_PIECES"


def test_check_refuses_no_branch_no_occasion_and_a_long_occasion():
    assert _code(lambda: L.check(_good(branch=""))) == "BAD_BRANCH"
    assert _code(lambda: L.check(_good(branch=["WH-A"]))) == "BAD_BRANCH"
    assert _code(lambda: L.check(_good(occasion="   "))) == "BAD_OCCASION"
    assert _code(lambda: L.check(_good(occasion=None))) == "BAD_OCCASION"
    assert _code(lambda: L.check(_good(occasion="x" * 141))) == "BAD_OCCASION"
    assert L.check(_good(occasion="x" * 140))["occasion"] == "x" * 140


def test_overlaps_counts_both_ends():
    assert L.overlaps("2026-12-01", "2026-12-10", "2026-12-10", "2026-12-20")         # the same last / first day
    assert L.overlaps("2026-12-05", "2026-12-06", "2026-12-01", "2026-12-31")         # inside
    assert not L.overlaps("2026-12-01", "2026-12-09", "2026-12-10", "2026-12-20")     # next to each other
    assert not L.overlaps("2027-01-01", "2027-01-02", "2026-12-01", "2026-12-31")


def test_first_overlap_same_branch_only_never_itself():
    t = {"name": "PBT-00002", "branch": "WH-A", "from_date": D(2026, 12, 15), "to_date": D(2027, 1, 6)}
    others = [{"name": "PBT-00002", "branch": "WH-A", "from_date": D(2026, 12, 15), "to_date": D(2027, 1, 6)},       # itself (a change)
              {"name": "PBT-00003", "branch": "WH-B", "from_date": D(2026, 12, 15), "to_date": D(2027, 1, 6)},       # another branch
              {"name": "PBT-00004", "branch": "WH-A", "from_date": D(2027, 1, 7), "to_date": D(2027, 1, 20)}]         # after it
    assert L.first_overlap(t, others) is None
    others.append({"name": "PBT-00001", "branch": "WH-A", "from_date": D(2026, 11, 1), "to_date": D(2026, 12, 15)})
    assert L.first_overlap(t, others) == "PBT-00001"
    assert L.first_overlap(dict(t, name=None), others[:1]) == "PBT-00002"         # a new one against a stored one with the same days


def test_shown_while_running_and_seven_days_after_never_before():
    f, t = D(2026, 12, 15), D(2027, 1, 6)
    assert L.GRACE_DAYS == 7
    assert L.shown_on(f, t, D(2026, 12, 15)) and L.shown_on(f, t, D(2026, 12, 20)) and L.shown_on(f, t, D(2027, 1, 6))
    assert L.shown_on(f, t, D(2027, 1, 13)) and not L.shown_on(f, t, D(2027, 1, 14))
    assert not L.shown_on(f, t, D(2026, 12, 14))


def test_fingerprint_and_changed_fields():
    a = L.check(_good())
    b = dict(a, target_value=260000.0)
    assert L.fingerprint(a) == L.fingerprint(dict(a)) and L.fingerprint(a) != L.fingerprint(b) and len(L.fingerprint(a)) == 16
    assert L.fingerprint({"from_date": "2026-12-15"}) == L.fingerprint({"from_date": D(2026, 12, 15)})
    assert L.changed_fields(a, b) == ["target_value"]
    assert L.changed_fields({"from_date": "2026-12-15", "target_value": "250000", "target_pieces": None}, {"from_date": D(2026, 12, 15),
                                                                                                            "target_value": 250000.0, "target_pieces": 0}) == []
    assert "250000" not in L.fingerprint(a)


# ---------------------------------------------------------------- the doctype
def test_doctype_fields_as_asked():
    d = json.loads(_read(DOCDIR, "paris_branch_target.json"))
    assert d["name"] == "PARIS Branch Target" and d["module"] == "PARIS ERP" and not d.get("istable") and not d.get("is_submittable")
    f = {x["fieldname"]: x for x in d["fields"]}
    assert list(f) == d["field_order"] == ["branch", "occasion", "from_date", "to_date", "target_value", "target_pieces", "note", "set_by", "set_on"]
    want = {"branch": ("Link", "Warehouse", 1), "occasion": ("Data", None, 1), "from_date": ("Date", None, 1), "to_date": ("Date", None, 1),
            "target_value": ("Currency", None, 1), "target_pieces": ("Int", None, 0), "note": ("Small Text", None, 0), "set_by": ("Link", "User", 0),
            "set_on": ("Datetime", None, 0)}
    for name, (ft, opt, reqd) in want.items():
        assert f[name]["fieldtype"] == ft and f[name].get("options") == opt and int(f[name].get("reqd") or 0) == reqd, name
    assert f["set_by"].get("read_only") == 1 and f["set_on"].get("read_only") == 1
    assert not [n for n in ("branch", "occasion", "from_date", "to_date", "target_value", "target_pieces", "note") if f[n].get("read_only")]


def test_doctype_no_history_no_share_export_print_or_mail_owner_roles_only():
    d = json.loads(_read(DOCDIR, "paris_branch_target.json"))
    assert d.get("track_changes") == 0 and not d.get("allow_rename") and not d.get("track_views") and not d.get("allow_import")
    assert {p["role"] for p in d["permissions"]} == {"System Manager", "PARIS Owner"}        # the hooks narrow them to the owner account
    for p in d["permissions"]:
        assert not [k for k in ("share", "export", "print", "email", "report", "import", "submit", "amend", "set_user_permissions") if p.get(k)], p
        assert int(p.get("permlevel") or 0) == 0
    for x in d["fields"]:
        assert not x.get("in_global_search") and not x.get("permlevel"), x["fieldname"]


def test_controller_delegates_every_write_to_the_module():
    src = _read(DOCDIR, "paris_branch_target.py")
    tree = ast.parse(src)
    cls = [n for n in tree.body if isinstance(n, ast.ClassDef)][0]
    assert cls.name == "PARISBranchTarget"
    methods = {n.name: ast.unparse(n) for n in cls.body if isinstance(n, ast.FunctionDef)}
    for m, fn in (("validate", "validate_doc"), ("on_update", "on_update_doc"), ("on_trash", "on_trash_doc"), ("after_delete", "after_delete_doc"),
                  ("before_rename", "before_rename_doc")):
        assert f"branch_target.{fn}(self" in methods[m], m
    assert os.path.exists(os.path.join(DOCDIR, "__init__.py"))


def test_hooks_register_every_guard():
    src = _read(APP, "hooks.py")
    for line in ('permission_query_conditions["PARIS Branch Target"] = "paris_erp.branch_target.q_target"',
                 'has_permission["PARIS Branch Target"] = "paris_erp.branch_target.has_permission"',
                 '"paris_erp.branch_target.guard_share"', '"paris_erp.branch_target.guard_version"',
                 'before_request.append("paris_erp.branch_target.before_request")', 'auth_hooks.append("paris_erp.branch_target.after_auth")'):
        assert line in src, line
    block = src.split("# PBT (D-072")[1]
    assert 'for _ev in ("before_insert", "validate"):' in block and 'doc_events["Version"]["before_insert"]' in block


def test_module_adds_no_url_method_and_guards_every_route_by_name():
    src = _read(APP, "branch_target.py")
    assert "frappe.whitelist" not in src                     # nothing new reachable by URL: the desk form is the owner's only screen
    tree = ast.parse(src)
    fns = {n.name: ast.unparse(n) for n in tree.body if isinstance(n, ast.FunctionDef)}
    for name in ("validate_doc", "on_trash_doc", "before_rename_doc", "q_target", "has_permission", "guard_share", "guard_version", "refuse_request",
                 "before_request", "after_auth", "after_delete_doc", "current_targets"):
        assert name in fns, name
    assert "_owner()" in fns["validate_doc"] and "_owner()" in fns["on_trash_doc"] and "_refuse" in fns["before_rename_doc"]
    assert "set_by = frappe.session.user" in fns["validate_doc"] and "set_on = now_datetime()" in fns["validate_doc"]
    assert "for update" in fns["validate_doc"]
    assert "'1=0'" in fns["q_target"]          # ast.unparse writes single quotes
    named = fns["_named"]
    assert "DT.lower()" in named and "SLUG" in named and "_doctypes_named" in named
    assert 'SLUG = "paris-branch-target"' in src and 'DT = "PARIS Branch Target"' in src
    assert "share" not in src.split("OWNER_PTYPES = ")[1].split("\n")[0] and "export" not in src.split("OWNER_PTYPES = ")[1].split("\n")[0]


def test_f36_screen_guard_stays_last_after_the_pbt_lines():
    """CI 50471762417 (WA-1, same shape): f36 hook_before_request_last fails when a guard is appended after F36's move-to-last block."""
    src = open(os.path.join(APP, "hooks.py"), encoding="utf-8").read()
    pbt = src.rindex('before_request.append("paris_erp.branch_target.before_request")')
    last = src.rindex('    before_request.append("paris_erp.role_screens.before_request")')
    assert last > pbt
