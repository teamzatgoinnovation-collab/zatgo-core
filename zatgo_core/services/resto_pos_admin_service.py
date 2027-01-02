"""Resto POS back-office: profile, menu items, stock, payments, customers, dashboard.

Everything here composes ERPNext documents (Item, Stock Entry, Customer, Sales
Invoice / Payment Entry read-only) -- no parallel ledgers. Stock changes are a
real Stock Entry (Material Receipt / Material Issue) keyed on
`zatgo_client_id`, so a retried request never posts twice.
"""

from __future__ import annotations

from typing import Any

import frappe
from frappe.utils import cint, flt, today

from zatgo_core.api.response import ok, paginated
from zatgo_core.api.validators import parse_pagination, require_login, require_str

_MODE_TO_KEY = {"cash": "cash", "card": "card", "wallet": "wallet"}
_OPEN_ORDER_STATUSES = ("Open", "Sent", "Ready")


def _company(company: str | None = None) -> str:
    from zatgo_core.services.resto_pos_service import _default_company

    return _default_company(company)


def _warehouse(company: str) -> str:
    from zatgo_core.services.resto_pos_service import _resolve_pos_warehouse

    return _resolve_pos_warehouse(company)


# --- profile -------------------------------------------------------------


def _address_text(row: Any) -> str:
    parts = [row.get(k) for k in ("address_line1", "address_line2", "city", "state", "pincode", "country")]
    return ", ".join(str(p).strip() for p in parts if p and str(p).strip())


def _seller_vat(company: str) -> str:
    """The VAT number the ZATCA QR carries (Company Settings first, then the Company), so the invoice and its QR agree."""
    from zatgo_core.services.zatca_qr import _seller_vat as vat

    return vat(company)


def company_info(company: str | None) -> dict[str, Any]:
    """What an invoice prints about the seller: legal name, VAT number, commercial registration, contact and address.
    Blank when ERPNext has nothing stored; the POS leaves blank lines out."""
    if not company:
        return {}
    row = frappe.db.get_value(
        "Company",
        company,
        ["company_name", "tax_id", "phone_no", "email", "website", "registration_details"],
        as_dict=True,
    ) or {}
    address = ""
    link = frappe.db.get_value(
        "Dynamic Link",
        {"link_doctype": "Company", "link_name": company, "parenttype": "Address"},
        "parent",
    )
    if link:
        address = _address_text(
            frappe.db.get_value(
                "Address", link, ["address_line1", "address_line2", "city", "state", "pincode", "country"], as_dict=True
            )
            or {}
        )
    name_ar = (
        frappe.db.get_value("Company", company, "zatgo_company_name_ar")
        if frappe.db.has_column("Company", "zatgo_company_name_ar")
        else None
    )
    return {
        "name": row.get("company_name") or company,
        "name_ar": name_ar or "",
        "vat_number": _seller_vat(company) or (row.get("tax_id") or "").strip(),
        "cr_number": (row.get("registration_details") or "").strip(),
        "phone": row.get("phone_no") or "",
        "email": row.get("email") or "",
        "website": row.get("website") or "",
        "address": address,
    }


def _tax_version(tax: dict[str, Any]) -> str:
    import hashlib

    raw = f"{tax.get('tax_template')}|{tax.get('tax_rate')}|{tax.get('tax_inclusive')}"
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def _bank_mode_or_none(company: str | None) -> str | None:
    if not company:
        return None
    try:
        from zatgo_core.services.retail_pos_service import bank_mode

        return bank_mode(company)
    except Exception:
        return None


def get_profile() -> dict[str, Any]:
    """What this site offers the POS: enabled industries, restaurant features,
    company / currency and payment modes. Not industry-gated, so the POS can
    still learn that Restaurant is switched off."""
    from zatgo_core.industries import gate, registry
    from zatgo_core.services import pos_settings

    require_login()
    enabled = sorted(gate.enabled_keys())
    restaurant = registry.get("restaurant")
    from zatgo_core.services.pos_settings import pos_industries

    restaurant_on = "restaurant" in enabled
    retail_on = "supermarket" in pos_industries(set(enabled))  # Supermarket stands in when no POS industry is on
    # The POS Type of ZatGo POS Settings decides; with none chosen the industries do, defaulting to Supermarket.
    pos_mode = pos_settings.pos_mode(set(enabled))
    try:
        company = _company()
    except Exception:
        company = None
    currency = (
        frappe.get_cached_value("Company", company, "default_currency") if company else None
    )
    modes = frappe.get_all("Mode of Payment", filters={"enabled": 1}, pluck="name", order_by="name asc")
    tax: dict[str, Any] = {"tax_template": None, "tax_rate": 0.0, "tax_inclusive": 0}
    if company:
        from zatgo_core.services.vansalex_settings import tax_summary

        tax = tax_summary(company)
        override = pos_settings.tax_inclusive_override()
        if override is not None:
            tax = {**tax, "tax_inclusive": int(override)}  # ZatGo POS Settings -> Prices and Tax wins over the template
    tax_rows: list[dict[str, Any]] = []
    if tax.get("tax_template"):
        # The template's rows, for the till's tax breakdown only (the invoice's own figures stay authoritative).
        for r in frappe.get_all(
            "Sales Taxes and Charges",
            filters={"parent": tax["tax_template"], "parenttype": "Sales Taxes and Charges Template", "charge_type": "On Net Total"},
            fields=["description", "rate"],
            order_by="idx asc",
        ):
            tax_rows.append({"description": r.description, "rate": float(r.rate or 0)})
    return ok(
        {
            # The invoice's tax comes from the company's Sales Taxes template (the
            # POS only displays it): percent on net total, and whether prices include it.
            "tax_template": tax["tax_template"],
            "tax_rate": tax["tax_rate"],
            "tax_rows": tax_rows,
            "tax_inclusive": tax["tax_inclusive"],
            # Changes whenever the tax a sale would carry changes: an offline POS compares it with the copy it sells from.
            "tax_version": _tax_version(tax),
            "industries": enabled,
            "restaurant": restaurant_on,
            "retail": retail_on,
            "pos_mode": pos_mode,
            "pos_type": pos_settings.pos_type(set(enabled)),
            "pos_vertical": pos_settings.pos_vertical(set(enabled)),
            "features": list(restaurant.features) if restaurant and restaurant_on else [],
            "company": company,
            "company_info": company_info(company),
            "currency": currency,
            "payment_modes": modes,
            # The Mode of Payment the till's Bank method posts to (None: the site has none, the till hides Bank).
            "bank_mode": _bank_mode_or_none(company),
            "user": frappe.session.user,
        },
        meta={"stub": False, "source": "ZatGo System Settings"},
    )


# --- menu items ------------------------------------------------------------


def _leaf_item_group() -> str:
    found = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
    if found:
        return found
    frappe.throw("No leaf Item Group exists. Create an Item Group first.")


def upsert_item(
    item_code: str | None = None,
    item_name: str | None = None,
    price: float | str | None = None,
    item_group: str | None = None,
    barcode: str | None = None,
    uom: str | None = None,
    enabled: int | str | None = None,
) -> dict[str, Any]:
    from zatgo_core.services.erpnext_reads import get_item

    require_login()
    code = (item_code or "").strip()
    if code and frappe.db.exists("Item", code):
        frappe.has_permission("Item", "write", doc=code, throw=True)
        doc = frappe.get_doc("Item", code)
    else:
        frappe.has_permission("Item", "create", throw=True)
        name = require_str(item_name, "item_name")
        doc = frappe.get_doc(
            {
                "doctype": "Item",
                "item_code": code or name,
                "item_name": name,
                "item_group": (item_group or "").strip() or _leaf_item_group(),
                "stock_uom": (uom or "").strip() or "Nos",
                "is_stock_item": 1,
                "is_sales_item": 1,
            }
        )
    if item_name and doc.get("name"):
        doc.item_name = item_name.strip()
    if item_group and (item_group or "").strip():
        doc.item_group = item_group.strip()
    if price is not None and price != "":
        doc.standard_rate = flt(price)
    if enabled is not None and enabled != "":
        doc.disabled = 0 if cint(enabled) else 1
    if barcode is not None and (barcode or "").strip():
        code_bc = barcode.strip()
        if not any(b.barcode == code_bc for b in doc.get("barcodes") or []):
            doc.append("barcodes", {"barcode": code_bc})
    doc.save()
    return get_item(doc.name)


def disable_item(item_code: str) -> dict[str, Any]:
    require_login()
    code = require_str(item_code, "item_code")
    frappe.has_permission("Item", "write", doc=code, throw=True)
    doc = frappe.get_doc("Item", code)
    doc.disabled = 1
    doc.save()
    return ok({"id": doc.name, "disabled": 1}, meta={"stub": False, "source": "Item"})


def find_by_barcode(code: str) -> dict[str, Any]:
    from zatgo_core.services.erpnext_reads import get_item

    require_login()
    value = require_str(code, "code")
    item = frappe.db.get_value("Item Barcode", {"barcode": value}, "parent")
    if not item:
        item = frappe.db.get_value("Item", {"name": value, "disabled": 0}, "name")
    if not item:
        return ok(None, meta={"stub": False, "found": False})
    return get_item(item)


# --- stock -----------------------------------------------------------------


def _stock_rows(company: str, warehouse: str | None) -> list[dict[str, Any]]:
    from zatgo_core.services import row_scope

    wh_filter = [warehouse] if warehouse else frappe.get_all(
        "Warehouse", filters={"company": company, "disabled": 0, "is_group": 0}, pluck="name"
    )
    # A user restricted to some warehouses / item groups / items (User Permissions) sees only those.
    wh_filter = row_scope.narrow(wh_filter, "Warehouse", "Bin")
    if not wh_filter:
        return []
    on_hand: dict[str, float] = {}
    for b in frappe.get_all(
        "Bin", filters={"warehouse": ("in", wh_filter)}, fields=["item_code", "actual_qty"]
    ):
        on_hand[b.item_code] = on_hand.get(b.item_code, 0.0) + flt(b.actual_qty)
    item_filters: dict[str, Any] = {"disabled": 0, "is_stock_item": 1}
    groups = row_scope.permitted_values("Item Group", "Item")
    if groups is not None:
        item_filters["item_group"] = ("in", groups or [""])
    only = row_scope.permitted_values("Item", "Item")
    if only is not None:
        item_filters["name"] = ("in", only or [""])
    items = frappe.get_all(
        "Item",
        filters=item_filters,
        fields=["name", "item_name", "stock_uom", "item_group"],
        order_by="item_name asc",
    )
    reorder = {
        r.parent: flt(r.warehouse_reorder_level)
        for r in frappe.get_all(
            "Item Reorder",
            filters={"warehouse": ("in", wh_filter), "parenttype": "Item"},
            fields=["parent", "warehouse_reorder_level"],
        )
    }
    return [
        {
            "id": i.name,
            "name": i.item_name or i.name,
            "unit": i.stock_uom or "Nos",
            "onHand": on_hand.get(i.name, 0.0),
            "reorderAt": reorder.get(i.name, 0.0),
            "category": i.item_group or "",
        }
        for i in items
    ]


def list_stock(
    warehouse: str | None = None,
    page: int | str = 1,
    page_size: int | str = 100,
    company: str | None = None,
    search: str | None = None,
) -> dict[str, Any]:
    require_login()
    frappe.has_permission("Bin", "read", throw=True)
    page_i, size_i, start = parse_pagination(page, page_size)
    rows = _stock_rows(_company(company), (warehouse or "").strip() or None)
    q = (search or "").strip().lower()
    if q:
        rows = [r for r in rows if q in r["id"].lower() or q in r["name"].lower()]
    return paginated(
        rows[start : start + size_i],
        page=page_i,
        page_size=size_i,
        total=len(rows),
        sort="item_name asc",
    )


def adjust_stock(
    item_code: str,
    qty: float | str,
    client_id: str,
    warehouse: str | None = None,
    reason: str | None = None,
    company: str | None = None,
) -> dict[str, Any]:
    """Add (qty > 0, Material Receipt) or remove (qty < 0, Material Issue) stock.
    Idempotent on `client_id`."""
    from zatgo_core.services.idempotency import find_by_client_id, insert_idempotent

    require_login()
    code = require_str(item_code, "item_code")
    cid = require_str(client_id, "client_id")
    delta = flt(qty)
    if not delta:
        frappe.throw("Quantity must not be zero.")

    existing = find_by_client_id("Stock Entry", cid)
    if existing:
        return ok(_stock_ack(existing, code), meta={"stub": False, "idempotent": True})

    frappe.has_permission("Stock Entry", "create", throw=True)
    if not frappe.db.exists("Item", code):
        frappe.throw(f"Item {code} does not exist.")
    comp = _company(company)
    wh = (warehouse or "").strip() or _warehouse(comp)

    line: dict[str, Any] = {"item_code": code, "qty": abs(delta)}
    if delta > 0:
        entry_type = "Material Receipt"
        line["t_warehouse"] = wh
        rate = flt(frappe.db.get_value("Item", code, "valuation_rate")) or flt(
            frappe.db.get_value("Item", code, "last_purchase_rate")
        ) or flt(frappe.db.get_value("Item", code, "standard_rate"))
        line["basic_rate"] = rate
        line["allow_zero_valuation_rate"] = 0 if rate else 1
    else:
        entry_type = "Material Issue"
        line["s_warehouse"] = wh

    doc = frappe.get_doc(
        {
            "doctype": "Stock Entry",
            "stock_entry_type": entry_type,
            "purpose": entry_type,
            "company": comp,
            "remarks": (reason or "").strip() or "Resto POS stock adjustment",
            "items": [line],
            "zatgo_client_id": cid,
        }
    )
    doc, created = insert_idempotent(doc, doctype="Stock Entry", client_id=cid)
    if created:
        doc.submit()
    return ok(_stock_ack(doc.name, code), meta={"stub": False, "idempotent": not created})


def _stock_ack(stock_entry: str, item_code: str) -> dict[str, Any]:
    qty = sum(flt(q) for q in frappe.get_all("Bin", filters={"item_code": item_code}, pluck="actual_qty"))
    return {"stock_entry": stock_entry, "item_code": item_code, "onHand": qty}


# --- payments --------------------------------------------------------------


def list_payments(
    date: str | None = None, page: int | str = 1, page_size: int | str = 100
) -> dict[str, Any]:
    """Paid POS orders (with their Sales Invoice / Payment Entry), newest first.
    `date` (YYYY-MM-DD) limits to one posting day."""
    from zatgo_core.services.resto_pos_service import _map_payment_record

    require_login()
    frappe.has_permission("Order", "read", throw=True)
    page_i, size_i, start = parse_pagination(page, page_size)
    filters: dict[str, Any] = {"status": "Paid", "sales_invoice": ("is", "set")}
    orders = frappe.get_all(
        "Order",
        filters=filters,
        fields=["name", "order_number", "channel", "sales_invoice", "payment_entry"],
        order_by="modified desc",
    )
    out: list[dict[str, Any]] = []
    for o in orders:
        si = frappe.db.get_value(
            "Sales Invoice", o.sales_invoice, ["name", "grand_total", "posting_date", "docstatus"], as_dict=True
        )
        if not si or si.docstatus != 1:
            continue
        if date and str(si.posting_date) != date:
            continue
        method_key = "cash"
        pe = None
        if o.payment_entry:
            pe = frappe.db.get_value(
                "Payment Entry", o.payment_entry, ["name", "mode_of_payment", "posting_date"], as_dict=True
            )
            if pe:
                method_key = _MODE_TO_KEY.get((pe.mode_of_payment or "").lower(), "cash")
        out.append(_map_payment_record(o, si, pe, method_key))
    total = len(out)
    return paginated(
        out[start : start + size_i],
        page=page_i,
        page_size=size_i,
        total=total,
        sort="modified desc",
    )


# --- customers -------------------------------------------------------------


def _customer_fields() -> list[str]:
    fields = ["name", "customer_name", "mobile_no", "email_id", "disabled", "modified", "tax_id", "primary_address"]
    if frappe.db.has_column("Customer", "zatgo_cr_number"):
        fields.append("zatgo_cr_number")
    return fields


def _map_customer(row: Any) -> dict[str, Any]:
    return {
        "id": row.get("name"),
        "name": row.get("customer_name") or row.get("name"),
        "phone": row.get("mobile_no") or "",
        "email": row.get("email_id") or "",
        "disabled": int(row.get("disabled") or 0),
        "modified": str(row.get("modified") or ""),
        "vat_number": (row.get("tax_id") or "").strip(),
        "cr_number": (row.get("zatgo_cr_number") or "").strip(),
        "address": (row.get("primary_address") or "").replace("<br>", ", ").replace("\n", ", ").strip(", "),
    }


def list_customers(
    search: str | None = None,
    page: int | str = 1,
    page_size: int | str = 50,
    modified_since: str | None = None,
    include_disabled: Any = None,
) -> dict[str, Any]:
    """Enabled Customers. `modified_since` makes it a delta feed (oldest change first); `include_disabled` also lists those
    switched off since (flagged `disabled`), so an offline copy can drop them."""
    require_login()
    frappe.has_permission("Customer", "read", throw=True)
    page_i, size_i, start = parse_pagination(page, page_size)
    filters: list[Any] = [] if cint(include_disabled) else [["disabled", "=", 0]]
    since = (modified_since or "").strip()
    if since:
        filters.append(["modified", ">", since])
    q = (search or "").strip()
    or_filters = (
        [["customer_name", "like", f"%{q}%"], ["mobile_no", "like", f"%{q}%"]] if q else None
    )
    # get_list, not get_all: a user restricted to some customers / groups / territories sees only those.
    total = len(frappe.get_list("Customer", filters=filters, or_filters=or_filters, pluck="name"))
    rows = frappe.get_list(
        "Customer",
        filters=filters,
        or_filters=or_filters,
        fields=_customer_fields(),
        order_by="modified asc" if since else "customer_name asc",
        start=start,
        page_length=size_i,
    )
    return paginated(
        [_map_customer(r) for r in rows],
        page=page_i,
        page_size=size_i,
        total=total,
        sort="modified asc" if since else "customer_name asc",
    )


def upsert_customer(
    customer_id: str | None = None,
    customer_name: str | None = None,
    phone: str | None = None,
    email: str | None = None,
    client_id: str | None = None,
    vat_number: str | None = None,
) -> dict[str, Any]:
    from zatgo_core.services.erpnext_writes import create_customer

    require_login()
    vat = (vat_number or "").strip()
    cid = (customer_id or "").strip()
    if cid and frappe.db.exists("Customer", cid):
        frappe.has_permission("Customer", "write", doc=cid, throw=True)
        doc = frappe.get_doc("Customer", cid)
        if customer_name and customer_name.strip():
            doc.customer_name = customer_name.strip()
        if vat_number is not None:
            doc.tax_id = vat or None
        doc.save()
        # mobile_no / email_id are fetched-from-contact fields: a plain save keeps
        # the fetched value, so write them directly (same as create_customer).
        if phone is not None:
            doc.db_set("mobile_no", phone.strip() or None)
        if email is not None:
            doc.db_set("email_id", email.strip() or None)
        return ok(_map_customer(doc), meta={"stub": False, "source": "Customer"})
    created = create_customer(
        customer_name=require_str(customer_name, "customer_name"),
        customer_type="Individual",
        email=email,
        phone=phone,
        client_id=client_id,
    )
    data = created["data"]
    name = data.get("id") or data.get("name")
    if vat:
        frappe.db.set_value("Customer", name, "tax_id", vat)  # ERPNext's own Tax ID: printed as the buyer's VAT number
    return ok(_map_customer(frappe.get_doc("Customer", name)), meta={"stub": False, "source": "Customer"})


# --- dashboard -------------------------------------------------------------


def dashboard_counts() -> dict[str, Any]:
    require_login()
    frappe.has_permission("Order", "read", throw=True)
    tables = {"Free": 0, "Occupied": 0, "Billing": 0}
    for status in tables:
        tables[status] = frappe.db.count("Table", {"status": status})
    open_orders = frappe.db.count("Order", {"status": ("in", _OPEN_ORDER_STATUSES)})

    low = 0
    try:
        rows = _stock_rows(_company(), None)
        low = sum(1 for r in rows if r["reorderAt"] and r["onHand"] <= r["reorderAt"])
    except Exception:
        # No warehouse configured yet: nothing to report, not an error for the dashboard.
        frappe.clear_last_message()

    sales = 0.0
    n = 0
    for o in frappe.get_all(
        "Order",
        filters={"status": "Paid", "sales_invoice": ("is", "set")},
        fields=["sales_invoice"],
    ):
        si = frappe.db.get_value(
            "Sales Invoice", o.sales_invoice, ["grand_total", "posting_date", "docstatus"], as_dict=True
        )
        if si and si.docstatus == 1 and str(si.posting_date) == today():
            sales += flt(si.grand_total)
            n += 1
    return ok(
        {
            "freeTables": tables["Free"],
            "occupiedTables": tables["Occupied"] + tables["Billing"],
            "openOrders": open_orders,
            "lowStock": low,
            "todaySales": sales,
            "paymentsToday": n,
            "revenueToday": sales,
        },
        meta={"stub": False, "source": "Order"},
    )
