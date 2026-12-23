"""Support ticket raised from the Desk Help menu (thin: the work is in services/support_ticket.py)."""

from __future__ import annotations

import frappe

from zatgo_core.services import support_ticket


@frappe.whitelist(methods=["POST"])
def create_ticket(subject: str, description: str = "", priority: str = "Medium", client_id: str = "") -> dict:
    """Create the session user's support ticket (an ERPNext Issue). Repeating a `client_id` returns the same ticket."""
    return support_ticket.create_ticket(subject, description, priority, client_id)
