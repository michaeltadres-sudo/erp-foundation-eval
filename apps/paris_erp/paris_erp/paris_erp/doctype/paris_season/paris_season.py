import frappe  # noqa: F401
from frappe.model.document import Document


class PARISSeason(Document):
    def validate(self):
        from paris_erp.season import validate_season

        validate_season(self)
