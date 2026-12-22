"""PARIS Team Card (TEAM-1, D-139): written by the team only (paris_erp.team), read by the owner alone."""
from frappe.model.document import Document

from paris_erp import team


class PARISTeamCard(Document):
    def validate(self):
        team.validate_row(self)

    def on_trash(self):
        team.refuse_change(self)

    def before_rename(self, old, new, merge=False):
        team.refuse_change(self)
