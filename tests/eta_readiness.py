"""ETA (Egyptian Tax Authority) technical readiness check on ERPNext 16 with the community app
erpnext_egypt_compliance. LOCAL ONLY: every tax number, credential and serial below is fake, the ETA
hosts are unreachable from the containers, the scheduler is off, and no submit/sign/token call is made.
Installing the app is not treated as readiness; each check states what was actually measured.
"""
import datetime
import json
import re
import traceback

import pos_scenario as P
from common import Report
from erp_api import ABBR, COMPANY, S, URL, call, get_doc, get_list, insert, wh
from erp_setup import ensure_pos_masters

R = Report("eta")
APP = "erpnext_egypt_compliance.erpnext_eta."
today = datetime.date.today().isoformat()
now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
FAKE_TAX_ID, FAKE_CUST_TAX_ID = "123456789", "987654321"   # invented, not real registrations
SKUS = ["TEST-M01-BLK-M", "TEST-M02-WHT-L"]


def put(doctype, name, values):
    r = S.put(f"{URL}/api/resource/{doctype}/{name}", json=values, timeout=300)
    if r.status_code >= 400:
        raise RuntimeError(f"update {doctype} {name} -> {r.status_code}: {r.text[:900]}")
    return r.json()["data"]


def step(label, fn):
    """Run one block; an unexpected error is reported and the remaining blocks still run."""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        print(f"INFO eta step '{label}' stopped: {str(e)[:900]}")
        print("INFO eta " + traceback.format_exc().splitlines()[-1][:300])
        R.check(label + "_completed", "error", "completed")


def invoice(customer, taxes, docstatus, pos=None):
    doc = {"doctype": "Sales Invoice", "company": COMPANY, "customer": customer, "posting_date": today, "currency": "EGP",
           "selling_price_list": "TEST RETAIL", "taxes": taxes, "docstatus": docstatus, "update_stock": 0,
           "items": [{"item_code": SKUS[0], "qty": 2, "rate": P.price(SKUS[0]), "price_list_rate": P.price(SKUS[0])},
                     {"item_code": SKUS[1], "qty": 1, "rate": P.price(SKUS[1]), "price_list_rate": P.price(SKUS[1])}]}
    if pos:
        doc.update(pos)
    return insert(doc)


def submit(name):
    """Second half of the screen path: the saved draft is submitted, which is when the app's own check runs."""
    return call("frappe.client.submit", doc=json.dumps(get_doc("Sales Invoice", name), default=str))


def two_step(customer, taxes, pos=None):
    d = invoice(customer, taxes, 0, pos)
    try:
        submit(d["name"])
        return "submitted", d["name"], ""
    except RuntimeError as e:
        return "refused", d["name"], re.sub(r"\s+", " ", str(e))[:520]


def short_error(text):
    try:
        j = json.loads(text)
        exc = json.loads(j.get("exc") or "[]")
        tail = [l for l in "".join(exc).splitlines() if l.strip() and not l.startswith(("  File", "    ")) and "Traceback" not in l]
        return (" | ".join(tail[-6:]) + " | " + str(j.get("_server_messages") or ""))[:700]
    except Exception:  # noqa: BLE001
        return re.sub(r"\s+", " ", text)[:500]


NET = 2 * P.price(SKUS[0]) + P.price(SKUS[1])
VAT = round(NET * 0.14, 2)

# ---------------------------------------------------------------- E1 what the app adds
def e1():
    wanted = ["ETA Activity Code", "ETA Connector", "ETA Log", "ETA POS Connector", "ETA Settings", "ETA Tax Type", "ETA UOM"]
    have = sorted(d["name"] for d in get_list("DocType", ["name"], {"name": ["in", wanted]}))
    R.check("E1_app_documents_present", have, wanted)
    cf = get_list("Custom Field", ["dt", "fieldname"], {"module": ["like", "%ETA%"]}) or get_list("Custom Field", ["dt", "fieldname"], {"fieldname": ["like", "%eta%"]})
    by = {}
    for c in cf:
        by[c["dt"]] = by.get(c["dt"], 0) + 1
    print(f"INFO eta custom fields added to core documents: {len(cf)} -> {by}")
    need = {("Company", "eta_tax_id"), ("Company", "eta_default_activity_code"), ("Branch", "eta_branch_id"), ("Item", "eta_item_code"),
            ("Sales Invoice", "eta_uuid"), ("Sales Invoice", "eta_signature"), ("Sales Taxes and Charges", "eta_tax_type"), ("Customer", "eta_receiver_type")}
    R.check("E1_tax_fields_present", sorted(need - {(c["dt"], c["fieldname"]) for c in cf}), [])
    counts = {d: len(get_list(d, ["name"])) for d in ("ETA Activity Code", "ETA Tax Type", "ETA UOM")}
    print(f"INFO eta code lists shipped with the app: {counts}")
    R.check("E1_code_lists_loaded", all(v > 0 for v in counts.values()), True)


step("E1", e1)

# ---------------------------------------------------------------- E2 side effect on ordinary invoices before any ETA setup
ensure_pos_masters("TEST Walk-in Customer")
cg = get_list("Customer Group", ["name"], {"is_group": 0})[0]["name"]
terr = get_list("Territory", ["name"], {"is_group": 0})[0]["name"]
if not get_list("Customer", ["name"], {"customer_name": "TEST ETA Business Customer"}):
    insert({"doctype": "Customer", "customer_name": "TEST ETA Business Customer", "customer_type": "Company", "customer_group": cg, "territory": terr})
tax_parent = (get_list("Account", ["name"], {"account_name": "Duties and Taxes", "company": COMPANY})
              or get_list("Account", ["name"], {"account_type": "Tax", "is_group": 1, "company": COMPANY})
              or get_list("Account", ["name"], {"root_type": "Liability", "is_group": 1, "company": COMPANY}))[0]["name"]
VAT_ACC = (get_list("Account", ["name"], {"account_name": "TEST VAT 14", "company": COMPANY}) or
           [insert({"doctype": "Account", "account_name": "TEST VAT 14", "parent_account": tax_parent, "company": COMPANY, "account_type": "Tax", "tax_rate": 14})])[0]["name"]
tax_row = lambda **kw: [dict({"charge_type": "On Net Total", "account_head": VAT_ACC, "rate": 14, "description": "TEST VAT 14%"}, **kw)]


def e2():
    plain = invoice("TEST ETA Business Customer", [], 1)
    R.check("E2_plain_invoice_still_submits_without_eta_setup", plain["docstatus"], 1)
    try:
        t = invoice("TEST ETA Business Customer", tax_row(), 1)
        out = "submitted"
        R.summary["vat_invoice_without_eta_type_total"] = t["grand_total"]
    except RuntimeError as e:
        out = "refused: " + re.sub(r"\s+", " ", str(e))[:260]
    print(f"INFO eta invoice with a VAT row that has no ETA tax type, before any ETA setup: {out}")


step("E2", e2)

# ---------------------------------------------------------------- E3 connector with fake credentials; incomplete data must be refused
def e3():
    insert({"doctype": "ETA Connector", "company": COMPANY, "environment": "Pre-Production", "client_id": "TEST-FAKE-CLIENT-ID",
            "client_secret": "TEST-FAKE-SECRET", "is_default": 1, "submission_mode": "Manual"})
    conn = get_list("ETA Connector", ["name", "environment", "submission_mode"], {"company": COMPANY})
    R.check("E3_connector_saved_as_preproduction_manual", [(c["environment"], c["submission_mode"]) for c in conn], [("Pre-Production", "Manual")])
    out, name, msg = two_step("TEST ETA Business Customer", [])
    print(f"INFO eta save-then-submit with tax master data missing: {out} {msg}")
    R.check("E3_incomplete_invoice_refused_on_save_then_submit", out, "refused")
    try:
        invoice("TEST ETA Business Customer", [], 1)
        one = "submitted"
    except RuntimeError as e:
        one = "refused"
        print("INFO eta one-call create+submit with data missing: " + re.sub(r"\s+", " ", str(e))[:300])
    R.check("E3b_incomplete_invoice_refused_on_one_call_create_and_submit", one, "refused")


step("E3", e3)

# ---------------------------------------------------------------- E4 fake master data -> e-invoice document built locally
def setup_master():
    addr = insert({"doctype": "Address", "address_title": "TEST ETA Branch", "address_type": "Office", "address_line1": "1 TEST Street",
                   "city": "Cairo", "state": "Cairo", "country": "Egypt", "building_number": "1",
                   "links": [{"link_doctype": "Company", "link_name": COMPANY}]})["name"]
    if not get_list("Branch", ["name"], {"name": "TEST ETA BRANCH"}):
        insert({"doctype": "Branch", "branch": "TEST ETA BRANCH", "is_eta_branch": 1, "eta_branch_id": "0", "eta_branch_address": addr})
    act = get_list("ETA Activity Code", ["name"])[0]["name"]
    put("Company", COMPANY, {"eta_issuer_type": "B", "eta_tax_id": FAKE_TAX_ID, "eta_issuer_name": "TEST PARIS GROUP (FAKE)",
                             "eta_default_branch": "TEST ETA BRANCH", "eta_default_activity_code": act})
    uoms = [u["name"] for u in get_list("ETA UOM", ["name"])]
    eta_uom = "EA" if "EA" in uoms else uoms[0]
    for sku in SKUS:
        it = get_doc("Item", sku)
        put("Item", sku, {"eta_code_type": "EGS", "eta_item_code": f"EG-{FAKE_TAX_ID}-{sku}"})
        put("UOM", it["stock_uom"], {"eta_uom": eta_uom})
    put("Customer", "TEST ETA Business Customer", {"eta_receiver_type": "B", "tax_id": FAKE_CUST_TAX_ID})
    types = {t["name"] for t in get_list("ETA Tax Type", ["name"])}
    print(f"INFO eta setup used: activity={act} uom={eta_uom} tax types available={len(types)} has_T1={'T1' in types} has_V009={'V009' in types}")
    return act


ACT = step("E4_setup", setup_master)


def e4():
    out, name, msg = two_step("TEST ETA Business Customer", tax_row(eta_tax_type="T1", eta_tax_sub_type="V009"))
    print(f"INFO eta complete data, business customer WITHOUT an address, save-then-submit: {out} {msg}")
    R.check("E4a_invoice_for_customer_without_address_handled", out, "submitted")
    addr = insert({"doctype": "Address", "address_title": "TEST ETA Customer", "address_type": "Billing", "address_line1": "2 TEST Street",
                   "city": "Giza", "state": "Giza", "country": "Egypt", "building_number": "2",
                   "links": [{"link_doctype": "Customer", "link_name": "TEST ETA Business Customer"}]})["name"]
    put("Customer", "TEST ETA Business Customer", {"customer_primary_address": addr})
    out, name, msg = two_step("TEST ETA Business Customer", tax_row(eta_tax_type="T1", eta_tax_sub_type="V009"))
    print(f"INFO eta complete data, customer with address, save-then-submit: {out} {msg}")
    R.check("E4_invoice_with_complete_tax_data_submits", out, "submitted")
    inv = get_doc("Sales Invoice", name)
    R.check("E4_invoice_totals", (inv["net_total"], inv["total_taxes_and_charges"], inv["grand_total"]), (float(NET), VAT, round(NET + VAT, 2)))
    j = call(APP + "eta_signer.get_eta_invoice_for_signer", docname=inv["name"])
    if not isinstance(j, dict) or j.get("error"):
        print(f"INFO eta e-invoice document not built: {str(j)[:600]}")
        R.check("E4_einvoice_document_built", "error", "built")
        return
    R.check("E4_einvoice_document_built", "built", "built")
    print("INFO eta e-invoice document (fake data): " + json.dumps(j, ensure_ascii=False)[:1500])
    R.check("E4_issuer", (j["issuer"]["type"], j["issuer"]["id"], j["issuer"]["address"]["branchId"]), ("B", FAKE_TAX_ID, "0"))
    R.check("E4_receiver", (j["receiver"]["type"], j["receiver"]["id"]), ("B", FAKE_CUST_TAX_ID))
    R.check("E4_document_type_and_activity", (j["documentType"], j["taxpayerActivityCode"], j["internalID"]), ("I", ACT, inv["name"]))
    R.check("E4_lines_carry_item_codes", sorted((l["itemType"], l["itemCode"], l["quantity"]) for l in j["invoiceLines"]),
            sorted([("EGS", f"EG-{FAKE_TAX_ID}-{SKUS[0]}", 2.0), ("EGS", f"EG-{FAKE_TAX_ID}-{SKUS[1]}", 1.0)]))
    R.check("E4_document_amounts_match_invoice", (j["netAmount"], [(t["taxType"], t["amount"]) for t in j["taxTotals"]], j["totalAmount"]),
            (float(NET), [("T1", VAT)], round(NET + VAT, 2)))
    stored = get_doc("Sales Invoice", inv["name"])
    R.check("E4_nothing_sent_or_signed", (stored.get("eta_uuid") or "", stored.get("eta_signature") or "", stored.get("eta_submission_id") or ""), ("", "", ""))
    print(f"INFO eta status fields on the invoice: eta_status={stored.get('eta_status')} signature_status={stored.get('signature_status')}")
    ret = call("erpnext.accounts.doctype.sales_invoice.sales_invoice.make_sales_return", source_name=inv["name"])
    ret["docstatus"] = 1
    ret = insert({k: v for k, v in ret.items() if not k.startswith("__")})
    jr = call(APP + "eta_signer.get_eta_invoice_for_signer", docname=ret["name"])
    R.check("E4_return_becomes_credit_note", (jr or {}).get("documentType") if isinstance(jr, dict) else str(jr)[:200], "C")


step("E4", e4)

# ---------------------------------------------------------------- E5 e-receipt document for a cashier sale, built locally
def e5():
    profile = "TEST ETA POS"
    comp = get_doc("Company", COMPANY)
    insert({"doctype": "POS Profile", "__newname": profile, "company": COMPANY, "customer": "TEST Walk-in Customer", "warehouse": wh("TEST-WH-BR1"),
            "currency": "EGP", "selling_price_list": "TEST RETAIL", "write_off_account": comp["write_off_account"],
            "write_off_cost_center": comp["cost_center"], "payments": [{"mode_of_payment": "Cash", "default": 1}],
            "applicable_for_users": [{"user": "Administrator", "default": 1}]})
    insert({"doctype": "POS Opening Entry", "period_start_date": now, "posting_date": today, "company": COMPANY, "pos_profile": profile,
            "user": "Administrator", "docstatus": 1, "balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}]})
    put("Company", COMPANY, {"custom_enable_ereceipt": 1})
    put("Customer", "TEST Walk-in Customer", {"eta_receiver_type": "P"})
    insert({"doctype": "ETA POS Connector", "pos_profile": profile, "client_id": "TEST-FAKE-POS-CLIENT", "client_secret": "TEST-FAKE-SECRET",
            "pos_name": "TEST POS 1", "serial_number": "TEST-SERIAL-0001", "pos_os_version": "os", "environment": "Pre-Production"})
    cash = call("erpnext.accounts.doctype.sales_invoice.sales_invoice.get_bank_cash_account", mode_of_payment="Cash", company=COMPANY)["account"]
    posargs = {"is_pos": 1, "is_created_using_pos": 1, "pos_profile": profile, "update_stock": 1, "set_warehouse": wh("TEST-WH-BR1"),
               "account_for_change_amount": cash, "payments": [{"mode_of_payment": "Cash", "amount": round(NET + VAT, 2), "account": cash}]}
    taxes = tax_row(eta_tax_type="T1", eta_tax_sub_type="V009")
    out, name, msg = two_step("TEST Walk-in Customer", taxes, posargs)
    print(f"INFO eta cashier sale to a walk-in customer with NO tax/national id, save-then-submit: {out} {msg}")
    R.check("E5a_walk_in_sale_without_buyer_id_handled", out, "submitted")
    R.check("E5_cashier_sale_with_receipt_checks_submits", out, "submitted")
    sale = get_doc("Sales Invoice", name)
    R.check("E5_sale_total", sale["grand_total"], round(NET + VAT, 2))

    def receipt(docname):
        r = S.post(f"{URL}/api/method/{APP}ereceipt_schema.download_ereceipt_json", data={"docname": docname, "doctype": "Sales Invoice"}, timeout=300)
        try:
            return json.loads(r.text)["receipts"][0], ""
        except Exception:  # noqa: BLE001
            return None, f"http={r.status_code} {short_error(r.text)}"

    rec, err = receipt(sale["name"])
    R.check("E5b_ereceipt_built_for_walk_in_buyer_without_id", "built" if rec else "error", "built")
    if not rec:
        print(f"INFO eta e-receipt for a walk-in buyer without id not built: {err}")
        put("Customer", "TEST Walk-in Customer", {"tax_id": "29001010000000"})   # invented 14 digits, only to see the rest of the path
        out, name, msg = two_step("TEST Walk-in Customer", taxes, posargs)
        print(f"INFO eta second sale after giving the walk-in customer an invented 14-digit id (workaround): {out} {msg}")
        sale = get_doc("Sales Invoice", name)
        rec, err = receipt(sale["name"])
    if not rec:
        print(f"INFO eta e-receipt document not built even with the workaround: {err}")
        R.check("E5_ereceipt_document_built", "error", "built")
        return
    R.check("E5_ereceipt_document_built", "built", "built")
    print("INFO eta e-receipt document (fake data): " + json.dumps(rec, ensure_ascii=False)[:1500])
    R.check("E5_receipt_uuid_is_sha256", bool(re.fullmatch(r"[0-9a-fA-F]{64}", rec["header"]["uuid"] or "")), True)
    R.check("E5_receipt_seller", (rec["seller"]["rin"], rec["seller"]["branchCode"], rec["seller"]["deviceSerialNumber"]), (FAKE_TAX_ID, "0", "TEST-SERIAL-0001"))
    R.check("E5_receipt_type_and_number", (rec["documentType"]["receiptType"], rec["header"]["receiptNumber"]), ("s", sale["name"]))
    R.check("E5_receipt_amounts_match_sale", (rec["netAmount"], [(t["taxType"], t["amount"]) for t in rec["taxTotals"]], rec["totalAmount"]),
            (float(NET), [("T1", VAT)], round(NET + VAT, 2)))
    print(f"INFO eta e-receipt payment method field: {rec.get('paymentMethod')} ; signatures field present: {'signatures' in rec}")
    ret = call("erpnext.accounts.doctype.sales_invoice.sales_invoice.make_sales_return", source_name=sale["name"])
    ret.update({"docstatus": 1, "is_created_using_pos": 1, "payments": [{"mode_of_payment": "Cash", "amount": -round(NET + VAT, 2), "account": cash}]})
    try:
        ret = insert({k: v for k, v in ret.items() if not k.startswith("__")})
        rr = S.post(f"{URL}/api/method/{APP}ereceipt_schema.download_ereceipt_json", data={"docname": ret["name"], "doctype": "Sales Invoice"}, timeout=300)
        rj = json.loads(rr.text)["receipts"][0]
        got = (rj["documentType"]["receiptType"], bool(rj["header"].get("referenceUUID") or rj["header"].get("previousUUID")))
    except Exception as e:  # noqa: BLE001
        got = "error: " + re.sub(r"\s+", " ", str(e))[:260]
    print(f"INFO eta return receipt as built (type, has reference to original): {got}")
    R.check("E5_return_receipt_marked_as_return", got[0] if isinstance(got, tuple) else got, "r")


step("E5", e5)

logs = get_list("ETA Log", ["name"])
R.check("E6_no_submission_was_made", len(logs), 0)

R.blocked("E7_digital_signature", "needs a real ETA e-seal certificate on a USB token or HSM and the vendor's Windows signer program; none may be bought or used here")
R.blocked("E8_login_to_eta_preproduction", "needs a real taxpayer registration and ERP client id/secret issued by the ETA portal; forbidden in this study")
R.not_tested("E9_submission_and_acceptance_by_eta", "sending any document to ETA is forbidden in this study; acceptance by ETA is therefore unknown")
R.not_tested("E10_receipt_qr_and_print_layout", "needs a person looking at a printed receipt")
R.not_tested("E11_with_pos_awesome_together", "the two add-ons were installed on separate test sites, never together")
R.finish("eta_readiness.json")
