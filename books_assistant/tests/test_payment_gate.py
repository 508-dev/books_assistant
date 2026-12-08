"""Payments only through Pay what we owe and Bank Review. Runs against the site's own data; rolled back."""

import unittest
from unittest.mock import patch

import frappe
from frappe.utils import today

from books_assistant import bank_review as br
from books_assistant import pay_supplier as ps
from books_assistant import payment_gate as gate


def unpaid_bill():
    bill = frappe.get_all("Purchase Invoice", filters={"docstatus": 1, "is_return": 0, "on_hold": 0,
                                                       "outstanding_amount": [">", 1]},
                          fields=["name", "supplier"], order_by="posting_date desc", limit=1)
    if not bill:
        raise unittest.SkipTest("needs an unpaid bill")
    return bill[0]


def manual_payment(bill):
    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

    pe = get_payment_entry("Purchase Invoice", bill, bank_account="Wise - 5")
    pe.update({"reference_no": "TEST", "reference_date": today()})
    return pe


def bank_journal(amount=12.34):
    return frappe.get_doc({
        "doctype": "Journal Entry", "voucher_type": "Bank Entry", "posting_date": today(), "cheque_no": "TEST",
        "cheque_date": today(), "accounts": [
            {"account": "Software Subscriptions - 5", "debit_in_account_currency": amount, "cost_center": "Main - 5"},
            {"account": "Wise - 5", "credit_in_account_currency": amount},
        ]})


class TestPaymentGate(unittest.TestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        frappe.db.set_single_value("Automation Settings", "payment_gate", gate.BLOCK)
        # Act as someone who isn't on the exempt list (Administrator always is).
        self.not_exempt = patch.object(gate, "is_exempt", return_value=False)
        self.not_exempt.start()

    def tearDown(self):
        self.not_exempt.stop()
        frappe.db.rollback()

    def test_payment_by_hand_is_blocked(self):
        with self.assertRaises(frappe.ValidationError):
            manual_payment(unpaid_bill().name).insert()

    def test_warn_saves_with_a_warning(self):
        frappe.db.set_single_value("Automation Settings", "payment_gate", gate.WARN)
        pe = manual_payment(unpaid_bill().name).insert()
        self.assertTrue(pe.name)

    def test_off_allows_it(self):
        frappe.db.set_single_value("Automation Settings", "payment_gate", gate.OFF)
        self.assertTrue(manual_payment(unpaid_bill().name).insert().name)

    def test_pay_what_we_owe_is_allowed_and_tagged(self):
        bill = unpaid_bill()
        pe = ps.new_payment(bill.supplier, ps.open_bills(bill.supplier, [bill.name]), "Wise - 5").insert()
        self.assertEqual(pe.books_assistant_source, gate.PAY_WHAT_WE_OWE)

    def test_bank_review_rule_journal_is_allowed_and_tagged(self):
        rule = frappe.get_doc({"doctype": "Bank Rule", "rule_name": "Gatetest", "description_contains": "GATETEST",
                               "direction": "Money out", "account": "Software Subscriptions - 5"}).insert()
        line = frappe.get_doc({"doctype": "Bank Transaction", "date": today(), "bank_account": "Novo - Novo",
                               "currency": "USD", "description": "GATETEST 123", "withdrawal": 9.99}).insert()
        line.submit()
        suggestion = br.Context().suggest(br.bank_line(line.name))
        self.assertEqual(suggestion["rule"], rule.name)
        br.execute(suggestion)
        journal = frappe.db.get_value("Bank Transaction Payments", {"parent": line.name}, "payment_entry")
        self.assertEqual(frappe.db.get_value("Journal Entry", journal, "books_assistant_source"), gate.BANK_REVIEW)

    def test_bank_journal_by_hand_is_blocked_but_other_journals_are_not(self):
        with self.assertRaises(frappe.ValidationError):
            bank_journal().insert()
        correction = frappe.get_doc({
            "doctype": "Journal Entry", "voucher_type": "Journal Entry", "posting_date": today(), "accounts": [
                {"account": "Software Subscriptions - 5", "debit_in_account_currency": 5, "cost_center": "Main - 5"},
                {"account": "5223 - Miscellaneous Expenses - 5", "credit_in_account_currency": 5, "cost_center": "Main - 5"},
            ]}).insert()
        self.assertTrue(correction.name)

    def test_bill_marked_paid_is_blocked(self):
        bill = frappe.get_doc({
            "doctype": "Purchase Invoice", "supplier": unpaid_bill().supplier, "posting_date": today(),
            "is_paid": 1, "cash_bank_account": "Wise - 5", "mode_of_payment": "Wire Transfer",
            "items": [{"item_code": "Contract Engineering (Purchasing)", "qty": 1, "rate": 10}]})
        with self.assertRaises(frappe.ValidationError):
            bill.insert()

    def test_corrections_are_allowed(self):
        self.not_exempt.stop()  # made by someone allowed (Administrator)…
        pe = manual_payment(unpaid_bill().name).insert()
        pe.submit()
        pe.cancel()
        self.not_exempt.start()  # …then amended by someone who isn't
        amended = frappe.copy_doc(pe)
        amended.docstatus = 0  # as the Amend button does: a fresh draft of the cancelled payment
        amended.amended_from = pe.name
        self.assertTrue(amended.insert().name)


class TestExemptList(unittest.TestCase):
    def tearDown(self):
        frappe.db.rollback()

    def test_exempt_list(self):
        user = frappe.get_all("User", filters={"enabled": 1, "user_type": "System User",
                                               "name": ["not in", ["Administrator", "Guest"]]}, pluck="name", limit=1)[0]
        self.assertTrue(gate.is_exempt("Administrator"))
        self.assertFalse(gate.is_exempt(user))
        settings = frappe.get_single("Automation Settings")
        settings.append("payment_gate_exempt", {"user": user})
        settings.save()
        self.assertTrue(gate.is_exempt(user))
