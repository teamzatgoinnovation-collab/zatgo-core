"""Users & Access API: the server side of the Users & Access page. Every rule is in services/access_admin.py.

Paths: zatgo_core.api.v1.access.<method>. Reads are GET, writes are POST. Callers must be a System Manager or hold
the role "ZatGo Access Manager"; the service refuses everything else (and every escalation) whatever the page sends.
"""

from __future__ import annotations

from typing import Any

import frappe

from zatgo_core.api.response import ok
from zatgo_core.services import access_admin as svc


def _json(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    return frappe.parse_json(value) if isinstance(value, str) else value


@frappe.whitelist()
def setup() -> dict[str, Any]:
    """Everything the page needs to draw itself: personas, screen switches, limit kinds and whether the caller is a System Manager."""
    svc.require_manager()
    from zatgo_core.permissions.user_limits import KINDS

    return ok({"personas": svc.personas(), "screens": svc.screens(), "limit_kinds": list(KINDS),
               "is_system_manager": svc._is_system_manager()})


@frappe.whitelist()
def people(search: str | None = None, start: int = 0, limit: int = 200) -> dict[str, Any]:
    return ok(svc.overview(search, start, limit))


@frappe.whitelist()
def person(email: str) -> dict[str, Any]:
    return ok(svc.person(email))


@frappe.whitelist()
def preview(roles: Any = None) -> dict[str, Any]:
    return ok(svc.preview(_json(roles, [])))


@frappe.whitelist()
def choices(kind: str, txt: str | None = None) -> dict[str, Any]:
    return ok(svc.choices(kind, txt))


@frappe.whitelist(methods=["POST"])
def create_person(email: str, first_name: str, last_name: str | None = None, persona: str | None = None,
                  roles: Any = None, send_welcome_email: Any = 1) -> dict[str, Any]:
    return ok(svc.create_person(email, first_name, persona or None, _json(roles, None), last_name,
                                bool(int(send_welcome_email))))


@frappe.whitelist(methods=["POST"])
def set_access(email: str, persona: str | None = None, roles: Any = None) -> dict[str, Any]:
    return ok(svc.set_access(email, persona or None, _json(roles, None)))


@frappe.whitelist(methods=["POST"])
def set_limits(email: str, limits: Any = None) -> dict[str, Any]:
    return ok(svc.set_limits(email, _json(limits, {})))


@frappe.whitelist(methods=["POST"])
def set_enabled(email: str, enabled: Any = 1) -> dict[str, Any]:
    return ok(svc.set_enabled(email, bool(int(enabled))))


@frappe.whitelist(methods=["POST"])
def set_access_manager(email: str, on: Any = 1) -> dict[str, Any]:
    return ok(svc.set_access_manager(email, bool(int(on))))
