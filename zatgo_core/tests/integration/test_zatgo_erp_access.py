"""ZatGo ERP is for selected users: only the role (and Administrator) sees the workspace and its icon."""

from __future__ import annotations

import frappe
from frappe.tests.classes.integration_test_case import IntegrationTestCase

from zatgo_core.patches.v1_0_1 import restrict_zatgo_erp_to_role as patch
from zatgo_core.services import erp_workspace


def _user(email: str, roles: list[str]) -> str:
    if frappe.db.exists("User", email):
        frappe.delete_doc("User", email, force=True, ignore_permissions=True)
    doc = frappe.get_doc({"doctype": "User", "email": email, "first_name": "ZG Access", "send_welcome_email": 0,
                          "user_type": "System User"})
    doc.insert(ignore_permissions=True)
    doc.add_roles(*roles)
    return email


def _sees(user: str) -> bool:
    from frappe.desk.desktop import Workspace  # the check Desk and boot.py use

    frappe.set_user(user)
    try:
        ws = Workspace({"name": erp_workspace.NAME, "title": erp_workspace.NAME, "public": 1}, minimal=True)
        return bool(ws.is_permitted())
    finally:
        frappe.set_user("Administrator")


class TestZatgoErpAccess(IntegrationTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        frappe.set_user("Administrator")
        from zatgo_core.setup.ensure_roles import ensure_roles

        ensure_roles()
        erp_workspace.sync_erp_desk()
        patch.limit_to_role("Workspace", erp_workspace.NAME)
        patch.limit_to_role("Desktop Icon", erp_workspace.NAME)
        cls.chosen = _user("zg-erp-chosen@example.com", [erp_workspace.ROLE])
        cls.working = _user("zg-erp-working@example.com", ["Accounts User", "Sales User"])
        cls.manager = _user("zg-erp-sysman@example.com", ["System Manager"])

    @classmethod
    def tearDownClass(cls) -> None:
        frappe.set_user("Administrator")
        for u in (cls.chosen, cls.working, cls.manager):
            frappe.delete_doc("User", u, force=True, ignore_permissions=True)
        super().tearDownClass()

    def test_only_the_chosen_user_and_administrator_see_it(self):
        self.assertTrue(_sees("Administrator"))
        self.assertTrue(_sees(self.chosen))
        self.assertFalse(_sees(self.working))
        self.assertFalse(_sees(self.manager))

    def test_workspace_and_icon_roles_are_exactly_the_zatgo_role(self):
        for doctype in ("Workspace", "Desktop Icon"):
            roles = {r.role for r in frappe.get_doc(doctype, erp_workspace.NAME).roles}
            self.assertEqual(roles, {erp_workspace.ROLE}, doctype)

    def test_a_site_edit_of_the_icon_roles_survives_a_repeated_sync(self):
        icon = frappe.get_doc("Desktop Icon", erp_workspace.NAME)
        icon.append("roles", {"role": "Stock User"})
        icon.flags.ignore_links = True
        icon.save(ignore_permissions=True)
        try:
            erp_workspace.sync_erp_desk()
            roles = {r.role for r in frappe.get_doc("Desktop Icon", erp_workspace.NAME).roles}
            self.assertIn("Stock User", roles)
        finally:
            patch.limit_to_role("Desktop Icon", erp_workspace.NAME)

    def test_patch_grants_the_role_once_to_legacy_holders_only(self):
        no_desk = _user("zg-erp-plain@example.com", [])
        try:
            self.assertFalse(frappe.db.exists("Has Role", {"parent": self.working, "role": erp_workspace.ROLE}))
            granted = patch.grant_to_legacy_holders()
            self.assertGreaterEqual(granted, 2)  # the Accounts/Sales user and the System Manager
            for u in (self.working, self.manager):
                self.assertTrue(frappe.db.exists("Has Role", {"parent": u, "role": erp_workspace.ROLE}))
            self.assertFalse(frappe.db.exists("Has Role", {"parent": no_desk, "role": erp_workspace.ROLE}))
            self.assertFalse(frappe.db.exists("Has Role", {"parent": "Guest", "role": erp_workspace.ROLE}))
            self.assertEqual(patch.grant_to_legacy_holders(), 0)  # idempotent
        finally:
            frappe.delete_doc("User", no_desk, force=True, ignore_permissions=True)
            for u in (self.working, self.manager):
                frappe.db.delete("Has Role", {"parent": u, "role": erp_workspace.ROLE})
