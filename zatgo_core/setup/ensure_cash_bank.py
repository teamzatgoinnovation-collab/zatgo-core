"""Cash & Bank defaults: the receipt / payment categories, created per company once, and the workspace.

Categories are created when missing and then belong to the site (an administrator may rename, remap or disable them;
a deleted one is not brought back: a marker per company and category records that it was seeded). A category is mapped
to a ledger account only when the company's chart has an obvious one; otherwise it is created *disabled* and an
accountant maps it once (Cash & Bank -> Receipt & Payment Categories). Nothing is ever created in the chart of accounts.
"""

from __future__ import annotations

import frappe

# (name, type, group, icon, color, root types, account-name keywords in order of preference)
DEFAULTS: tuple[tuple[str, str, str, str, str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("Owner Investment", "Receipt", "Capital", "wallet", "#2e7d32", ("Equity",), ("owner", "capital stock", "capital")),
    ("Additional Capital", "Receipt", "Capital", "wallet", "#2e7d32", ("Equity",), ("additional capital", "capital")),
    ("Bank Interest", "Receipt", "Income", "percent", "#00897b", ("Income",), ("interest",)),
    ("Other Income", "Receipt", "Income", "plus", "#00897b", ("Income",), ("other income", "indirect income", "miscellaneous")),
    ("Commission Income", "Receipt", "Income", "percent", "#00897b", ("Income",), ("commission",)),
    ("Rental Income", "Receipt", "Income", "home", "#00897b", ("Income",), ("rent",)),
    ("Loan Received", "Receipt", "Loans", "landmark", "#1565c0", ("Liability",), ("loan",)),
    ("Refund Received", "Receipt", "Income", "refresh", "#00897b", ("Income", "Expense"), ("refund", "other income")),
    ("Asset Sale", "Receipt", "Assets", "tag", "#6a1b9a", ("Asset", "Income"), ("asset sale", "sale of asset", "fixed asset", "gain")),
    ("Other Receipt", "Receipt", "Income", "plus", "#00897b", ("Income",), ("other income", "indirect income", "miscellaneous")),
    ("Electricity", "Payment", "Utilities", "zap", "#ef6c00", ("Expense",), ("electric", "utilit")),
    ("Water", "Payment", "Utilities", "droplet", "#ef6c00", ("Expense",), ("water", "utilit")),
    ("Internet", "Payment", "Utilities", "wifi", "#ef6c00", ("Expense",), ("internet", "telephone", "communication")),
    ("Telephone", "Payment", "Utilities", "phone", "#ef6c00", ("Expense",), ("telephone", "phone", "communication")),
    ("Office Rent", "Payment", "Operations", "home", "#c62828", ("Expense",), ("rent",)),
    ("Salary", "Payment", "Payroll", "users", "#c62828", ("Expense",), ("salary", "salaries", "payroll", "wages")),
    ("Fuel", "Payment", "Operations", "fuel", "#c62828", ("Expense",), ("fuel", "vehicle", "travel")),
    ("Transportation", "Payment", "Operations", "truck", "#c62828", ("Expense",), ("transport", "freight", "travel")),
    ("Bank Charges", "Payment", "Banking", "landmark", "#c62828", ("Expense",), ("bank charge", "bank fee", "bank")),
    ("Maintenance", "Payment", "Operations", "wrench", "#c62828", ("Expense",), ("maintenance", "repair")),
    ("Office Expenses", "Payment", "Operations", "briefcase", "#c62828", ("Expense",), ("office", "administrative")),
    ("Marketing", "Payment", "Operations", "megaphone", "#c62828", ("Expense",), ("marketing", "advertis")),
    ("Owner Withdrawal", "Payment", "Owner", "wallet", "#6a1b9a", ("Equity",), ("drawing", "withdrawal")),
    ("Loan Repayment", "Payment", "Loans", "landmark", "#1565c0", ("Liability",), ("loan",)),
    ("Asset Purchase", "Payment", "Assets", "shopping-cart", "#6a1b9a", ("Asset",), ("fixed asset", "equipment", "furniture", "vehicle")),
    ("Other Payment", "Payment", "Operations", "minus", "#c62828", ("Expense",), ("miscellaneous", "other", "administrative")),
)


def find_account(company: str, root_types: tuple[str, ...], keywords: tuple[str, ...]) -> str | None:
    """The first ordinary ledger account of the company whose name contains a keyword (keywords in order of preference)."""
    from zatgo_core.services.cash_bank import CONTROL_ACCOUNT_TYPES

    rows = frappe.get_all(
        "Account",
        filters={"company": company, "is_group": 0, "disabled": 0, "root_type": ["in", list(root_types)]},
        fields=["name", "account_name", "account_type"],
        order_by="name asc",
        limit_page_length=2000,
    )
    rows = [r for r in rows if (r.account_type or "") not in CONTROL_ACCOUNT_TYPES]
    for word in keywords:
        for r in rows:
            if word in (r.account_name or r.name).lower():
                return r.name
    return None


def ensure_default_categories(company: str) -> list[str]:
    """Create this company's missing default categories (once each). Returns the names created."""
    if not frappe.db.exists("DocType", "ZatGo Transaction Category") or not frappe.db.exists("Company", company):
        return []
    created = []
    for name, ttype, group, icon, color, roots, words in DEFAULTS:
        marker = f"zg_cb_cat_{frappe.scrub(company)}_{frappe.scrub(ttype)}_{frappe.scrub(name)}"
        if frappe.db.get_global(marker):
            continue
        if not frappe.db.exists("ZatGo Transaction Category", {"category_name": name, "transaction_type": ttype, "company": company}):
            account = find_account(company, roots, words)
            doc = frappe.get_doc({"doctype": "ZatGo Transaction Category", "category_name": name, "transaction_type": ttype,
                                  "company": company, "category_group": group, "icon": icon, "color": color,
                                  "account": account, "enabled": 1 if account else 0})
            doc.insert(ignore_permissions=True)
            created.append(doc.name)
        frappe.db.set_global(marker, 1)
    return created


def ensure_cash_bank() -> None:
    """Install / migrate step: categories for every company, then the workspace."""
    for company in frappe.get_all("Company", pluck="name"):
        ensure_default_categories(company)
    ensure_cashier_rights()
    from zatgo_core.services import cash_bank_workspace

    cash_bank_workspace.sync()


# What a cashier (and the accountants' role on the new documents' lookups) may read: the lists a form offers.
CASHIER_READ = ("Account", "Company", "Mode of Payment", "Cost Center", "Currency", "ZatGo Transaction Category")


def ensure_cashier_rights() -> None:
    from zatgo_core.setup.ensure_vansale_perms import _ensure_perm

    for dt in CASHIER_READ:
        _ensure_perm(dt, "ZatGo Cashier", {"read": 1})
