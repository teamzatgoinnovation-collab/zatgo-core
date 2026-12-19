"""Local-first backend contract: delta feed (`sync.changes`) and idempotent replay through `sync.batch`."""

from __future__ import annotations

import frappe
from frappe.tests.classes.integration_test_case import IntegrationTestCase
from frappe.utils import random_string

from zatgo_core.api.v1.sync.batch import batch
from zatgo_core.services import sync_changes
from zatgo_core.tests.integration._fixtures import get_or_create_test_company


def _customer(name: str) -> str:
    if not frappe.db.exists("Customer", name):
        frappe.get_doc(
            {
                "doctype": "Customer",
                "customer_name": name,
                "customer_type": "Individual",
                "customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}, "name"),
                "territory": frappe.db.get_value("Territory", {"is_group": 0}, "name"),
            }
        ).insert(ignore_permissions=True)
    return name


class TestSyncChanges(IntegrationTestCase):
    def setUp(self) -> None:
        frappe.set_user("Administrator")

    def test_unknown_entity_is_refused(self) -> None:
        with self.assertRaises(frappe.ValidationError):
            sync_changes.list_changes("nope")

    def test_guest_cannot_read(self) -> None:
        frappe.set_user("Guest")
        with self.assertRaises(frappe.PermissionError):
            sync_changes.list_changes("customer")

    def test_new_row_appears_and_cursor_is_inclusive(self) -> None:
        # oldest-first feed: pull from just before the row exists (a site may hold more than one page of customers)
        before = frappe.utils.add_to_date(frappe.utils.now_datetime(), seconds=-5).strftime("%Y-%m-%d %H:%M:%S")
        name = _customer(f"LF Customer {random_string(6)}")
        rows = sync_changes.list_changes("customer", before, 1, 100)
        mine = [r for r in rows if r["id"] == name]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["disabled"], 0)
        # inclusive: a client whose cursor equals this row's `modified` still gets it (never skipped)
        again = sync_changes.list_changes("customer", mine[0]["modified"], 1, 100)
        self.assertIn(name, [r["id"] for r in again])

    def test_paging_covers_every_row_once(self) -> None:
        for _ in range(3):
            _customer(f"LF Page {random_string(6)}")
        total = frappe.db.count("Customer")
        seen: list[str] = []
        for page in range(1, total + 2):
            rows = sync_changes.list_changes("customer", None, page, 2)
            if not rows:
                break
            seen += [r["id"] for r in rows]
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(len(seen), total)

    def test_deleted_document_comes_back_as_tombstone(self) -> None:
        name = _customer(f"LF Gone {random_string(6)}")
        since = frappe.utils.add_to_date(frappe.utils.now_datetime(), seconds=-5).strftime("%Y-%m-%d %H:%M:%S")
        frappe.delete_doc("Customer", name, force=True, ignore_permissions=True)
        rows = sync_changes.list_changes("customer", since, 1, 100)
        gone = [r for r in rows if r["id"] == name]
        self.assertEqual(len(gone), 1)
        self.assertEqual(gone[0]["disabled"], 1)
        # a first full pull has nothing to delete: no tombstones
        self.assertFalse([r for r in sync_changes.list_changes("customer", None, 1, 100) if r["id"] == name])


class TestSyncBatchFinancial(IntegrationTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.company = get_or_create_test_company()
        abbr = frappe.db.get_value("Company", cls.company, "abbr")
        cls.warehouse = f"LocalFirstTest - {abbr}"
        if not frappe.db.exists("Warehouse", cls.warehouse):
            frappe.get_doc({"doctype": "Warehouse", "warehouse_name": "LocalFirstTest", "company": cls.company}).insert(ignore_permissions=True)
        cls.item_code = f"LF-TEST-{random_string(6).upper()}"
        frappe.get_doc(
            {
                "doctype": "Item",
                "item_code": cls.item_code,
                "item_name": cls.item_code,
                "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
                "stock_uom": "Nos",
                "is_stock_item": 1,
            }
        ).insert(ignore_permissions=True)
        frappe.get_doc(
            {
                "doctype": "Stock Entry",
                "stock_entry_type": "Material Receipt",
                "company": cls.company,
                "items": [{"item_code": cls.item_code, "qty": 100, "t_warehouse": cls.warehouse, "basic_rate": 10}],
            }
        ).insert(ignore_permissions=True).submit()
        cls.customer = _customer("LF Batch Customer")

    def setUp(self) -> None:
        frappe.set_user("Administrator")

    def _op(self, cid: str, **over) -> dict:
        payload = {
            "customer": self.customer,
            "items": [{"item_code": self.item_code, "qty": 1, "rate": 10}],
            "warehouse": self.warehouse,
            "company": self.company,
        }
        payload.update(over)
        return {"id": f"local-{cid}", "entity_type": "sales_invoice", "op": "create", "client_id": cid, "payload": payload}

    def _run(self, *ops: dict) -> list[dict]:
        return batch(operations=list(ops))["data"]["results"]

    def test_replay_with_same_client_id_creates_one_invoice(self) -> None:
        cid = f"lf-{random_string(8)}"
        first = self._run(self._op(cid))[0]
        self.assertTrue(first["success"], first)
        # the app never saw the reply (timeout) and replays the same op
        second = self._run(self._op(cid))[0]
        self.assertTrue(second["success"], second)
        self.assertEqual(first["data"]["erp_name"], second["data"]["erp_name"])
        self.assertEqual(frappe.db.count("Sales Invoice", {"zatgo_client_id": cid}), 1)

    def test_unexpected_field_is_refused_not_passed_along(self) -> None:
        res = self._run(self._op(f"lf-{random_string(8)}", grand_total=1))[0]
        self.assertFalse(res["success"])
        self.assertEqual(res["status"], 417)
        self.assertIn("grand_total", res["error"])

    def test_financial_update_is_refused(self) -> None:
        op = self._op(f"lf-{random_string(8)}")
        op["op"] = "update"
        res = self._run(op)[0]
        self.assertFalse(res["success"])
        self.assertEqual(res["status"], 417)

    def test_one_bad_op_does_not_take_the_batch_down(self) -> None:
        good = f"lf-{random_string(8)}"
        bad = self._op(f"lf-{random_string(8)}", customer="No Such Customer")
        results = self._run(bad, self._op(good))
        self.assertFalse(results[0]["success"])
        self.assertIn(results[0]["status"], (417, 500))
        self.assertTrue(results[1]["success"], results[1])
        self.assertEqual(frappe.db.count("Sales Invoice", {"zatgo_client_id": good}), 1)

    def test_unknown_entity_gets_a_status(self) -> None:
        res = self._run({"id": "x", "entity_type": "journal_entry", "op": "create", "client_id": "c", "payload": {}})[0]
        self.assertFalse(res["success"])
        self.assertEqual(res["status"], 417)


class TestAccountingCreateReplay(IntegrationTestCase):
    """The desktop accounting app queues these creates while the site is unreachable and replays them with the
    ORIGINAL client_id. A replay (the first reply was lost, or two sends overlap) must return the first document."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.company = get_or_create_test_company()
        cls.item_code = f"LF-SVC-{random_string(6).upper()}"
        frappe.get_doc(
            {
                "doctype": "Item",
                "item_code": cls.item_code,
                "item_name": cls.item_code,
                "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
                "stock_uom": "Nos",
                "is_stock_item": 0,
            }
        ).insert(ignore_permissions=True)
        cls.customer = _customer("LF Accounting Customer")

    def setUp(self) -> None:
        frappe.set_user("Administrator")

    def test_invoice_create_replay_returns_the_same_invoice(self) -> None:
        from zatgo_core.api.v1.accounting import invoices

        cid = f"lf-acc-{random_string(8)}"
        args = {
            "customer": self.customer,
            "items": [{"item_code": self.item_code, "qty": 1, "rate": 10}],
            "company": self.company,
            "client_id": cid,
        }
        first = invoices.create(**args)
        second = invoices.create(**args)  # replayed after a lost reply
        self.assertTrue(first["success"], first)
        self.assertEqual(first["data"]["name"], second["data"]["name"])
        self.assertTrue(second["meta"].get("idempotent"))
        self.assertEqual(frappe.db.count("Sales Invoice", {"zatgo_client_id": cid}), 1)

    def test_customer_create_replay_returns_the_same_customer(self) -> None:
        from zatgo_core.api.v1.accounting import customers

        cid = f"lf-cust-{random_string(8)}"
        name = f"LF Replay {random_string(6)}"
        first = customers.create(customer_name=name, client_id=cid)
        second = customers.create(customer_name=name, client_id=cid)
        self.assertTrue(first["success"], first)
        self.assertEqual(first["data"]["name"], second["data"]["name"])
        self.assertEqual(frappe.db.count("Customer", {"zatgo_client_id": cid}), 1)

    def test_every_create_the_desktop_queues_takes_a_client_id(self) -> None:
        """Guards the allow-list in desktop-accounting's gateway: a create without client_id is never queued."""
        import inspect
        from importlib import import_module

        for path in (
            "invoices.create", "invoices.create_return", "purchase_invoices.create", "purchase_invoices.create_return",
            "payments.create_receive", "payments.create_pay", "journals.create", "customers.create", "suppliers.create",
        ):
            mod, fn = path.split(".")
            sig = inspect.signature(getattr(import_module(f"zatgo_core.api.v1.accounting.{mod}"), fn))
            self.assertIn("client_id", sig.parameters, path)
