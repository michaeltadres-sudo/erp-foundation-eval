"""F6: a record of the data import wizard (paris_erp/data_import.py). Written by the server only; the doctype is owner-only (data_import.has_permission)."""
import frappe  # noqa: F401
from frappe.model.document import Document


class PARISImportPreset(Document):
    pass
