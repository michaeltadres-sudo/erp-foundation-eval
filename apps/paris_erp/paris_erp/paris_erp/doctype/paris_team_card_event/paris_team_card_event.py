"""PARIS Team Card Event (TEAM-1 «فريقك»): written by paris_erp.team only (owner only to read); never edited by hand, never deleted."""
from frappe.model.document import Document

from paris_erp import team


class PARISTeamCardEvent(Document):
    def validate(self):
        team.validate_written(self)

    def on_trash(self):
        team.on_trash_locked(self)
