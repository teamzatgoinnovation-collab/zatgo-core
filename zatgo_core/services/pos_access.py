"""ZatGo POS modules & features — what this site (and cashier) may use.

Same model as VanSaleX (services/vansalex_access.py): one POS app build serves every site; what a site's cashiers get
is configured here, server-side, and the app only renders it (`pos_settings.get` -> `access`).

- `CATALOG` defines every key (stable machine identifiers, never page titles). Adding a key: add it here, mirror it in
  the app's `src/lib/access.ts`, and gate the endpoint/UI.
- `ZatGo POS Settings.access` (child table `POS Access`) holds the site's on/off per key; `ensure_pos_access` adds
  missing rows on migrate without touching existing ones. A key with no row uses its default: for the nine page
  modules the old ZatGo POS Settings -> Pages tick (`page_<key>`), else the catalog default (off for anything new).
- `POS User Access` can switch a row key OFF for one cashier, never on beyond the site.
- A few keys mirror an existing ZatGo POS Settings value instead of a row (`derived`: discount, split payment, credit
  sale, price change), so there is still one place to change them.
- The POS screen itself is always on and not in the catalog.

Effective rule per key: site on AND not disabled for the user. Hiding something in the app is not the control —
`require()` on the server is.
"""

from __future__ import annotations

from typing import Any

import frappe
from frappe.utils import cint

SETTINGS = "ZatGo POS Settings"
ROW_DOCTYPE = "POS Access"
USER_DOCTYPE = "POS User Access"
OVERRIDE_DOCTYPE = "POS Access Override"

MODULE = "Module"
FEATURE = "Feature"

# key: (kind, label, default when the site has no row, derived-from ZatGo POS Settings value or None)
CATALOG: dict[str, tuple[str, str, int, str | None]] = {
    # -- modules: the app's pages (default = the old Pages tick, so upgrading changes nothing)
    "dashboard": (MODULE, "Dashboard", 0, None),
    "orders": (MODULE, "Orders", 0, None),
    "floor": (MODULE, "Floor (tables)", 0, None),
    "kds": (MODULE, "Kitchen display", 0, None),
    "catalog": (MODULE, "Menu / Products", 0, None),
    "billing": (MODULE, "Billing", 0, None),
    "delivery": (MODULE, "Couriers (delivery)", 0, None),
    "inventory": (MODULE, "Inventory", 0, None),
    "reports": (MODULE, "Reports", 0, None),
    # Creating / editing customers from the POS (picking one for a sale is part of the POS screen).
    "customers": (MODULE, "Customers", 1, None),
    # -- features on the POS screen
    "sell.discount": (FEATURE, "Discount", 1, "allow_discounts"),
    "sell.edit_rate": (FEATURE, "Change item price", 1, "allow_price_change"),
    "sell.split_payment": (FEATURE, "Split payment across methods", 1, "allow_split_payment"),
    "sell.credit_sale": (FEATURE, "Credit sales (pay later)", 0, "allow_credit_sales"),
    "sell.card_payment": (FEATURE, "Card / non-cash payment", 1, None),
    "sell.hold": (FEATURE, "Hold / resume sales", 1, None),
    "sell.print_a4": (FEATURE, "Print A4 invoice", 1, None),
    "sell.print_80mm": (FEATURE, "Print 80mm receipt", 1, None),
}

# Where each key shows in the app — shown beside the switch in ZatGo POS Settings.
APP_LOCATION: dict[str, str] = {
    "dashboard": "Sidebar → Dashboard",
    "orders": "Sidebar → Orders, Orders button on the POS screen",
    "floor": "Sidebar → Floor, Tables button on the POS screen",
    "kds": "Sidebar → KDS, Kitchen button on the POS screen",
    "catalog": "Sidebar → Menu / Products (add, edit, disable items)",
    "billing": "Sidebar → Billing",
    "delivery": "Sidebar → Couriers, Send to delivery",
    "inventory": "Sidebar → Inventory (stock list, adjust stock)",
    "reports": "Sidebar → Reports page",
    "customers": "POS screen → New customer / edit customer",
    "sell.discount": "POS screen → Discount (whole sale)",
    "sell.edit_rate": "POS screen → price on each cart line",
    "sell.split_payment": "Payment → Split",
    "sell.credit_sale": "Payment → Credit, collect later",
    "sell.card_payment": "Payment → Card / Bank / Wallet",
    "sell.hold": "POS screen → Hold sale, Held sales",
    "sell.print_a4": "After a sale / Invoices → Print A4",
    "sell.print_80mm": "After a sale / Invoices → Print 80mm",
}

# Page-module keys, in the app's order (the old `pages` block).
PAGE_KEYS = ("dashboard", "orders", "floor", "kds", "catalog", "billing", "delivery", "inventory", "reports")

MODULE_KEYS = tuple(k for k, v in CATALOG.items() if v[0] == MODULE)
FEATURE_KEYS = tuple(k for k, v in CATALOG.items() if v[0] == FEATURE)
# Keys with a row in ZatGo POS Settings.access (derived keys have none).
ROW_KEYS = tuple(k for k, v in CATALOG.items() if not v[3])


def site_rows() -> dict[str, int]:
    """The site's on/off per row key, read from the child table itself.

    Not through the settings document: a Single that was only partly stored (an old patch writes just a few values) has no
    `name` in tabSingles, and `frappe.get_doc("ZatGo POS Settings")` then comes back without a single child row. One indexed
    query on a handful of rows, and an admin's save is seen at once on every worker."""
    try:
        rows = frappe.db.sql(
            f"select access_key, enabled from `tab{ROW_DOCTYPE}` where parent = %s and parenttype = %s and parentfield = 'access'",
            (SETTINGS, SETTINGS),
        )
    except Exception as exc:
        if frappe.db.is_table_missing(exc):  # code deployed, migrate not run yet: every key uses its default
            return {}
        raise
    return {key: cint(enabled) for key, enabled in rows}


def _user_disabled(user: str) -> set[str]:
    """The keys a cashier's POS User Access record switches off (none without a record, or while the record is not Enabled).

    Looked up by the record's `user` field, not by its name: renaming a User re-points that field but leaves the record's name
    alone, and a lookup by name would then lose every switch-off without a word. One query, no document load -- a cashier
    without a record is the common case and must cost nothing and raise nothing."""
    try:
        rows = frappe.db.sql(
            f"select o.access_key from `tab{OVERRIDE_DOCTYPE}` o inner join `tab{USER_DOCTYPE}` u on u.name = o.parent "
            "where u.user = %s and u.enabled = 1 and o.disabled = 1 and o.parenttype = %s and o.parentfield = 'overrides'",
            (user, USER_DOCTYPE),
        )
    except Exception as exc:
        if frappe.db.is_table_missing(exc):  # code deployed, migrate not run yet: nobody is restricted per cashier
            return set()
        raise
    return {key for (key,) in rows}


def _derived(setting: str) -> int:
    from zatgo_core.services import pos_settings

    if setting == "allow_discounts":
        return 1 if pos_settings.discount_policy()[0] else 0
    if setting == "allow_price_change":
        return cint(pos_settings.counter_policy()["allow_price_change"])
    if setting == "allow_split_payment":
        return 1 if pos_settings.split_allowed() else 0
    if setting == "allow_credit_sales":
        return 1 if pos_settings.credit_allowed() else 0
    return 0


def legacy_default(key: str) -> int:
    """What a site with no row for [key] gets: the old Pages tick for a page, else the catalog default."""
    default = CATALOG[key][2]
    if key not in PAGE_KEYS:
        return default
    # Straight from tabSingles: get_single_value goes through a cache that a set_single_value can leave stale.
    rows = frappe.db.sql("select value from tabSingles where doctype = %s and field = %s", (SETTINGS, f"page_{key}"))
    return cint(rows[0][0]) if rows else default


def config_version() -> int:
    # Straight from tabSingles, like the row switches: nothing stored yet reads as 0.
    rows = frappe.db.sql("select value from tabSingles where doctype = %s and field = 'config_version'", SETTINGS)
    return cint(rows[0][0]) if rows else 0


def _key_on(key: str, rows: dict[str, int], disabled: set[str]) -> bool:
    """Effective rule for one key: the site's switch on AND not taken away from this cashier."""
    derived = CATALOG[key][3]
    if derived:
        site_on = _derived(derived)
    elif key in rows:
        site_on = rows[key]
    else:
        site_on = legacy_default(key)  # no row yet (before the first migrate that seeds it)
    # A cashier switch-off can only take away; it also takes away a derived key.
    return bool(site_on) and key not in disabled


def effective(user: str | None = None) -> dict[str, Any]:
    """Effective modules/features for [user] (default: session user)."""
    rows, disabled = site_rows(), _user_disabled(user or frappe.session.user)
    out = {key: _key_on(key, rows, disabled) for key in CATALOG}
    return {
        "modules": {k: out[k] for k in MODULE_KEYS},
        "features": {k: out[k] for k in FEATURE_KEYS},
        "config_version": config_version(),
    }


def is_enabled(key: str, user: str | None = None, eff: dict[str, Any] | None = None) -> bool:
    """One key, for [user] -- or read from an `effective()` result already at hand."""
    if key not in CATALOG:
        return False
    if eff is not None:
        return bool(eff["modules" if CATALOG[key][0] == MODULE else "features"].get(key))
    return _key_on(key, site_rows(), _user_disabled(user or frappe.session.user))


def off_keys(*keys: str, user: str | None = None) -> list[str]:
    """Which of [keys] are switched off for [user] (default: session user)."""
    rows, disabled = site_rows(), _user_disabled(user or frappe.session.user)
    return [k for k in keys if k in CATALOG and not _key_on(k, rows, disabled)]


def pages(user: str | None = None, eff: dict[str, Any] | None = None) -> dict[str, int]:
    """The old `pages` block (page modules only), for clients built before `access`."""
    eff = eff or effective(user)
    return {k: 1 if eff["modules"][k] else 0 for k in PAGE_KEYS}


def require(*keys: str, error: type[Exception] = frappe.PermissionError) -> None:
    """Pass if ANY of [keys] is enabled for the session user; else refuse with [error].

    A screen or API behind a module answers 403 (PermissionError). A refusal inside a sale is a ValidationError (417) instead:
    the POS app treats a 403 as a lost login and would put the sale away offline, where the switches are not checked."""
    rows, disabled = site_rows(), _user_disabled(frappe.session.user)
    if any(k in CATALOG and _key_on(k, rows, disabled) for k in keys):
        return
    refuse(*keys, error=error)


def refuse(*keys: str, error: type[Exception] = frappe.PermissionError) -> None:
    """Turn the caller away: every one of [keys] is switched off for them. Names all of them (a sale that used two switched-off
    features should not be refused twice), and says where it can be fixed -- the site's row or the cashier's own record."""
    names = ", ".join(CATALOG[k][1] if k in CATALOG else k for k in keys)
    many = len(keys) > 1
    frappe.throw(
        f"{names} {'are' if many else 'is'} switched off for your account (ZatGo POS Settings → Modules & Features, or your Cashier "
        f"Access record). Ask your admin to turn {'them' if many else 'it'} on.",
        error,
    )


def gate(*keys: str):
    """Decorator for a whitelisted POS endpoint (under @frappe.whitelist()): passes while ANY of [keys] is on for the user.

    The keys stay readable as `fn.pos_access_keys`, so a test can check the policy table without calling the endpoint."""
    import functools

    unknown = [k for k in keys if k not in CATALOG]
    if not keys or unknown:
        raise ValueError(f"pos_access.gate needs catalog keys, got {keys!r} (unknown: {unknown!r})")

    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            require(*keys)
            return fn(*args, **kwargs)

        wrapper.pos_access_keys = keys
        return wrapper

    return deco
