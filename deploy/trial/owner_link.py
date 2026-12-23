"""TRIAL-HOST: a one-time link for the trial copy's owner to choose his own password (Frappe's own /update-password page). Runs inside the backend
container from bootstrap.sh. The link works once (Frappe clears the key when it is used) and for 30 minutes; it is printed once on the console of
the person who runs bootstrap.sh, and never written to a file or a log here. Fake data only."""
import frappe

frappe.init(site="frontend", sites_path=".")
frappe.connect()
try:
    from paris_erp.owner import owner_account

    owner = owner_account()
    if not owner or owner == "Administrator":
        raise SystemExit("no designated owner on this site")
    frappe.db.set_single_value("System Settings", "reset_password_link_expiry_duration", 1800)
    u = frappe.get_doc("User", owner)
    link = u._reset_password(send_email=False)
    frappe.db.commit()
    print("OWNER_USER " + u.name, flush=True)
    print("OWNER_LINK " + link, flush=True)
finally:
    frappe.destroy()
