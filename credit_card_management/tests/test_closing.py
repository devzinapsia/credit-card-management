import copy
from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import PAYLOAD, CreditCardCommon


def _installment(number, total, amount, currency, description="TIENDA CUOTAS", digits="6811", day="2026-09-05"):
    return {
        "card_last_digits": digits, "holder_name": "ROE JANE", "date": day, "description": description,
        "reference": None, "line_type": "installment", "amount": amount, "currency": currency,
        "converted_amount": None, "converted_currency": None, "installment_number": number,
        "installment_total": total, "confidence": 0.95, "notes": None,
    }


def _payload(lines):
    totals = {}
    for line in lines:
        totals[line["currency"]] = totals.get(line["currency"], 0.0) + line["amount"]
    return {
        "statement": {
            "bank_name": None, "card_brand": None, "closing_date": None, "due_date": None,
            "previous_closing_date": None,
            "totals": [{"currency": c, "previous_balance": 0.0, "total_to_pay": round(v, 2)} for c, v in totals.items()],
        },
        "cards": [],
        "transactions": lines,
    }


@tagged("post_install", "-at_install")
class TestInstallments(CreditCardCommon):
    """FRD 5.7, UAT-12."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cur = cls.company.currency_id.name
        cls.shop = cls.env["res.partner"].create({"name": "TIENDA CUOTAS SA", "supplier_rank": 1})
        cls.full_bill = cls.init_invoice(
            "in_invoice", partner=cls.shop, invoice_date="2026-09-04", amounts=[300.0], taxes=[], post=True,
        )

    def _statement_for(self, closing, payload):
        statement = self._create_statement()
        statement.write({
            "date_from": date(closing.year, closing.month, 1), "date_to": closing,
            "closing_date": closing, "due_date": closing,
        })
        self._read(statement, payload)
        return statement

    def test_uat_12_later_installment_uses_the_original_voucher(self):
        first = self._statement_for(date(2026, 9, 30), _payload([_installment(1, 3, 100.0, self.cur)]))
        line1 = first.transaction_ids
        self.assertEqual(line1.voucher_move_id, self.full_bill, "first installment: full purchase document")
        second = self._statement_for(date(2026, 10, 30), _payload([_installment(2, 3, 100.0, self.cur, day="2026-09-05")]))
        line2 = second.transaction_ids
        self.assertEqual(line2.installment_origin_id, line1)
        self.assertEqual(line2.voucher_move_id, self.full_bill)
        self.assertEqual(line2.voucher_state, "found")
        third = self._statement_for(date(2026, 11, 30), _payload([_installment(3, 3, 100.0, self.cur, day="2026-09-05")]))
        self.assertEqual(third.transaction_ids.installment_origin_id, line1)

    def test_installments_of_one_purchase_share_the_voucher(self):
        """The voucher-used-once rule (D-T32) leaves out the installments of one purchase."""
        first = self._statement_for(date(2026, 9, 30), _payload([_installment(1, 3, 100.0, self.cur)]))
        second = self._statement_for(date(2026, 10, 30), _payload([
            _installment(2, 3, 100.0, self.cur, day="2026-09-05"),
            _installment(1, 2, 45.0, self.cur, description="OTRA COMPRA", day="2026-10-10"),
        ]))
        later = second.transaction_ids.filtered(lambda l: l.installment_origin_id)
        later.voucher_move_id = False
        later.voucher_move_id = self.full_bill
        self.assertEqual((later.voucher_move_id, later.voucher_match), (self.full_bill, "manual"))
        other = second.transaction_ids - later
        with self.assertRaises(ValidationError):
            other.voucher_move_id = self.full_bill
        self.assertEqual(first.transaction_ids.voucher_move_id, self.full_bill)

    def test_uat_12_installment_without_antecedent_is_reviewed(self):
        statement = self._statement_for(date(2026, 10, 30), _payload([_installment(4, 6, 70.0, self.cur)]))
        line = statement.transaction_ids
        self.assertEqual(line.voucher_state, "to_review")
        self.assertTrue(line.needs_review)
        self.assertFalse(line.voucher_move_id)

    def test_installment_is_never_paid_automatically(self):
        self.env["ir.config_parameter"].sudo().set_param("credit_card_management.payment_generation", "1")
        statement = self._statement_for(date(2026, 9, 30), _payload([_installment(1, 3, 100.0, self.cur)]))
        statement.action_start_process()
        statement.action_generate_payments()
        self.assertFalse(statement.transaction_ids.generated_payment_id)

    def test_per_installment_mode(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "credit_card_management.installment_voucher_mode", "per_installment",
        )
        bill = self.init_invoice("in_invoice", partner=self.shop, invoice_date="2026-09-05",
                                 amounts=[100.0], taxes=[], post=True)
        statement = self._statement_for(date(2026, 10, 30), _payload([_installment(2, 3, 100.0, self.cur)]))
        self.assertEqual(statement.transaction_ids.voucher_move_id, bill)


@tagged("post_install", "-at_install")
class TestClosing(CreditCardCommon):
    """FRD 4.2 step 11, 5.8, 6.2, 6.3, 6.5; UAT-13, UAT-14."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ars = cls.setup_other_currency("ARS")
        cls.expense = cls.company_data["default_account_expense"]
        cls.vat_account = cls.env["account.account"].create({
            "name": "VAT credit", "code": "119992", "account_type": "asset_current",
        })
        cls.charges_journal = cls.env["account.journal"].create({
            "name": "Vendor bills (fiscal)", "type": "purchase", "code": "FBILL",
        })
        cls.bank.write({
            "create_closing_documents": True,
            "consumption_journal_id": cls.company_data["default_journal_purchase"].id,
            "charges_journal_id": cls.charges_journal.id,
            "charges_account_id": cls.expense.id,
            "taxes_account_id": cls.expense.id,
            "charge_rule_ids": [(0, 0, {"keyword": "IVA", "line_type": "tax", "account_id": cls.vat_account.id})],
            "payment_grouping": "per_currency",
        })

    def _done_statement(self):
        statement = self._create_statement()
        self._read(statement)
        statement.action_start_process()
        statement.action_done()
        return statement

    def test_uat_13_14_closing_documents_per_currency(self):
        statement = self._done_statement()
        moves = statement.closing_move_ids
        self.assertEqual(len(moves), 3)
        consumption_ars = moves.filtered(lambda m: m.credit_card_document_kind == "consumption" and m.currency_id == self.ars)
        consumption_usd = moves.filtered(lambda m: m.credit_card_document_kind == "consumption" and m.currency_id.name == "USD")
        charges = moves.filtered(lambda m: m.credit_card_document_kind == "charges")
        self.assertEqual(consumption_ars.amount_total, 800.0)  # 500 + installment 300, payments excluded
        self.assertEqual(consumption_usd.amount_total, 3.98)
        self.assertEqual(charges.amount_total, 121.0)
        self.assertEqual(charges.currency_id, self.ars)
        for move in moves:
            self.assertEqual(move.partner_id, self.bank_partner)
            self.assertEqual(move.invoice_date, statement.closing_date)
            self.assertEqual(move.invoice_date_due, statement.due_date)
            self.assertEqual(move.state, "draft")
            self.assertEqual(move.move_type, "in_invoice")
        self.assertEqual(consumption_ars.journal_id, self.company_data["default_journal_purchase"])
        self.assertEqual(charges.journal_id, self.charges_journal)
        self.assertEqual(consumption_ars.invoice_line_ids.account_id, self.liability)
        vat_line = charges.invoice_line_ids.filtered(lambda l: "IVA" in l.name)
        self.assertEqual(vat_line.account_id, self.vat_account)
        self.assertEqual(
            (charges.invoice_line_ids - vat_line).account_id, self.expense,
        )
        # Idempotent: a second run creates nothing.
        statement.action_create_closing_documents()
        self.assertEqual(statement.closing_move_ids, moves)

    def test_charge_lines_taxes(self):
        zero = self.env["account.tax"].create({
            "name": "VAT not applicable", "amount": 0.0, "type_tax_use": "purchase",
        })
        other = self.env["account.tax"].create({
            "name": "Exempt", "amount": 0.0, "type_tax_use": "purchase",
        })
        self.bank.charges_tax_id = zero
        self.bank.charge_rule_ids.tax_id = other
        statement = self._done_statement()
        charges = statement.closing_move_ids.filtered(lambda m: m.credit_card_document_kind == "charges")
        vat_line = charges.invoice_line_ids.filtered(lambda l: "IVA" in l.name)
        self.assertEqual(vat_line.tax_ids, other)
        self.assertEqual((charges.invoice_line_ids - vat_line).tax_ids, zero)
        self.assertEqual(charges.amount_total, 121.0, "amounts are booked as printed")

    def test_statement_payment_per_currency(self):
        statement = self._done_statement()
        with self.assertRaises(UserError):
            statement.action_register_statement_payment()  # documents in draft
        statement.closing_move_ids.action_post()
        with self.assertRaises(AccessError):
            statement.with_user(self.cc_user).action_register_statement_payment()
        statement.action_register_statement_payment()
        payments = statement.statement_payment_ids
        self.assertEqual(len(payments), 2)
        self.assertEqual(payments.journal_id, self.bank_journal)
        self.assertTrue(all(m.payment_state in ("paid", "in_payment") for m in statement.closing_move_ids))
        with self.assertRaises(UserError):
            statement.action_register_statement_payment()

    def test_closing_blocked_without_configuration_or_balance(self):
        self.bank.charges_journal_id = False
        statement = self._create_statement()
        self._read(statement)
        statement.action_start_process()
        with self.assertRaises(UserError):
            statement.action_done()
        self.bank.charges_journal_id = self.charges_journal
        payload = copy.deepcopy(PAYLOAD)
        payload["statement"]["totals"][0]["total_to_pay"] = 1.0
        unbalanced = self._create_statement()
        self._read(unbalanced, payload)
        unbalanced.action_start_process()
        with self.assertRaises(UserError):
            unbalanced.action_done()

    def test_no_documents_when_bank_does_not_create_them(self):
        self.bank.create_closing_documents = False
        statement = self._done_statement()
        self.assertFalse(statement.closing_move_ids)
        with self.assertRaises(UserError):
            statement.action_create_closing_documents()

    def test_close_requires_payment_review(self):
        self.env["ir.config_parameter"].sudo().set_param("credit_card_management.close_requires_payment_review", "1")
        statement = self._create_statement()
        self._read(statement)
        statement.action_start_process()
        line = statement.transaction_ids.filtered(lambda t: t.card_account_id == self.card_jane)
        line.sudo().with_context(credit_card_from_matching=True).write({"payment_state": "wrong_journal", "needs_review": True})
        with self.assertRaises(UserError):
            statement.action_done()
        line.action_mark_reviewed()
        statement.action_done()
        self.assertEqual(statement.state, "done")
