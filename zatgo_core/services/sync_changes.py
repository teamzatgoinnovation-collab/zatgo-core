"""Delta feed for local-first clients: rows of an entity changed since a cursor, plus tombstones.

The server stays authoritative; a client keeps a mutable cache of these rows (see `@zatgo/local-first` and
`SharedSDK/dart_sdk`). Rules:

- **Read-only and permission-aware**: `frappe.get_list` (DocPerm + User Permissions), never raw SQL. A caller
  without read access to the DocType is refused, so this endpoint cannot show more than the Desk would.
- **Cursor** = newest `modified` the client has seen. The filter is `modified >= since` (inclusive) so rows that
  share the cursor's timestamp are never skipped; the client merges by id, so a re-sent row is harmless.
  Order is `(modified, name)`, which keeps offset paging stable while nothing changes.
- **Tombstones** (`disabled: 1`): a cancelled document (docstatus 2), a disabled master record, and a deleted
  document (from Frappe's `Deleted Document` log, only when `since` is given -- a first full pull has nothing to
  delete). They are returned with page 1 and are not counted against `page_size`.
"""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, cstr

MAX_PAGE_SIZE = 100

# entity -> DocType and the columns a client may cache. Columns missing on a site (custom fields not yet
# installed) are skipped, never an error.
ENTITIES: dict[str, dict[str, Any]] = {
    "customer": {
        "doctype": "Customer",
        "fields": ["customer_name", "customer_type", "customer_group", "territory", "tax_id", "mobile_no", "email_id", "disabled", "zatgo_client_id"],
    },
    "item": {
        "doctype": "Item",
        "fields": ["item_code", "item_name", "item_group", "stock_uom", "standard_rate", "image", "is_stock_item", "disabled", "zatgo_client_id"],
    },
    "sales_invoice": {
        "doctype": "Sales Invoice",
        "fields": [
            "customer", "customer_name", "company", "posting_date", "grand_total", "outstanding_amount", "currency",
            "status", "docstatus", "is_return", "return_against", "zatgo_client_id",
        ],
    },
    "sales_order": {
        "doctype": "Sales Order",
        "fields": ["customer", "customer_name", "company", "transaction_date", "grand_total", "status", "docstatus", "zatgo_client_id"],
    },
    "payment_entry": {
        "doctype": "Payment Entry",
        "fields": [
            "payment_type", "party", "party_name", "company", "posting_date", "paid_amount", "mode_of_payment",
            "reference_no", "docstatus", "zatgo_client_id",
        ],
    },
}


def entity_names() -> list[str]:
    return sorted(ENTITIES)


def _is_gone(row: dict[str, Any]) -> bool:
    """Cancelled (docstatus 2) or disabled: the client must drop it from its cache."""
    return cint(row.get("docstatus")) == 2 or cint(row.get("disabled")) == 1


def _tombstones(doctype: str, since: str) -> list[dict[str, Any]]:
    if not frappe.db.exists("DocType", "Deleted Document"):
        return []
    rows = frappe.get_all(
        "Deleted Document",
        filters={"deleted_doctype": doctype, "creation": [">=", since]},
        fields=["deleted_name", "creation"],
        order_by="creation asc",
        limit_page_length=0,
    )
    return [{"id": r.deleted_name, "name": r.deleted_name, "modified": cstr(r.creation), "disabled": 1} for r in rows]


def list_changes(entity: str, since: str | None = None, page: int | str = 1, page_size: int | str = MAX_PAGE_SIZE) -> list[dict[str, Any]]:
    spec = ENTITIES.get(cstr(entity).strip().lower())
    if not spec:
        frappe.throw(_("Unknown entity: {0}").format(entity), frappe.ValidationError)
    doctype = spec["doctype"]
    frappe.has_permission(doctype, "read", throw=True)

    page = max(1, cint(page) or 1)
    size = min(MAX_PAGE_SIZE, max(1, cint(page_size) or MAX_PAGE_SIZE))
    since = cstr(since).strip() or None

    valid = set(frappe.get_meta(doctype).get_valid_columns())
    fields = ["name", "modified", *[f for f in spec["fields"] if f in valid]]
    filters: list[Any] = [["modified", ">=", since]] if since else []

    rows = frappe.get_list(
        doctype,
        filters=filters,
        fields=fields,
        order_by="modified asc, name asc",
        limit_start=(page - 1) * size,
        limit_page_length=size,
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        row = dict(r)
        row["id"] = row["name"]
        row["modified"] = cstr(row["modified"])
        row["disabled"] = 1 if _is_gone(row) else 0
        out.append(row)
    if page == 1 and since:
        out.extend(_tombstones(doctype, since))
    return out
