"""Users & Access: what a client administrator may and may not do (services/access_admin.py)."""

from __future__ import annotations

import frappe
from frappe.tests.classes.integration_test_case import IntegrationTestCase

from zatgo_core.services import access_admin as svc

MANAGER = "zg-ua-manager@example.com"
SYSMAN = "zg-ua-sysman@example.com"
STAFF = "zg-ua-staff@example.com"
NEW = "zg-ua-new@example.com"
ALL = (MANAGER, SYSMAN, STAFF, NEW)


def _user(email: str, roles: list[str]) -> None:
    if frappe.db.exists("User", email):
        frappe.delete_doc("User", email, force=True, ignore_permissions=True)
    doc = frappe.get_doc({"doctype": "User", "email": email, "first_name": "ZG UA", "send_welcome_email": 0,
                          "user_type": "System User"}).insert(ignore_permissions=True)
    if roles:
        doc.add_roles(*roles)


class TestUsersAccess(IntegrationTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        frappe.set_user("Administrator")
        from zatgo_core.setup.ensure_role_profiles import ensure_role_profiles
        from zatgo_core.setup.ensure_roles import ensure_roles

        ensure_roles()
        ensure_role_profiles()
        _user(MANAGER, [svc.ACCESS_MANAGER])
        _user(SYSMAN, ["System Manager"])
        _user(STAFF, ["Sales User"])
        frappe.db.commit()

    @classmethod
    def tearDownClass(cls) -> None:
        frappe.set_user("Administrator")
        for email in ALL:
            frappe.db.delete("User Permission", {"user": email})
            if frappe.db.exists("User", email):
                frappe.delete_doc("User", email, force=True, ignore_permissions=True)
        frappe.db.commit()
        super().tearDownClass()

    def as_(self, user: str) -> None:
        frappe.set_user(user)
        self.addCleanup(frappe.set_user, "Administrator")

    # -- the happy paths ------------------------------------------------------------------------------------------

    def test_persona_is_stored_as_role_profile(self):
        self.as_(MANAGER)
        out = svc.set_access(STAFF, persona="ZatGo Sales User")
        self.assertEqual(out["persona"], "ZatGo Sales User")
        self.assertFalse(out["custom"])
        self.assertEqual(out["roles"], ["Sales User"])
        self.assertEqual(svc._own_roles(STAFF), {"Sales User"})

    def test_custom_screens_survive_a_user_save(self):
        self.as_(MANAGER)
        out = svc.set_access(STAFF, roles=["Sales User", "Purchase User"])
        self.assertTrue(out["custom"])
        doc = frappe.get_doc("User", STAFF)
        doc.save(ignore_permissions=True)  # Frappe re-applies a Role Profile on save; custom has none
        self.assertEqual(svc._own_roles(STAFF), {"Sales User", "Purchase User"})

    def test_roles_equal_to_a_persona_stay_a_persona(self):
        self.as_(MANAGER)
        out = svc.set_access(STAFF, persona="ZatGo Stock User", roles=["Stock User"])
        self.assertEqual(out["persona"], "ZatGo Stock User")

    def test_limits_replace_and_remove(self):
        self.as_(MANAGER)
        company = frappe.db.get_value("Company", {}, "name")
        if not company:
            self.skipTest("no Company on this site")
        out = svc.set_limits(STAFF, {"companies": [company]})
        self.assertEqual(out["limits"]["companies"], [company])
        out = svc.set_limits(STAFF, {"companies": []})
        self.assertEqual(out["limits"]["companies"], [])

    def test_limit_to_a_missing_record_is_refused(self):
        self.as_(MANAGER)
        with self.assertRaises(frappe.ValidationError):
            svc.set_limits(STAFF, {"warehouses": ["No Such Warehouse - ZZ"]})

    def test_disable_and_enable(self):
        self.as_(MANAGER)
        self.assertEqual(svc.set_enabled(STAFF, False)["enabled"], 0)
        self.assertEqual(svc.set_enabled(STAFF, True)["enabled"], 1)

    def test_create_person_with_persona(self):
        self.as_(MANAGER)
        if frappe.db.exists("User", NEW):
            frappe.set_user("Administrator")
            frappe.delete_doc("User", NEW, force=True, ignore_permissions=True)
            self.as_(MANAGER)
        out = svc.create_person(NEW, "New", persona="ZatGo Accountant", send_welcome_email=False)
        self.assertEqual(out["persona"], "ZatGo Accountant")
        self.assertEqual(out["roles"], ["Accounts User"])

    def test_overview_lists_people_and_marks_who_is_editable(self):
        self.as_(MANAGER)
        rows = {r["email"]: r for r in svc.overview("zg-ua-")}
        rows.update({r["email"]: r for r in svc.overview("Administrator")})
        self.assertTrue(rows[STAFF]["manageable"])
        self.assertFalse(rows[SYSMAN]["manageable"])  # a System Manager is changed in the User form
        self.assertFalse(rows[MANAGER]["manageable"])  # not oneself
        self.assertNotIn("Administrator", rows)

    def test_preview_follows_the_roles(self):
        self.as_(MANAGER)
        links = {x for sec in svc.preview(["ZatGo Accounts & Inventory"]) for x in sec["links"]}
        self.assertIn("Sales Invoice", links)
        self.assertEqual(svc.preview([]), [])

    # -- escalation is refused -------------------------------------------------------------------------------------

    def test_cannot_give_system_manager(self):
        self.as_(MANAGER)
        with self.assertRaises(frappe.PermissionError):
            svc.set_access(STAFF, roles=["System Manager"])

    def test_cannot_give_access_manager_or_administrator_role(self):
        self.as_(MANAGER)
        for role in (svc.ACCESS_MANAGER, "Administrator", "ZatGo Application Admin"):
            with self.assertRaises(frappe.PermissionError):
                svc.set_access(STAFF, roles=[role])
        with self.assertRaises(frappe.PermissionError):
            svc.set_access_manager(STAFF, True)

    def test_cannot_change_a_system_manager(self):
        self.as_(MANAGER)
        with self.assertRaises(frappe.PermissionError):
            svc.set_access(SYSMAN, persona="ZatGo Sales User")
        with self.assertRaises(frappe.PermissionError):
            svc.set_enabled(SYSMAN, False)

    def test_cannot_change_oneself_or_administrator(self):
        self.as_(MANAGER)
        with self.assertRaises(frappe.PermissionError):
            svc.set_access(MANAGER, persona="ZatGo Sales User")
        with self.assertRaises(frappe.PermissionError):
            svc.set_enabled("Administrator", False)

    def test_a_person_without_the_role_is_refused_everything(self):
        self.as_(STAFF)
        for call in (lambda: svc.overview(), lambda: svc.set_access(NEW, persona="ZatGo Sales User"),
                     lambda: svc.preview([]), lambda: svc.choices("companies")):
            with self.assertRaises(frappe.PermissionError):
                call()

    def test_only_a_system_manager_makes_an_access_manager(self):
        self.as_(SYSMAN)
        out = svc.set_access_manager(STAFF, True)
        self.assertTrue(out["is_access_manager"])
        self.assertTrue(out["custom"])
        # the new manager may keep managing the person's screens but no other manager can be changed by a manager
        frappe.set_user(MANAGER)
        with self.assertRaises(frappe.PermissionError):
            svc.set_access(STAFF, persona="ZatGo Sales User")
        frappe.set_user(SYSMAN)
        self.assertFalse(svc.set_access_manager(STAFF, False)["is_access_manager"])

    def test_no_role_at_all_is_refused(self):
        self.as_(MANAGER)
        with self.assertRaises(frappe.ValidationError):
            svc.set_access(STAFF, roles=[])

    def test_unknown_persona_is_refused(self):
        self.as_(MANAGER)
        with self.assertRaises(frappe.ValidationError):
            svc.set_access(STAFF, persona="Made Up")

    def test_site_edited_role_profile_cannot_widen_the_list(self):
        # The allow-list comes from code, not from the editable Role Profile documents.
        self.assertNotIn("System Manager", svc.ASSIGNABLE_ROLES)
        self.assertNotIn(svc.ACCESS_MANAGER, svc.ASSIGNABLE_ROLES)
