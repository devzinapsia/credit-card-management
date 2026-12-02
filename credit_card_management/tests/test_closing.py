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
        # D-T44: one charges line; with no rule, the tax goes into it (noted).
        self.assertEqual(len(charges.invoice_line_ids), 1)
        self.assertEqual(charges.invoice_line_ids.account_id, self.expense)
        self.assertFalse(charges.invoice_line_ids.tax_ids)
        self.assertTrue(statement.message_ids.filtered(lambda m: "taxes without a rule" in (m.body or "")))
        # Idempotent: a second run creates nothing.
        statement.action_create_closing_documents()
        self.assertEqual(statement.closing_move_ids, moves)

    def test_payment_button_and_smart_button(self):
        """D-T49: the button goes away once the documents are paid; a smart
        button opens the statement payments."""
        statement = self._done_statement()
        self.assertTrue(statement.show_register_payment)
        self.assertFalse(statement.statement_payment_count)
        statement.closing_move_ids.action_post()
        statement.action_register_statement_payment()
        self.assertFalse(statement.show_register_payment)
        self.assertEqual(statement.statement_payment_count, 2)
        action = statement.action_open_statement_payments()
        self.assertEqual(self.env["account.payment"].search(action["domain"]), statement.statement_payment_ids)
        # A payment taken back to draft and deleted: the button comes back.
        payment = statement.statement_payment_ids[:1]
        payment.action_draft()
        payment.unlink()
        statement.invalidate_recordset(["show_register_payment", "statement_payment_count"])
        self.assertTrue(statement.show_register_payment)
        self.bank.payment_grouping = "none"
        statement.invalidate_recordset(["show_register_payment"])
        self.assertFalse(statement.show_register_payment)

    def _pay_by_hand(self, documents):
        """A payment registered from the bill itself, not from the statement."""
        return self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=documents.ids,
        ).create({"journal_id": self.bank_journal.id, "group_payment": True})._create_payments()

    def test_payments_made_from_the_bill_count_and_are_deleted(self):
        """D-T50: a payment made by hand from a closing document shows in the
        Payments smart button and is deleted when going back to in process."""
        statement = self._done_statement()
        statement.closing_move_ids.action_post()
        charges = statement.closing_move_ids.filtered(lambda m: m.credit_card_document_kind == "charges")
        manual = self._pay_by_hand(charges)
        statement.invalidate_recordset(["statement_payment_count", "show_register_payment"])
        self.assertEqual(statement.statement_payment_count, 1)
        self.assertFalse(statement.statement_payment_ids, "not registered from the statement")
        action = statement.action_open_statement_payments()
        self.assertEqual(self.env["account.payment"].search(action["domain"]), manual)
        self.assertTrue(statement.show_register_payment, "the consumption documents are still unpaid")
        # A payment still in draft is not reconciled yet: it counts too.
        consumption = statement.closing_move_ids.filtered(lambda m: m.credit_card_document_kind == "consumption")[:1]
        draft = self.env["account.payment"].create({
            "payment_type": "outbound", "partner_type": "supplier", "partner_id": self.bank_partner.id,
            "amount": consumption.amount_total, "currency_id": consumption.currency_id.id,
            "journal_id": self.bank_journal.id, "invoice_ids": [(6, 0, consumption.ids)],
        })
        statement.invalidate_recordset(["statement_payment_count"])
        self.assertEqual(statement.statement_payment_count, 2)
        statement.action_reopen()
        self.assertFalse(draft.exists())
        self.assertFalse(manual.exists())
        self.assertFalse(statement.closing_move_ids)

    def test_back_to_in_process_refused_when_a_payment_pays_other_bills(self):
        statement = self._done_statement()
        statement.closing_move_ids.action_post()
        charges = statement.closing_move_ids.filtered(lambda m: m.credit_card_document_kind == "charges")
        other = self.init_invoice("in_invoice", partner=self.bank_partner, invoice_date="2026-10-08",
                                  amounts=[50.0], taxes=[], currency=charges.currency_id, post=True)
        shared = self._pay_by_hand(charges | other)
        with self.assertRaises(UserError) as error:
            statement.action_reopen()
        self.assertIn("other statements or bills", str(error.exception))
        self.assertTrue(shared.exists())
        self.assertEqual(statement.state, "done")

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

    # ------------------------------------------------------------------
    # VAT and perceptions with printed amounts (D-T42)
    # ------------------------------------------------------------------
    def _tax(self, name, amount, amount_type="percent", account=None):
        return self.env["account.tax"].create({
            "name": name, "amount": amount, "amount_type": amount_type, "type_tax_use": "purchase",
            "invoice_repartition_line_ids": [
                (0, 0, {"repartition_type": "base"}),
                (0, 0, {"repartition_type": "tax", "account_id": (account or self.vat_account).id}),
            ],
            "refund_repartition_line_ids": [
                (0, 0, {"repartition_type": "base"}),
                (0, 0, {"repartition_type": "tax", "account_id": (account or self.vat_account).id}),
            ],
        })

    def _charges_payload(self, vat=20.95, perception=7.5, fee=100.0):
        """PAYLOAD with a printed VAT that differs from 21% of the fee and a
        perception whose base is not the fee (synthetic figures)."""
        payload = copy.deepcopy(PAYLOAD)
        lines = payload["transactions"]
        fee_line = next(l for l in lines if l["line_type"] == "fee")
        vat_line = next(l for l in lines if l["description"] == "DB IVA 21%")
        if fee:
            fee_line["amount"] = fee
        else:
            lines.remove(fee_line)
        vat_line["amount"] = vat
        lines.append(dict(vat_line, description="PERCEP IIBB 2%", amount=perception, notes="Base 375,00"))
        ars_total = 500.0 + 300.0 + (fee or 0.0) + vat + perception
        payload["statement"]["totals"][0]["total_to_pay"] = round(ars_total, 2)
        return payload

    def _set_tax_rules(self):
        self.perc_account = self.env["account.account"].create({
            "name": "Perception suffered", "code": "119993", "account_type": "asset_current",
        })
        self.vat21 = self._tax("VAT 21% test", 21.0)
        self.perception = self._tax("Perception test", 1.0, "fixed", self.perc_account)
        self.brand.charge_rule_ids = [(5, 0, 0),
            (0, 0, {"sequence": 5, "keyword": "PERCEP", "line_type": "tax", "booking": "perception",
                    "tax_id": self.perception.id}),
            (0, 0, {"sequence": 10, "keyword": "IVA", "line_type": "tax", "booking": "vat",
                    "tax_id": self.vat21.id}),
        ]

    def _close(self, payload):
        statement = self._create_statement()
        self._read(statement, payload)
        statement.action_start_process()
        statement.action_done()
        return statement

    def _charges(self, statement):
        return statement.closing_move_ids.filtered(lambda m: m.credit_card_document_kind == "charges")

    def _tax_amounts(self, move):
        return {line.tax_line_id: line.amount_currency for line in move.line_ids if line.tax_line_id}

    def test_vat_and_perceptions_take_the_printed_amounts(self):
        self._set_tax_rules()
        statement = self._close(self._charges_payload())
        charges = self._charges(statement)
        # One document line (the fee) carrying the VAT and the perception.
        self.assertEqual(charges.invoice_line_ids.mapped("name"), ["COMISION MANT DE CTA"])
        self.assertEqual(charges.invoice_line_ids.account_id, self.expense)
        self.assertEqual(charges.invoice_line_ids.tax_ids, self.vat21 | self.perception)
        # Printed amounts, not the computed ones: 21% of 100 is 21.00 and the
        # fixed tax computes 1.00.
        self.assertEqual(self._tax_amounts(charges), {self.vat21: 20.95, self.perception: 7.5})
        self.assertAlmostEqual(charges.amount_total, 128.45)
        self.assertTrue(statement.message_ids.filtered(
            lambda m: "printed amount was booked" in (m.body or "") and "VAT 21% test" in (m.body or "")
        ))
        # They survive a write and the posting.
        charges.write({"ref": "checked"})
        charges.action_post()
        self.assertEqual(self._tax_amounts(charges), {self.vat21: 20.95, self.perception: 7.5})
        self.assertAlmostEqual(charges.amount_total, 128.45)
        tax_line = charges.line_ids.filtered(lambda l: l.tax_line_id == self.perception)
        self.assertEqual(tax_line.account_id, self.perc_account)
        # Idempotent: closing documents are not created twice.
        moves = statement.closing_move_ids
        statement.action_create_closing_documents()
        self.assertEqual(statement.closing_move_ids, moves)

    def test_percent_perception_takes_the_printed_amount(self):
        self._set_tax_rules()
        percent = self._tax("Perception 3% test", 3.0, account=self.perc_account)
        self.brand.charge_rule_ids.filtered(lambda r: r.booking == "perception").tax_id = percent
        statement = self._close(self._charges_payload(perception=11.25))
        self.assertEqual(self._tax_amounts(self._charges(statement))[percent], 11.25)  # 3% of 100 would be 3.00

    def test_taxes_without_a_document_line_are_booked_as_lines(self):
        self._set_tax_rules()
        statement = self._close(self._charges_payload(fee=0.0))
        charges = self._charges(statement)
        self.assertEqual(len(charges.invoice_line_ids), 2)
        self.assertFalse(charges.line_ids.filtered("tax_line_id"))
        # On the accounts of their taxes.
        accounts = {l.name: l.account_id for l in charges.invoice_line_ids}
        self.assertEqual(accounts, {"DB IVA 21%": self.vat_account, "PERCEP IIBB 2%": self.perc_account})
        self.assertAlmostEqual(charges.amount_total, 28.45)
        self.assertTrue(statement.message_ids.filtered(lambda m: "no charges line to carry" in (m.body or "")))

    def test_rule_requirements_per_booking(self):
        Rule = self.env["credit.card.charge.rule"]
        Rule.create({"brand_id": self.brand.id, "keyword": "COMISION", "booking": "line"})  # no tax needed
        with self.assertRaises(ValidationError):
            Rule.create({"brand_id": self.brand.id, "keyword": "IVA", "booking": "vat"})
        with self.assertRaises(ValidationError):
            Rule.create({"brand_id": self.brand.id, "keyword": "PERCEP", "booking": "perception",
                         "tax_id": self._tax("Zero test", 0.0).id})
        rule = Rule.create({"brand_id": self.brand.id, "keyword": "PERCEP", "booking": "perception",
                            "tax_id": self._tax("Perc test", 1.0, "fixed").id})
        self.assertTrue(rule.include_foreign_payment, "included by default")
        self.assertEqual(rule.company_id, self.brand.company_id)

    def test_each_brand_of_a_bank_has_its_own_rules(self):
        """D-T44: a bank with two brands; each statement follows the rules of its brand."""
        self._set_tax_rules()
        amex = self.env["credit.card.brand"].create({
            "bank_id": self.bank.id, "brand": "amex", "liability_account_id": self.liability.id,
        })
        self.assertFalse(amex.charge_rule_ids)
        visa_statement = self._close(self._charges_payload())
        self.assertEqual(self._tax_amounts(self._charges(visa_statement)),
                         {self.vat21: 20.95, self.perception: 7.5})
        # Same PDF, read as Visa (its cards), booked as an Amex statement.
        amex_statement = self._create_statement()
        self._read(amex_statement, self._charges_payload())
        amex_statement.action_start_process()
        amex_statement.sudo().brand_id = amex
        amex_statement.action_done()
        charges = self._charges(amex_statement)
        # No rules in Amex: everything in the charges line, without taxes.
        self.assertEqual(len(charges.invoice_line_ids), 1)
        self.assertFalse(charges.line_ids.filtered("tax_line_id"))
        self.assertAlmostEqual(charges.amount_total, 128.45)

    # ------------------------------------------------------------------
    # Foreign currency part: journal, excluded charges, payments (D-T43)
    # ------------------------------------------------------------------
    def _foreign_journal(self):
        # The test company works in dollars: the "foreign" currency here is ARS.
        return self.env["account.journal"].create({
            "name": "Banco Test ARS", "type": "bank", "code": "BTAR", "currency_id": self.ars.id,
        })

    def test_charge_left_out_only_when_paid_in_foreign_currency(self):
        self.brand.charge_rule_ids = [(0, 0, {
            "keyword": "IVA", "line_type": "tax", "booking": "line", "include_foreign_payment": False,
        })]
        in_local = self._close(PAYLOAD)
        self.assertEqual(in_local.foreign_payment_journal_id, self.bank_journal)
        self.assertFalse(in_local.paid_in_foreign_currency)
        self.assertAlmostEqual(self._charges(in_local).amount_total, 121.0)

        self.bank.foreign_journal_id = self._foreign_journal()
        in_foreign = self._close(PAYLOAD)
        self.assertEqual(in_foreign.foreign_payment_journal_id, self.bank.foreign_journal_id)
        self.assertTrue(in_foreign.paid_in_foreign_currency)
        charges = self._charges(in_foreign)
        self.assertAlmostEqual(charges.amount_total, 100.0)
        self.assertNotIn("DB IVA 21%", charges.invoice_line_ids.name)

    def test_foreign_part_paid_in_local_currency_from_the_same_journal(self):
        statement = self._close(PAYLOAD)
        statement.closing_move_ids.action_post()
        statement.action_register_statement_payment()
        payments = statement.statement_payment_ids
        self.assertEqual(len(payments), 2)
        self.assertEqual(payments.journal_id, self.bank_journal)
        # Both debits in the company currency: the foreign part converted.
        self.assertEqual(payments.currency_id, self.company.currency_id)
        self.assertTrue(all(m.payment_state in ("paid", "in_payment") for m in statement.closing_move_ids))

    def test_foreign_part_paid_with_the_foreign_currency_journal(self):
        foreign_journal = self._foreign_journal()
        self.bank.foreign_journal_id = foreign_journal
        statement = self._close(PAYLOAD)
        statement.closing_move_ids.action_post()
        statement.action_register_statement_payment()
        payments = statement.statement_payment_ids
        self.assertEqual(len(payments), 2)
        local = payments.filtered(lambda p: p.journal_id == self.bank_journal)
        foreign = payments.filtered(lambda p: p.journal_id == foreign_journal)
        self.assertEqual(local.currency_id, self.company.currency_id)
        self.assertEqual(foreign.currency_id, self.ars)
        self.assertAlmostEqual(foreign.amount, 800.0 + 121.0)
        self.assertTrue(all(m.payment_state in ("paid", "in_payment") for m in statement.closing_move_ids))

    def test_mark_done_asks_how_the_foreign_part_is_paid(self):
        foreign_journal = self._foreign_journal()
        self.bank.foreign_journal_id = foreign_journal
        statement = self._create_statement()
        self._read(statement)
        statement.action_start_process()
        action = statement.action_mark_done()
        self.assertEqual(action["res_model"], "credit.card.statement.close.wizard")
        self.assertEqual(statement.state, "in_process")
        wizard = self.env[action["res_model"]].browse(action["res_id"])
        self.assertEqual((wizard.bank_journal_id, wizard.foreign_payment_journal_id),
                         (self.bank_journal, foreign_journal))
        self.assertIn("in dollars", wizard.payment_summary)
        # The user pays the dollars in pesos from the bank journal instead.
        wizard.foreign_payment_journal_id = self.bank_journal
        self.assertIn("Two debits", wizard.payment_summary)
        wizard.action_confirm()
        self.assertEqual(statement.state, "done")
        self.assertEqual(statement.foreign_payment_journal_id, self.bank_journal)
        self.assertTrue(statement.closing_move_ids)
        # Without closing documents there is nothing to choose.
        self.bank.create_closing_documents = False
        other = self._create_statement()
        self._read(other)
        other.action_start_process()
        other.action_mark_done()
        self.assertEqual(other.state, "done")

    def test_foreign_journal_locked_once_documents_exist(self):
        statement = self._create_statement()
        self._read(statement)
        statement.action_start_process()
        statement.action_create_closing_documents()
        with self.assertRaises(ValidationError):
            statement.foreign_payment_journal_id = self._foreign_journal()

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

    def test_unbalanced_totals_message_says_what_and_how_much(self):
        """The closing error names the currency or card, the amounts and the
        difference, and recognizes a deleted payment of the previous statement."""
        statement = self._create_statement()
        self._read(statement)
        statement.action_start_process()
        # The payments were deleted by hand before they went to the totals
        # (zinapsia, 2026-12): the totals lose exactly the previous balance.
        statement.total_ids.sudo().write({"payments": 0.0})
        with self.assertRaises(UserError) as error:
            statement.action_done()
        message = str(error.exception)
        self.assertIn("Totals tab", message)
        self.assertIn("ARS: total to pay printed", message)
        self.assertIn("previous balance", message)
        self.assertIn("difference", message)
        self.assertIn("1,000.00", message)  # the missing ARS payment
        self.assertEqual(message.count("The payment of the previous statement is missing"), 1)
        # A card that does not add up is named with its digits.
        statement.total_ids.sudo().write({"payments": 0.0})
        card_total = statement.card_total_ids.filtered(lambda t: t.card_last_digits == "6811")
        card_total.sudo().amount_reported = 499.0
        message = statement._totals_mismatch_message()
        self.assertIn("Card 6811", message)

    def test_create_documents_button_only_when_it_can_create(self):
        statement = self._create_statement()
        self._read(statement)
        self.assertFalse(statement.show_create_closing_documents, "draft")
        statement.action_start_process()
        self.assertFalse(statement.show_create_closing_documents, "in process: Mark as done creates them")
        self.assertFalse(statement.show_register_payment, "in process: nothing to pay yet")
        statement.action_done()
        self.assertEqual(len(statement.closing_move_ids), 3)
        self.assertFalse(statement.show_create_closing_documents, "done with its documents")
        # Accounting cancels one: the button comes back to create it again.
        charges = statement.closing_move_ids.filtered(lambda m: m.credit_card_document_kind == "charges")
        charges.button_cancel()
        self.assertTrue(statement.show_create_closing_documents)
        statement.action_create_closing_documents()
        self.assertFalse(statement.show_create_closing_documents)
        # Done without documents (closing switched on afterwards): shown.
        statement.action_reopen()
        self.assertFalse(statement.show_create_closing_documents)
        self.bank.create_closing_documents = False
        other = self._create_statement()
        self._read(other)
        other.action_start_process()
        other.action_done()
        self.assertFalse(other.show_create_closing_documents)
        self.bank.create_closing_documents = True
        other.invalidate_recordset(["show_create_closing_documents"])
        self.assertTrue(other.show_create_closing_documents)

    def test_back_to_in_process_deletes_documents_and_payments(self):
        """D-T48: a done statement goes back to in process; its closing
        documents and payments are reset to draft and deleted."""
        statement = self._done_statement()
        statement.closing_move_ids.action_post()
        statement.action_register_statement_payment()
        moves = statement.closing_move_ids
        payments = statement.statement_payment_ids
        self.assertEqual((len(moves), len(payments)), (3, 2))
        with self.assertRaises(AccessError):
            statement.with_user(self.cc_user).action_reopen()
        statement.action_reopen()
        self.assertEqual(statement.state, "in_process")
        self.assertFalse(statement.done_date)
        self.assertFalse(moves.exists())
        self.assertFalse(payments.exists())
        self.assertTrue(statement.message_ids.filtered(lambda m: "back to in process" in (m.body or "")))
        # It can be corrected and done again: the documents are created again.
        statement.action_done()
        self.assertEqual(len(statement.closing_move_ids), 3)

    def test_back_to_in_process_refused_in_a_locked_period(self):
        statement = self._done_statement()
        statement.closing_move_ids.action_post()
        self.company.sudo().fiscalyear_lock_date = statement.closing_date
        with self.assertRaises(UserError) as error:
            statement.action_reopen()
        self.assertIn("locked period", str(error.exception))
        self.assertEqual(statement.state, "done")
        self.assertEqual(len(statement.closing_move_ids.exists()), 3)
        self.assertTrue(all(m.state == "posted" for m in statement.closing_move_ids))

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
