"""Delta feed for local-first clients (see services/sync_changes.py)."""

from __future__ import annotations

from typing import Any

import frappe

from zatgo_core.api.response import ok
from zatgo_core.api.validators import require_login
from zatgo_core.services import sync_changes


@frappe.whitelist()
def entities() -> dict[str, Any]:
    """The entities a client may pull."""
    require_login()
    return ok({"entities": sync_changes.entity_names()})


@frappe.whitelist()
def list(entity: str, since: str | None = None, page: int | str = 1, page_size: int | str = 100) -> dict[str, Any]:
    """Rows of `entity` changed at or after `since` (the newest `modified` the client holds; blank = everything),
    oldest first, 100 per page at most. Cancelled/disabled/deleted records come back with `disabled: 1`."""
    require_login()
    rows = sync_changes.list_changes(entity, since, page, page_size)
    return ok(rows, meta={"entity": entity, "since": since, "page": int(page or 1), "count": len(rows), "now": frappe.utils.now()})
