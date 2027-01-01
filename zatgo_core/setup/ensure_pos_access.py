"""Seed ZatGo POS Settings -> Modules & Features rows (services/pos_access.py).

Runs on every migrate. Only ADDS rows for catalog keys the site doesn't have yet -- never changes an existing row's
on/off, so an admin's switch survives upgrades. A page module starts from the old ZatGo POS Settings -> Pages tick, so
upgrading changes nothing; any other new key starts from its catalog default (off for new functionality). Existing rows only
get their wording (label, where in the app) refreshed and their position put in the app's order. A row whose key the catalog no
longer has is removed: it means nothing, and left in the table it would fail every save of the form. So is a second row of one key.

The rows are written straight into the child table, not through `ZatGoPOSSettings.save()`: a save would run every validation
of the settings form and rewrite every other value of the Single, and a site whose settings were only partly stored (the
`keep_pages_for_restaurant_sites` patch stores just the page ticks) must not be able to fail -- or change -- its migrate here.
Seeding does not change what any key resolves to (an absent row already falls back to the same default), so
`config_version` is left alone.

`complete_stored_defaults` is the second step: it stores the missing defaults of a partly stored Single (see there).
"""

from __future__ import annotations

import frappe
from frappe.utils import cint, flt

from zatgo_core.services.pos_access import APP_LOCATION, CATALOG, ROW_DOCTYPE, ROW_KEYS, SETTINGS, legacy_default


def ensure_pos_access() -> None:
    if not frappe.db.exists("DocType", ROW_DOCTYPE) or not frappe.db.exists("DocType", SETTINGS):
        return
    rows = frappe.db.sql(
        f"select name, access_key, kind, label, app_location, idx from `tab{ROW_DOCTYPE}` "
        "where parent = %s and parenttype = %s and parentfield = 'access' order by idx, creation",
        (SETTINGS, SETTINGS),
        as_dict=True,
    )
    order = {key: i for i, key in enumerate(ROW_KEYS)}
    changed = False

    # A retired key, and a second row of one key (the grid cannot delete rows, so an admin could never fix that one by hand and
    # every save of the form would refuse it): the first row of a key -- by position, then age -- stays.
    stale = []
    first: set[str] = set()
    for r in rows:
        if r.access_key not in order or r.access_key in first:
            stale.append(r)
        else:
            first.add(r.access_key)
    for row in stale:
        frappe.db.delete(ROW_DOCTYPE, {"name": row.name})
        changed = True
    gone = {row.name for row in stale}
    rows = [r for r in rows if r.name not in gone]
    have = {r.access_key: r for r in rows}

    for key in ROW_KEYS:
        if key in have:
            continue
        kind, label, _default, _derived = CATALOG[key]
        child = frappe.get_doc(
            {
                "doctype": ROW_DOCTYPE,
                "name": frappe.generate_hash(length=10),
                "parent": SETTINGS,
                "parenttype": SETTINGS,
                "parentfield": "access",
                "idx": len(rows) + 1,
                "access_key": key,
                "kind": kind,
                "label": label,
                "app_location": APP_LOCATION.get(key, ""),
                "enabled": legacy_default(key),
            }
        )
        child.db_insert()
        rows.append(frappe._dict(name=child.name, access_key=key, kind=kind, label=label, app_location=APP_LOCATION.get(key, ""), idx=child.idx))
        have[key] = rows[-1]
        changed = True

    # Rows follow the catalog's order (the app's order).
    for position, row in enumerate(sorted(rows, key=lambda r: order[r.access_key]), start=1):
        wanted = {"idx": position}
        wanted.update(kind=CATALOG[row.access_key][0], label=CATALOG[row.access_key][1], app_location=APP_LOCATION.get(row.access_key, ""))
        diff = {field: value for field, value in wanted.items() if (row.get(field) if row.get(field) is not None else "") != value}
        if diff:
            frappe.db.set_value(ROW_DOCTYPE, row.name, diff, update_modified=False)
            changed = True

    if changed:
        frappe.clear_document_cache(SETTINGS, SETTINGS)


def complete_stored_defaults() -> None:
    """Store the default of every numeric ZatGo POS Settings field that has one and that a partly stored Single never stored.

    The page-ticks patch of the restaurant sites wrote only nine values into this Single. Frappe then reads every other Check as 0
    and every Int as empty -- while the POS still resolves them to their defaults (Allow Discounts on, 100%, one receipt copy ...),
    because nothing is stored. The Desk form shows those defaults, but any other save (REST, `frappe.client.set_value`) stores the
    0 over them, and the site silently loses discounts, price change and split payment. Storing the default itself changes nothing
    now -- it is the value the POS already resolves -- and leaves nothing to zero later. A Single with nothing stored at all is
    left alone (Frappe builds it from its defaults), and a value somebody stored is never touched."""
    if not frappe.db.exists("DocType", SETTINGS):
        return
    stored = {field for (field,) in frappe.db.sql("select field from tabSingles where doctype = %s", SETTINGS)}
    if not stored:
        return
    changed = False
    for df in frappe.get_meta(SETTINGS).fields:
        if df.fieldname in stored or df.fieldtype not in ("Check", "Int", "Float", "Currency", "Percent"):
            continue
        default = flt(df.default) if df.default not in (None, "") else 0
        if not default:  # an unstored 0 already reads as 0
            continue
        value = cint(default) if df.fieldtype in ("Check", "Int") else default
        frappe.db.set_single_value(SETTINGS, df.fieldname, value, update_modified=False)
        changed = True
    if changed:
        frappe.clear_document_cache(SETTINGS, SETTINGS)
