"""PARIS Piece Rate (PIECE-1): the rules (owner only, a reason, logged, never deleted) are in paris_erp.payroll."""
from frappe.model.document import Document

from paris_erp import payroll


class PARISPieceRate(Document):
    def validate(self):
        payroll.validate_piece_rate(self)

    def on_update(self):
        payroll.on_update_piece_rate(self)

    def on_trash(self):
        payroll.on_trash_locked(self)
