"""Care Of (C/O) + Salesman on Sales Invoice, default Care Of on Customer.

`Sales Invoice.custom_care_of` is optional and editable after submit (it is a
print-only label, no accounting effect). `Customer.custom_default_care_of`
pre-fills it on a new invoice (public/js/sales_invoice.js).
"""

from __future__ import annotations

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute() -> None:
    fields = {}
    if frappe.db.exists("DocType", "Sales Invoice"):
        fields["Sales Invoice"] = [
            {
                "fieldname": "custom_care_of",
                "label": "Care Of",
                "fieldtype": "Data",
                "insert_after": "customer_name",
                "allow_on_submit": 1,
                "translatable": 0,
                "description": "Printed as C/O under the customer name.",
            },
            {
                "fieldname": "custom_salesman",
                "label": "Salesman",
                "fieldtype": "Link",
                "options": "Sales Person",
                "insert_after": "custom_care_of",
                "allow_on_submit": 1,
                "hidden": 1,
                "description": "Shown when ZatGo System Settings > Show Salesman on Sales Invoice is ticked.",
            },
        ]
    if frappe.db.exists("DocType", "Customer"):
        fields["Customer"] = [
            {
                "fieldname": "custom_default_care_of",
                "label": "Default Care Of",
                "fieldtype": "Data",
                "insert_after": "customer_name",
                "translatable": 0,
                "description": "Pre-filled as Care Of on new Sales Invoices for this customer.",
            }
        ]
    if fields:
        create_custom_fields(fields, update=True)
        frappe.db.commit()
