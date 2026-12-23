"""ZatGo ERP is for selected users: only the role "ZatGo Accounts & Inventory" (and Administrator) sees it.

Until 1.0.1 System Manager and ERPNext's working roles saw it too. To keep anyone from losing the workspace on this release,
the role is given once to every enabled desk user who held one of those roles; an administrator removes it where it is not
wanted (User form -> Roles, or a Role Profile). The Workspace and its Apps-screen icon are then limited to the role. After
this patch the site's own role edits are kept (services/erp_workspace.sync_erp_desk no longer resets them)."""

from __future__ import annotations

import frappe

from zatgo_core.services.erp_workspace import LEGACY_ROLES, NAME, ROLE, ROLES

_SKIP_USERS = ("Administrator", "Guest")


def execute() -> None:
    if not frappe.db.exists("Role", ROLE):
        frappe.get_doc({"doctype": "Role", "role_name": ROLE, "desk_access": 1}).insert(ignore_permissions=True)
    grant_to_legacy_holders()
    limit_to_role("Workspace", NAME)
    limit_to_role("Desktop Icon", NAME)
    frappe.clear_cache()


def grant_to_legacy_holders() -> int:
    """Give ROLE to the enabled system users holding a legacy role. Returns how many were granted."""
    holders = frappe.get_all(
        "Has Role", filters={"role": ("in", LEGACY_ROLES), "parenttype": "User"}, pluck="parent", distinct=True
    )
    granted = 0
    for user in holders:
        if user in _SKIP_USERS:
            continue
        enabled, user_type = frappe.db.get_value("User", user, ["enabled", "user_type"]) or (0, "")
        if not enabled or user_type != "System User":
            continue
        if frappe.db.exists("Has Role", {"parent": user, "parenttype": "User", "role": ROLE}):
            continue
        frappe.get_doc(
            {"doctype": "Has Role", "parent": user, "parenttype": "User", "parentfield": "roles", "role": ROLE}
        ).insert(ignore_permissions=True)
        granted += 1
    return granted


def limit_to_role(doctype: str, name: str) -> bool:
    """Make the roles of this Workspace / Desktop Icon exactly ROLES. False when it does not exist or already is."""
    if not frappe.db.exists(doctype, name):
        return False
    doc = frappe.get_doc(doctype, name)
    if {r.role for r in doc.get("roles", [])} == set(ROLES):
        return False
    doc.set("roles", [{"role": r} for r in ROLES])
    doc.flags.ignore_links = True
    doc.save(ignore_permissions=True)
    return True
