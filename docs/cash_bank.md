# Cash & Bank (receipts, payments, transfers)

Workspace **ZatGo Cash & Bank** (`services/cash_bank_workspace.py`). Business-language forms on top of ERPNext's own
Journal Entry: nothing parallel is kept, no GL row is ever written by this code.

## Documents

| DocType | What it is | Accounting entry on Confirm |
|---|---|---|
| ZatGo Transaction Category | what the user picks (Electricity, Owner Investment...); per company, mapped once to one ledger account | - |
| ZatGo Receipt | money in from a category | Dr cash/bank, Cr category account |
| ZatGo Payment | money out to a category | Dr category account, Cr cash/bank |
| ZatGo Internal Transfer | Cash <-> Bank of one company | Dr destination, Cr source |

All three submittable documents post through `services/cash_bank.py::post_entry` (Journal Entry `insert` + `submit`,
`ignore_permissions` only after every rule has run). *Confirm Transaction* = submit; *Reverse Transaction* = cancel (the Journal
Entry is cancelled, so the audit trail stays). The Journal Entry is stored in `journal_entry` ("Accounting Entry"); a repeated
post reuses it, so nothing posts twice. Everything is in the company currency.

## Rules enforced on the server (`cash_bank.py`)
* A category account must be a ledger of the same company, enabled, and **not** Receivable / Payable / Stock / Cash / Bank
  (those need a party or belong to stock/cash handling). Customer receipts and supplier payments stay in **Payment Entry**.
* The cash/bank account must be an active Cash or Bank account of the company, in the company currency.
* Amount > 0; date not in the future; category type must match the document; category must belong to the company.
* Duplicate guard: same company + amount + reference number as another Cash & Bank document, or a submitted Payment Entry.
* Approval: a category with *Requires Approval* needs Draft -> Pending Approval -> Approved (an accounts manager other than the
  maker) before it can be confirmed. *Requires Attachment* blocks saving without the file.
* Categories can be disabled, not deleted, once used.

## Roles (defaults)
* **ZatGo Cashier** (new): create + confirm own receipts/payments/transfers, see only their own (DocPerm `if_owner`), read
  categories and the lookups a form needs. No cancel, no approval, no books, no balances, no Journal Entry access.
* **Accounts User**: everything above for everyone, books and balances. **Accounts Manager / System Manager**: also approve,
  reverse (cancel), delete drafts, manage categories.
* The accounting fields are permlevel 1 (read only for accountants, hidden from the cashier).

## Defaults and setup
`setup/ensure_cash_bank.py` (install + migrate): creates ~26 default categories per company *once* (a marker per company and
category; a deleted one is not brought back). A category is mapped to an account only when the chart has an obvious one by
name; otherwise it is created **disabled** for an accountant to map (Receipt & Payment Categories). Nothing is created in the
chart of accounts. The workspace is created once and then belongs to the site.

## Summary and books
`services/cash_bank_summary.py`, API `api/v1/cash_bank.py` (`summary`, `book`): Cash in Hand / Bank Balance from the GL
(accountants only); today's and this month's receipts/payments and net movement from the documents (a cashier sees their own).
Cash Book / Bank Book pages (`zg-cash-book`, `zg-bank-book`): opening, lines with running balance, closing; accountants only.

## Not built (ask if wanted)
Receipts/payments against a customer or supplier (use Payment Entry); multi-currency cash accounts; Payment Entry based
transfers; per-category approval roles; translations of the new labels; Receipt/Payment print formats.
