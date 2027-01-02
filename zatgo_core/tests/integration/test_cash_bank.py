"""Cash & Bank: receipts, payments and transfers post one balanced Journal Entry each (services/cash_bank.py)."""

from __future__ import annotations

import frappe
from frappe.tests.classes.integration_test_case import IntegrationTestCase
from frappe.utils import flt, nowdate

from zatgo_core.services import cash_bank

CASHIER = "zg-cb-cashier@example.com"
OTHER = "zg-cb-other@example.com"
TAG = "ZGCB"


def _gl(voucher_no):
    return frappe.get_all("GL Entry", filters={"voucher_no": voucher_no, "is_cancelled": 0}, fields=["account", "debit", "credit"])


class TestCashBank(IntegrationTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        frappe.set_user("Administrator")
        from zatgo_core.setup.ensure_roles import ensure_roles

        ensure_roles()
        year = frappe.utils.getdate(nowdate()).year
        if not frappe.db.exists("Fiscal Year", str(year)):  # the dev site only ships the previous year
            frappe.get_doc({"doctype": "Fiscal Year", "year": str(year), "year_start_date": f"{year}-01-01",
                            "year_end_date": f"{year}-12-31"}).insert(ignore_permissions=True)
        cls.company = "ZatGo Core Test Co" if frappe.db.exists("Company", "ZatGo Core Test Co") else frappe.db.get_value("Company", {}, "name", order_by="creation asc")
        cls.abbr = frappe.get_cached_value("Company", cls.company, "abbr")
        cls.cash = frappe.db.get_value("Account", {"company": cls.company, "account_type": "Cash", "is_group": 0}, "name")
        cls.bank = frappe.db.get_value("Account", {"company": cls.company, "account_type": "Bank", "is_group": 0}, "name")
        cls.income = frappe.db.get_value("Account", {"company": cls.company, "root_type": "Income", "is_group": 0,
                                                     "account_type": ["in", ["", None, "Income Account"]]}, "name")
        cls.expense = frappe.db.get_value("Account", {"company": cls.company, "root_type": "Expense", "is_group": 0,
                                                      "account_type": ["in", ["", None, "Expense Account"]]}, "name")
        cls.receivable = frappe.db.get_value("Account", {"company": cls.company, "account_type": "Receivable", "is_group": 0}, "name")
        assert cls.cash and cls.income and cls.expense, "test company needs cash, income and expense accounts"
        if not cls.bank:
            cls.bank = cls._make_bank()
        cls.rcat = cls._cat(f"{TAG} Receipt", "Receipt", cls.income)
        cls.pcat = cls._cat(f"{TAG} Payment", "Payment", cls.expense)
        cls.acat = cls._cat(f"{TAG} Approve", "Payment", cls.expense, approval=1)
        for email, roles in ((CASHIER, ["ZatGo Cashier"]), (OTHER, ["ZatGo Cashier"])):
            if frappe.db.exists("User", email):
                frappe.delete_doc("User", email, force=True, ignore_permissions=True)
            frappe.get_doc({"doctype": "User", "email": email, "first_name": "CB", "send_welcome_email": 0, "user_type": "System User",
                            "roles": [{"role": r} for r in roles]}).insert(ignore_permissions=True)
        frappe.db.commit()

    @classmethod
    def _make_bank(cls):
        parent = frappe.db.get_value("Account", {"company": cls.company, "account_type": "Bank", "is_group": 1}, "name") or \
            frappe.db.get_value("Account", {"company": cls.company, "root_type": "Asset", "is_group": 1}, "name")
        return frappe.get_doc({"doctype": "Account", "account_name": f"{TAG} Bank", "parent_account": parent, "company": cls.company,
                               "account_type": "Bank", "is_group": 0}).insert(ignore_permissions=True).name

    @classmethod
    def _cat(cls, name, ttype, account, approval=0):
        existing = frappe.db.get_value("ZatGo Transaction Category", {"category_name": name, "company": cls.company})
        if existing:
            return existing
        return frappe.get_doc({"doctype": "ZatGo Transaction Category", "category_name": name, "transaction_type": ttype,
                               "company": cls.company, "account": account, "requires_approval": approval, "enabled": 1}
                              ).insert(ignore_permissions=True).name

    @classmethod
    def tearDownClass(cls) -> None:
        frappe.set_user("Administrator")
        for email in (CASHIER, OTHER):
            if frappe.db.exists("User", email):
                frappe.delete_doc("User", email, force=True, ignore_permissions=True)
        frappe.db.commit()
        super().tearDownClass()

    def setUp(self):
        frappe.set_user("Administrator")

    # -- helpers --
    def _receipt(self, **kw):
        d = {"doctype": "ZatGo Receipt", "company": self.company, "posting_date": nowdate(), "category": self.rcat,
             "received_into": self.cash, "amount": 150}
        d.update(kw)
        return frappe.get_doc(d).insert()

    def _payment(self, **kw):
        d = {"doctype": "ZatGo Payment", "company": self.company, "posting_date": nowdate(), "category": self.pcat,
             "paid_from": self.cash, "amount": 40}
        d.update(kw)
        return frappe.get_doc(d).insert()

    # -- tests --
    def test_receipt_posts_balanced_entry(self):
        doc = self._receipt()
        doc.submit()
        doc.reload()
        self.assertEqual(doc.status, "Submitted")
        self.assertTrue(doc.journal_entry)
        gl = {r.account: (flt(r.debit), flt(r.credit)) for r in _gl(doc.journal_entry)}
        self.assertEqual(gl[self.cash], (150.0, 0.0))  # Dr cash
        self.assertEqual(gl[self.income], (0.0, 150.0))  # Cr category account
        self.assertEqual(sum(d for d, _ in gl.values()), sum(c for _, c in gl.values()))

    def test_payment_posts_reverse_direction(self):
        doc = self._payment(paid_from=self.bank)
        doc.submit()
        gl = {r.account: (flt(r.debit), flt(r.credit)) for r in _gl(doc.reload().journal_entry)}
        self.assertEqual(gl[self.expense], (40.0, 0.0))
        self.assertEqual(gl[self.bank], (0.0, 40.0))

    def test_cancel_reverses_entry(self):
        doc = self._receipt(amount=77)
        doc.submit()
        je = doc.reload().journal_entry
        doc.cancel()
        doc.reload()
        self.assertEqual(doc.status, "Cancelled")
        self.assertEqual(frappe.db.get_value("Journal Entry", je, "docstatus"), 2)
        self.assertEqual(_gl(je), [])  # no live GL rows left

    def test_no_double_posting(self):
        doc = self._receipt(amount=12)
        doc.submit()
        je = doc.reload().journal_entry
        self.assertEqual(cash_bank.post_entry(doc, self.cash, self.income), je)  # a second call reuses it
        self.assertEqual(frappe.db.count("Journal Entry", {"user_remark": ["like", f"%{doc.name}%"], "docstatus": 1}), 1)

    def test_zero_and_negative_amount_refused(self):
        for amount in (0, -5):
            with self.assertRaises(frappe.ValidationError):
                self._receipt(amount=amount)

    def test_control_accounts_refused_for_category(self):
        if not self.receivable:
            self.skipTest("no receivable account")
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc({"doctype": "ZatGo Transaction Category", "category_name": f"{TAG} Bad", "transaction_type": "Receipt",
                            "company": self.company, "account": self.receivable, "enabled": 1}).insert()
        with self.assertRaises(frappe.ValidationError):
            frappe.get_doc({"doctype": "ZatGo Transaction Category", "category_name": f"{TAG} Bad2", "transaction_type": "Receipt",
                            "company": self.company, "account": self.cash, "enabled": 1}).insert()

    def test_wrong_category_type_and_company(self):
        with self.assertRaises(frappe.ValidationError):
            self._receipt(category=self.pcat)  # a payment category on a receipt
        with self.assertRaises(frappe.ValidationError):
            self._payment(paid_from=self.income)  # not a cash/bank account

    def test_future_date_refused(self):
        with self.assertRaises(frappe.ValidationError):
            self._receipt(posting_date=frappe.utils.add_days(nowdate(), 3))

    def test_duplicate_reference_refused(self):
        ref = f"{TAG}-{frappe.generate_hash(length=8)}"
        self._receipt(amount=31, reference_number=ref)
        with self.assertRaises(frappe.ValidationError):
            self._receipt(amount=31, reference_number=ref)

    def test_internal_transfer(self):
        doc = frappe.get_doc({"doctype": "ZatGo Internal Transfer", "company": self.company, "posting_date": nowdate(),
                              "transfer_from": self.cash, "transfer_to": self.bank, "amount": 25}).insert()
        doc.submit()
        gl = {r.account: (flt(r.debit), flt(r.credit)) for r in _gl(doc.reload().journal_entry)}
        self.assertEqual(gl[self.bank], (25.0, 0.0))
        self.assertEqual(gl[self.cash], (0.0, 25.0))
        same = frappe.get_doc({"doctype": "ZatGo Internal Transfer", "company": self.company, "posting_date": nowdate(),
                               "transfer_from": self.cash, "transfer_to": self.cash, "amount": 5})
        with self.assertRaises(frappe.ValidationError):
            same.insert()

    def test_approval_flow(self):
        doc = self._payment(category=self.acat, amount=9)
        with self.assertRaises(frappe.ValidationError):
            doc.submit()  # needs approval first
        doc = frappe.get_doc("ZatGo Payment", doc.name)
        doc.request_approval()
        self.assertEqual(frappe.db.get_value("ZatGo Payment", doc.name, "status"), "Pending Approval")
        # the maker (non-Administrator) cannot approve their own
        maker = frappe.get_doc("ZatGo Payment", doc.name)
        frappe.db.set_value("ZatGo Payment", doc.name, "owner", "zg-cb-other@example.com")
        doc = frappe.get_doc("ZatGo Payment", doc.name)
        doc.approve()  # Administrator approves someone else's
        self.assertEqual(frappe.db.get_value("ZatGo Payment", doc.name, "status"), "Approved")
        doc.reload()
        doc.submit()
        self.assertEqual(doc.reload().status, "Submitted")
        self.assertTrue(doc.journal_entry)

    def test_cashier_rights(self):
        frappe.set_user(CASHIER)
        doc = self._receipt(amount=5)
        doc.submit()  # can create and confirm
        self.assertTrue(frappe.db.get_value("ZatGo Receipt", doc.name, "journal_entry"))
        with self.assertRaises(frappe.PermissionError):
            frappe.get_doc("ZatGo Receipt", doc.name).cancel()
        self.assertFalse(frappe.has_permission("Journal Entry", "read", user=CASHIER))
        with self.assertRaises(frappe.PermissionError):
            cash_bank_summary_book()
        summary = __import__("zatgo_core.services.cash_bank_summary", fromlist=["x"]).summary(self.company)
        self.assertNotIn("cash_in_hand", summary)  # no balances for a cashier
        frappe.set_user(OTHER)
        self.assertNotIn(doc.name, frappe.get_list("ZatGo Receipt", pluck="name"))  # sees only their own


def cash_bank_summary_book():
    from zatgo_core.services import cash_bank_summary

    return cash_bank_summary.book("Cash")
