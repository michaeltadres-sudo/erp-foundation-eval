"""PARIS Campaign Redemption (F28, D-085): written by paris_erp.campaigns only; never changed, deleted or renamed by hand."""
from frappe.model.document import Document

from paris_erp import campaigns


class PARISCampaignRedemption(Document):
    def validate(self):
        campaigns.validate_row(self)

    def on_trash(self):
        campaigns.refuse_row_change(self)

    def before_rename(self, old, new, merge=False):
        campaigns.refuse_row_change(self)
