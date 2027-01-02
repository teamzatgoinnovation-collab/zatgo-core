# Copyright (c) 2027, ZatGo Innovation and contributors
# For license information, please see license.txt
"""ZatGo Internal Transfer: money moved between Cash and Bank accounts of one company, one Journal Entry."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from zatgo_core.services import cash_bank


class ZatGoInternalTransfer(Document):
    def validate(self):
        self.amount = flt(self.amount)
        cash_bank._require_positive(self.amount)
        if self.docstatus == 0:
            self.status = "Draft"
        if not self.company:
            frappe.throw(_("Please choose the company."))
        if self.transfer_from == self.transfer_to:
            frappe.throw(_("Transfer From and Transfer To cannot be the same account."))
        for field in ("transfer_from", "transfer_to"):
            cash_bank.check_cash_bank_account(self.get(field), self.company)
        cash_bank.check_duplicate(self, "transfer_from")

    def on_submit(self):
        for field in ("transfer_from", "transfer_to"):
            cash_bank.check_cash_bank_account(self.get(field), self.company)
        je = cash_bank.post_entry(self, self.transfer_to, self.transfer_from)  # Dr destination, Cr source
        self.db_set({"journal_entry": je, "status": "Submitted"})

    def on_cancel(self):
        cash_bank.reverse_entry(self)
        self.db_set("status", "Cancelled")
