"""Support tickets raised from the Desk Help menu.

A ticket is a native ERPNext `Issue` (Support module), so it shows up in ZatGo Service > Issue and follows the
site's own SLA, assignment and reports. The caller never chooses who raised it: `raised_by` is always the session
user, and a repeated submit with the same `client_id` returns the ticket already created.

`Issue` is not writable by every Desk user, so the insert skips the DocType permission check -- only after the
caller is a real (non-Guest, enabled) user, the fields are validated here, and `raised_by` is forced to that user.
"""

from __future__ import annotations

import frappe
from frappe import _

PRIORITIES = ("Low", "Medium", "High")
MAX_SUBJECT = 140
MAX_DESCRIPTION = 5000
_CLIENT_ID_TTL = 24 * 60 * 60


def _clean(value, limit: int) -> str:
    return frappe.utils.strip_html_tags(str(value or "")).strip()[:limit]


def _cache_key(user: str, client_id: str) -> str:
    return f"zatgo_support_ticket|{user}|{client_id}"


def create_ticket(subject: str, description: str = "", priority: str = "Medium", client_id: str = "") -> dict:
    """Create (or return, for a repeated `client_id`) the session user's support ticket."""
    user = frappe.session.user
    if user == "Guest" or not frappe.db.get_value("User", user, "enabled"):
        raise frappe.PermissionError(_("Authentication required"))

    subject = _clean(subject, MAX_SUBJECT)
    if not subject:
        frappe.throw(_("Please describe the problem in a subject line."))
    description = _clean(description, MAX_DESCRIPTION)
    priority = priority if priority in PRIORITIES else "Medium"
    client_id = _clean(client_id, 64)

    cache = frappe.cache()
    if client_id:
        existing = cache.get_value(_cache_key(user, client_id))
        if existing and frappe.db.exists("Issue", existing):
            return _result(existing, created=False)

    doc = frappe.get_doc(
        {
            "doctype": "Issue",
            "subject": subject,
            "description": description or subject,
            "priority": priority if frappe.db.exists("Issue Priority", priority) else None,
            "raised_by": frappe.db.get_value("User", user, "email") or user,
            "via_customer_portal": 0,
        }
    )
    doc.insert(ignore_permissions=True)
    if client_id:
        cache.set_value(_cache_key(user, client_id), doc.name, expires_in_sec=_CLIENT_ID_TTL)
    return _result(doc.name, created=True)


def _result(name: str, created: bool) -> dict:
    return {"name": name, "created": created, "route": f"/desk/issue/{name}"}
