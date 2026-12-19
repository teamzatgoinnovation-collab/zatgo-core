# Local-first sync contract (server side)

Clients that keep a local store (`@zatgo/local-first`, `zatgo-dart-sdk`) talk to two endpoints. The server stays
authoritative: the client holds a mutable cache plus an outbox, never a second ledger.

## Pull: `zatgo_core.api.v1.sync.changes.list(entity, since, page, page_size)`
- Entities: `customer`, `item`, `sales_invoice`, `sales_order`, `payment_entry` (`changes.entities`).
  Registry and columns: `services/sync_changes.py`; a column a site lacks is skipped.
- Read-only, `frappe.get_list` (DocPerm + User Permissions); no read right on the DocType = PermissionError.
- `since` = newest `modified` the client holds, **inclusive** (`modified >= since`), ordered `(modified, name)`,
  max 100 per page. Re-sent rows are harmless: the client merges by `id`. Blank `since` = full pull.
- `disabled: 1` marks rows the client must drop: cancelled (docstatus 2), disabled, or deleted. Deleted
  documents (from `Deleted Document`) come with page 1 when `since` is given, uncounted against `page_size`.

## Push: `zatgo_core.api.v1.sync.batch.batch(operations)` (max 50 ops per call; `meta.truncated` says if more were sent)
- `customer` / `product`: create/update/delete with `base_modified` conflict check (`meta.conflict` = the server row is newer).
- `sales_invoice`, `sales_order`, `collection`, `sales_return`: **create only**, replayed through the same endpoint the
  online app calls (`services/sync_batch_ops.py::CREATE_OPS`) -- same access switches, naming hooks, ERPNext posting,
  and `zatgo_client_id` idempotency. Replaying a `client_id` returns the first document (`idempotent: true`),
  never a second one. The endpoint's signature is the allow-list: an unknown payload key is refused. A submitted
  document is never edited: a change is a return/cancellation, its own op.
- Per-op result: `{id, success, status, error, data, meta}`. `status` (failures only) is what the client's retry
  classifier reads: 401/403 pause the queue, 404 = feature switched off (pause), 503/500 retry the same client id
  with backoff (deadlock, MariaDB 1020 same-series race), other 4xx (417) park the op for a person.
  A missing document is 417, never 404 (404 would pause the whole queue).
- One failed op never fails the batch; each op commits on its own.

Tests: `tests/unit/test_sync_batch_ops.py`, `tests/integration/test_sync_local_first.py`.
