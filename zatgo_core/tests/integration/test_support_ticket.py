"""Help menu > Support Ticket: a native Issue for the signed-in user, never for someone else, once per client_id.
Also: the Help items are seeded in Navbar Settings, and the ZatGo ERP sidebar has no "Modules" section."""

from __future__ import annotations

import frappe
from frappe.tests.classes.integration_test_case import IntegrationTestCase
from frappe.utils import random_string

from zatgo_core.api.v1 import support
from zatgo_core.services import erp_workspace, support_ticket


class TestSupportTicket(IntegrationTestCase):
    def tearDown(self) -> None:
        frappe.set_user("Administrator")

    def test_ticket_is_an_issue_raised_by_the_session_user(self) -> None:
        subject = f"Printer jams {random_string(6)}"
        result = support.create_ticket(subject=subject, description="<b>Every</b> time", priority="High")
        issue = frappe.get_doc("Issue", result["name"])
        self.assertTrue(result["created"])
        self.assertEqual(issue.subject, subject)
        self.assertEqual(issue.raised_by, frappe.db.get_value("User", "Administrator", "email") or "Administrator")
        self.assertNotIn("<b>", issue.description, "markup is stripped")

    def test_same_client_id_returns_the_same_ticket(self) -> None:
        client_id = random_string(12)
        first = support.create_ticket(subject="Once only", client_id=client_id)
        again = support.create_ticket(subject="Once only", client_id=client_id)
        self.assertEqual(first["name"], again["name"])
        self.assertFalse(again["created"])

    def test_guest_and_empty_subject_are_refused(self) -> None:
        with self.assertRaises(frappe.ValidationError):
            support_ticket.create_ticket(subject="   ")
        frappe.set_user("Guest")
        with self.assertRaises(frappe.PermissionError):
            support_ticket.create_ticket(subject="Let me in")

    def test_endpoint_is_post_only(self) -> None:
        self.assertEqual(frappe.allowed_http_methods_for_whitelisted_func[support.create_ticket], ["POST"])

    def test_help_items_are_seeded_for_navbar_settings(self) -> None:
        labels = {h["item_label"] for h in frappe.get_hooks("standard_help_items")}
        self.assertTrue({"ERPNext Documentation", "Support Ticket"} <= labels)

    def test_erp_sidebar_has_no_modules_section(self) -> None:
        from zatgo_core.services import app_sidebar

        sections = [i["label"] for i in app_sidebar.desired_items(erp_workspace.app_dict()) if i["type"] == "Section Break"]
        self.assertNotIn("Modules", sections)
