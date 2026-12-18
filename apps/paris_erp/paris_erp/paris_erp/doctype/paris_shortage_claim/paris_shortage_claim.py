"""PARIS Shortage Claim (D-100): written by paris_erp.shortage_claim only; never deleted or renamed."""
from frappe.model.document import Document


class PARISShortageClaim(Document):
    def before_insert(self):
        from paris_erp.shortage_claim import guard_record

        guard_record(self, "insert")

    def validate(self):
        from paris_erp.shortage_claim import guard_record

        guard_record(self, "insert" if self.is_new() else "change")

    def on_trash(self):
        from paris_erp.shortage_claim import guard_record

        guard_record(self, "delete")

    def before_rename(self, old, new, merge=False):
        from paris_erp.shortage_claim import guard_record

        guard_record(self, "rename")
