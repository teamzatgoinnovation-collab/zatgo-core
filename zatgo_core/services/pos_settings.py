"""What the ZatGo POS app is told about this site: `ZatGo POS Settings` as one flat dict.

Read by api/v1/pos_settings.py. Defaults are the ones in the DocType JSON, so a site that never saved the form
gets the same answer as one that saved it untouched."""

from __future__ import annotations

from typing import Any

import frappe
from frappe.utils import cint, flt

SETTINGS = "ZatGo POS Settings"

# POS Type -> (pos_mode the POS app gets, industry that must be on for it, vertical the POS app labels itself with).
# The industry gate stays the access rule. Cafe and General Retail are variants that run on the Restaurant and
# Supermarket engines; the types in COMING_SOON have no backend yet and cannot be chosen.
POS_TYPES = {
    "Restaurant": ("restaurant", "restaurant", "restaurant"),
    "Cafe": ("restaurant", "restaurant", "cafe"),
    "Supermarket": ("retail", "supermarket", "supermarket"),
    "General Retail": ("retail", "supermarket", "general"),
}
COMING_SOON = ("Pharmacy (coming soon)", "Electrical (coming soon)")
# With no POS Type chosen the site's industries decide: Restaurant only when it is the only POS industry on, otherwise
# (Supermarket on, both on, or none on) the POS opens as a Supermarket.
DEFAULT_TYPE_NAME = "Supermarket"


def _chosen_type() -> str | None:
    """The stored POS Type, None while the form never set it (a Single reads blank, there is no default)."""
    try:
        value = frappe.get_cached_doc(SETTINGS).get("pos_type")
    except Exception:
        return None
    return value if value in POS_TYPES else None


def derived_type(enabled: set[str] | None = None) -> str:
    """What the POS opens as when no type was chosen: Restaurant only when Restaurant is the one POS industry on,
    else Supermarket (also when nothing is on, so the POS always has a default mode)."""
    if enabled is None:
        from zatgo_core.industries import gate

        enabled = gate.enabled_keys()
    if "restaurant" in enabled and "supermarket" not in enabled:
        return "Restaurant"
    return DEFAULT_TYPE_NAME


def implied_type(enabled: set[str] | None = None) -> str | None:
    """What the site's own POS industries imply, None while neither is on (the Supermarket stand-in is not an implied choice:
    a site that then picks Supermarket must still have its industry switched on, or it vanishes when Restaurant is switched on)."""
    from zatgo_core.industries import gate

    enabled = gate.enabled_keys() if enabled is None else enabled
    return derived_type(enabled) if enabled.intersection(gate.POS_INDUSTRIES) else None


def pos_type(enabled: set[str] | None = None) -> str | None:
    return _chosen_type() or derived_type(enabled)


def pos_industries(enabled: set[str] | None = None) -> set[str]:
    """The industries the POS runs on: the enabled ones, plus Supermarket when neither POS industry is on."""
    from zatgo_core.industries import gate

    enabled = set(gate.enabled_keys() if enabled is None else enabled)
    if gate.pos_default_applies(enabled):
        enabled.add(gate.DEFAULT_POS_INDUSTRY)
    return enabled


def pos_mode(enabled: set[str] | None = None) -> str | None:
    """"restaurant" | "retail" | None (nothing for the POS to do). A chosen type is authoritative but still needs
    its industry on; with no choice the industries decide and the default is Supermarket (retail)."""
    enabled = pos_industries(enabled)
    chosen = _chosen_type()
    if chosen:
        mode, industry, _vertical = POS_TYPES[chosen]
        return mode if industry in enabled else None
    return POS_TYPES[derived_type(enabled)][0]


def pos_vertical(enabled: set[str] | None = None) -> str | None:
    """What the POS app calls its business: restaurant | cafe | supermarket | general (None: nothing to do)."""
    chosen = pos_type(enabled)
    return POS_TYPES[chosen][2] if chosen and pos_mode(enabled) else None


def switch_industry_on(chosen: str) -> bool:
    """Make sure the industry of `chosen` is on. True if it had to be switched. Only turns on, never off: the other
    POS industry keeps its data and Desk entries, the type just stops selecting it."""
    industry = POS_TYPES[chosen][1]
    from zatgo_core.industries import gate
    from zatgo_core.industries.sync import ensure_rows

    if industry in gate.enabled_keys():
        return False
    settings = frappe.get_doc(gate.SETTINGS)
    ensure_rows(settings)
    for row in settings.enabled_industries:
        if row.industry == industry:
            row.enabled = 1
    # ZatGo System Settings' own validate checks the industry's requirements and who may switch.
    settings.save(ignore_permissions=True)
    return True


OFFLINE_DEFAULTS = {"max_offline_hours": 72, "max_pending_sales": 500, "snapshot_refresh_minutes": 15}


def offline_policy(doc=None) -> dict[str, Any]:
    """What the POS may do without a connection (ZatGo POS Settings -> Offline). Off unless the site switched it on."""
    doc = doc or frappe.get_cached_doc(SETTINGS)
    return {
        "enabled": cint(doc.get("offline_enabled")),
        "max_offline_hours": cint(doc.get("max_offline_hours")) or OFFLINE_DEFAULTS["max_offline_hours"],
        "max_pending_sales": cint(doc.get("max_pending_sales")) or OFFLINE_DEFAULTS["max_pending_sales"],
        "snapshot_refresh_minutes": cint(doc.get("snapshot_refresh_minutes")) or OFFLINE_DEFAULTS["snapshot_refresh_minutes"],
        "allow_card_offline": cint(doc.get("allow_card_offline")),
    }


def _stored(doc, field: str, default):
    """The value the form shows. A Single nobody saved yet stores nothing and the document reads blank / 0, which is not the
    DocType's default (discounts on, 100%, split payment on ...): read tabSingles to tell 'never stored' from 'stored 0'."""
    if frappe.db.sql("select 1 from tabSingles where doctype = %s and field = %s", (SETTINGS, field)):
        return doc.get(field)
    return default


def credit_allowed(doc=None) -> bool:
    """Credit (pay later) sales at the counter: off unless a manager ticked it in ZatGo POS Settings -> Payments."""
    doc = doc or frappe.get_cached_doc(SETTINGS)
    return bool(cint(_stored(doc, "allow_credit_sales", 0)))


def split_allowed(doc=None) -> bool:
    """One sale paid with more than one mode of payment (ZatGo POS Settings -> Payments), on unless switched off."""
    doc = doc or frappe.get_cached_doc(SETTINGS)
    return bool(cint(_stored(doc, "allow_split_payment", 1)))


def discount_policy(doc=None) -> tuple[int, float]:
    """(allow_discounts, max_discount_percent) as ZatGo POS Settings stores them, with the DocType defaults when never saved."""
    doc = doc or frappe.get_cached_doc(SETTINGS)
    allow = cint(_stored(doc, "allow_discounts", 1))
    cap = flt(_stored(doc, "max_discount_percent", 100))
    # No discounting means a 0 cap, whatever the stored percent says.
    return allow, (cap if allow else 0.0)


def counter_policy(doc=None) -> dict[str, Any]:
    """Counter screen and invoice print defaults (ZatGo POS Settings), with the DocType defaults when never saved."""
    doc = doc or frappe.get_cached_doc(SETTINGS)
    paper = _stored(doc, "paper_size", "80mm")
    view = _stored(doc, "product_view", "Grid")
    qr = _stored(doc, "invoice_qr", "Phase 1")
    return {
        "paper_size": paper if paper in ("80mm", "A4") else "80mm",
        "product_view": "row" if view == "Row" else "grid",
        "allow_price_change": cint(_stored(doc, "allow_price_change", 1)),
        "invoice_qr": "off" if qr == "Off" else "phase1",
    }


TAX_MODES = {"Prices include tax": True, "Prices exclude tax": False}


def tax_inclusive_override(doc=None) -> bool | None:
    """ZatGo POS Settings -> Prices and Tax: True = prices include tax, False = tax is added on top, None = follow the company's
    Sales Taxes template (the default, and what a site that never chose gets)."""
    doc = doc or frappe.get_cached_doc(SETTINGS)
    return TAX_MODES.get(_stored(doc, "tax_mode", "Follow tax template"))


def apply_tax_mode(doc) -> None:
    """Make a POS Sales Invoice's tax rows follow the chosen mode (after the template's rows were copied onto it). Only
    rows that can be part of a price (On Net Total / On Previous Row ...) change: an Actual amount cannot be inclusive."""
    mode = tax_inclusive_override()
    if mode is None:
        return
    for row in doc.get("taxes") or []:
        if row.get("charge_type") == "Actual":
            continue
        row.included_in_print_rate = 1 if mode else 0


PAGE_KEYS = ("dashboard", "orders", "floor", "kds", "catalog", "billing", "delivery", "inventory", "reports")


def pages_policy(doc=None, access: dict[str, Any] | None = None) -> dict[str, int]:
    """Which POS app pages the session user may open (ZatGo POS Settings -> Modules & Features). The POS screen itself is always
    on and not listed. A page the site never ticked is off: a site shows only the POS screen until an admin ticks more."""
    from zatgo_core.services import pos_access

    # The Modules & Features table is the source (the old page_<key> ticks only seed it); this stays for older clients.
    return pos_access.pages(eff=access)


def effective() -> dict[str, Any]:
    from zatgo_core.services import pos_access

    doc = frappe.get_cached_doc(SETTINGS)
    allow_discounts, max_discount_percent = discount_policy(doc)
    access = pos_access.effective()
    return {
        "pos_type": pos_type(),
        "pos_mode": pos_mode(),
        "pos_vertical": pos_vertical(),
        "default_warehouse": doc.default_warehouse or None,
        "default_price_list": doc.default_price_list or None,
        "default_customer": doc.default_customer or None,
        "allow_discounts": allow_discounts,
        "max_discount_percent": max_discount_percent,
        "default_payment_mode": doc.default_payment_mode or None,
        "allow_split_payment": cint(_stored(doc, "allow_split_payment", 1)),
        "allow_credit_sales": 1 if credit_allowed(doc) else 0,
        "receipt_header": doc.receipt_header or "",
        "receipt_footer": doc.receipt_footer or "",
        "show_tax_on_receipt": cint(_stored(doc, "show_tax_on_receipt", 1)),
        "print_copies": max(cint(doc.print_copies), 1),
        "offline": offline_policy(doc),
        "counter": counter_policy(doc),
        "pages": pages_policy(doc, access),
        "access": access,
    }
