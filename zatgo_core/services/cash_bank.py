"""Cash & Bank: receipts, payments and transfers in plain words, posted as one standard Journal Entry each.

The user picks a *category* (Electricity, Owner Investment...), *Cash or Bank*, an amount and a description. The accounting
is done here, once, from the category's mapped account:

    Receipt   Dr  cash/bank account   Cr  category account
    Payment   Dr  category account    Cr  cash/bank account
    Transfer  Dr  destination         Cr  source

Rules (the accounting contract of this workspace, see docs/cash_bank.md):
* Posting goes through ERPNext's Journal Entry controller (`insert` + `submit`); nothing here writes GL Entry rows.
* No party: a category account may not be a Receivable / Payable / Stock / Cash / Bank account. Customer receipts and supplier
  payments stay in Payment Entry (party + invoice allocation). The same check runs again when posting.
* Everything is in the company currency: a cash/bank account in another currency is refused.
* Submit posts, cancel reverses (the Journal Entry is cancelled, never edited). Re-submitting never posts twice: the
  Journal Entry is found again through `journal_entry` on the document.
* Approval (category "Requires Approval"): Draft -> Pending Approval -> Approved (by someone other than the maker) -> Submitted.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, getdate, nowdate

CASH_BANK = ("Cash", "Bank")
# Accounts a category may not point at: they need a party or belong to stock / cash handling.
CONTROL_ACCOUNT_TYPES = ("Receivable", "Payable", "Stock", "Cash", "Bank")
APPROVER_ROLES = ("Accounts Manager", "System Manager")
STATUSES = ("Draft", "Pending Approval", "Approved", "Submitted", "Cancelled")


# -- accounts ---------------------------------------------------------------------------------------------------------

def _account(name: str) -> frappe._dict:
    row = frappe.db.get_value("Account", name, ["name", "company", "account_type", "is_group", "disabled", "root_type",
                                                "account_currency", "account_name"], as_dict=True)
    if not row:
        frappe.throw(_("Account {0} does not exist.").format(name))
    return row


def check_category_account(account: str, company: str) -> frappe._dict:
    """The account a category maps to: of this company, a ledger (not a group), enabled and not a control account."""
    acc = _account(account)
    if acc.company != company:
        frappe.throw(_("{0} belongs to {1}, not to {2}.").format(acc.name, acc.company, company))
    if acc.is_group:
        frappe.throw(_("{0} is a group account. Choose a ledger account.").format(acc.name))
    if acc.disabled:
        frappe.throw(_("{0} is disabled.").format(acc.name))
    if acc.account_type in CONTROL_ACCOUNT_TYPES:
        frappe.throw(_("{0} is a {1} account. Use Payment Entry for customer and supplier money, and Internal Transfer "
                       "for moving money between cash and bank.").format(acc.name, _(acc.account_type)))
    return acc


def check_cash_bank_account(account: str, company: str) -> frappe._dict:
    acc = _account(account)
    if acc.company != company:
        frappe.throw(_("{0} belongs to {1}, not to {2}.").format(acc.name, acc.company, company))
    if acc.account_type not in CASH_BANK or acc.is_group or acc.disabled:
        frappe.throw(_("{0} is not an active Cash or Bank account.").format(acc.name))
    currency = frappe.get_cached_value("Company", company, "default_currency")
    if acc.account_currency and acc.account_currency != currency:
        frappe.throw(_("{0} is in {1}. Cash & Bank works in the company currency ({2}).").format(
            acc.name, acc.account_currency, currency))
    return acc


def default_cash_bank(company: str, kind: str = "Cash") -> str | None:
    field = "default_cash_account" if kind == "Cash" else "default_bank_account"
    return frappe.get_cached_value("Company", company, field) if company else None


# -- shared document behaviour ----------------------------------------------------------------------------------------

def _require_positive(amount) -> None:
    if flt(amount) <= 0:
        frappe.throw(_("Amount must be greater than zero."))


def check_duplicate(doc, account_field: str) -> None:
    """Refuse a second record of the same money: same company, account, amount, date and reference number (a reference number
    is the only thing that identifies the same cheque / transfer), in another Cash & Bank document or a Payment Entry."""
    ref = (doc.get("reference_number") or "").strip()
    if not ref:
        return
    for dt in ("ZatGo Receipt", "ZatGo Payment", "ZatGo Internal Transfer"):
        if not frappe.db.exists("DocType", dt):
            continue
        filters = {"company": doc.company, "reference_number": ref, "amount": doc.amount, "docstatus": ["<", 2],
                   "name": ["!=", doc.name or ""]}
        hit = frappe.db.get_value(dt, filters, "name")
        if hit:
            frappe.throw(_("{0} {1} already records this amount with reference {2}.").format(_(dt), hit, ref))
    pe = frappe.db.get_value("Payment Entry", {"company": doc.company, "reference_no": ref, "docstatus": 1,
                                               "paid_amount": doc.amount}, "name")
    if pe:
        frappe.throw(_("Payment Entry {0} already records this payment (reference {1}). Do not record it twice.").format(pe, ref))


def _voucher_type(doc, *accounts: str) -> str:
    """Bank Entry needs a cheque number and date in ERPNext; use it only when both are given."""
    types = {_account(a).account_type for a in accounts}
    if "Bank" in types and doc.get("reference_number") and doc.get("reference_date"):
        return "Bank Entry"
    if types == {"Cash"}:
        return "Cash Entry"
    return "Journal Entry"


def _existing_entry(doc) -> Document | None:
    name = doc.get("journal_entry")
    if name and frappe.db.exists("Journal Entry", name):
        return frappe.get_doc("Journal Entry", name)
    return None


def _default_cost_center(company: str) -> str | None:
    """The company's default cost center, else its only / first ledger cost center."""
    return (frappe.get_cached_value("Company", company, "cost_center")
            or frappe.db.get_value("Cost Center", {"company": company, "is_group": 0, "disabled": 0}, "name", order_by="creation asc"))


def post_entry(doc, debit_account: str, credit_account: str) -> str:
    """Create and submit the Journal Entry for `doc` (once). Balanced by construction: one debit, one credit, same amount."""
    existing = _existing_entry(doc)
    if existing and existing.docstatus == 1:
        return existing.name
    amount = flt(doc.amount)
    _require_positive(amount)
    cost_center = doc.get("cost_center") or _default_cost_center(doc.company)
    rows = []
    for account, debit, credit in ((debit_account, amount, 0), (credit_account, 0, amount)):
        acc = _account(account)
        row = {"account": account, "debit_in_account_currency": debit, "credit_in_account_currency": credit}
        if acc.root_type in ("Income", "Expense"):
            if not cost_center:
                frappe.throw(_("{0} has no cost center. Set a default cost center on the company first.").format(doc.company))
            row["cost_center"] = cost_center
        rows.append(row)
    je = frappe.get_doc({
        "doctype": "Journal Entry",
        "voucher_type": _voucher_type(doc, debit_account, credit_account),
        "company": doc.company,
        "posting_date": doc.get("posting_date") or doc.get("date"),
        "cheque_no": doc.get("reference_number") or None,
        "cheque_date": doc.get("reference_date") or None,
        "user_remark": f"{_(doc.doctype)} {doc.name}: {doc.get('description') or ''}".strip(": "),
        "accounts": rows,
    })
    je.flags.ignore_permissions = True  # the cashier has no Journal Entry rights; every rule was checked above
    je.insert()
    je.submit()
    if abs(flt(je.total_debit) - flt(je.total_credit)) > 0.005 or abs(flt(je.total_debit) - amount) > 0.005:
        frappe.throw(_("The accounting entry is not balanced."))
    return je.name


def reverse_entry(doc) -> None:
    je = _existing_entry(doc)
    if je and je.docstatus == 1:
        je.flags.ignore_permissions = True
        je.cancel()


class SimpleTransaction(Document):
    """Common behaviour of ZatGo Receipt and ZatGo Payment (subclasses set KIND, CASH_BANK_FIELD)."""

    KIND = ""  # "Receipt" | "Payment"
    CASH_BANK_FIELD = ""  # received_into | paid_from

    # lifecycle ----------------------------------------------------------------------------------------------------
    def validate(self):
        self.amount = flt(self.amount)
        _require_positive(self.amount)
        if self.docstatus == 0 and self.status not in ("Pending Approval", "Approved"):
            self.status = "Draft"
        self._check_date()
        self._fill_defaults()
        cat = self._category()
        cash = check_cash_bank_account(self.get(self.CASH_BANK_FIELD), self.company)
        self.account_type = cash.account_type
        check_category_account(cat.account, self.company)
        self.accounting_account = cat.account
        if cat.requires_attachment and not self.attachment:
            frappe.throw(_("Please attach the supporting document for {0}.").format(cat.category_name))
        check_duplicate(self, self.CASH_BANK_FIELD)

    def before_submit(self):
        cat = self._category()
        if cat.requires_approval and self.status != "Approved":
            frappe.throw(_("{0} needs approval before it can be confirmed.").format(cat.category_name))

    def on_submit(self):
        cat = self._category()
        cash = self.get(self.CASH_BANK_FIELD)
        check_category_account(cat.account, self.company)  # again at posting time
        debit, credit = (cash, cat.account) if self.KIND == "Receipt" else (cat.account, cash)
        je = post_entry(self, debit, credit)
        self.db_set({"journal_entry": je, "status": "Submitted"})

    def on_cancel(self):
        reverse_entry(self)
        self.db_set("status", "Cancelled")

    # approval -----------------------------------------------------------------------------------------------------
    @frappe.whitelist()
    def request_approval(self):
        if self.docstatus != 0:
            frappe.throw(_("Only a draft can be sent for approval."))
        self.save()
        if not self._category().requires_approval:
            frappe.throw(_("This category does not need approval. Confirm the transaction directly."))
        self.db_set("status", "Pending Approval")

    @frappe.whitelist()
    def approve(self):
        self._check_approver()
        if self.status != "Pending Approval":
            frappe.throw(_("Only a transaction waiting for approval can be approved."))
        if self.owner == frappe.session.user and frappe.session.user != "Administrator":
            frappe.throw(_("You cannot approve a transaction you recorded yourself."))
        self.db_set("status", "Approved")

    @frappe.whitelist()
    def reject(self):
        self._check_approver()
        if self.status not in ("Pending Approval", "Approved"):
            frappe.throw(_("Nothing to reject."))
        self.db_set("status", "Draft")

    # helpers ------------------------------------------------------------------------------------------------------
    def _check_approver(self):
        if not set(APPROVER_ROLES) & set(frappe.get_roles()):
            frappe.throw(_("Only an accounts manager can approve or reject."), frappe.PermissionError)

    def _check_date(self):
        if self.posting_date and getdate(self.posting_date) > getdate(nowdate()) and not cint(self.get("allow_future")):
            frappe.throw(_("The transaction date cannot be in the future."))

    def _fill_defaults(self):
        self.company = self.company or frappe.defaults.get_user_default("Company")
        if not self.company:
            frappe.throw(_("Please choose the company."))
        if not self.get(self.CASH_BANK_FIELD):
            self.set(self.CASH_BANK_FIELD, default_cash_bank(self.company, "Cash"))
        if not self.get(self.CASH_BANK_FIELD):
            frappe.throw(_("Choose Cash or Bank."))

    def _category(self) -> frappe._dict:
        if not self.category:
            frappe.throw(_("Please choose a category."))
        cat = frappe.db.get_value("ZatGo Transaction Category", self.category,
                                  ["name", "category_name", "transaction_type", "company", "account", "enabled",
                                   "requires_approval", "requires_attachment"], as_dict=True)
        if not cat:
            frappe.throw(_("Category {0} does not exist.").format(self.category))
        if cat.transaction_type != self.KIND:
            frappe.throw(_("{0} is a {1} category.").format(cat.category_name, _(cat.transaction_type)))
        if cat.company != self.company:
            frappe.throw(_("{0} belongs to {1}, not to {2}.").format(cat.category_name, cat.company, self.company))
        if not cat.enabled or not cat.account:
            frappe.throw(_("{0} is not ready to use. Ask an accountant to set it up.").format(cat.category_name))
        return cat
