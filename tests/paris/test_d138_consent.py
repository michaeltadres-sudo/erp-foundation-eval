"""D-138 (2) (Michael, 22 Dec 2026, replacing D-134 (3)): a customer who leaves his number counts as agreeing to offers; he stops them by
sending a stop message on WhatsApp or by leaving the group. The owner setting campaign_consent_by_number (default on) says which basis the
campaigns use; off = the recorded-consent basis of D-134 (3). Incoming WhatsApp stop messages mark the customer as opted out. Pure Python."""
import json
import pathlib
import re
import sys

APP = pathlib.Path(__file__).resolve().parents[2] / "apps" / "paris_erp"
sys.path.insert(0, str(APP))
from paris_erp import campaign_logic as L  # noqa: E402

PKG = APP / "paris_erp"
TODAY = __import__("datetime").date(2026, 12, 22)


def cust(c, phone, consented=0, opted_out=0):
    return {"customer": c, "name": c, "phone": phone, "opted_out": opted_out, "consented": consented}


def test_number_left_counts_as_consent():
    inc, exc = L.segment([cust("A", "01012345678"), cust("B", "01112345678", opted_out=1)], {}, TODAY, require_consent=False)
    assert [c["customer"] for c in inc] == ["A"] and ("B", "opted_out") in exc


def test_stop_words():
    for t in ("وقف", "اوقف", "أوقف العروض", "ستوب", "STOP", "stop please", "الغاء", "إلغاء الاشتراك", "مش عايز عروض", "كفاية",
              "  وقّف!!  ", "ماتبعتليش تاني", "unsubscribe", "لا ترسل"):
        assert L.is_stop_request(t), t
    for t in ("", None, "عايز اعرف الجاكت لسه موجود ولا وقف انتاجه في المحل اللي في الشارع التاني", "بكام الفستان", "شكرا",
              "الطلب وصل؟", "متى تفتحوا"):
        assert not L.is_stop_request(t), t


def test_inbound_event():
    assert L.inbound_stops("message", "وقف") is True
    assert L.inbound_stops("left_group", None) is True
    assert L.inbound_stops("message", "بكام") is False
    assert L.inbound_stops("joined_group", "وقف") is False


def test_mask_phone():
    assert L.mask_phone("01012345678") == "*******5678"


def test_setting_and_the_campaign_path():
    s = json.loads((PKG / "paris_erp" / "doctype" / "paris_settings" / "paris_settings.json").read_text(encoding="utf-8"))
    f = {x["fieldname"]: x for x in s["fields"]}
    assert f["campaign_consent_by_number"]["fieldtype"] == "Check" and f["campaign_consent_by_number"].get("permlevel") == 1
    lim = (PKG / "limits.py").read_text(encoding="utf-8")
    assert "campaign_consent_by_number" in lim
    inst = (PKG / "install.py").read_text(encoding="utf-8")
    assert '"campaign_consent_by_number": 1' in inst
    c = (PKG / "campaigns.py").read_text(encoding="utf-8")
    seg = re.search(r"def _segment\(doc\):(.*?)\n\n\ndef ", c, re.S).group(1)
    assert "_consent_required()" in seg


def test_inbound_method_is_post_and_gated_by_its_own_action():
    c = (PKG / "campaigns.py").read_text(encoding="utf-8")
    m = re.search(r'@frappe.whitelist\(methods=\["POST"\]\)\ndef receive_whatsapp\(', c)
    assert m
    body = c[m.end():c.find("\n\n\n", m.end())]
    assert '"CAMP-INBOUND"' in body and "allow_guest" not in c[m.start() - 5:m.end()]
    assert '"CAMP-INBOUND": ("PARIS WhatsApp Gateway",)' in c
