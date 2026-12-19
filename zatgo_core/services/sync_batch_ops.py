"""Document write ops for the batch sync endpoint (`api/v1/sync/batch.py`).

A queued write is replayed through **the same whitelisted function the online endpoint uses** (so access
switches, naming hooks, ERPNext posting and the `zatgo_client_id` idempotency are exactly the online path --
no second posting path, nothing written to GL/stock by hand). Replaying an op with the same `client_id` returns
the document the first attempt created (`idempotent: true`).

Only `create` is supported for financial documents: a submitted document is never edited in place -- a change
is a return / cancellation, which is its own op.
"""

from __future__ import annotations

import inspect
from typing import Any, Callable

import frappe

from zatgo_core.services import app_gate

# Error -> HTTP-like status the client's classifier understands (@zatgo/local-first `classifyFailure`):
# 401/403 pause the queue, 404 = feature switched off (pause), 5xx/408/429 retry the same client id with backoff,
# any other 4xx parks the op for a person.
STATUS_SWITCHED_OFF = 404


def status_for(exc: BaseException) -> int:
    if isinstance(exc, frappe.AuthenticationError):
        return 401
    if isinstance(exc, frappe.PermissionError):
        return 403
    # A concurrent same-series insert (MariaDB 11.8 snapshot isolation, error 1020) and deadlocks are retryable.
    if isinstance(exc, (frappe.QueryDeadlockError, frappe.QueryTimeoutError, frappe.TimestampMismatchError)):
        return 503
    args = getattr(exc, "args", ())
    if args and args[0] == 1020:
        return 503
    if isinstance(exc, (frappe.ValidationError, frappe.DoesNotExistError, frappe.DuplicateEntryError, TypeError, ValueError)):
        return 417
    return 500


class OpRefused(Exception):
    """An op the server will not run (unsupported entity/op, unexpected field). Permanent: parked for a person."""

    status = 417


class AppOff(Exception):
    status = STATUS_SWITCHED_OFF


def _vansalex(fn_path: str) -> Callable[..., Any]:
    from importlib import import_module

    mod, name = fn_path.rsplit(".", 1)
    return getattr(import_module(mod), name)


# entity -> (app that must be on, dotted path of the online endpoint)
CREATE_OPS: dict[str, tuple[str, str]] = {
    "sales_invoice": ("vansalex", "zatgo_core.api.v1.vansalex.orders.create"),
    "sales_order": ("vansalex", "zatgo_core.api.v1.vansalex.orders.create_order_draft"),
    "collection": ("vansalex", "zatgo_core.api.v1.vansalex.collections.create"),
    "sales_return": ("vansalex", "zatgo_core.api.v1.vansalex.returns.create"),
}


def supported_entities() -> list[str]:
    return sorted(CREATE_OPS)


def run_create(entity: str, client_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Replay a `create` through its online endpoint. Raises AppOff / OpRefused / the endpoint's own error."""
    spec = CREATE_OPS.get(entity)
    if not spec:
        raise OpRefused(f"unsupported entity_type: {entity}")
    app_key, path = spec
    try:
        app_gate.require_app(app_key)
    except frappe.PermissionError as exc:
        raise AppOff(str(exc)) from exc

    fn = _vansalex(path)
    # The endpoint's own signature is the allow-list: an unknown key is refused, never silently passed along.
    params = set(inspect.signature(fn).parameters)
    data = dict(payload or {})
    data["client_id"] = client_id
    unknown = sorted(set(data) - params)
    if unknown:
        raise OpRefused(f"unexpected field(s) for {entity}: {', '.join(unknown)}")
    resp = fn(**data)
    return resp if isinstance(resp, dict) else {"success": True, "data": resp, "meta": {}}
