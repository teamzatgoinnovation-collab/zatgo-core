"""ZatGo POS Settings controller -- site-wide defaults for the ZatGo POS desktop app.
The values reach the POS through zatgo_core.services.pos_settings.effective()
(API: zatgo_core.api.v1.pos_settings.get)."""

from __future__ import annotations

import frappe
from frappe.model import table_fields
from frappe.model.document import Document
from frappe.utils import cint, flt

from zatgo_core.services import app_authority, pos_settings


class ZatGoPOSSettings(Document):
    def onload(self) -> None:
        # A site that never chose a type shows the one its industries imply, not a blank.
        if not self.pos_type:
            self.pos_type = pos_settings.derived_type()
        self._show_defaults_of_unstored_fields()

    def _show_defaults_of_unstored_fields(self) -> None:
        """Frappe builds a Single from its DocType defaults only while nothing at all is stored. Once any value is (the page-ticks
        patch stores just those), an unstored Check loads as 0 and an unstored Int as empty -- yet the POS resolves such a value to
        its default (discounts on, one receipt copy ...). Show that default, so opening the form and saving it does not store a 0
        over a setting the admin never touched."""
        stored = {field for (field,) in frappe.db.sql("select field from tabSingles where doctype = %s", self.doctype)}
        if not stored:
            return
        for df in self.meta.fields:
            if df.fieldname in stored or df.default in (None, "") or df.fieldtype in table_fields:
                continue
            if df.fieldtype in ("Check", "Int"):
                self.set(df.fieldname, cint(df.default))
            elif df.fieldtype in ("Float", "Currency", "Percent"):
                self.set(df.fieldname, flt(df.default))
            elif df.fieldtype in ("Select", "Data"):
                self.set(df.fieldname, df.default)

    def validate(self) -> None:
        self._validate_pos_type()
        self._validate_access()
        if not 0 <= flt(self.max_discount_percent) <= 100:
            frappe.throw("Max Discount % must be between 0 and 100.")
        if self.print_copies is None or self.print_copies == "":
            # Never stored (a Single that was only partly written, e.g. by the page-ticks patch): the field's default, not an error.
            self.print_copies = 1
        if cint(self.print_copies) < 1:
            frappe.throw("Receipt Copies must be at least 1.")
        for field, label, low, high in (
            ("max_offline_hours", "Longest Offline Period", 1, 720),
            ("max_pending_sales", "Most Sales Waiting on a Device", 1, 5000),
            ("snapshot_refresh_minutes", "Refresh Items and Prices Every", 1, 1440),
        ):
            value = cint(self.get(field))
            if value and not low <= value <= high:
                frappe.throw(f"{label} must be between {low} and {high}.")
        if self.default_payment_mode and not frappe.db.get_value("Mode of Payment", self.default_payment_mode, "enabled"):
            frappe.throw("Default Mode of Payment must be an enabled Mode of Payment.")

    def _validate_access(self) -> None:
        """Rows describe catalog keys only (label/kind come from the catalog, not the user); every key keeps its row; bump
        config_version when any switch changes so the app and support can tell configurations apart."""
        from zatgo_core.services.pos_access import APP_LOCATION, CATALOG, PAGE_KEYS, ROW_KEYS, legacy_default, site_rows

        seen: set[str] = set()
        for row in self.get("access") or []:
            key = (row.access_key or "").strip()
            if key not in ROW_KEYS:
                frappe.throw(f"Row {row.idx}: unknown module/feature key '{key}'.")
            if key in seen:
                frappe.throw(f"Row {row.idx}: '{key}' is listed twice.")
            seen.add(key)
            row.kind, row.label, row.app_location = CATALOG[key][0], CATALOG[key][1], APP_LOCATION.get(key, "")
        # What the table holds before this save -- read from the table, not from the loaded document: a Single that was only partly
        # stored (no `name` in tabSingles) loads without its rows, and `get_doc_before_save()` is just as empty then.
        old = site_rows()
        # A row that went missing (the grid hides its Add / Delete buttons, but REST and a stale form can still drop one) must not
        # turn its module back to the default -- a deleted "Reports: off" would switch Reports ON for every cashier. It comes back
        # as it was. The document carries every key from here on, which `after_insert` relies on.
        for key in ROW_KEYS:
            if key not in seen:
                self.append(
                    "access",
                    {
                        "access_key": key,
                        "kind": CATALOG[key][0],
                        "label": CATALOG[key][1],
                        "app_location": APP_LOCATION.get(key, ""),
                        "enabled": old.get(key, legacy_default(key)),
                    },
                )
        access = self.get("access")
        position = {key: i for i, key in enumerate(ROW_KEYS)}
        access.sort(key=lambda r: position[r.access_key])
        for idx, row in enumerate(access, start=1):
            row.idx = idx
        new = {r.access_key: cint(r.enabled) for r in access}
        # The nine page ticks of the old Pages tab stay what the rows say: they are what an older release reads (a rollback), and
        # what a page without a row falls back to.
        for key in PAGE_KEYS:
            self.set(f"page_{key}", new[key])
        if old != new:
            self.config_version = cint(self.config_version) + 1

    def _validate_pos_type(self) -> None:
        if self.pos_type in pos_settings.COMING_SOON:
            frappe.throw(f"{self.pos_type.split(' (')[0]} is not available yet.")
        # No choice stays "no choice" (the industries keep deciding); only a picked type is stored.
        before = self.get_doc_before_save()
        was = (before.pos_type if before else None) or pos_settings.implied_type()
        self.flags.pos_type_changed = bool(self.pos_type) and self.pos_type != was
        # Choosing a type may switch an industry on, so it is the same call as switching one.
        if self.flags.pos_type_changed and not app_authority.is_system_context() and not app_authority.can_switch():
            frappe.throw("Only a System Manager can change the POS Type.", frappe.PermissionError)

    def after_insert(self) -> None:
        """Frappe saves a Single that was only partly stored (no `name` in tabSingles) as an INSERT -- `frappe.get_doc("ZatGo POS
        Settings")` comes back nameless and without its rows. An insert adds the document's rows to the ones the table already
        holds and deletes none, so every key would then have two rows and every later save would refuse the form ("listed twice").
        The document carries every key (`_validate_access`), so whatever else the table holds for it is the stale copy."""
        from zatgo_core.services.pos_access import ROW_DOCTYPE

        names = [row.name for row in self.get("access") or [] if row.name]
        if names:
            frappe.db.sql(
                f"delete from `tab{ROW_DOCTYPE}` where parent = %(parent)s and parenttype = %(parent)s "
                "and parentfield = 'access' and name not in %(names)s",
                {"parent": self.doctype, "names": tuple(names)},
            )

    def on_update(self) -> None:
        if self.flags.pos_type_changed:
            pos_settings.switch_industry_on(self.pos_type)
