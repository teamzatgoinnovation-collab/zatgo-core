"""Record limits of a person: User Permissions that apply to every DocType ("this user sees only these ...").

One place for both callers: the bench command `setup.ensure_role_profiles.restrict_user` (add only) and the
Users & Access page (`services/access_admin.py`, replace the person's whole selection). Every limit is a standard
`User Permission`, enforced by Frappe; nothing here is a second source of truth.
"""

from __future__ import annotations

from typing import Iterable

import frappe

# key -> DocType the limit points at
KINDS: dict[str, str] = {
    "companies": "Company",
    "warehouses": "Warehouse",
    "item_groups": "Item Group",
    "items": "Item",
    "customers": "Customer",
}


def current_limits(user: str) -> dict[str, list[str]]:
    """The user's all-DocType limits, grouped by kind. Limits made for one DocType only (set by hand) are not listed."""
    by_doctype = {doctype: key for key, doctype in KINDS.items()}
    out: dict[str, list[str]] = {key: [] for key in KINDS}
    rows = frappe.get_all(
        "User Permission",
        filters={"user": user, "apply_to_all_doctypes": 1, "allow": ("in", list(by_doctype))},
        fields=["allow", "for_value"],
        order_by="for_value asc",
    )
    for row in rows:
        out[by_doctype[row.allow]].append(row.for_value)
    return out


def apply_limits(user: str, wanted: dict[str, Iterable[str] | None], *, replace: bool) -> dict[str, list[str]]:
    """Make `user`'s limits match `wanted` ({kind: values}). A kind that is missing or None is left alone.

    replace=False only adds what is missing (the bench command); replace=True also removes the limits of that kind that
    are not wanted any more (the page). Idempotent. Returns {"added": [User Permission names], "removed": [...]}."""
    plan: dict[str, list[str]] = {}
    for key, values in wanted.items():
        if key not in KINDS or values is None:
            continue
        plan[key] = sorted({str(v).strip() for v in values if str(v).strip()})
    for key, values in plan.items():
        for value in values:
            if not frappe.db.exists(KINDS[key], value):
                frappe.throw(f"No such {KINDS[key]}: {value}")

    existing = current_limits(user)
    added: list[str] = []
    removed: list[str] = []
    for key, values in plan.items():
        doctype = KINDS[key]
        for value in values:
            if value in existing[key]:
                continue
            doc = frappe.get_doc({"doctype": "User Permission", "user": user, "allow": doctype, "for_value": value,
                                  "apply_to_all_doctypes": 1}).insert(ignore_permissions=True)
            added.append(doc.name)
        if replace:
            for value in existing[key]:
                if value in values:
                    continue
                name = frappe.db.get_value("User Permission", {"user": user, "allow": doctype, "for_value": value,
                                                               "apply_to_all_doctypes": 1})
                if name:
                    frappe.delete_doc("User Permission", name, ignore_permissions=True)
                    removed.append(name)
    return {"added": added, "removed": removed}
