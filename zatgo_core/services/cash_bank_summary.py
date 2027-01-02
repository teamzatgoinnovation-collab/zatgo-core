"""Numbers and ledgers for the Cash & Bank workspace.

Balances come from the General Ledger (read only, submitted and not cancelled entries); receipts and payments totals from
the ZatGo Receipt / ZatGo Payment documents. Who sees what:
* Accounts User / Accounts Manager / System Manager: everything of the companies they may open.
* A cashier (no accounts role): only totals of the documents they themselves recorded; balances and the books are hidden.
"""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate, get_first_day

ACCOUNTS_ROLES = {"Accounts User", "Accounts Manager", "System Manager"}


def _is_accountant() -> bool:
    return bool(ACCOUNTS_ROLES & set(frappe.get_roles()))


def _companies() -> list[str]:
    return [c.name for c in frappe.get_list("Company", fields=["name"])]


def _company(company: str | None) -> str:
    allowed = _companies()
    if company:
        if company not in allowed:
            frappe.throw(_("You cannot open {0}.").format(company), frappe.PermissionError)
        return company
    default = frappe.defaults.get_user_default("Company")
    return default if default in allowed else (allowed[0] if allowed else "")


def _cash_bank_accounts(company: str, kind: str | None = None) -> list[frappe._dict]:
    types = [kind] if kind else ["Cash", "Bank"]
    return frappe.get_all("Account", filters={"company": company, "is_group": 0, "disabled": 0, "account_type": ["in", types]},
                          fields=["name", "account_name", "account_type"], order_by="account_type desc, name asc")


def balances(company: str, upto: str | None = None) -> list[dict[str, Any]]:
    accounts = _cash_bank_accounts(company)
    if not accounts:
        return []
    names = [a.name for a in accounts]
    cond = "and posting_date <= %(upto)s" if upto else ""
    rows = frappe.db.sql(
        f"""select account, sum(debit) d, sum(credit) c from `tabGL Entry`
            where company=%(company)s and is_cancelled=0 and account in %(names)s {cond} group by account""",
        {"company": company, "names": names, "upto": upto}, as_dict=True)
    by = {r.account: flt(r.d) - flt(r.c) for r in rows}
    return [{"account": a.name, "label": a.account_name, "type": a.account_type, "balance": by.get(a.name, 0.0)} for a in accounts]


def _totals(doctype: str, company: str, start, end, own: bool) -> float:
    filters: dict[str, Any] = {"company": company, "docstatus": 1, "posting_date": ["between", [start, end]]}
    if own:
        filters["owner"] = frappe.session.user
    rows = frappe.get_all(doctype, filters=filters, fields=[{"SUM": "amount", "as": "total"}])
    return flt(rows[0].total) if rows else 0.0


def summary(company: str | None = None) -> dict[str, Any]:
    company = _company(company)
    accountant = _is_accountant()
    today, month = getdate(nowdate()), get_first_day(nowdate())
    own = not accountant
    data: dict[str, Any] = {
        "company": company, "accountant": accountant,
        "currency": frappe.get_cached_value("Company", company, "default_currency") if company else None,
        "today_receipts": _totals("ZatGo Receipt", company, today, today, own),
        "today_payments": _totals("ZatGo Payment", company, today, today, own),
        "month_receipts": _totals("ZatGo Receipt", company, month, today, own),
        "month_payments": _totals("ZatGo Payment", company, month, today, own),
    }
    data["net_movement"] = data["month_receipts"] - data["month_payments"]
    if accountant:
        rows = balances(company)
        data["accounts"] = rows
        data["cash_in_hand"] = sum(r["balance"] for r in rows if r["type"] == "Cash")
        data["bank_balance"] = sum(r["balance"] for r in rows if r["type"] == "Bank")
    return data


def book(kind: str, company: str | None = None, account: str | None = None, from_date: str | None = None,
         to_date: str | None = None) -> dict[str, Any]:
    """Cash Book / Bank Book: opening balance, each ledger line with a running balance, closing balance."""
    if kind not in ("Cash", "Bank"):
        frappe.throw(_("Choose Cash or Bank."))
    if not _is_accountant():
        frappe.throw(_("You do not have access to the books."), frappe.PermissionError)
    company = _company(company)
    accounts = [a.name for a in _cash_bank_accounts(company, kind)]
    if account:
        if account not in accounts:
            frappe.throw(_("{0} is not a {1} account of {2}.").format(account, _(kind), company))
        accounts = [account]
    if not accounts:
        return {"company": company, "opening": 0.0, "closing": 0.0, "lines": []}
    to_date = to_date or nowdate()
    from_date = from_date or str(get_first_day(to_date))
    opening = frappe.db.sql(
        """select coalesce(sum(debit-credit),0) from `tabGL Entry` where company=%s and is_cancelled=0 and account in %s
           and posting_date < %s""", (company, accounts, from_date))[0][0]
    rows = frappe.db.sql(
        """select posting_date, account, voucher_type, voucher_no, debit, credit, remarks from `tabGL Entry`
           where company=%s and is_cancelled=0 and account in %s and posting_date between %s and %s
           order by posting_date, creation""", (company, accounts, from_date, to_date), as_dict=True)
    running, lines = flt(opening), []
    for r in rows:
        running += flt(r.debit) - flt(r.credit)
        lines.append({**r, "balance": running})
    return {"company": company, "opening": flt(opening), "closing": running, "lines": lines}
