"""Seeding print formats on a site whose "PDF Generator" list does not offer chrome (seen on live sites)."""

from __future__ import annotations

import frappe
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.tests.classes.integration_test_case import IntegrationTestCase

from zatgo_core.setup import ensure_print_formats as seed


class TestPrintFormatSeed(IntegrationTestCase):
    def setUp(self) -> None:
        frappe.set_user("Administrator")
        self.setter = make_property_setter("Print Format", "pdf_generator", "options", "wkhtmltopdf", "Text")
        frappe.clear_cache(doctype="Print Format")

    def tearDown(self) -> None:
        frappe.delete_doc("Property Setter", self.setter.name, force=True)
        frappe.clear_cache(doctype="Print Format")
        frappe.db.commit()

    def test_seeding_twice_succeeds_and_keeps_chrome(self) -> None:
        seed.ensure_print_formats()
        seed.ensure_print_formats()  # the second run saves documents that already store "chrome"
        for name in (seed.DEMO_TAX_INVOICE_NAME, seed.DEMO_QUOTATION_AR_NAME, seed.DEMO_DELIVERY_NOTE_AR_NAME):
            self.assertEqual(frappe.db.get_value("Print Format", name, "pdf_generator"), "chrome", name)
