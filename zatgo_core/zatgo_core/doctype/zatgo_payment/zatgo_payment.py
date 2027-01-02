# Copyright (c) 2027, ZatGo Innovation and contributors
# For license information, please see license.txt
"""ZatGo Payment: the business-language form; services/cash_bank.py does the accounting."""

from zatgo_core.services.cash_bank import SimpleTransaction


class ZatGoPayment(SimpleTransaction):
    KIND = "Payment"
    CASH_BANK_FIELD = "paid_from"
