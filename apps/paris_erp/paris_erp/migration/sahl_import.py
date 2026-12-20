"""MIG-1 (D-133 (1)): the Frappe side of moving Sahl data into PARIS ERP (the rules are in sahl_logic.py; the plan in docs/MIG1_sahl_to_paris.md).

Run ONLY as Administrator in `bench --site <COPY> console` (nothing here is whitelisted, so nothing is reachable from the web):

    from paris_erp.migration import sahl_import as M
    cfg = {...}                                    # see docs/MIG1_sahl_to_paris.md, part 2
    r = M.dry_run(folder="/path/to/exports", config=cfg)          # 1. the full run on the copy, rolled back; report written
    r = M.commit(folder="/path/to/exports", config=cfg, approved_by="...")   # 2. only after a clean dry run of the SAME files and config
    r = M.reconcile_site(folder="/path/to/exports", config=cfg)   # 3. any time: compare Sahl's totals with the site's ledgers

  * DRY RUN: every step runs for real inside a savepoint and is rolled back, so ERPNext's own validation is exercised and nothing stays.
  * COMMIT: Administrator only, setup load mode only (D-032 (5), the go-live line), an approval text (for REAL data: Michael's written approval),
    and a clean dry run of exactly these files + configuration (same fingerprint). Real data needs Michael's approval; this code never asks for it.
  * ALL OR NOTHING PER STEP: items (all branches' item files together), customers, suppliers, then the opening stock of each branch. A failing step is
    rolled back whole; the stock of a branch is skipped when the items step failed. Each finished step is committed, so a run is resumable: run again.
  * IDEMPOTENT: an existing item / price / party / opening entry / opening stock entry (found by its name or its MIG1 marker) is never created twice
    and never changed; it is counted as 'same' or listed as 'different' for a person to look at.
  * RECONCILE: stock pieces and value per branch warehouse from the Stock Ledger, receivables per customer and payables per supplier from the GL,
    compared with Sahl's files. Every difference is in the report (Markdown + JSON under sites/<site>/mig1_reports/).
  * Native ERPNext documents only (Item, Item Attribute, Item Group, Item Price, Price List, Customer, Supplier, Contact, Journal Entry 'Opening Entry',
    Stock Entry 'Material Receipt' marked opening, FIFO lots at Sahl's cost: study D-F10). No ERPNext core change."""
import json
import os

import frappe
from frappe import _
from frappe.utils import now_datetime

from paris_erp import audit_log
from paris_erp.migration import sahl_logic as S

EVENT = "sahl_migration"
ATTR = {"Size": "PARIS Size", "Color": "PARIS Color"}
MAX_FILES = 60


# ------------------------------------------------------------------ guards and inputs
def _refuse(code, message, exc=frappe.PermissionError):
    frappe.throw(_("[MIG1_{0}] {1}").format(code, message), exc, title=_("PARIS Sahl migration"))


def _guard():
    if frappe.session.user != "Administrator":
        _refuse("NOT_ADMINISTRATOR", "the Sahl migration runs only as Administrator in a bench console on a copy")


def _company():
    c = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name", order_by="creation")
    if not c:
        _refuse("NO_COMPANY", "no company is set up", frappe.ValidationError)
    return c


def _load(files=None, folder=None):
    """{file name: bytes}: either given, or every <kind>__<BRANCH>.csv|.xlsx in `folder` (other files are refused, not skipped silently)."""
    if files is not None:
        out = dict(files)
    elif folder:
        out = {}
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            if not os.path.isfile(path) or os.path.islink(path):
                continue
            with open(path, "rb") as f:
                out[name] = f.read()
    else:
        _refuse("NO_FILES", "give files= or folder=", frappe.ValidationError)
    if not out or len(out) > MAX_FILES:
        _refuse("NO_FILES", f"between 1 and {MAX_FILES} export files are expected", frappe.ValidationError)
    for name in out:
        try:
            S.parse_filename(name)
        except ValueError as e:
            _refuse("BAD_FILE_NAME", str(e), frappe.ValidationError)
    return out


def _site_config(config):
    """The configuration plus what only the site knows (units, seasons, barcodes already used): the plan stays pure."""
    problems = S.check_config(config)
    if problems:
        _refuse("CONFIG", "the configuration is not complete: " + ", ".join(problems), frappe.ValidationError)
    for src, s in (config.get("sources") or {}).items():
        if not frappe.db.exists("Warehouse", (s or {}).get("warehouse")):
            _refuse("NO_WAREHOUSE", f"branch {src}: warehouse {(s or {}).get('warehouse')!r} does not exist", frappe.ValidationError)
    cfg = dict(config)
    cfg["known_uoms"] = frappe.get_all("UOM", pluck="name")
    cfg["site_seasons"] = frappe.get_all("PARIS Season", pluck="name") if frappe.db.exists("DocType", "PARIS Season") else []
    cfg["site_barcodes"] = {b.barcode: b.parent for b in frappe.get_all("Item Barcode", fields=["barcode", "parent"], limit_page_length=0)}
    return cfg


def plan_files(files, config):
    """The plan of these files on this site (read-only)."""
    cfg = _site_config(config)
    results = [S.read_file(name, data) for name, data in sorted(files.items())]
    return S.build_plan(results, cfg)


# ------------------------------------------------------------------ creating, never changing
class _Run:
    def __init__(self, config, dry):
        self.config, self.dry = config, dry
        self.created, self.same, self.different = {}, 0, []
        self.company = _company()
        self.date = config["cutover_date"]
        self.batch = config["batch"]

    def add(self, doc, submit=False):
        doc.flags.ignore_permissions = True
        doc.insert()
        if submit:
            doc.submit()
        self.created[doc.doctype] = self.created.get(doc.doctype, 0) + 1
        return doc

    def differs(self, doctype, name, what):
        self.different.append({"doctype": doctype, "name": name, "what": what})


def _temporary_opening(run):
    acc = frappe.db.get_value("Account", {"company": run.company, "account_name": "Temporary Opening", "is_group": 0}, "name")
    if not acc:
        _refuse("NO_ACCOUNT", "the company has no 'Temporary Opening' account", frappe.ValidationError)
    return acc


def _price_list(run, kind):
    name = run.config["price_lists"][kind]
    if not frappe.db.exists("Price List", name):
        if not run.config.get("create_missing_price_lists"):
            _refuse("NO_PRICE_LIST", f"price list {name!r} does not exist (create it, or set create_missing_price_lists)", frappe.ValidationError)
        cur = frappe.get_cached_value("Company", run.company, "default_currency")
        run.add(frappe.get_doc({"doctype": "Price List", "price_list_name": name, "selling": 1, "currency": cur, "enabled": 1}))
    return name


def _group(run, name):
    if not name:
        return frappe.db.get_single_value("Stock Settings", "item_group") or frappe.db.get_value("Item Group", {"is_group": 0}, "name", order_by="creation") or "All Item Groups"
    if not frappe.db.exists("Item Group", name):
        run.add(frappe.get_doc({"doctype": "Item Group", "item_group_name": name, "parent_item_group": "All Item Groups", "is_group": 0}))
    return name


def _attributes(run, values):
    for key, vals in values.items():
        name = ATTR[key]
        if frappe.db.exists("Item Attribute", name):
            at = frappe.get_doc("Item Attribute", name)
            have = {v.attribute_value for v in at.item_attribute_values}
            abbrs = {v.abbr for v in at.item_attribute_values}
            add = [v for v in vals if v not in have]
            for v in add:
                if v in abbrs:
                    _refuse("ATTRIBUTE_ABBR", f"{name}: abbreviation {v!r} is already used by another value", frappe.ValidationError)
                at.append("item_attribute_values", {"attribute_value": v, "abbr": v})
            if add:
                at.flags.ignore_permissions = True
                at.save()
                run.created["Item Attribute Value"] = run.created.get("Item Attribute Value", 0) + len(add)
        else:
            run.add(frappe.get_doc({"doctype": "Item Attribute", "attribute_name": name, "item_attribute_values": [{"attribute_value": v, "abbr": v} for v in vals]}))


def _item(run, it, extra=None):
    code = it["item_code"]
    if frappe.db.exists("Item", code):
        cur = frappe.db.get_value("Item", code, ["item_name", "variant_of", "has_variants"], as_dict=True)
        want = (it["item_name"], it.get("variant_of") or None, 1 if (extra or {}).get("has_variants") else 0)
        if (cur.item_name, cur.variant_of or None, int(cur.has_variants or 0)) == want:
            run.same += 1
        else:
            run.differs("Item", code, f"site: {cur.item_name} / {cur.variant_of} ; Sahl: {want[0]} / {want[1]}")
        return
    d = {"doctype": "Item", "item_code": code, "item_name": it["item_name"], "item_group": _group(run, it.get("group")), "stock_uom": it.get("uom") or "Nos",
         "is_stock_item": 1, "valuation_method": "FIFO", "barcodes": [{"barcode": b} for b in it.get("barcodes") or []]}
    if it.get("season") and frappe.get_meta("Item").has_field("paris_season"):
        d["paris_season"] = it["season"]
    d.update(extra or {})
    run.add(frappe.get_doc(d))


def _prices(run, prices):
    lists = {k: _price_list(run, k) for k in ("retail", "wholesale") if any(p["list"] == k for p in prices)}
    for p in prices:
        pl = lists[p["list"]]
        cur = frappe.db.get_value("Item Price", {"item_code": p["item_code"], "price_list": pl}, "price_list_rate")
        if cur is not None:
            if abs(float(cur) - p["rate"]) < 0.005:
                run.same += 1
            else:
                run.differs("Item Price", f"{p['item_code']} / {pl}", f"site {cur}, Sahl {p['rate']}")
            continue
        run.add(frappe.get_doc({"doctype": "Item Price", "item_code": p["item_code"], "price_list": pl, "price_list_rate": p["rate"], "selling": 1,
                                "currency": frappe.db.get_value("Price List", pl, "currency")}))


def _step_items(run, plan):
    items = plan["items"]
    _attributes(run, items["attribute_values"])
    for t in items["templates"]:
        _item(run, {"item_code": t["item_code"], "item_name": t["item_name"], "group": t.get("group"), "uom": t.get("uom"), "season": t.get("season")},
              {"has_variants": 1, "attributes": [{"attribute": ATTR[a]} for a in t["attributes"]]})
    for v in items["variants"]:
        attrs = [{"attribute": ATTR[a], "attribute_value": v[f]} for a, f in (("Size", "size"), ("Color", "color")) if v.get(f)]
        _item(run, v, {"variant_of": v["variant_of"], "attributes": attrs})
    for s in items["simple"]:
        _item(run, s)
    _prices(run, items["prices"])


def _opening_je(run, party_type, party, amount):
    mark = S.marker(run.batch, "opening", party)
    if frappe.db.exists("Journal Entry", {"user_remark": mark, "docstatus": 1}):
        run.same += 1
        return
    acc = "default_receivable_account" if party_type == "Customer" else "default_payable_account"
    party_account = frappe.get_cached_value("Company", run.company, acc)
    if not party_account:
        _refuse("NO_ACCOUNT", f"the company has no {acc}", frappe.ValidationError)
    temp = _temporary_opening(run)
    # a customer's positive balance is owed TO us (debit); a supplier's positive balance is owed BY us (credit); negatives are kept as the opposite side
    party_debit = amount > 0 if party_type == "Customer" else amount < 0
    a = abs(amount)
    rows = [{"account": party_account, "party_type": party_type, "party": party, ("debit_in_account_currency" if party_debit else "credit_in_account_currency"): a},
            {"account": temp, ("credit_in_account_currency" if party_debit else "debit_in_account_currency"): a}]
    run.add(frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Opening Entry", "is_opening": "Yes", "company": run.company, "posting_date": run.date,
                            "user_remark": mark, "accounts": rows}), submit=True)


def _step_parties(run, plan, kind):
    doctype = "Customer" if kind == "customers" else "Supplier"
    if doctype == "Customer":
        group = frappe.db.get_single_value("Selling Settings", "customer_group") or frappe.db.get_value("Customer Group", {"is_group": 0}, "name", order_by="creation")
        terr = frappe.db.get_single_value("Selling Settings", "territory") or frappe.db.get_value("Territory", {"is_group": 0}, "name", order_by="creation")
    else:
        group = frappe.db.get_single_value("Buying Settings", "supplier_group") or frappe.db.get_value("Supplier Group", {"is_group": 0}, "name", order_by="creation")
    for p in plan[kind]:
        name = p["party"]
        if frappe.db.exists(doctype, name):
            cur = frappe.db.get_value(doctype, name, "customer_name" if doctype == "Customer" else "supplier_name")
            if cur == p["name"]:
                run.same += 1
            else:
                run.differs(doctype, name, f"site name {cur!r}, Sahl name {p['name']!r}")
        else:
            if doctype == "Customer":
                d = {"doctype": "Customer", "customer_name": p["name"], "customer_type": "Individual", "customer_group": group, "territory": terr}
                if p.get("credit_limit"):
                    d["credit_limits"] = [{"company": run.company, "credit_limit": p["credit_limit"]}]
            else:
                d = {"doctype": "Supplier", "supplier_name": p["name"], "supplier_group": group, "supplier_type": "Company"}
            doc = frappe.get_doc(d)
            doc.flags.ignore_permissions = True
            doc.insert(set_name=name)
            run.created[doctype] = run.created.get(doctype, 0) + 1
            if p.get("mobile"):
                run.add(frappe.get_doc({"doctype": "Contact", "first_name": p["name"][:100], "links": [{"link_doctype": doctype, "link_name": name}],
                                        "phone_nos": [{"phone": p["mobile"], "is_primary_mobile_no": 1}]}))
        if p.get("balance"):
            _opening_je(run, doctype, name, p["balance"])


def _step_stock(run, plan, src):
    rows = plan["stock"].get(src) or []
    if not rows:
        return
    mark = S.marker(run.batch, "opening-stock", src)
    if frappe.db.exists("Stock Entry", {"remarks": mark, "docstatus": 1}):
        run.same += 1
        return
    wh = run.config["sources"][src]["warehouse"]
    temp = _temporary_opening(run)
    items = []
    for r in rows:
        row = {"item_code": r["item_code"], "qty": r["qty"], "basic_rate": r["rate"], "t_warehouse": wh, "expense_account": temp}
        if not r["rate"]:
            row["allow_zero_valuation_rate"] = 1
        items.append(row)
    run.add(frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "purpose": "Material Receipt", "company": run.company, "is_opening": "Yes",
                            "posting_date": run.date, "to_warehouse": wh, "remarks": mark, "items": items}), submit=True)


def _error_text(e):
    import traceback

    return f"{type(e).__name__}: {str(e)[:300]} @ " + " <- ".join(f"{f.name}:{f.lineno}" for f in reversed(traceback.extract_tb(e.__traceback__)[-5:]))


def apply_plan(plan, config, dry):
    """Run the steps (each all or nothing). dry=True: the caller rolls everything back. dry=False: each finished step is committed (resumable)."""
    run = _Run(config, dry)
    steps = []
    done = set()

    def step(name, fn, needs=()):
        if any(n not in done for n in needs):
            steps.append({"step": name, "status": "SKIPPED", "error": "needs: " + ", ".join(needs)})
            return
        sp = "mig1_" + "".join(ch if ch.isalnum() else "_" for ch in name)
        frappe.db.savepoint(sp)
        before = dict(run.created)
        try:
            fn()
        except Exception as e:  # noqa: BLE001  (a failing step is rolled back whole and reported)
            frappe.db.rollback(save_point=sp)
            run.created = before
            steps.append({"step": name, "status": "FAILED", "error": _error_text(e)})
            return
        if not dry:
            frappe.db.commit()  # nosemgrep: a finished step is kept, so a later failure does not undo it and the run can resume
        done.add(name)
        steps.append({"step": name, "status": "OK", "created": {k: v - before.get(k, 0) for k, v in run.created.items() if v - before.get(k, 0)}})

    step("items", lambda: _step_items(run, plan))
    step("customers", lambda: _step_parties(run, plan, "customers"))
    step("suppliers", lambda: _step_parties(run, plan, "suppliers"))
    for src in sorted(plan["stock"]):
        step(f"stock {src}", lambda s=src: _step_stock(run, plan, s), needs=("items",))
    return {"steps": steps, "created": run.created, "existing": {"same": run.same, "different": len(run.different), "different_rows": run.different}}


# ------------------------------------------------------------------ independent reads and the report
def _actual(plan, config):
    """Read the site's ledgers (not what the run created): stock per branch warehouse (all items there), and the GL balance of every party Sahl gave."""
    out = {"stock": {}, "receivables": {}, "payables": {}}
    for src in sorted(set(plan["stock"]) | set(plan["expected"]["stock"])):
        wh = config["sources"][src]["warehouse"]
        rows = frappe.db.sql("select item_code, sum(actual_qty), sum(stock_value_difference) from `tabStock Ledger Entry` where warehouse = %s and is_cancelled = 0 "
                             "group by item_code", (wh,))
        out["stock"][src] = {r[0]: (float(r[1] or 0), round(float(r[2] or 0), 4)) for r in rows if abs(float(r[1] or 0)) > 1e-9 or abs(float(r[2] or 0)) > 0.005}
    held_parties = {S.party_name(h["kind"], h["source"], h["raw"].get("code")) for h in plan["held"] if h["kind"] in ("customers", "suppliers") and h["raw"].get("code")}
    for area, party_type in (("receivables", "Customer"), ("payables", "Supplier")):
        parties = sorted(set(plan["expected"][area]) | {p for p in held_parties if (p.split("-", 3)[2] == "C") == (party_type == "Customer")})
        if not parties:
            continue
        rows = frappe.db.sql("select party, sum(debit - credit) from `tabGL Entry` where party_type = %s and party in %s and is_cancelled = 0 group by party",
                             (party_type, tuple(parties)))
        sign = 1 if party_type == "Customer" else -1          # a supplier's balance is what we owe: credit - debit
        out[area] = {r[0]: round(sign * float(r[1] or 0), 4) for r in rows if abs(float(r[1] or 0)) > 0.005}
    return out


def _write(report):
    folder = frappe.get_site_path("mig1_reports")
    os.makedirs(folder, exist_ok=True)
    stamp = now_datetime().strftime("%Y%m%d-%H%M%S")
    base = os.path.join(folder, f"{report['batch']}-{report['mode']}-{stamp}")
    md = S.render_markdown(report)
    with open(base + ".md", "w", encoding="utf-8") as f:
        f.write(md)
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1, default=str)
    return {"markdown": base + ".md", "json": base + ".json"}


def _dry_key(h):
    return "paris_mig1_dry_ok_" + h[:40]


def _report(mode, files, config, plan, out, rec, h):
    rep = {"mode": mode, "batch": config["batch"], "cutover_date": config["cutover_date"], "files_hash": h, "files": sorted(files), "plan": plan,
           "steps": out.get("steps", []), "created": out.get("created", {}), "existing": out.get("existing", {}), "reconcile": rec}
    rep["ok"] = all(s["status"] == "OK" for s in rep["steps"]) and not plan["file_problems"]
    rep["unexplained"], rep["unexplained_rows"] = rec["unexplained"], rec["unexplained_rows"]      # the headline, also at the top
    rep["report_files"] = _write(rep)
    return rep


def dry_run(files=None, folder=None, config=None):
    """The whole migration on this copy inside a savepoint that is rolled back, with the reconciliation read inside it. Nothing stays (except the report
    file and the audit row). A clean dry run (every step OK, no file problem) lets commit() run with exactly the same files and configuration."""
    _guard()
    files = _load(files, folder)
    h = S.files_hash(files, config)
    plan = plan_files(files, config)
    sp = "mig1_dry_run"
    frappe.db.savepoint(sp)
    try:
        out = apply_plan(plan, config, dry=True)
        rec = S.reconcile(plan, _actual(plan, config))
    finally:
        frappe.db.rollback(save_point=sp)
    rep = _report("dry_run", files, config, plan, out, rec, h)
    if rep["ok"]:
        frappe.db.set_global(_dry_key(h), str(now_datetime()))
    audit_log.log(EVENT, reason=f"dry run (rolled back) batch {config['batch']}", details={"mode": "dry_run", "ok": rep["ok"], "files_hash": h, "would_create": out["created"],
                                                                                         "held": plan["counts"]["held"], "unexplained": rec["unexplained"]})
    frappe.db.commit()  # nosemgrep: only the dry-run mark and its audit row are kept; the migration itself was rolled back above
    return rep


def commit(files=None, folder=None, config=None, approved_by=None):
    """The migration for real on this site, after a clean dry run of exactly these files and configuration. Each step all or nothing; then the
    reconciliation by independent reads. A second run creates nothing."""
    _guard()
    from paris_erp import limits

    files = _load(files, folder)
    h = S.files_hash(files, config)
    ok, code = S.may_commit(frappe.session.user, limits.setup_load_mode(), approved_by, bool(frappe.db.get_global(_dry_key(h))))
    if not ok:
        msg = {"NOT_SETUP_MODE": "loading is allowed only in the setup load mode (before go-live)", "NO_APPROVAL": "approved_by is empty: real data needs Michael's written approval",
               "NO_DRY_RUN": "run a clean dry run of exactly these files and configuration first", "NOT_ADMINISTRATOR": "Administrator only"}[code]
        _refuse(code, msg)
    plan = plan_files(files, config)
    out = apply_plan(plan, config, dry=False)
    rec = S.reconcile(plan, _actual(plan, config))
    rep = _report("commit", files, config, plan, out, rec, h)
    audit_log.log(EVENT, reason=f"commit batch {config['batch']} approved by: {approved_by.strip()[:120]}",
                  details={"mode": "commit", "ok": rep["ok"], "files_hash": h, "created": out["created"], "existing": {k: v for k, v in out["existing"].items() if k != "different_rows"},
                           "steps": [(s["step"], s["status"]) for s in out["steps"]], "held": plan["counts"]["held"], "unexplained": rec["unexplained"], "setup_load": 1})
    frappe.db.commit()  # nosemgrep: the audit row of a finished commit
    return rep


def reconcile_site(files=None, folder=None, config=None):
    """Only the comparison: Sahl's files against the site's ledgers, with the report written. Changes nothing."""
    _guard()
    files = _load(files, folder)
    plan = plan_files(files, config)
    rec = S.reconcile(plan, _actual(plan, config))
    return _report("reconcile", files, config, plan, {}, rec, S.files_hash(files, config))
