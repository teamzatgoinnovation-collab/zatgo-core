"""Users who may use ZatGo ERP and nothing else.

A user whose only desk role is the ZatGo ERP role (erp_workspace.ROLE) is *confined*: the Apps screen, the sidebar and the
workspace list show ZatGo ERP only, and a bare /desk opens it. Add any other working role (System Manager, an ERPNext role...)
and the user is not confined. Administrator never is.

This tidies navigation; it is not the security boundary. What such a user can open or change is decided by their document
rights (setup/ensure_erp_perms.py): none outside the ERP documents. Hiding is done in the boot payload, like the licence
filter (licensing/desk.py), so a page reload applies a role change.
"""

from __future__ import annotations

from typing import Any

import frappe

from zatgo_core.services import erp_workspace

# Roles every system user has without being given them.
_AUTOMATIC = {"All", "Guest", "Desk User"}


def is_erp_only(user: str | None = None) -> bool:
    user = user or frappe.session.user
    if user in ("Administrator", "Guest"):
        return False
    return set(frappe.get_roles(user)) - _AUTOMATIC == {erp_workspace.ROLE}


def filter_boot(bootinfo: Any) -> None:
    """boot_session: for a confined user keep ZatGo ERP only. Does nothing for everyone else."""
    if not is_erp_only():
        return
    keep = erp_workspace.NAME

    workspaces = bootinfo.get("workspaces")
    if isinstance(workspaces, dict) and isinstance(workspaces.get("pages"), list):
        workspaces["pages"] = [p for p in workspaces["pages"] if _name(p) == keep]

    sidebars = bootinfo.get("workspace_sidebar_item")
    if isinstance(sidebars, dict):
        for key in [k for k in sidebars if str(k).lower() != keep.lower()]:
            sidebars.pop(key, None)

    icons = bootinfo.get("desktop_icons")
    if isinstance(icons, list):
        bootinfo["desktop_icons"] = [i for i in icons if isinstance(i, dict) and keep in (i.get("label"), i.get("link_to"))]

    module_wise = bootinfo.get("module_wise_workspaces")
    if isinstance(module_wise, dict):
        for key in list(module_wise):
            kept = [w for w in (module_wise[key] or []) if w == keep]
            module_wise[key] = kept
    bootinfo["zatgo_erp_only"] = True


def _name(page: Any) -> str | None:
    return page.get("name") if isinstance(page, dict) else getattr(page, "name", None)
