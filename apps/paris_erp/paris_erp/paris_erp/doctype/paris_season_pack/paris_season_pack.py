"""PARIS Season Pack (F14, D-083): written by paris_erp.season_pack only; never changed after approval, never deleted or renamed."""
from frappe.model.document import Document


class PARISSeasonPack(Document):
    def before_insert(self):
        from paris_erp.season_pack import guard_record

        guard_record(self, "insert")

    def validate(self):
        from paris_erp.season_pack import guard_record

        guard_record(self, "insert" if self.is_new() else "change")

    def on_trash(self):
        from paris_erp.season_pack import guard_record

        guard_record(self, "delete")

    def before_rename(self, old, new, merge=False):
        from paris_erp.season_pack import guard_record

        guard_record(self, "rename")
