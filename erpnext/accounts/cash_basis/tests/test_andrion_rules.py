# Copyright (c) 2026, Andrion Technologies and contributors
# For license information, please see license.txt

"""Andrion's cash basis rules (second-brain#566, #582): the cash basis of QuickBooks Online.

The series frappe/erpnext#68992-#68998 is the base. Each rule here is one commit on
andrion-technologies/erpnext andrion/cash-basis, with its test, found by comparing a real
firm's books (bba-firm) with QuickBooks' cash General Ledger.
"""

from erpnext.accounts.cash_basis.tests.cash_basis_case import CashBasisTestCase
from erpnext.accounts.cash_basis.tests.fixtures import CUSTOMER, acc
from erpnext.accounts.cash_basis.tests.vouchers import line, make_journal_entry, make_return, make_sales_invoice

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
