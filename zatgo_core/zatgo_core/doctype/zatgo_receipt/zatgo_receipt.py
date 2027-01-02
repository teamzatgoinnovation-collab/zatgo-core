# Copyright (c) 2027, ZatGo Innovation and contributors
# For license information, please see license.txt
"""ZatGo Receipt: the business-language form; services/cash_bank.py does the accounting."""

from zatgo_core.services.cash_bank import SimpleTransaction


class ZatGoReceipt(SimpleTransaction):
    KIND = "Receipt"
    CASH_BANK_FIELD = "received_into"
