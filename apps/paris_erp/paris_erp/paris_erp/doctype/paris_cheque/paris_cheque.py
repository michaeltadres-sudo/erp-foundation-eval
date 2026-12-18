"""PARIS Cheque (F10, D-083): the rules are in paris_erp.cheques; this controller only calls them."""
from frappe.model.document import Document

from paris_erp import cheques


class PARISCheque(Document):
    def _validate_links(self, *args, **kwargs):
        # Frappe checks the links before any hook runs: a new cheque gets its party type and loses the client's controlled fields first
        cheques.before_validate(self)
        return super()._validate_links(*args, **kwargs)

    def before_validate(self):
        cheques.before_validate(self)

    def validate(self):
        cheques.validate(self)

    def after_insert(self):
        cheques.after_insert(self)

    def on_trash(self):
        cheques.on_trash(self)

    def before_rename(self, old, new, merge=False):
        cheques.before_rename(self, old, new, merge)
