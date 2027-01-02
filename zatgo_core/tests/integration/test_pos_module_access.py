"""ZatGo POS Modules & Features: effective access and server-side enforcement (services/pos_access.py).

Switches are flipped per test through `pos_access_rows` and put back afterwards (the site's configuration is left as it was).
"""

from __future__ import annotations

import importlib
import pkgutil

import frappe
from frappe.tests.classes.integration_test_case import IntegrationTestCase
from frappe.utils import random_string

from zatgo_core.services import pos_access, pos_settings
from zatgo_core.setup.ensure_pos_access import complete_stored_defaults, ensure_pos_access
from zatgo_core.tests.integration._fixtures import pos_access_rows, pos_setting, pos_settings_guard

API = "zatgo_core.api.v1."
ORDER_SCREENS = ("orders", "floor", "kds", "billing")

# endpoint -> the keys that open it (ANY of them). The one place the enforcement policy is written down for the tests.
GATED = {
    "resto_pos.orders.list": ORDER_SCREENS,
    "resto_pos.orders.send": ORDER_SCREENS,
    "resto_pos.orders.add_item": ORDER_SCREENS,
    "resto_pos.orders.update_item_qty": ORDER_SCREENS,
    "resto_pos.orders.set_note": ORDER_SCREENS,
    "resto_pos.orders.void": ORDER_SCREENS,
    "resto_pos.orders.give_to_delivery": ("delivery",),
    "resto_pos.billing.mark_billing": ("billing", "orders", "floor"),
    "resto_pos.tables.list": ("floor",),
    "resto_pos.tables.get": ("floor",),
    "resto_pos.tables.seat": ("floor",),
    "resto_pos.tables.set_status": ("floor",),
    "resto_pos.kds_tickets.list": ("kds",),
    "resto_pos.kds_tickets.get": ("kds",),
    "resto_pos.kds_tickets.advance": ("kds",),
    "resto_pos.kds_tickets.recall": ("kds",),
    "resto_pos.kds_tickets.bump_station": ("kds",),
    "resto_pos.catalog.upsert": ("catalog",),
    "resto_pos.catalog.disable": ("catalog",),
    "resto_pos.stock.list": ("inventory",),
    "resto_pos.stock.adjust": ("inventory",),
    "resto_pos.dashboard.counts": ("dashboard", "reports"),
    "resto_pos.customers.upsert": ("customers",),
    "retail_pos.catalog.upsert": ("catalog",),
    "retail_pos.catalog.disable": ("catalog",),
    "retail_pos.stock.list": ("inventory",),
    "retail_pos.stock.adjust": ("inventory",),
    "retail_pos.dashboard.counts": ("dashboard", "reports"),
    "retail_pos.customers.upsert": ("customers",),
}

# The POS screen's own flow -- selling, paying, re-opening a receipt, the cash session -- is never behind a module: a counter
# checkout (also one replayed from the offline queue) must work with every module off.
OPEN = (
    "resto_pos.orders.get",
    "resto_pos.orders.create",
    "resto_pos.billing.modes",
    "resto_pos.billing.pay",
    "resto_pos.payments.list",
    "resto_pos.catalog.list",
    "resto_pos.catalog.get",
    "resto_pos.catalog.by_barcode",
    "resto_pos.customers.list",
    "resto_pos.health.ping",
    "resto_pos.health.status",
    "retail_pos.sale.create",
    "retail_pos.sale.collect",
    "retail_pos.sale.unpaid",
    "retail_pos.payments.list",
    "retail_pos.catalog.list",
    "retail_pos.catalog.get",
    "retail_pos.catalog.by_barcode",
    "retail_pos.customers.list",
    "retail_pos.customers.balance",
    "retail_pos.session.current",
    "retail_pos.session.open",
    "retail_pos.session.close",
)


def _reload() -> None:
    frappe.clear_document_cache(pos_access.SETTINGS, pos_access.SETTINGS)


def _settings():
    """The settings document the way the Desk form loads it (by name). `frappe.get_doc(SETTINGS)` alone comes back without child
    rows when the Single was only partly stored, which is exactly the shape some sites have."""
    return frappe.get_doc(pos_access.SETTINGS, pos_access.SETTINGS)


def _whitelisted_pos_endpoints() -> set[str]:
    found: set[str] = set()
    for pkg_name in ("resto_pos", "retail_pos"):
        pkg = importlib.import_module(f"{API}{pkg_name}")
        for info in pkgutil.iter_modules(pkg.__path__):
            module = importlib.import_module(f"{API}{pkg_name}.{info.name}")
            for attr, obj in vars(module).items():
                if callable(obj) and getattr(obj, "__module__", None) == module.__name__ and obj in frappe.whitelisted:
                    found.add(f"{pkg_name}.{info.name}.{attr}")
    return found


class TestPOSModuleAccess(IntegrationTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        ensure_pos_access()
        _reload()

    def tearDown(self) -> None:
        frappe.set_user("Administrator")

    def _user(self) -> str:
        email = f"pos_access_{random_string(6).lower()}@example.com"
        frappe.get_doc(
            {"doctype": "User", "email": email, "first_name": "Cashier", "send_welcome_email": 0, "roles": [{"role": "System Manager"}]}
        ).insert(ignore_permissions=True)
        return email

    # -- seeding / settings ---------------------------------------------------------------------

    def test_seeding_adds_a_row_per_row_key_and_is_idempotent(self) -> None:
        doc = _settings()
        self.assertEqual([r.access_key for r in doc.access], list(pos_access.ROW_KEYS))
        before = [(r.access_key, r.enabled) for r in doc.access]
        version = pos_access.config_version()
        ensure_pos_access()
        _reload()
        self.assertEqual([(r.access_key, r.enabled) for r in _settings().access], before)
        self.assertEqual(pos_access.config_version(), version, "a re-run changes nothing")
        for r in doc.access:
            self.assertTrue(r.label and r.kind)
            self.assertEqual(r.app_location, pos_access.APP_LOCATION[r.access_key])

    def test_a_missing_row_is_seeded_without_touching_the_others(self) -> None:
        with pos_settings_guard(), pos_access_rows({"reports": 1, "kds": 0}):
            frappe.db.sql(
                f"delete from `tab{pos_access.ROW_DOCTYPE}` where parent = %s and parenttype = %s and access_key = 'sell.hold'",
                (pos_access.SETTINGS, pos_access.SETTINGS),
            )
            _reload()
            ensure_pos_access()
            _reload()
            rows = {r.access_key: r.enabled for r in _settings().access}
            self.assertEqual(list(rows), list(pos_access.ROW_KEYS), "the row is back, in the catalog's place")
            self.assertEqual(rows["sell.hold"], 1, "a feature that was on keeps its catalog default")
            self.assertEqual((rows["reports"], rows["kds"]), (1, 0), "an admin's switches survive the seeding")

    def test_a_row_of_a_retired_key_is_removed_by_the_seeding(self) -> None:
        """A row the catalog no longer has means nothing and would fail every save of the form (unknown key): the seeder drops it."""
        with pos_settings_guard():
            frappe.get_doc(
                {
                    "doctype": pos_access.ROW_DOCTYPE,
                    "name": frappe.generate_hash(length=10),
                    "parent": pos_access.SETTINGS,
                    "parenttype": pos_access.SETTINGS,
                    "parentfield": "access",
                    "idx": 99,
                    "access_key": "retired.key",
                    "kind": "Module",
                    "label": "Retired",
                    "enabled": 1,
                }
            ).db_insert()
            _reload()
            self.assertIn("retired.key", [r.access_key for r in _settings().access])
            ensure_pos_access()
            _reload()
            self.assertEqual([r.access_key for r in _settings().access], list(pos_access.ROW_KEYS))

    def test_the_form_of_a_partly_stored_single_opens_with_the_defaults_of_what_was_never_stored(self) -> None:
        """Frappe reads a Check nobody stored as 0 once anything at all is stored, so a form opened and saved would switch
        Allow Discounts and the like OFF. The form shows what the POS resolves instead; a value the admin stored is left as it is."""
        with pos_settings_guard():
            frappe.db.sql("delete from tabSingles where doctype = %s", pos_access.SETTINGS)
            frappe.db.sql(
                "insert into tabSingles (doctype, field, value) values (%s, 'allow_credit_sales', '1')", pos_access.SETTINGS
            )
            _reload()
            doc = _settings()
            self.assertEqual(doc.allow_discounts, 0, "precondition: Frappe itself shows an unstored Check as 0")
            doc.run_method("onload")
            self.assertEqual(
                (doc.allow_discounts, doc.allow_price_change, doc.allow_split_payment, doc.show_tax_on_receipt),
                (1, 1, 1, 1),
            )
            self.assertEqual((doc.max_discount_percent, doc.print_copies, doc.product_view), (100, 1, "Grid"))
            self.assertEqual(doc.allow_credit_sales, 1, "what was stored is not overwritten by a default")
            self.assertEqual(doc.page_reports, 0)

    def test_the_settings_form_refuses_unknown_and_duplicate_rows_and_keeps_the_catalog_wording(self) -> None:
        with pos_settings_guard():
            doc = _settings()
            doc.append("access", {"access_key": "no.such.key", "enabled": 1})
            with self.assertRaises(frappe.ValidationError):
                doc.save()
            doc = _settings()
            doc.append("access", {"access_key": "reports", "enabled": 1})
            with self.assertRaises(frappe.ValidationError):
                doc.save()
            doc = _settings()
            doc.access[0].label = "Hacked"
            doc.access[0].app_location = "nowhere"
            doc.flags.ignore_permissions = True
            doc.save()
            _reload()
            first = _settings().access[0]
            self.assertEqual(first.label, pos_access.CATALOG[first.access_key][1])
            self.assertEqual(first.app_location, pos_access.APP_LOCATION[first.access_key])

    def test_a_row_dropped_by_a_save_comes_back_as_it_was(self) -> None:
        """The grid hides Add / Delete, but REST and a stale form can still drop a row. A missing row means 'the default', which
        for Reports (ticked on restaurant sites) is ON: deleting 'Reports: off' must not switch Reports on for every cashier."""
        with pos_settings_guard(), pos_access_rows({"reports": 0, "kds": 1}):
            version = pos_access.config_version()
            doc = _settings()
            for row in [r for r in doc.access if r.access_key in ("reports", "kds")]:
                doc.remove(row)
            doc.flags.ignore_permissions = True
            doc.save()
            _reload()
            rows = {r.access_key: r.enabled for r in _settings().access}
            self.assertEqual(list(rows), list(pos_access.ROW_KEYS), "every key has its row again, in the app's order")
            self.assertEqual((rows["reports"], rows["kds"]), (0, 1), "each as it was")
            self.assertFalse(pos_access.effective()["modules"]["reports"])
            self.assertEqual(pos_access.config_version(), version, "nothing changed, so the version stays")

    def test_the_hidden_page_ticks_follow_the_rows(self) -> None:
        """An older release reads `page_<key>` (a rollback), and a page without a row falls back to it: they must say what the rows
        say, not what the site had before the first save of the grid."""
        with pos_settings_guard(), pos_access_rows({"reports": 0, "kds": 0}):
            doc = _settings()
            next(r for r in doc.access if r.access_key == "kds").enabled = 1
            next(r for r in doc.access if r.access_key == "reports").enabled = 0
            doc.flags.ignore_permissions = True
            doc.save()
            stored = dict(frappe.db.sql("select field, value from tabSingles where doctype = %s and field like 'page\\_%%'", pos_access.SETTINGS))
            self.assertEqual((stored["page_kds"], stored["page_reports"]), ("1", "0"))
            self.assertEqual(set(stored), {f"page_{key}" for key in pos_access.PAGE_KEYS})
            self.assertEqual((pos_access.legacy_default("kds"), pos_access.legacy_default("reports")), (1, 0))

    def test_a_partly_stored_single_is_completed_with_the_defaults_it_resolves_to_and_nothing_else(self) -> None:
        """Anything but the Desk form that saves a partly stored Single (REST, set_value) would store 0 over every default-on
        number nobody stored -- switching off discounts, price change and split payment. The migrate stores the defaults itself:
        what the POS resolves does not change, and there is nothing left to zero."""
        with pos_settings_guard():
            frappe.db.sql("delete from tabSingles where doctype = %s", pos_access.SETTINGS)
            complete_stored_defaults()
            self.assertEqual(frappe.db.sql("select count(*) from tabSingles where doctype = %s", pos_access.SETTINGS)[0][0], 0, "nothing stored: left alone")
            for field, value in (("allow_credit_sales", "1"), ("page_reports", "1"), ("max_discount_percent", "25")):
                frappe.db.sql("insert into tabSingles (doctype, field, value) values (%s, %s, %s)", (pos_access.SETTINGS, field, value))
            _reload()
            resolved = (pos_settings.discount_policy(), pos_settings.split_allowed(), pos_settings.counter_policy()["allow_price_change"])
            complete_stored_defaults()
            _reload()
            stored = dict(frappe.db.sql("select field, value from tabSingles where doctype = %s", pos_access.SETTINGS))
            for field in ("allow_discounts", "allow_price_change", "allow_split_payment", "show_tax_on_receipt", "print_copies"):
                self.assertEqual(stored.get(field), "1", field)
            self.assertEqual((stored["allow_credit_sales"], stored["page_reports"], stored["max_discount_percent"]), ("1", "1", "25"), "stored values stay")
            self.assertNotIn("page_kds", stored, "a default of 0 is not stored: unstored already reads 0")
            self.assertEqual(
                (pos_settings.discount_policy(), pos_settings.split_allowed(), pos_settings.counter_policy()["allow_price_change"]),
                resolved,
                "what the POS resolves is the same before and after",
            )
            complete_stored_defaults()
            self.assertEqual(dict(frappe.db.sql("select field, value from tabSingles where doctype = %s", pos_access.SETTINGS)), stored, "idempotent")
            doc = _settings()
            doc.flags.ignore_permissions = True
            doc.save()  # any save at all now keeps them
            _reload()
            self.assertEqual((pos_settings.discount_policy()[0], pos_settings.split_allowed()), (1, True))

    def test_a_refusal_names_every_key_and_says_where_it_is_fixed(self) -> None:
        with pos_access_rows({"orders": 0, "floor": 0}):
            with self.assertRaises(frappe.PermissionError) as refused:
                pos_access.require("orders", "floor")
            message = str(refused.exception)
            self.assertIn("Orders, Floor (tables) are switched off for your account", message)
            self.assertIn("Cashier Access record", message)
            with self.assertRaises(frappe.PermissionError) as refused:
                pos_access.require("orders")
            self.assertIn("Orders is switched off for your account", str(refused.exception))

    def test_the_override_select_lists_every_catalog_key(self) -> None:
        options = frappe.get_meta("POS Access Override").get_field("access_key").options.split("\n")
        self.assertEqual(options, list(pos_access.CATALOG))

    def test_a_switch_changes_effective_access_and_the_config_version(self) -> None:
        def save_reports(value: int) -> None:
            doc = _settings()
            next(r for r in doc.access if r.access_key == "reports").enabled = value
            doc.flags.ignore_permissions = True
            doc.save()
            _reload()

        with pos_settings_guard():
            version = pos_access.config_version()
            for value in (1, 0):  # whatever the site started with, one of the two saves changes the switch
                save_reports(value)
                self.assertEqual(pos_access.effective()["modules"]["reports"], bool(value))
                self.assertEqual(pos_settings.effective()["access"]["modules"]["reports"], bool(value))
                self.assertEqual(pos_settings.effective()["pages"]["reports"], value)
            with self.assertRaises(frappe.PermissionError):
                pos_access.require("reports")
            self.assertGreater(pos_access.config_version(), version)
            version = pos_access.config_version()
            save_reports(0)  # nothing changed: the version stays
            self.assertEqual(pos_access.config_version(), version)

    def test_a_partly_stored_single_still_resolves_its_rows(self) -> None:
        """An old patch stores only a few values of the Single, so it has no `name` in tabSingles and a plain
        frappe.get_doc(SETTINGS) comes back without child rows. The switches (and a save of the form) must not depend on that."""
        with pos_settings_guard(), pos_access_rows({"reports": 0, "kds": 1}):
            for field in ("name", "owner", "creation", "docstatus", "idx", "print_copies"):
                frappe.db.sql("delete from tabSingles where doctype = %s and field = %s", (pos_access.SETTINGS, field))
            _reload()
            eff = pos_access.effective()
            self.assertFalse(eff["modules"]["reports"])
            self.assertTrue(eff["modules"]["kds"])
            self.assertEqual(pos_settings.effective()["pages"]["reports"], 0)
            with self.assertRaises(frappe.PermissionError):
                pos_access.require("reports")
            self.assertIsNone(pos_access.require("kds"))
            doc = _settings()
            self.assertEqual({r.access_key: r.enabled for r in doc.access}["reports"], 0)
            doc.flags.ignore_permissions = True
            doc.save()  # Receipt Copies was never stored: its default, not an error
            _reload()
            self.assertEqual(pos_access.effective()["modules"]["reports"], False)
            self.assertEqual(len(_settings().access), len(pos_access.ROW_KEYS))

    def test_saving_a_partly_stored_single_loaded_without_its_name_leaves_one_row_per_key(self) -> None:
        """`frappe.get_doc(SETTINGS)` on a Single with no `name` in tabSingles comes back nameless and without rows, and Frappe saves
        it as an INSERT that deletes nothing: the rows the form adds must replace the stored ones, not sit beside them (every later
        save would refuse the form: "listed twice")."""
        with pos_settings_guard(), pos_access_rows({"reports": 0, "kds": 1}):
            frappe.db.sql("delete from tabSingles where doctype = %s", pos_access.SETTINGS)
            frappe.db.sql(
                "insert into tabSingles (doctype, field, value) values (%s, 'page_orders', '1')", pos_access.SETTINGS
            )
            _reload()
            version = pos_access.config_version()
            for _ in range(2):  # the second save loads the Single by name
                doc = frappe.get_doc(pos_access.SETTINGS)
                doc.flags.ignore_permissions = True
                doc.save()
                _reload()
            counts = frappe.db.sql(
                f"select access_key, count(*) from `tab{pos_access.ROW_DOCTYPE}` where parent = %s and parentfield = 'access' group by access_key",
                pos_access.SETTINGS,
            )
            self.assertEqual({key: n for key, n in counts}, {key: 1 for key in pos_access.ROW_KEYS})
            rows = pos_access.site_rows()
            self.assertEqual((rows["reports"], rows["kds"]), (0, 1), "each as it was")
            self.assertEqual(pos_access.config_version(), version, "nothing changed, so the version stays")

    def test_a_second_row_of_one_key_is_collapsed_by_the_seeding(self) -> None:
        with pos_settings_guard():
            ensure_pos_access()
            original = frappe.db.sql(
                f"select * from `tab{pos_access.ROW_DOCTYPE}` where parent = %s and access_key = 'reports'",
                pos_access.SETTINGS,
                as_dict=True,
            )[0]
            copy = dict(original, name=frappe.generate_hash(length=10), enabled=1 - original.enabled, idx=original.idx + 100)
            fields = list(copy)
            frappe.db.bulk_insert(pos_access.ROW_DOCTYPE, fields, [[copy[f] for f in fields]])
            ensure_pos_access()
            left = frappe.db.sql(
                f"select name, enabled from `tab{pos_access.ROW_DOCTYPE}` where parent = %s and access_key = 'reports'",
                pos_access.SETTINGS,
            )
            self.assertEqual(left, ((original.name, original.enabled),), "the first row stays")

    def test_the_settings_endpoint_delivers_the_access_block(self) -> None:
        access = pos_settings.effective()["access"]
        self.assertEqual(tuple(access["modules"]), pos_access.MODULE_KEYS)
        self.assertEqual(tuple(access["features"]), pos_access.FEATURE_KEYS)
        self.assertIsInstance(access["config_version"], int)
        self.assertEqual(set(pos_settings.effective()["pages"]), set(pos_access.PAGE_KEYS))

    def test_derived_features_follow_zatgo_pos_settings(self) -> None:
        for feature, field in (
            ("sell.split_payment", "allow_split_payment"),
            ("sell.discount", "allow_discounts"),
            ("sell.credit_sale", "allow_credit_sales"),
            ("sell.edit_rate", "allow_price_change"),
        ):
            with pos_setting(field, 0):
                self.assertFalse(pos_access.effective()["features"][feature], feature)
            with pos_setting(field, 1):
                self.assertTrue(pos_access.effective()["features"][feature], feature)

    # -- per cashier ----------------------------------------------------------------------------

    def test_a_cashier_override_only_takes_away(self) -> None:
        user = self._user()
        with pos_access_rows({"customers": 1}):
            self.assertTrue(pos_access.effective(user)["modules"]["customers"])
            frappe.get_doc(
                {"doctype": pos_access.USER_DOCTYPE, "user": user, "overrides": [{"access_key": "customers", "disabled": 1}]}
            ).insert(ignore_permissions=True)
            try:
                self.assertFalse(pos_access.effective(user)["modules"]["customers"])
                self.assertTrue(pos_access.effective()["modules"]["customers"])  # other users untouched
            finally:
                frappe.delete_doc(pos_access.USER_DOCTYPE, user, ignore_permissions=True, force=True)
        for site_on in (1, 0):
            with pos_access_rows({"customers": site_on}):
                frappe.get_doc(
                    {"doctype": pos_access.USER_DOCTYPE, "user": user, "overrides": [{"access_key": "customers", "disabled": 0}]}
                ).insert(ignore_permissions=True)
                try:
                    # an unticked override row restricts nothing, and never adds what the site has off
                    self.assertEqual(pos_access.effective(user)["modules"]["customers"], bool(site_on))
                finally:
                    frappe.delete_doc(pos_access.USER_DOCTYPE, user, ignore_permissions=True, force=True)

    def test_an_override_also_takes_away_a_derived_feature_and_can_be_paused(self) -> None:
        user = self._user()
        with pos_setting("allow_discounts", 1):
            frappe.get_doc(
                {"doctype": pos_access.USER_DOCTYPE, "user": user, "overrides": [{"access_key": "sell.discount", "disabled": 1}]}
            ).insert(ignore_permissions=True)
            try:
                self.assertFalse(pos_access.effective(user)["features"]["sell.discount"])
                self.assertTrue(pos_access.effective()["features"]["sell.discount"])
                doc = frappe.get_doc(pos_access.USER_DOCTYPE, user)
                doc.enabled = 0  # a paused record restricts nothing
                doc.save(ignore_permissions=True)
                frappe.clear_document_cache(pos_access.USER_DOCTYPE, user)
                self.assertTrue(pos_access.effective(user)["features"]["sell.discount"])
            finally:
                frappe.delete_doc(pos_access.USER_DOCTYPE, user, ignore_permissions=True, force=True)

    def test_the_session_users_override_refuses_the_endpoint(self) -> None:
        from zatgo_core.api.v1.retail_pos import dashboard as retail_dash

        user = self._user()
        with pos_access_rows({"dashboard": 1, "reports": 0}):
            frappe.get_doc(
                {"doctype": pos_access.USER_DOCTYPE, "user": user, "overrides": [{"access_key": "dashboard", "disabled": 1}]}
            ).insert(ignore_permissions=True)
            try:
                frappe.set_user(user)
                with self.assertRaises(frappe.PermissionError):
                    retail_dash.counts()
            finally:
                frappe.set_user("Administrator")
                frappe.delete_doc(pos_access.USER_DOCTYPE, user, ignore_permissions=True, force=True)

    # -- the server is the control --------------------------------------------------------------

    def test_every_pos_endpoint_is_classified(self) -> None:
        """A new whitelisted POS endpoint must be put in GATED or OPEN above (and gated, or deliberately not)."""
        classified = set(GATED) | set(OPEN)
        self.assertEqual(sorted(_whitelisted_pos_endpoints() - classified), [], "new endpoint: classify it in GATED or OPEN")
        self.assertEqual(sorted(classified - _whitelisted_pos_endpoints()), [], "classified endpoint no longer exists")
        self.assertFalse(set(GATED) & set(OPEN))

    def test_the_policy_table_is_what_the_code_declares(self) -> None:
        for path, keys in GATED.items():
            fn = frappe.get_attr(API + path)
            self.assertEqual(getattr(fn, "pos_access_keys", None), keys, path)
            self.assertIn(fn, frappe.whitelisted, path)
        for path in OPEN:
            self.assertIsNone(getattr(frappe.get_attr(API + path), "pos_access_keys", None), f"{path} must stay open")

    def test_a_gated_endpoint_is_refused_while_all_its_keys_are_off(self) -> None:
        everything_off = {key: 0 for keys in GATED.values() for key in keys}
        with pos_access_rows(everything_off):
            for path in GATED:
                with self.assertRaises(frappe.PermissionError, msg=path):
                    frappe.get_attr(API + path)()

    def test_any_one_key_of_a_gate_opens_it(self) -> None:
        everything_off = {key: 0 for keys in GATED.values() for key in keys}
        for keys in {k for k in GATED.values()}:
            with pos_access_rows({**everything_off, keys[-1]: 1}):
                self.assertIsNone(pos_access.require(*keys))
            with pos_access_rows(everything_off):
                with self.assertRaises(frappe.PermissionError):
                    pos_access.require(*keys)

    def test_the_request_layer_still_filters_arguments_of_a_gated_endpoint(self) -> None:
        """frappe.call drops keyword arguments the endpoint does not declare (the request always carries `cmd`); the gate wrapper
        must not turn that into a TypeError."""
        path = API + "retail_pos.dashboard.counts"
        with pos_access_rows({"dashboard": 1}):
            try:
                frappe.call(path, cmd="retail_pos.dashboard.counts", something_else=1)
            except TypeError as exc:
                self.fail(f"gate wrapper broke argument filtering: {exc}")
            except Exception:
                pass  # any other failure is the endpoint's own (no demo data), not the gate

    def test_the_server_rejects_a_module_that_is_off(self) -> None:
        from zatgo_core.api.v1.resto_pos import dashboard as dash
        from zatgo_core.api.v1.retail_pos import dashboard as retail_dash

        with pos_access_rows({"dashboard": 0, "reports": 0}):
            for fn in (dash.counts, retail_dash.counts):
                with self.assertRaises(frappe.PermissionError):
                    fn()
        with pos_access_rows({"dashboard": 0, "reports": 1}):  # the Reports page shows the same counts
            try:
                retail_dash.counts()
            except frappe.PermissionError as exc:  # pragma: no cover
                self.fail(f"module on must not be refused: {exc}")
            except Exception:
                pass

    def test_a_sale_needs_its_features(self) -> None:
        from zatgo_core.services import retail_pos_service as svc

        cash, card, credit = {"key": "cash"}, {"key": "card"}, {"key": "credit"}
        with pos_access_rows({"sell.card_payment": 0}):
            self.assertEqual(svc._switched_off([card], False, 0), ["sell.card_payment"])
            self.assertEqual(svc._switched_off([cash], False, 0), [])
        with pos_access_rows({"sell.card_payment": 1}), pos_setting("allow_split_payment", 1):
            self.assertEqual(svc._switched_off([card], False, 0), [])
            self.assertEqual(svc._switched_off([cash, card], False, 0), [])
        with pos_setting("allow_discounts", 0):
            self.assertEqual(svc._switched_off([cash], False, 5), ["sell.discount"])
            self.assertEqual(svc._switched_off([cash], False, 0), [])  # no discount asked
        with pos_setting("allow_discounts", 1):
            self.assertEqual(svc._switched_off([cash], False, 5), [])
        with pos_setting("allow_credit_sales", 0):
            self.assertEqual(svc._switched_off([credit], True, 0), ["sell.credit_sale"])
        with pos_setting("allow_split_payment", 0):
            self.assertEqual(svc._switched_off([cash, cash], False, 0), ["sell.split_payment"])

    def test_a_refusal_inside_a_sale_is_a_validation_error_never_a_403(self) -> None:
        """The POS app takes a 403 for a lost login and puts the sale away offline (where these switches are not checked); a 417
        is shown to the cashier and never retried."""
        from zatgo_core.services import retail_pos_service as svc

        with pos_access_rows({"sell.card_payment": 0}):
            with self.assertRaises(frappe.ValidationError) as ctx:
                svc._refuse_switched_off(["sell.card_payment"])
            self.assertNotIsInstance(ctx.exception, frappe.PermissionError)
            self.assertEqual(ctx.exception.http_status_code, 417)
        with pos_access_rows({"dashboard": 0, "reports": 0}):  # a screen's own call stays a 403
            with self.assertRaises(frappe.PermissionError) as ctx:
                pos_access.require("dashboard", "reports")
            self.assertEqual(ctx.exception.http_status_code, 403)

    def test_a_cashier_without_the_card_switch_cannot_post_a_card_sale(self) -> None:
        from zatgo_core.services import retail_pos_service as svc

        user = self._user()
        with pos_access_rows({"sell.card_payment": 1}):
            frappe.get_doc(
                {"doctype": pos_access.USER_DOCTYPE, "user": user, "overrides": [{"access_key": "sell.card_payment", "disabled": 1}]}
            ).insert(ignore_permissions=True)
            try:
                frappe.set_user(user)
                self.assertEqual(svc._switched_off([{"key": "card"}], False, 0), ["sell.card_payment"])
                with self.assertRaises(frappe.ValidationError):
                    svc._refuse_switched_off(svc._switched_off([{"key": "card"}], False, 0))
                self.assertEqual(svc._switched_off([{"key": "cash"}], False, 0), [])
            finally:
                frappe.set_user("Administrator")
                frappe.delete_doc(pos_access.USER_DOCTYPE, user, ignore_permissions=True, force=True)

    def test_an_override_follows_the_user_field_not_the_record_name(self) -> None:
        """Renaming a User re-points the record's `user` field but leaves the record's name: the switch-offs must keep applying."""
        old, new = self._user(), self._user()
        with pos_access_rows({"customers": 1}):
            doc = frappe.get_doc(
                {"doctype": pos_access.USER_DOCTYPE, "user": old, "overrides": [{"access_key": "customers", "disabled": 1}]}
            ).insert(ignore_permissions=True)
            try:
                frappe.db.set_value(pos_access.USER_DOCTYPE, doc.name, "user", new, update_modified=False)  # what rename_doc does to a Link
                self.assertFalse(pos_access.effective(new)["modules"]["customers"])
                self.assertTrue(pos_access.effective(old)["modules"]["customers"])
            finally:
                frappe.delete_doc(pos_access.USER_DOCTYPE, doc.name, ignore_permissions=True, force=True)

    def test_a_cashier_without_a_record_leaves_no_stray_message(self) -> None:
        """A failed lookup of a record is a red message the POS shows instead of the real error: looking for one must not leave it."""
        user = self._user()  # creating a User leaves messages of its own ("Username ... already exists"): take the log after it
        before = list(frappe.local.message_log)
        pos_access.effective(user)
        pos_access.require("customers", "sell.hold")
        self.assertEqual(list(frappe.local.message_log), before)

    def test_new_code_on_a_site_that_has_not_migrated_yet_uses_the_defaults(self) -> None:
        """The code reaches a site before `migrate` does: with no POS tables yet every key uses its default and nobody is
        restricted per cashier -- the POS keeps working instead of answering 500."""
        import pymysql
        from unittest.mock import patch

        real_sql = frappe.db.sql

        def sql(query, *args, **kwargs):
            if "tabPOS Access" in str(query) or "tabPOS User Access" in str(query):
                raise pymysql.err.ProgrammingError(1146, "Table 'x.tabPOS Access' doesn't exist")
            return real_sql(query, *args, **kwargs)

        # The values the four derived keys mirror come from the settings document, whose DocType (as the database still knows it before
        # the migrate) has no `access` table either: leave that read out of the simulation, it is not what this test is about.
        with patch.object(frappe.db, "sql", side_effect=sql), patch.object(pos_access, "_derived", return_value=1):
            self.assertEqual(pos_access.site_rows(), {})
            self.assertEqual(pos_access._user_disabled("someone@example.com"), set())
            eff = pos_access.effective()
            self.assertEqual(set(eff["modules"]), set(pos_access.MODULE_KEYS))
            self.assertEqual(set(eff["features"]), set(pos_access.FEATURE_KEYS))
            pos_access.require("customers")  # a default-on module is still open
