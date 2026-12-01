"""D-041 WP1: seal 0 covers every audit row that exists when the chain starts (old rows keep their empty new fields; they are immutable and the
seal records the hash of their content as it is now). Idempotent: does nothing when a seal exists."""
import frappe


def execute():
    if not frappe.db.exists("DocType", "PARIS Audit Seal") or frappe.db.count("PARIS Audit Seal"):
        return
    from paris_erp import audit_chain

    audit_chain.seal_pending(full=True)
