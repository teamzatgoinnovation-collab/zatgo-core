# Copyright (c) 2027, ZatGo Innovation and contributors
# For license information, please see license.txt
"""ZatGo Transaction Category: what a user picks (Electricity, Owner Investment...), mapped once by an accountant to
one ledger account of one company. Users only ever see category_name."""

import frappe
from frappe import _
from frappe.model.document import Document

from zatgo_core.services import cash_bank


class ZatGoTransactionCategory(Document):
    def autoname(self):
        abbr = frappe.get_cached_value("Company", self.company, "abbr") or self.company
        self.name = f"{self.category_name.strip()} - {self.transaction_type} - {abbr}"

    def validate(self):
        self.category_name = (self.category_name or "").strip()
        if self.account:
            cash_bank.check_category_account(self.account, self.company)
        elif self.enabled:
            frappe.throw(_("Choose the accounting account for {0}, or untick Enabled.").format(self.category_name))
        if self.account and self.transaction_type == "Receipt":
            if frappe.db.get_value("Account", self.account, "root_type") == "Expense":
                frappe.msgprint(_("{0} is an expense account. A receipt normally credits income, capital, loans or assets.").format(self.account), indicator="orange")
        if self.account and self.transaction_type == "Payment":
            if frappe.db.get_value("Account", self.account, "root_type") == "Income":
                frappe.msgprint(_("{0} is an income account. A payment normally debits an expense, a withdrawal, a loan or an asset.").format(self.account), indicator="orange")

    def on_trash(self):
        for dt in ("ZatGo Receipt", "ZatGo Payment"):
            if frappe.db.exists(dt, {"category": self.name, "docstatus": ["<", 2]}):
                frappe.throw(_("{0} is used by {1} records. Untick Enabled instead of deleting it.").format(self.category_name, _(dt)))
