"""D-065 (Michael, 4 Dec 2026): mandatory owner device binding is ON from now on, by code. The old site config key paris_device_binding_required (OFF by default) is removed:
its presence would now be an out-of-band change (paris_erp.emergency.check_drift). The values the switches have now become the expected ones. Safe for an existing site: an
owner who has a passkey keeps it; an owner without one must enrol it through the first-device window (bench + one-time enrolment code) before any sensitive action - recorded
in one row and told to him in his desk."""
import frappe
from frappe.installer import update_site_config


def execute():
    from paris_erp import audit_log, emergency
    from paris_erp.owner import owner_account
    from paris_erp.stepup import _conf_raw, devices

    was = _conf_raw("paris_device_binding_required")
    if was not in (None, ""):
        update_site_config("paris_device_binding_required", "None")          # Frappe removes a key given the value "None"
    emergency.expect_current()
    owner = owner_account()
    has = bool(owner and devices(owner))
    audit_log.log("access_mode_change", "PARIS Settings", "PARIS Settings", reason="D-065: mandatory device binding is ON by code; the site config key is removed",
                  branch="(access control)", sensitivity="owner", outcome="allowed", rule="AC-FIRST-DEVICE", route="migrate",
                  details={"control": "device binding", "os_user": "migrate", "before": {"binding_config": was}, "after": {"binding_required": True},
                           "owner_has_passkey": has})
    if owner and not has:
        try:
            n = frappe.get_doc({"doctype": "Notification Log", "for_user": owner, "type": "Alert",
                                "subject": "PARIS: a passkey is now required for every security action. Ask for a first-device window and its enrolment code on the server."})
            n.flags.ignore_permissions = True
            n.insert()
        except Exception:  # noqa: BLE001
            pass
