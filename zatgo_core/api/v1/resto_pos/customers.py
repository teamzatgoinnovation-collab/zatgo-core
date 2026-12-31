"""Resto POS customers (ERPNext Customer)."""

from __future__ import annotations

from typing import Any

import frappe

from zatgo_core.services import resto_pos_admin_service as svc
from zatgo_core.services import pos_access


@frappe.whitelist()
def list(search: str | None = None, page: int | str = 1, page_size: int | str = 50) -> dict[str, Any]:
    return svc.list_customers(search, page, page_size)


@frappe.whitelist(methods=["POST"])
@pos_access.gate("customers")
def upsert(customer_id: str | None = None, customer_name: str | None = None, phone: str | None = None, email: str | None = None, client_id: str | None = None) -> dict[str, Any]:
    return svc.upsert_customer(customer_id, customer_name, phone, email, client_id)
