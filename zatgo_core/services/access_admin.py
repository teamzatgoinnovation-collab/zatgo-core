"""Users & Access: the rules behind the "Users & Access" Desk page (page/zg_users_access, api/v1/access.py).

A client administrator gives people a ready-made role (a *persona* = a Role Profile), switches single screens on or off,
and limits a person to a company / warehouse / item group / customer. Everything is stored in standard records (User,
Has Role, Role Profile, User Permission) and enforced by Frappe; nothing here is a second permission system.

The rules live here, on the server. The page only shows them:

* Who may use it: Administrator, a System Manager, or a holder of the role "ZatGo Access Manager".
* What may be given: only the roles in ASSIGNABLE_ROLES, which are built from the CODE table PERSONAS (never from the
  Role Profile documents, which a site may edit). System Manager, Administrator and the like can never be given here.
  "ZatGo Access Manager" itself is given only by a System Manager.
* Whom: a System User who is not Administrator / Guest, not the caller, and whose roles are all ones this page manages.
  A person who also holds any other role (a System Manager, an accountant with ERPNext roles...) is changed in the User form.
* A Role Profile makes Frappe reset the person's roles to the profile's on every save. So a persona is stored as the profile;
  anything custom (own screens, or Access Manager) is stored as plain roles with no profile and is labelled "Custom".
* New people count against the licence's user limit: the licence gate runs on every User save (licensing/gate.py).
"""

from __future__ import annotations

from typing import Any, Iterable

import frappe
from frappe import _
from frappe.utils import cint

from zatgo_core.constants.roles import ROLES
from zatgo_core.permissions import user_limits
from zatgo_core.services import erp_workspace

ACCESS_MANAGER = ROLES["ACCESS_MANAGER"]
_AUTOMATIC = {"All", "Guest", "Desk User"}
_NEVER = {"Administrator", "Guest"}

# (profile name, label, one-line description, roles). The roles are the source of truth for what may be assigned.
PERSONAS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("ZatGo ERP User", "ZatGo ERP (everyday accounts and stock)",
     "Opens ZatGo ERP only: invoices, orders, payments, items and the standard reports.", ("ZatGo Accounts & Inventory",)),
    ("ZatGo Sales User", "Sales", "Customers, quotations, sales orders and sales invoices.", ("Sales User",)),
    ("ZatGo Sales Manager", "Sales manager", "Everything in Sales, plus the manager's reports and settings.",
     ("Sales Manager", "Sales User")),
    ("ZatGo Purchase User", "Purchases", "Suppliers, purchase orders and purchase invoices.", ("Purchase User",)),
    ("ZatGo Stock User", "Storekeeper", "Items, stock entries and delivery or receipt of goods.", ("Stock User",)),
    ("ZatGo Restricted Stock User", "Storekeeper (own store only)",
     "Like Storekeeper. Add a warehouse or item-group limit so they see only their own store.", ("Stock User",)),
    ("ZatGo Accountant", "Accountant", "Journal entries, payments, ledgers and financial reports.", ("Accounts User",)),
)
PERSONA = {p[0]: p for p in PERSONAS}
# Roles this page may add to or remove from a person (all of them are working roles with no administrative power).
ASSIGNABLE_ROLES: frozenset[str] = frozenset(r for p in PERSONAS for r in p[3])
# Roles a managed person may hold: the assignable ones, plus Access Manager (kept, never added by a non-System Manager).
_MANAGED_ROLES = ASSIGNABLE_ROLES | {ACCESS_MANAGER}


# -- who may do what -------------------------------------------------------------------------------------------------

def _is_system_manager() -> bool:
    return frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles()


def require_manager() -> None:
    if not (_is_system_manager() or ACCESS_MANAGER in frappe.get_roles()):
        frappe.throw(_("You are not allowed to manage users' access."), frappe.PermissionError)


def _own_roles(user: str) -> set[str]:
    """The roles stored on a user (read from the table, never from the role cache), without the automatic ones."""
    return set(frappe.get_all("Has Role", filters={"parent": user, "parenttype": "User"}, pluck="role")) - _AUTOMATIC


def _target(email: str) -> frappe.model.document.Document:
    """The User to change, after the rules about whom a caller may change."""
    require_manager()
    if not email or not frappe.db.exists("User", email):
        frappe.throw(_("No such user: {0}").format(email))
    if email in _NEVER or email == frappe.session.user:
        frappe.throw(_("You cannot change this user's access here."), frappe.PermissionError)
    doc = frappe.get_doc("User", email)
    if doc.user_type != "System User":
        frappe.throw(_("Only desk users can be managed here."), frappe.PermissionError)
    if not _own_roles(email) <= _MANAGED_ROLES:
        frappe.throw(_("{0} has roles that are not managed here. Change them in the User form.").format(email),
                     frappe.PermissionError)
    if ACCESS_MANAGER in _own_roles(email) and not _is_system_manager():
        frappe.throw(_("Only a System Manager can change an Access Manager."), frappe.PermissionError)
    return doc


def _check_roles(roles: Iterable[str]) -> list[str]:
    roles = sorted({str(r).strip() for r in roles if str(r).strip()})
    bad = [r for r in roles if r not in ASSIGNABLE_ROLES]
    if bad:
        frappe.throw(_("These roles cannot be given here: {0}").format(", ".join(bad)), frappe.PermissionError)
    for r in roles:
        if not frappe.db.exists("Role", r):
            frappe.throw(_("The role {0} does not exist on this site.").format(r))
    return roles


# -- how a person's access is stored and read back -------------------------------------------------------------------

def _label(doc: Any) -> dict[str, Any]:
    """{"persona": profile or None, "label": text, "custom": bool}"""
    profiles = [r.role_profile for r in (doc.get("role_profiles") or [])]
    if len(profiles) == 1 and profiles[0] in PERSONA:
        return {"persona": profiles[0], "label": PERSONA[profiles[0]][1], "custom": False}
    return {"persona": None, "label": _("Custom") if _own_roles(doc.name) else _("No access"), "custom": True}


def _write(doc: Any, roles: list[str], persona: str | None) -> None:
    """Store a person's access: the persona as its Role Profile, or plain roles when custom."""
    keep_manager = ACCESS_MANAGER in _own_roles(doc.name)
    # Frappe mirrors the first profile into the old role_profile_name field and, on save, adds that name back to
    # role_profiles when it is missing there. Clear it, or the person's previous persona survives a change.
    doc.role_profile_name = None
    if persona and not keep_manager:
        doc.set("role_profiles", [{"role_profile": persona}])
        doc.set("roles", [{"role": r} for r in roles])  # Frappe makes them exactly the profile's on save
    else:
        doc.set("role_profiles", [])
        wanted = set(roles) | ({ACCESS_MANAGER} if keep_manager else set())
        doc.set("roles", [{"role": r} for r in sorted(wanted)])
    doc.save(ignore_permissions=True)


# -- reads ------------------------------------------------------------------------------------------------------------

def personas() -> list[dict[str, Any]]:
    out = []
    for name, label, text, roles in PERSONAS:
        out.append({"name": name, "label": _(label), "description": _(text), "roles": list(roles),
                    "ready": all(frappe.db.exists("Role", r) for r in roles)})
    return out


SCREEN_LABELS = {
    "Sales User": "Sales (customers, orders, invoices)",
    "Sales Manager": "Sales manager (extra reports and settings)",
    "Purchase User": "Purchases (suppliers, orders, bills)",
    "Stock User": "Stock and items",
    "Accounts User": "Accounts (payments, journals, ledgers)",
    "ZatGo Accounts & Inventory": "ZatGo ERP workspace (everyday accounts and stock)",
}


def screens() -> list[dict[str, Any]]:
    """The switches of the "Screens" step: one per assignable role, in plain words (preview shows what each opens)."""
    return [{"role": r, "label": _(SCREEN_LABELS.get(r, r))} for r in sorted(ASSIGNABLE_ROLES, key=lambda r: SCREEN_LABELS.get(r, r))]


def _can_open(roles: set[str], item: dict[str, Any]) -> bool:
    kind, target = item.get("link_type"), item.get("link_to")
    if kind == "DocType":
        # Frappe's rule: Custom DocPerm rows, when there are any for the DocType, replace the standard ones.
        rows = (frappe.get_all("Custom DocPerm", filters={"parent": target}, fields=["role", "read", "permlevel"])
                or frappe.get_all("DocPerm", filters={"parent": target}, fields=["role", "read", "permlevel"]))
        return any(r.role in roles and cint(r.read) and not cint(r.permlevel) for r in rows)
    if kind == "Report":
        custom = frappe.get_all("Custom Role", filters={"report": target}, pluck="name")
        owners = (frappe.get_all("Has Role", filters={"parent": custom[0], "parenttype": "Custom Role"}, pluck="role")
                  if custom else frappe.get_all("Has Role", filters={"parent": target, "parenttype": "Report"},
                                                pluck="role"))
        return bool(roles & set(owners))
    if kind == "Page":
        return bool(roles & set(frappe.get_all("Has Role", filters={"parent": target, "parenttype": "Page"},
                                               pluck="role")))
    return False


def preview(roles: Iterable[str]) -> list[dict[str, Any]]:
    """What a person holding exactly these roles would find in ZatGo ERP: [{section, links[label]}]."""
    require_manager()
    held = set(_check_roles(roles))
    out = []
    for label, _icon, items in erp_workspace.SECTIONS:
        links = [i["label"] for i in items if _can_open(held, i)]
        if links:
            out.append({"section": _(label), "links": links})
    return out


def overview(search: str | None = None, start: int = 0, limit: int = 200) -> list[dict[str, Any]]:
    """Desk users with the access they hold, for the People table (searched and paged on the server)."""
    require_manager()
    filters: dict[str, Any] = {"user_type": "System User", "name": ["not in", list(_NEVER)]}
    needle = (search or "").strip()
    or_filters = [["name", "like", f"%{needle}%"], ["full_name", "like", f"%{needle}%"]] if needle else None
    rows = frappe.get_all("User", filters=filters, or_filters=or_filters,
                          fields=["name", "full_name", "enabled", "last_login"], order_by="full_name asc, name asc",
                          start=max(cint(start), 0), page_length=min(max(cint(limit), 1), 500))
    out = []
    for row in rows:
        doc = frappe.get_doc("User", row.name)
        limits = user_limits.current_limits(row.name)
        roles = _own_roles(row.name)
        manageable = roles <= _MANAGED_ROLES and row.name != frappe.session.user and (
            ACCESS_MANAGER not in roles or _is_system_manager())
        out.append({
            "email": row.name, "name": row.full_name, "enabled": cint(row.enabled), "last_login": row.last_login,
            **_label(doc), "roles": sorted(roles), "is_access_manager": ACCESS_MANAGER in roles,
            "limits": {k: v for k, v in limits.items() if v}, "limit_count": sum(len(v) for v in limits.values()),
            "manageable": manageable,
            "note": None if manageable else _("Has roles managed elsewhere (User form)."),
        })
    return out


def person(email: str) -> dict[str, Any]:
    doc = _target(email)
    return {"email": email, "name": doc.full_name, "enabled": cint(doc.enabled), **_label(doc),
            "roles": sorted(_own_roles(email) & ASSIGNABLE_ROLES), "limits": user_limits.current_limits(email),
            "is_access_manager": ACCESS_MANAGER in _own_roles(email)}


def choices(kind: str, txt: str | None = None) -> list[dict[str, str]]:
    """Values for a limit picker (Company, Warehouse, Item Group, Customer, Item)."""
    require_manager()
    doctype = user_limits.KINDS.get(kind)
    if not doctype:
        frappe.throw(_("Unknown limit: {0}").format(kind))
    filters: list[Any] = [["name", "like", f"%{txt}%"]] if txt else []
    return [{"value": n} for n in frappe.get_all(doctype, filters=filters, pluck="name", limit_page_length=50,
                                                 order_by="name asc")]


# -- writes -----------------------------------------------------------------------------------------------------------

def create_person(email: str, first_name: str, persona: str | None = None, roles: Iterable[str] | None = None,
                  last_name: str | None = None, send_welcome_email: bool = True) -> dict[str, Any]:
    """A new desk user with their access. The licence's user limit is checked by the User save itself."""
    require_manager()
    email = (email or "").strip().lower()
    if not email or not (first_name or "").strip():
        frappe.throw(_("Email and first name are required."))
    if frappe.db.exists("User", email):
        frappe.throw(_("{0} already exists. Open them from the list to change their access.").format(email))
    chosen = _roles_for(persona, roles)
    plain = bool(persona) and (roles is None or set(chosen) == set(PERSONA[persona][3]))
    # Roles go in with the first save: Frappe warns "No Roles Specified" about a user inserted without any.
    doc = frappe.get_doc({"doctype": "User", "email": email, "first_name": first_name.strip(),
                          "last_name": (last_name or "").strip() or None, "user_type": "System User",
                          "send_welcome_email": cint(send_welcome_email), "enabled": 1,
                          "role_profiles": [{"role_profile": persona}] if plain else [],
                          "roles": [{"role": r} for r in chosen]})
    doc.insert(ignore_permissions=True)  # the licence gate may refuse here: nothing is half-created
    return person(email)


def _roles_for(persona: str | None, roles: Iterable[str] | None) -> list[str]:
    if persona is not None and persona not in PERSONA:
        frappe.throw(_("Unknown role: {0}").format(persona))
    chosen = _check_roles(roles) if roles is not None else _check_roles(PERSONA[persona][3]) if persona else []
    if not chosen:
        # Frappe turns a user without desk roles into a website user, who could no longer be managed here.
        frappe.throw(_("Choose a role or at least one screen. To stop someone's access, disable them instead."))
    return chosen


def set_access(email: str, persona: str | None = None, roles: Iterable[str] | None = None) -> dict[str, Any]:
    """Give a person a persona (their roles become the persona's) or an exact list of screens/roles (custom)."""
    doc = _target(email)
    chosen = _roles_for(persona, roles)
    is_plain_persona = bool(persona) and (roles is None or set(chosen) == set(PERSONA[persona][3]))
    _write(doc, chosen, persona if is_plain_persona else None)
    return person(email)


def set_limits(email: str, limits: dict[str, Iterable[str]]) -> dict[str, Any]:
    """Make the person's record limits exactly `limits` for each kind given (the others are left alone)."""
    _target(email)
    user_limits.apply_limits(email, dict(limits), replace=True)
    return person(email)


def set_enabled(email: str, enabled: bool) -> dict[str, Any]:
    """Enable or disable a person (a disabled user cannot sign in; nothing of theirs is deleted)."""
    doc = _target(email)
    doc.enabled = cint(enabled)
    doc.save(ignore_permissions=True)  # re-enabling is checked against the licence limit
    return person(email)


def set_access_manager(email: str, on: bool) -> dict[str, Any]:
    """Make someone an Access Manager (a client administrator of people). System Manager only."""
    if not _is_system_manager():
        frappe.throw(_("Only a System Manager can make someone an Access Manager."), frappe.PermissionError)
    if email in _NEVER or email == frappe.session.user or not frappe.db.exists("User", email):
        frappe.throw(_("You cannot change this user's access here."), frappe.PermissionError)
    doc = frappe.get_doc("User", email)
    if not _own_roles(email) <= _MANAGED_ROLES:
        frappe.throw(_("{0} has roles that are not managed here. Change them in the User form.").format(email),
                     frappe.PermissionError)
    roles = _own_roles(email) - {ACCESS_MANAGER}
    if on:
        roles.add(ACCESS_MANAGER)
    doc.role_profile_name = None
    doc.set("role_profiles", [])
    doc.set("roles", [{"role": r} for r in sorted(roles)])
    doc.save(ignore_permissions=True)
    return person(email)
