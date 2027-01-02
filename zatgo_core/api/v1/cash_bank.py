"""Cash & Bank workspace data. Path: zatgo_core.api.v1.cash_bank.<function>"""

from __future__ import annotations

from typing import Any

import frappe

from zatgo_core.api.response import ok
from zatgo_core.services import cash_bank_summary


@frappe.whitelist()
def summary(company: str | None = None) -> dict[str, Any]:
    return ok(cash_bank_summary.summary(company))


@frappe.whitelist()
def book(kind: str, company: str | None = None, account: str | None = None, from_date: str | None = None,
         to_date: str | None = None) -> dict[str, Any]:
    return ok(cash_bank_summary.book(kind, company, account, from_date, to_date))
