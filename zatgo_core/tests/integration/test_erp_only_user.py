"""A user whose only desk role is the ZatGo ERP role sees ZatGo ERP and nothing else in the Desk navigation."""

from __future__ import annotations

import frappe
from frappe.tests.classes.integration_test_case import IntegrationTestCase

from zatgo_core.services import erp_only, erp_workspace


def _user(email: str, roles: list[str]) -> str:
    if frappe.db.exists("User", email):
        frappe.delete_doc("User", email, force=True, ignore_permissions=True)
    doc = frappe.get_doc({"doctype": "User", "email": email, "first_name": "ZG ErpOnly", "send_welcome_email": 0,
                          "user_type": "System User"})
    doc.insert(ignore_permissions=True)
    doc.add_roles(*roles)
    return email


def _boot() -> frappe._dict:
    return frappe._dict(
        workspaces={"pages": [{"name": "ZatGo ERP"}, {"name": "Buying"}, {"name": "Stock"}]},
        workspace_sidebar_item={"zatgo erp": {"items": []}, "buying": {"items": []}, "home": {"items": []}},
        desktop_icons=[{"label": "ZatGo ERP"}, {"label": "Buying"}, {"label": "Home"}],
        module_wise_workspaces={"Accounts": ["ZatGo ERP", "Buying"]},
    )


class TestErpOnlyUser(IntegrationTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        frappe.set_user("Administrator")
        from zatgo_core.setup.ensure_roles import ensure_roles

        ensure_roles()
        cls.only = _user("zg-erponly@example.com", [erp_workspace.ROLE])
        cls.plus = _user("zg-erpplus@example.com", [erp_workspace.ROLE, "Stock User"])
        cls.none = _user("zg-erpnone@example.com", ["Stock User"])

    @classmethod
    def tearDownClass(cls) -> None:
        frappe.set_user("Administrator")
        for u in (cls.only, cls.plus, cls.none):
            frappe.delete_doc("User", u, force=True, ignore_permissions=True)
        super().tearDownClass()

    def test_who_is_confined(self):
        self.assertTrue(erp_only.is_erp_only(self.only))
        self.assertFalse(erp_only.is_erp_only(self.plus))  # another working role: not confined
        self.assertFalse(erp_only.is_erp_only(self.none))
        self.assertFalse(erp_only.is_erp_only("Administrator"))
        self.assertFalse(erp_only.is_erp_only("Guest"))

    def test_the_boot_payload_keeps_zatgo_erp_only_for_a_confined_user(self):
        frappe.set_user(self.only)
        try:
            boot = _boot()
            erp_only.filter_boot(boot)
        finally:
            frappe.set_user("Administrator")
        self.assertEqual([p["name"] for p in boot.workspaces["pages"]], ["ZatGo ERP"])
        self.assertEqual(list(boot.workspace_sidebar_item), ["zatgo erp"])
        self.assertEqual([i["label"] for i in boot.desktop_icons], ["ZatGo ERP"])
        self.assertEqual(boot.module_wise_workspaces, {"Accounts": ["ZatGo ERP"]})
        self.assertTrue(boot.zatgo_erp_only)

    def test_everyone_else_sees_the_boot_payload_unchanged(self):
        for user in (self.plus, "Administrator"):
            frappe.set_user(user)
            try:
                boot = _boot()
                erp_only.filter_boot(boot)
            finally:
                frappe.set_user("Administrator")
            self.assertEqual(len(boot.desktop_icons), 3, user)
            self.assertEqual(len(boot.workspaces["pages"]), 3, user)
            self.assertNotIn("zatgo_erp_only", boot, user)

    def test_a_confined_user_starts_on_zatgo_erp(self):
        from zatgo_core.events.boot import _start_route

        frappe.set_user(self.only)
        try:
            route = _start_route()
        finally:
            frappe.set_user("Administrator")
        self.assertIn("zatgo-erp", route or "")
