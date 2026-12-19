"""Pure parts of the local-first sync endpoints: error -> status mapping, entity registry, op allow-list."""

from __future__ import annotations

import unittest

import frappe

from zatgo_core.services import sync_batch_ops, sync_changes


class TestStatusFor(unittest.TestCase):
    def test_auth_and_permission(self) -> None:
        self.assertEqual(sync_batch_ops.status_for(frappe.AuthenticationError("x")), 401)
        self.assertEqual(sync_batch_ops.status_for(frappe.PermissionError("x")), 403)

    def test_retryable_conflicts_are_5xx(self) -> None:
        self.assertEqual(sync_batch_ops.status_for(frappe.QueryDeadlockError("x")), 503)
        # MariaDB 11.8 same-series race: error 1020 must be retried, never parked
        self.assertEqual(sync_batch_ops.status_for(Exception(1020, "Record has changed")), 503)

    def test_validation_is_permanent_4xx(self) -> None:
        self.assertEqual(sync_batch_ops.status_for(frappe.ValidationError("x")), 417)
        self.assertEqual(sync_batch_ops.status_for(frappe.DoesNotExistError("x")), 417)
        # a missing document must NOT be 404: 404 means "feature off" and would pause the whole queue
        self.assertNotEqual(sync_batch_ops.status_for(frappe.DoesNotExistError("x")), 404)

    def test_unknown_error_is_5xx(self) -> None:
        self.assertEqual(sync_batch_ops.status_for(RuntimeError("boom")), 500)


class TestRegistry(unittest.TestCase):
    def test_financial_entities_are_create_only_and_mapped(self) -> None:
        self.assertEqual(
            sync_batch_ops.supported_entities(), ["collection", "sales_invoice", "sales_order", "sales_return"]
        )

    def test_unsupported_entity_is_refused(self) -> None:
        with self.assertRaises(sync_batch_ops.OpRefused):
            sync_batch_ops.run_create("journal_entry", "c1", {})

    def test_changes_entities(self) -> None:
        self.assertIn("sales_invoice", sync_changes.entity_names())
        self.assertTrue(sync_changes._is_gone({"docstatus": 2}))
        self.assertTrue(sync_changes._is_gone({"disabled": 1}))
        self.assertFalse(sync_changes._is_gone({"docstatus": 1, "disabled": 0}))
