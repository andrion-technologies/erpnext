# Copyright (c) 2026, Andrion Technologies and contributors
# For license information, please see license.txt

"""Andrion's cash basis rules (second-brain#566, #582): the cash basis of QuickBooks Online.

The series frappe/erpnext#68992-#68998 is the base. Each rule here is one commit on
andrion-technologies/erpnext andrion/cash-basis, with its test, found by comparing a real
client's books with QuickBooks' cash General Ledger.
"""

from erpnext.accounts.cash_basis.tests.cash_basis_case import CashBasisTestCase
from erpnext.accounts.cash_basis.tests.fixtures import CUSTOMER, acc
from erpnext.accounts.cash_basis.tests.vouchers import (
	line,
	make_advance,
	make_journal_entry,
	make_return,
	make_sales_invoice,
)

SALES = acc("Sales")
SERVICE = acc("Service")
DEBTORS = acc("Debtors")


def link_journal(posting_date, invoice, credit_note, amount):
	"""A credit note applied to an invoice: a Journal Entry with only the two party rows."""
	return make_journal_entry(
		posting_date,
		[
			{
				"account": DEBTORS,
				"credit": amount,
				"party_type": "Customer",
				"party": CUSTOMER,
				"reference_type": "Sales Invoice",
				"reference_name": invoice.name,
			},
			{
				"account": DEBTORS,
				"debit": amount,
				"party_type": "Customer",
				"party": CUSTOMER,
				"reference_type": "Sales Invoice",
				"reference_name": credit_note.name,
			},
		],
	)


class TestAndrionCashRules(CashBasisTestCase):
	def test_r1_applied_credit_memo_recognises_both_sides_on_the_apply_date(self):
		"""R1: QuickBooks counts an applied credit memo's own lines, and the part of the invoice it
		settles, on the date it is applied. The totals net to the same; the accounts do not."""
		invoice = make_sales_invoice("2026-03-01", [line(100)])
		credit_note = make_return(invoice, "2026-03-05", 40, submit=False)
		credit_note.items[0].income_account = SERVICE
		credit_note.save()
		credit_note.submit()
		self.assert_balances("2026-03-31", accrual={SALES: -100, SERVICE: 40}, cash={SALES: 0, SERVICE: 0})

		link_journal("2026-04-10", invoice, credit_note, 40)
		# Applied on 4/10: 40 of the invoice's Sales and the credit memo's 40 of Service.
		self.assert_balances("2026-03-31", cash={SALES: 0, SERVICE: 0})
		self.assert_balances("2026-04-30", cash={SALES: -40, SERVICE: 40, DEBTORS: -60 + 60})
		self.assert_invariants("2026-04-30")

	def test_r3_journal_entry_with_a_customer_line_stays_as_posted(self):
		"""R3: QuickBooks' cash basis keeps a journal entry to A/R as posted: its income on its own
		date, its receivable on the cash balance sheet, and a payment of it moves only cash and A/R."""
		journal = make_journal_entry(
			"2026-03-01",
			[
				{"account": DEBTORS, "debit": 100, "party_type": "Customer", "party": CUSTOMER},
				{"account": SERVICE, "credit": 100},
			],
		)
		self.assert_balances("2026-03-31", cash={SERVICE: -100, DEBTORS: 100})
		make_advance("Customer", CUSTOMER, "2026-04-10", 100, references=[("Journal Entry", journal.name, 100)])
		self.assert_balances("2026-04-30", from_date="2026-04-01", cash={SERVICE: 0})
		self.assert_balances("2026-04-30", cash={SERVICE: -100, DEBTORS: 0})
		self.assert_invariants("2026-04-30")

	def test_r4_credit_memo_applied_to_a_journal_entry_receivable_is_a_settlement(self):
		"""R4: QuickBooks counts a credit memo applied to a receivable that came from a journal
		entry on the date it is applied: its own lines, and the receivable closes."""
		journal = make_journal_entry(
			"2026-03-01",
			[
				{"account": DEBTORS, "debit": 100, "party_type": "Customer", "party": CUSTOMER},
				{"account": SERVICE, "credit": 100},
			],
		)
		credit_memo = make_sales_invoice("2026-04-01", [line(-100, qty=-1)], is_return=1)
		self.assert_balances("2026-04-05", cash={SERVICE: -100, SALES: 0, DEBTORS: 100})
		make_journal_entry(
			"2026-04-10",
			[
				{
					"account": DEBTORS,
					"credit": 100,
					"party_type": "Customer",
					"party": CUSTOMER,
					"reference_type": "Journal Entry",
					"reference_name": journal.name,
				},
				{
					"account": DEBTORS,
					"debit": 100,
					"party_type": "Customer",
					"party": CUSTOMER,
					"reference_type": "Sales Invoice",
					"reference_name": credit_memo.name,
				},
			],
		)
		self.assert_balances("2026-04-30", from_date="2026-04-06", cash={SALES: 100, SERVICE: 0})
		self.assert_balances("2026-04-30", cash={SERVICE: -100, SALES: 100, DEBTORS: 0})
		self.assert_invariants("2026-04-30")

	def test_r5_a_customer_name_with_a_comma_still_converts(self):
		"""R5: GL Entry 'against' is a comma-joined list, and customer names hold commas
		('Example Holdings, LLC'). Splitting on commas lost the party, so the invoice failed
		the proof rule and stayed accrual (every customer named 'Last, First' or '..., LLC')."""
		import frappe

		from erpnext.accounts.cash_basis.tests.vouchers import pay

		name = "_Test Cash Basis Customer, LLC"
		if not frappe.db.exists("Customer", name):
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": name, "customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}), "territory": frappe.db.get_value("Territory", {"is_group": 0})}
			).insert()
		invoice = make_sales_invoice("2026-03-01", [line(100)], customer=name)
		pay(invoice, "2026-04-10", 100)
		self.assertNotIn(invoice.name, self.exception_reasons())
		self.assert_balances("2026-03-31", cash={SALES: 0})
		self.assert_balances("2026-04-30", cash={SALES: -100})

	def test_r6_each_payment_is_split_and_rounded_on_its_own(self):
		"""R6: QuickBooks splits each payment over an invoice's lines and rounds that payment's
		shares on their own (the last line takes the cent). Rounding a running total instead moves
		a cent between lines and years. An invoice of 1,238.50 and -123.85,
		paid 200, 215, 100, 100, 200: QuickBooks books 222.22 and -22.22 for the fifth payment."""
		from erpnext.accounts.cash_basis.tests.vouchers import pay
		from erpnext.tests.utils import change_settings

		with change_settings("Selling Settings", {"allow_negative_rates_for_items": 1}):
			invoice = make_sales_invoice("2026-01-02", [line(1238.5), line(-123.85, account=SERVICE)])
		for date, amount in (("2026-02-01", 200), ("2026-03-01", 215), ("2026-04-01", 100), ("2026-05-01", 100)):
			pay(invoice, date, amount)
		pay(invoice, "2026-06-15", 200)
		self.assert_balances("2026-06-30", from_date="2026-06-01", cash={SALES: -222.22, SERVICE: 22.22})
		self.assert_balances("2026-06-30", cash={SALES: -905.55, SERVICE: 90.55})
		pay(invoice, "2026-07-01", 299.65)
		# Fully paid: the last payment takes what is left, so each line is whole.
		self.assert_balances("2026-07-31", cash={SALES: -1238.5, SERVICE: 123.85})

	def test_r7_a_balance_sheet_line_on_an_invoice_converts_like_its_income(self):
		"""R7: QuickBooks spreads each payment over every line of an invoice, a balance sheet line
		too (a customer retainer line, kept out of the cash balance sheet until the invoice is
		settled). The series kept such a line as posted."""
		import frappe

		from erpnext.accounts.cash_basis.tests.fixtures import US_COMPANY
		from erpnext.accounts.cash_basis.tests.vouchers import pay
		from erpnext.tests.utils import change_settings

		retainers = frappe.db.get_value("Account", {"company": US_COMPANY, "account_name": "Test Customer Retainers"})
		if not retainers:
			parent = frappe.db.get_value(
				"Account", {"company": US_COMPANY, "account_name": "Current Liabilities", "is_group": 1}
			)
			retainers = (
				frappe.get_doc(
					{"doctype": "Account", "account_name": "Test Customer Retainers", "company": US_COMPANY, "parent_account": parent}
				)
				.insert()
				.name
			)
		self.converted_accounts = {retainers}
		with change_settings("Selling Settings", {"allow_negative_rates_for_items": 1}):
			invoice = make_sales_invoice("2026-03-01", [line(1000), line(-250, account=retainers)])
		self.assert_balances("2026-03-31", accrual={SALES: -1000, retainers: 250}, cash={SALES: 0, retainers: 0})
		pay(invoice, "2026-04-10", 375)
		# Half of the invoice is paid: half of each line.
		self.assert_balances("2026-04-30", cash={SALES: -500, retainers: 125, DEBTORS: 0})
		pay(invoice, "2026-05-10", 375)
		self.assert_balances("2026-05-31", cash={SALES: -1000, retainers: 250, DEBTORS: 0})
		self.assert_invariants("2026-05-31")
