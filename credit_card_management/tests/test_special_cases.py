from datetime import date

from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged

from ..services.statement_schema import STATEMENT_JSON_SCHEMA
from .common import CreditCardCommon


def _line(description, amount, currency, line_type="purchase", day="2026-09-20", digits="6811"):
    return {
        "card_last_digits": digits, "holder_name": "ROE JANE", "date": day, "description": description,
        "reference": None, "line_type": line_type, "amount": amount, "currency": currency,
        "converted_amount": None, "converted_currency": None, "installment_number": None,
        "installment_total": None, "confidence": 0.95, "notes": None,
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
class TestSpecialCases(CreditCardCommon):
    """Phase 5: claims, unknown consumption, direct debits, refunds (FRD 9)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cur = cls.company.currency_id.name
        cls.insurer = cls.env["res.partner"].create({"name": "SEGUROS TEST SA", "supplier_rank": 1})
        cls.store = cls.env["res.partner"].create({"name": "TIENDA DEVOLUCION SA", "supplier_rank": 1})

    def _statement_for(self, closing, lines):
        statement = self._create_statement()
        statement.write({
            "date_from": date(closing.year, closing.month, 1), "date_to": closing,
            "closing_date": closing, "due_date": closing,
        })
        self._read(statement, _payload(lines))
        return statement

    def test_schema_knows_direct_debits(self):
        enum = STATEMENT_JSON_SCHEMA["properties"]["transactions"]["items"]["properties"]["line_type"]["enum"]
        self.assertIn("direct_debit", enum)

    def test_direct_debit_matches_recurring_bill(self):
        bill = self.init_invoice("in_invoice", partner=self.insurer, invoice_date="2026-09-18",
                                 amounts=[80.0], taxes=[], post=True)
        statement = self._statement_for(date(2026, 9, 30), [
            _line("SEGUROS TEST DEB AUT", 80.0, self.cur, line_type="direct_debit"),
        ])
        line = statement.transaction_ids
        self.assertEqual(line.line_type, "direct_debit")
        self.assertEqual(line.card_account_id, self.card_jane)
        self.assertEqual(line.voucher_move_id, bill)
        self.assertEqual(statement._closing_lines("consumption"), line)

    def test_unknown_consumption_claim_is_not_authorization(self):
        statement = self._statement_for(date(2026, 9, 30), [_line("COMERCIO DESCONOCIDO", 45.0, self.cur)])
        line = statement.transaction_ids
        action = line.action_open_claim()
        wizard = Form(self.env["credit.card.claim.wizard"].with_context(action["context"]))
        wizard.reference = "REC-123"
        wizard.note = "Not recognized by the holder"
        wizard.save().action_confirm()
        self.assertEqual(line.claim_state, "open")
        self.assertEqual(line.claim_reference, "REC-123")
        self.assertEqual(line.claim_user_id, self.env.user)
        self.assertEqual(line.authorization_state, "pending", "a claim is not a not authorized consumption")
        self.assertEqual(statement.open_claim_count, 1)
        with self.assertRaises(AccessError):
            line.with_user(self.plain_user)._open_claim("X", "")
        with self.assertRaises(UserError):
            line._open_claim("REC-124", "")

    def test_claim_survives_the_closing_and_refund_is_linked(self):
        first = self._statement_for(date(2026, 9, 30), [_line("TIENDA DEVOLUCION", 120.0, self.cur)])
        purchase = first.transaction_ids
        purchase._open_claim("REC-9", "Unknown")
        first.action_start_process()
        first.action_done()  # claims are allowed while open (default)
        self.assertEqual(first.state, "done")
        second = self._statement_for(date(2026, 10, 30), [
            _line("TIENDA DEVOLUCION CREDITO", -120.0, self.cur, line_type="refund", day="2026-10-10"),
        ])
        refund = second.transaction_ids
        self.assertEqual(refund.refund_origin_id, purchase)
        self.assertIn("in claim", refund.control_message)
        self.assertEqual(purchase.claim_state, "open", "the claim is resolved by a person")
        purchase._resolve_claim("refunded", "Bank refunded", refund)
        self.assertEqual(purchase.claim_state, "refunded")
        self.assertTrue(purchase.claim_resolution_date)

    def test_refunded_claim_with_employee_debt_is_flagged(self):
        statement = self._statement_for(date(2026, 9, 30), [_line("TIENDA DEVOLUCION", 60.0, self.cur)])
        line = statement.transaction_ids
        receivable = self.env["account.account"].create({
            "name": "Employees receivable", "code": "119993", "account_type": "asset_receivable", "reconcile": True,
        })
        recovery = self.env["account.account"].create({"name": "Recovery", "code": "419993", "account_type": "income_other"})
        self.company.write({
            "credit_card_debt_mode": "entry",
            "credit_card_debt_journal_id": self.company_data["default_journal_misc"].id,
            "credit_card_debt_account_id": receivable.id,
            "credit_card_recovery_account_id": recovery.id,
        })
        line._set_authorization("not_authorized", "Personal")
        line.action_create_employee_debt()
        debt = line.employee_debt_move_id
        line._open_claim("REC-1", "")
        line.action_mark_reviewed()
        line._resolve_claim("refunded", "")
        self.assertTrue(line.needs_review)
        self.assertIn("employee debt", line.control_message)
        self.assertEqual(line.employee_debt_move_id, debt, "the debt is never changed automatically")

    def test_close_blocked_by_open_claims_when_configured(self):
        self.env["ir.config_parameter"].sudo().set_param("credit_card_management.close_with_open_claims", "0")
        statement = self._statement_for(date(2026, 9, 30), [_line("COMERCIO DESCONOCIDO", 45.0, self.cur)])
        statement.transaction_ids._open_claim("R", "")
        statement.action_start_process()
        with self.assertRaises(UserError):
            statement.action_done()

    def test_claimed_consumption_left_out_of_closing_when_configured(self):
        statement = self._statement_for(date(2026, 9, 30), [
            _line("COMERCIO DESCONOCIDO", 45.0, self.cur),
            _line("COMPRA NORMAL", 10.0, self.cur, day="2026-09-21"),
        ])
        claimed = statement.transaction_ids.filtered(lambda t: t.description == "COMERCIO DESCONOCIDO")
        claimed._open_claim("R", "")
        self.assertEqual(len(statement._closing_lines("consumption")), 2)
        self.env["ir.config_parameter"].sudo().set_param("credit_card_management.exclude_claims_from_closing", "1")
        self.assertEqual(statement._closing_lines("consumption").description, "COMPRA NORMAL")

    def test_refund_matches_vendor_credit_note(self):
        credit_note = self.init_invoice("in_refund", partner=self.store, invoice_date="2026-09-22",
                                        amounts=[30.0], taxes=[], post=True)
        statement = self._statement_for(date(2026, 9, 30), [
            _line("TIENDA DEVOLUCION", -30.0, self.cur, line_type="refund", day="2026-09-22"),
        ])
        line = statement.transaction_ids
        self.assertEqual(line.voucher_move_id, credit_note)
        self.assertEqual(line.voucher_state, "found")
        self.assertFalse(line.voucher_difference)
