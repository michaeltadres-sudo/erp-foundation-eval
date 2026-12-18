"""PARIS Attendance (F32, D-086): written only by paris_erp.attendance (the doc_events there refuse any other write; docs/features/F32.md)."""
from frappe.model.document import Document


class PARISAttendance(Document):
    def autoname(self):
        # one row per employee per day: a second check-in of the same day collides on the name (a race cannot make two)
        self.name = f"ATT-{self.att_date}-{self.employee}"
