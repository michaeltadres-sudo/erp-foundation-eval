"""PARIS Attendance Close (F32, D-086): written only by paris_erp.attendance (the doc_events there refuse any other write; docs/features/F32.md)."""
from frappe.model.document import Document


class PARISAttendanceClose(Document):
    def autoname(self):
        self.name = f"{self.branch}::{self.month}"
