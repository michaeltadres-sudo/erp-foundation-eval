"""PARIS Campaign (F28, D-085): the rules are in paris_erp.campaigns; this controller only calls them."""
from frappe.model.document import Document

from paris_erp import campaigns


class PARISCampaign(Document):
    def validate(self):
        campaigns.validate(self)

    def on_update(self):
        campaigns.on_update(self)

    def on_trash(self):
        campaigns.on_trash(self)

    def before_rename(self, old, new, merge=False):
        campaigns.refuse_rename(self)
