"""Shared, deterministic fixtures for zatgo_core integration tests.

On the shared dev bench, other apps' test suites (e.g. zatca_integration)
create their own throwaway Company records. An unfiltered/unordered
`frappe.db.get_value("Company", {}, "name")` can pick one of those up
instead of a company these tests actually control, silently assuming
whatever currency/country that company happens to have. Use
`get_or_create_test_company()` instead of querying "any Company".
"""

from __future__ import annotations

from contextlib import contextmanager

import frappe

TEST_COMPANY_NAME = "ZatGo Core Test Co"
TEST_COMPANY_ABBR = "ZCTC"


def get_or_create_test_company() -> str:
    if not frappe.db.exists("Company", TEST_COMPANY_NAME):
        frappe.get_doc(
            {
                "doctype": "Company",
                "company_name": TEST_COMPANY_NAME,
                "abbr": TEST_COMPANY_ABBR,
                "default_currency": "SAR",
                "country": "Saudi Arabia",
            }
        ).insert(ignore_permissions=True)
    return TEST_COMPANY_NAME


def get_or_create_cash_mode_of_payment(company: str, cash_account: str) -> str:
    """"Cash" is a standard setup-wizard fixture that a bare `bench new-site
    --install-app erpnext` (skipping the wizard) never creates -- see
    erpnext/CLAUDE.md. Real, wizard-provisioned sites already have it; this
    just makes the test suite not depend on which kind of site it runs
    against."""
    if not frappe.db.exists("Mode of Payment", "Cash"):
        frappe.get_doc(
            {
                "doctype": "Mode of Payment",
                "mode_of_payment": "Cash",
                "type": "Cash",
                "accounts": [{"company": company, "default_account": cash_account}],
            }
        ).insert(ignore_permissions=True)
    elif not frappe.db.exists(
        "Mode of Payment Account", {"parent": "Cash", "company": company}
    ):
        mop = frappe.get_doc("Mode of Payment", "Cash")
        mop.append("accounts", {"company": company, "default_account": cash_account})
        mop.save(ignore_permissions=True)
    return "Cash"


@contextmanager
def pos_access_rows(values: dict[str, int], commit: bool = False):
    """Set rows of ZatGo POS Settings -> Modules & Features (key -> 0/1) for the length of a test and put every row back
    afterwards. The POS back-office endpoints (catalog, stock, dashboard, customers, floor, kitchen ...) are refused while their
    module is off, which is the default for anything the site never ticked.

    The rows are written directly: saving the whole settings single would also store every Check the site never stored as 0
    (Frappe reads an unstored Check as 0), silently switching off defaults such as Allow Discounts for the rest of the test run.

    `commit=True` when the block calls services that commit (a sale, a stock adjustment ...): the switched state is then committed
    too, so the restore is committed as well -- a class-level rollback would not undo what a service already committed."""
    from zatgo_core.services import pos_access
    from zatgo_core.setup.ensure_pos_access import ensure_pos_access

    def _set(wanted: dict[str, int]) -> None:
        for key, value in wanted.items():
            frappe.db.sql(
                f"update `tab{pos_access.ROW_DOCTYPE}` set enabled = %s where parent = %s and parenttype = %s and access_key = %s",
                (1 if value else 0, pos_access.SETTINGS, pos_access.SETTINGS, key),
            )
        frappe.clear_document_cache(pos_access.SETTINGS, pos_access.SETTINGS)

    ensure_pos_access()
    before = {
        key: enabled
        for key, enabled in frappe.db.sql(
            f"select access_key, enabled from `tab{pos_access.ROW_DOCTYPE}` where parent = %s and parenttype = %s",
            (pos_access.SETTINGS, pos_access.SETTINGS),
        )
    }
    unknown = [key for key in values if key not in before]
    if unknown:
        raise KeyError(f"no ZatGo POS Settings row for {unknown}: a derived feature follows its setting (use pos_setting), or the key is misspelt")
    _set(dict(values))
    if commit:
        frappe.db.commit()
    try:
        yield
    finally:
        _set(before)
        if commit:
            frappe.db.commit()


@contextmanager
def pos_settings_guard():
    """Put ZatGo POS Settings back exactly as it was -- its stored values and its Modules & Features rows -- whatever the block saved
    through the form (a form save stores every unstored Check as 0)."""
    from zatgo_core.services import pos_access

    singles = frappe.db.sql("select field, value from tabSingles where doctype = %s", pos_access.SETTINGS)
    rows = frappe.db.sql(
        f"select * from `tab{pos_access.ROW_DOCTYPE}` where parent = %s and parenttype = %s",
        (pos_access.SETTINGS, pos_access.SETTINGS),
        as_dict=True,
    )
    try:
        yield
    finally:
        frappe.db.sql("delete from tabSingles where doctype = %s", pos_access.SETTINGS)
        for field, value in singles:
            frappe.db.sql("insert into tabSingles (doctype, field, value) values (%s, %s, %s)", (pos_access.SETTINGS, field, value))
        frappe.db.sql(
            f"delete from `tab{pos_access.ROW_DOCTYPE}` where parent = %s and parenttype = %s",
            (pos_access.SETTINGS, pos_access.SETTINGS),
        )
        if rows:
            fields = list(rows[0].keys())
            frappe.db.bulk_insert(pos_access.ROW_DOCTYPE, fields, [[row[f] for f in fields] for row in rows])
        frappe.clear_document_cache(pos_access.SETTINGS, pos_access.SETTINGS)


def pos_modules_on(*keys: str, commit: bool = False):
    """`with pos_modules_on("catalog", "inventory"):` -- those POS modules/features on, everything else as the site has it."""
    return pos_access_rows({key: 1 for key in keys}, commit=commit)


@contextmanager
def pos_setting(field: str, value):
    """Set one ZatGo POS Settings value for a moment; a value that was never stored goes back to 'nothing stored'."""
    from zatgo_core.services import pos_settings

    doctype = pos_settings.SETTINGS
    stored = frappe.db.sql("select value from tabSingles where doctype = %s and field = %s", (doctype, field))
    frappe.db.set_single_value(doctype, field, value)
    frappe.clear_document_cache(doctype, doctype)
    try:
        yield
    finally:
        if stored:
            frappe.db.set_single_value(doctype, field, stored[0][0])
        else:
            frappe.db.sql("delete from tabSingles where doctype = %s and field = %s", (doctype, field))
        frappe.clear_document_cache(doctype, doctype)


@contextmanager
def pos_cashier_switched_off(*keys: str, user: str | None = None):
    """The session user (or `user`) as a cashier with these ZatGo POS Settings -> Modules & Features keys switched off for them: a
    `POS User Access` record, committed (a service that rolls back would otherwise take it with it) and removed -- and the removal
    committed -- afterwards. A record the user already has is set aside for the length of the block and put back after it (never a
    skipped test: a leftover record would then silently switch the enforcement tests off)."""
    user = user or frappe.session.user
    kept = None
    existing = frappe.db.get_value("POS User Access", {"user": user}, "name")
    if existing:
        old = frappe.get_doc("POS User Access", existing)
        kept = {"enabled": old.enabled, "overrides": [{"access_key": o.access_key, "disabled": o.disabled} for o in old.overrides]}
        frappe.delete_doc("POS User Access", existing, force=True, ignore_permissions=True)
    doc = frappe.get_doc(
        {"doctype": "POS User Access", "user": user, "enabled": 1, "overrides": [{"access_key": key, "disabled": 1} for key in keys]}
    ).insert(ignore_permissions=True)
    frappe.db.commit()
    try:
        yield doc
    finally:
        frappe.delete_doc("POS User Access", doc.name, force=True, ignore_permissions=True)
        if kept is not None:
            frappe.get_doc({"doctype": "POS User Access", "user": user, **kept}).insert(ignore_permissions=True)
        frappe.db.commit()
        frappe.clear_document_cache("POS User Access", doc.name)
