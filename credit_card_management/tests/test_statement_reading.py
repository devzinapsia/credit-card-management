import copy
import json
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from ..services.ai import ReaderError
from .common import FAKE_KEY, PAYLOAD, CreditCardCommon, FakeReader, make_pdf


@tagged("post_install", "-at_install")
class TestStatementReading(CreditCardCommon):

    def test_uat_01_create_statement_draft_with_pdf(self):
        statement = self._create_statement()
        self.assertEqual(statement.state, "draft")
        self.assertEqual(statement.reading_status, "pending")
        self.assertEqual(statement.name, "TEST/VISA/2026-10")
        self.assertEqual(statement.bank_journal_id, self.bank_journal)
        self.assertTrue(statement.attachment_id)
        self.assertEqual(statement.attachment_id.res_model, "credit.card.statement")
        self.assertEqual(statement.attachment_id.res_id, statement.id)
        self.assertTrue(statement.attachment_id.raw.content.startswith(b"%PDF"))
        self.assertEqual(len(statement.pdf_sha256), 64)

    def test_uat_01_wizard_rejects_non_pdf(self):
        with self.assertRaises(UserError):
            self._create_statement(pdf=b"not a pdf")

    def test_statement_name_bank_brand_month(self):
        """<BANK>/<BRAND>/<YYYY-MM>; -2 only for a second statement of the month (D-T31)."""
        first = self._create_statement()
        self.assertEqual(first.name, "TEST/VISA/2026-10")
        # A new brand of the bank does not change the numbering.
        cabal = self.env["credit.card.brand"].create({"bank_id": self.bank.id, "brand": "cabal"})
        self.assertEqual(self._create_statement().name, "TEST/VISA/2026-10-2")
        self.assertEqual(self._create_statement().name, "TEST/VISA/2026-10-3")
        other_brand = self._create_statement()
        other_brand.brand_id = cabal
        self.assertEqual(other_brand.name, "TEST/CABAL/2026-10")
        self.assertEqual(first.name, "TEST/VISA/2026-10")

    def test_renumber_existing_statements(self):
        """The migration renames every statement, done ones included."""
        done = self._create_statement()
        self._read(done)
        done.action_start_process()
        done.action_done()
        second = self._create_statement()
        # Numbers given by the previous versions.
        done.sudo().with_context(credit_card_allow_done_write=True).write({"name": "TEST/2026-10"})
        second.sudo().write({"name": "TEST/2026-10"})
        self.env["credit.card.statement"]._renumber_statements()
        self.assertEqual((done.name, second.name), ("TEST/VISA/2026-10", "TEST/VISA/2026-10-2"))
        self.assertEqual(done.state, "done")

    def test_uat_02_read_multi_card_multi_currency(self):
        statement = self._create_statement()
        reader = self._read(statement)
        self.assertEqual(reader.calls, 1)
        self.assertEqual(statement.reading_status, "done", statement.reading_message)
        lines = statement.transaction_ids
        self.assertEqual(len(lines), 6)  # the two payments go to the totals (D-T40)
        self.assertEqual(set(lines.mapped("currency_id.name")), {"ARS", "USD"})
        self.assertEqual(len(lines.filtered(lambda t: t.card_account_id == self.card_john)), 3)
        self.assertEqual(len(lines.filtered(lambda t: t.card_account_id == self.card_jane)), 1)
        self.assertEqual(lines.filtered(lambda t: t.card_account_id == self.card_jane).employee_id, self.emp_jane)
        installment = lines.filtered(lambda t: t.line_type == "installment")
        self.assertEqual((installment.installment_number, installment.installment_total), (2, 6))
        self.assertEqual(installment.installment_label, "2/6")
        # Two identical lines are kept as two transactions (ordinal in the key).
        self.assertEqual(len(lines.filtered(lambda t: t.description == "CLOUD STORAGE")), 2)
        self.assertTrue(statement.totals_balanced)
        self.assertEqual(len(statement.total_ids), 2)
        self.assertEqual(len(statement.card_total_ids), 3)
        # UAT-12: a later installment without its previous one is left for review.
        self.assertEqual(lines.filtered("needs_review"), installment)
        self.assertEqual(installment.voucher_state, "to_review")
        self.assertIn("previous installment was not found", installment.control_message)
        # Grid grouped by physical card (FRD 4.4).
        groups = self.env["credit.card.transaction"]._read_group(
            [("statement_id", "=", statement.id)], ["card_account_id"], ["__count"],
        )
        self.assertEqual({card: count for card, count in groups},
                         {self.card_jane: 1, self.card_john: 3, self.env["credit.card.account"]: 2})
        log = statement.ai_log_ids
        self.assertEqual(len(log), 1)
        self.assertEqual(log.status, "success")
        self.assertEqual(log.transaction_count, 6)
        self.assertEqual(log.created_count, 6)
        self.assertEqual(log.page_count, 1)
        self.assertTrue(log.response_attachment_id)

    def test_uat_02_ambiguous_data_flagged(self):
        payload = copy.deepcopy(PAYLOAD)
        payload["transactions"][2]["card_last_digits"] = "9999"
        payload["transactions"][2]["holder_name"] = "SOMEBODY ELSE"
        payload["transactions"][3]["confidence"] = 0.4
        payload["transactions"][4]["date"] = "12/09/2026"
        statement = self._create_statement()
        self._read(statement, payload)
        self.assertEqual(statement.reading_status, "needs_review")
        unknown = statement.transaction_ids.filtered(lambda t: t.extracted_card_digits == "9999")
        self.assertFalse(unknown.card_account_id)
        self.assertTrue(unknown.needs_review)
        self.assertIn("Card not identified", unknown.ai_review_reason)
        low = statement.transaction_ids.filtered(lambda t: t.line_type == "installment")
        self.assertIn("Low AI confidence", low.ai_review_reason)
        bad_date = statement.transaction_ids.filtered(lambda t: t.description == "CLOUD STORAGE" and not t.date)
        self.assertTrue(bad_date.needs_review)
        self.assertEqual(statement.unidentified_count, 1)
        self.assertFalse(statement.totals_balanced)  # card 9999 is not in the printed subtotals

    def test_uat_02_unbalanced_totals_need_review(self):
        payload = copy.deepcopy(PAYLOAD)
        payload["statement"]["totals"][0]["total_to_pay"] = 999.0
        statement = self._create_statement()
        self._read(statement, payload)
        self.assertEqual(statement.reading_status, "needs_review")
        self.assertIn("Totals do not match", statement.reading_message)
        self.assertFalse(statement.totals_balanced)

    def test_uat_03_provider_error_logged_without_secret(self):
        statement = self._create_statement()
        self.env["credit.card.ai.service"]._set_api_key("claude", FAKE_KEY)
        error = ReaderError("auth", "Authentication failed for key %s" % FAKE_KEY, 401)
        self._read(statement, error=error)
        self.assertEqual(statement.reading_status, "error")
        self.assertFalse(statement.transaction_ids)
        log = statement.ai_log_ids
        self.assertEqual(log.status, "error")
        self.assertNotIn(FAKE_KEY, log.error_message)
        self.assertNotIn(FAKE_KEY, statement.reading_message)
        for message in statement.message_ids:
            self.assertNotIn(FAKE_KEY, message.body or "")

    def test_uat_03_invalid_response_no_lines(self):
        statement = self._create_statement()
        self._read(statement, {"something": "else"})
        self.assertEqual(statement.reading_status, "error")
        self.assertEqual(statement.ai_log_ids.status, "invalid_response")
        self.assertFalse(statement.transaction_ids)
        # The raw answer is kept for audit even when it is invalid.
        self.assertTrue(statement.ai_log_ids.response_attachment_id)

    def test_uat_03_error_after_partial_work_rolls_back_lines(self):
        statement = self._create_statement()

        def boom(_self, data, currencies):
            raise ValueError("unexpected")

        with patch.object(self.registry["credit.card.statement"], "_store_totals", boom), \
                mute_logger("odoo.addons.credit_card_management.models.credit_card_statement"):
            self._read(statement)
        # Lines were created before the failure; the savepoint removed them.
        self.assertEqual(statement.reading_status, "error")
        self.assertFalse(statement.transaction_ids)
        self.assertEqual(statement.ai_log_ids.status, "error")

    def test_uat_03_unreadable_pdf_and_limits(self):
        statement = self._create_statement(pdf=b"%PDF-1.4 broken")
        with mute_logger("pypdf._reader", "PyPDF2._reader", "odoo.tools.pdf"):
            reader = self._read(statement)
        self.assertEqual(reader.calls, 0)
        self.assertEqual(statement.reading_status, "error")
        self.env["ir.config_parameter"].sudo().set_str("credit_card_management.ai_max_pages", "1")
        statement2 = self._create_statement(pdf=make_pdf(pages=3))
        reader = self._read(statement2)
        self.assertEqual(reader.calls, 0)
        self.assertIn("pages", statement2.reading_message)

    def test_uat_03_retry_after_error(self):
        statement = self._create_statement()
        self._read(statement, error=ReaderError("temporary", "Overloaded", 529))
        self.assertEqual(statement.reading_status, "error")
        self._read(statement)
        self.assertEqual(statement.reading_status, "done")
        self.assertEqual(len(statement.transaction_ids), 6)
        self.assertEqual(len(statement.ai_log_ids), 2)

    def test_uat_04_start_process_without_mail(self):
        statement = self._create_statement()
        with self.assertRaises(UserError):
            statement.action_start_process()
        self._read(statement)
        mails_before = self.env["mail.mail"].search_count([])
        statement.action_start_process()
        self.assertEqual(statement.state, "in_process")
        self.assertEqual(self.env["mail.mail"].search_count([]), mails_before)
        with self.assertRaises(UserError):
            statement.action_read_pdf()  # re-reading the PDF is a draft action
        statement.action_back_to_draft()
        self.assertEqual(statement.state, "draft")

    def test_uat_15_reread_same_pdf_no_duplicates_keeps_manual(self):
        statement = self._create_statement()
        self._read(statement)
        payment = statement.transaction_ids.filtered(lambda t: t.description == "COMISION MANT DE CTA")
        jane_line = statement.transaction_ids.filtered(lambda t: t.card_account_id == self.card_jane)
        # Manual decisions
        payment.write({"card_account_id": self.card_john.id, "review_reason": "Checked by treasury"})
        jane_line.write({"needs_review": True, "review_reason": "Ask for the voucher"})
        ids_before = set(statement.transaction_ids.ids)

        self._read(statement)
        self.assertEqual(set(statement.transaction_ids.ids), ids_before)
        log = statement.ai_log_ids.sorted("id")[-1]
        self.assertEqual((log.created_count, log.updated_count, log.missing_count), (0, 0, 0))
        self.assertEqual(payment.card_account_id, self.card_john)
        self.assertTrue(payment.card_manually_set)
        self.assertEqual(payment.review_reason, "Checked by treasury")
        self.assertTrue(jane_line.needs_review)
        self.assertEqual(jane_line.review_reason, "Ask for the voucher")

    def test_uat_15_reread_with_changes(self):
        statement = self._create_statement()
        self._read(statement)
        manual = statement.transaction_ids.filtered(lambda t: t.description == "TIENDA TEST")
        manual.write({"card_account_id": self.card_jane.id})
        payload = copy.deepcopy(PAYLOAD)
        removed = payload["transactions"].pop(6)  # account fee no longer read
        payload["transactions"][3]["confidence"] = 0.97  # same line, new AI value
        payload["transactions"].append(dict(removed, description="NEW LINE", amount=7.0))
        self._read(statement, payload)
        lines = statement.transaction_ids
        self.assertEqual(len(lines), 7)
        missing = lines.filtered(lambda t: not t.in_last_reading)
        self.assertEqual(missing.description, "COMISION MANT DE CTA")
        self.assertTrue(missing.needs_review)
        self.assertEqual(manual.confidence, 0.97)
        self.assertEqual(manual.card_account_id, self.card_jane, "manual card kept")

    def test_uat_15_reread_shifted_lines_keep_manual_review(self):
        payload = copy.deepcopy(PAYLOAD)
        payload["transactions"][2]["card_last_digits"] = "9999"  # unknown card
        payload["transactions"][2]["confidence"] = 0.3
        statement = self._create_statement()
        self._read(statement, payload)
        line = statement.transaction_ids.filtered(lambda t: t.extracted_card_digits == "9999")
        self.assertTrue(line.needs_review)
        line.write({"card_account_id": self.card_jane.id, "review_reason": "Jane's new card, voucher requested"})
        line.action_mark_reviewed()
        # New reading with a line inserted on top: every sequence shifts.
        payload["transactions"].insert(0, dict(payload["transactions"][6], description="NEW FEE", amount=3.0))
        self._read(statement, payload)
        self.assertEqual(line.sequence, 2)  # payments are not lines (D-T40)
        self.assertFalse(line.needs_review, "a manual review survives a shifted reading")
        self.assertEqual(line.review_reason, "Jane's new card, voucher requested")
        self.assertEqual(line.card_account_id, self.card_jane)
        self.assertNotIn("Card not identified", line.ai_review_reason or "")
        self.assertIn("Low AI confidence", line.ai_review_reason)
        others = statement.transaction_ids.filtered(
            lambda t: t.description not in ("NEW FEE",) and t != line and t.line_type != "installment"
        )
        self.assertFalse(others.filtered("needs_review"))

    def test_pdf_filename_masked(self):
        statement = self.env["credit.card.statement"].create({
            "brand_id": self.brand.id, "description": "x", "bank_journal_id": self.bank_journal.id,
            "date_from": "2026-09-11", "date_to": "2026-10-08", "closing_date": "2026-10-08",
            "due_date": "2026-10-19",
        })
        statement._set_pdf(make_pdf(), "Resumen Cuenta 1234567890123456 - Del 2026-08-26.pdf")
        self.assertNotIn("1234567890123456", statement.attachment_id.name)
        # The Documents bridge renames the PDF (AAAA_MM_DD_Resumen_Tarjeta_...).
        if "Resumen_Tarjeta" not in statement.attachment_id.name:
            self.assertIn("3456", statement.attachment_id.name)

    def test_stale_reading_ends_in_error_without_resending(self):
        statement = self._create_statement()
        statement.action_read_pdf()
        reader = FakeReader(PAYLOAD)
        # Simulate a worker killed during the provider call.
        log = self.env["credit.card.ai.log"].sudo().create({
            "statement_id": statement.id, "status": "running",
            "date_start": "2026-01-01 00:00:00",
        })
        statement.sudo().reading_status = "processing"
        with self.fake_ai(reader):
            self.env["credit.card.statement"]._cron_read_queued_statements()
        self.assertEqual(reader.calls, 0)
        self.assertEqual(statement.reading_status, "error")
        self.assertEqual(log.status, "error")

    def test_uat_15_reread_with_other_merchant_spelling(self):
        statement = self._create_statement()
        self._read(statement)
        ids_before = set(statement.transaction_ids.ids)
        payload = copy.deepcopy(PAYLOAD)
        payload["transactions"][2]["description"] = "AUTOPISTAS TEST SA"
        payload["transactions"][3]["description"] = "TIENDA  TEST*"
        self._read(statement, payload)
        log = statement.ai_log_ids.sorted("id")[-1]
        self.assertEqual(log.created_count, 0)
        self.assertEqual(log.updated_count, 2)
        self.assertEqual(set(statement.transaction_ids.ids), ids_before)
        self.assertTrue(statement.transaction_ids.filtered(lambda t: t.description == "AUTOPISTAS TEST SA"))

    def test_done_statement_name_is_frozen(self):
        statement = self._create_statement()
        self._read(statement)
        statement.action_start_process()
        statement.action_done()
        self.assertEqual(statement.name, "TEST/VISA/2026-10")
        self.bank.code = "OTHER"
        self.env.flush_all()
        self.assertEqual(statement.name, "TEST/VISA/2026-10")
        draft = self._create_statement()
        self.assertEqual(draft.name, "OTHER/VISA/2026-10-2")

    def test_same_digits_told_apart_by_holder(self):
        twin_journal = self._create_card_journal("Tarjeta de crédito - Visa - Test - Max Twin (6811)", "TCT8")
        emp_twin = self.env["hr.employee"].sudo().create({"name": "TWIN, MAX"})
        twin = self.env["credit.card.account"].create({
            "brand_id": self.brand.id, "journal_id": twin_journal.id, "employee_id": emp_twin.id,
            "last_digits": "6811", "holder_name": "MAX TWIN",
        })
        Card = self.env["credit.card.account"]
        self.assertEqual(Card._match_card_account(self.brand, "6811", "ROE JANE"), (self.card_jane, "matched"))
        self.assertEqual(Card._match_card_account(self.brand, "6811", "MAX TWIN"), (twin, "matched"))
        self.assertEqual(Card._match_card_account(self.brand, "6811", None)[1], "ambiguous")

    def test_uat_16_close_without_rights_blocked(self):
        statement = self._create_statement()
        self._read(statement)
        statement.action_start_process()
        with self.assertRaises(AccessError), \
                mute_logger("odoo.addons.credit_card_management.models.credit_card_statement"):
            statement.with_user(self.plain_user).action_done()
        self.assertEqual(statement.state, "in_process")

    def test_close_requires_identified_cards(self):
        payload = copy.deepcopy(PAYLOAD)
        payload["transactions"][2]["card_last_digits"] = "9999"
        statement = self._create_statement()
        self._read(statement, payload)
        statement.action_start_process()
        with self.assertRaises(UserError):
            statement.with_user(self.cc_user).action_done()
        line = statement.transaction_ids.filtered(lambda t: t.extracted_card_digits == "9999")
        line.with_user(self.cc_user).card_account_id = self.card_jane
        statement.with_user(self.cc_user).action_done()
        self.assertEqual(statement.state, "done")
        self.assertEqual(statement.done_by_id, self.cc_user)

    def test_done_statement_is_read_only(self):
        statement = self._create_statement()
        self._read(statement)
        statement.action_start_process()
        statement.action_done()
        with self.assertRaises(UserError):
            statement.description = "changed"
        with self.assertRaises(UserError):
            statement.transaction_ids[0].review_reason = "changed"
        with self.assertRaises(UserError):
            statement.unlink()
        with self.assertRaises(UserError):
            statement.transaction_ids.unlink()
        with self.assertRaises(UserError):
            self.env["credit.card.transaction"].create({
                "statement_id": statement.id, "currency_id": self.ars.id, "amount": 1, "key": "x",
            })
        statement.message_post(body="Chatter still works")

    def test_user_flow_with_user_rights(self):
        statement = self._create_statement(env=self.env(user=self.cc_user))
        self.assertEqual(statement.env.user, self.cc_user)
        statement.action_read_pdf()
        with self.fake_ai(FakeReader(PAYLOAD)):
            self.env["credit.card.statement"]._cron_read_queued_statements()
        self.assertEqual(statement.reading_status, "done")
        self.assertEqual(statement.ai_log_ids.user_id, self.cc_user)
        lines = self.env["credit.card.transaction"].with_user(self.cc_user).search([("statement_id", "=", statement.id)])
        self.assertEqual(len(lines), 6)
        raw = json.loads(lines[0].raw_item)
        self.assertIn("amount", raw)


@tagged("post_install", "-at_install")
class TestTransactionGrid(CreditCardCommon):
    """Consumos grid: amount in company currency and deletion (D-T35, D-T36)."""

    def test_amount_in_company_currency_at_closing_rate(self):
        company_currency = self.company.currency_id
        foreign = self.ars if company_currency != self.ars else self.usd
        Rate = self.env["res.currency.rate"]
        Rate.search([("currency_id", "=", foreign.id), ("company_id", "in", [self.company.id, False])]).unlink()
        Rate.create({"currency_id": foreign.id, "name": "2026-10-01", "rate": 4.0, "company_id": self.company.id})
        Rate.create({"currency_id": foreign.id, "name": "2026-10-20", "rate": 8.0, "company_id": self.company.id})
        statement = self._create_statement()
        self._read(statement)
        lines = statement.transaction_ids
        foreign_line = lines.filtered(lambda l: l.currency_id == foreign and l.amount > 0)[:1]
        # Closing 2026-10-08: the last rate on or before it is the one of 2026-10-01.
        self.assertAlmostEqual(foreign_line.amount_company_currency, foreign_line.amount / 4.0, places=2)
        own_line = lines.filtered(lambda l: l.currency_id == company_currency)[:1]
        self.assertEqual(own_line.amount_company_currency, own_line.amount)
        self.assertEqual(foreign_line.company_currency_id, company_currency)

    def test_delete_transactions_by_role_and_state(self):
        statement = self._create_statement()
        self._read(statement)
        lines = statement.transaction_ids.sorted("id")
        # Draft: any credit card user.
        lines[0].with_user(self.cc_user).unlink()
        statement.action_start_process()
        # In process: administrators only, recorded in the chatter.
        with self.assertRaises(AccessError):
            lines[1].with_user(self.cc_user).unlink()
        with self.assertRaises(AccessError):
            # Browsed again: "lines" still holds the line deleted above.
            lines.browse(lines[1].id).with_user(self.plain_user).unlink()
        description = lines[1].description
        lines[1].with_user(self.cc_manager).unlink()
        self.assertTrue(statement.message_ids.filtered(lambda m: "Transactions deleted by" in (m.body or "")
                                                       and description in (m.body or "")))
        # A line with a claim is kept.
        lines[2].sudo().claim_state = "open"
        with self.assertRaises(UserError):
            lines[2].with_user(self.cc_manager).unlink()
        statement.action_done()
        with self.assertRaises(UserError):
            lines[3].with_user(self.cc_manager).unlink()


class TestPreviousStatementPayments(CreditCardCommon):
    """Payments and adjustments of the previous statement are not lines (D-T40)."""

    def _old_payment_line(self, statement, amount=-1000.0):
        return self.env["credit.card.transaction"].sudo().create({
            "statement_id": statement.id, "key": "old-payment", "sequence": 99, "date": "2026-09-21",
            "description": "SU PAGO EN PESOS", "line_type": "payment", "amount": amount,
            "currency_id": self.ars.id, "in_last_reading": True,
        })

    def test_payments_are_kept_in_the_totals_not_in_the_grid(self):
        statement = self._create_statement()
        self._read(statement)
        self.assertFalse(statement.transaction_ids.filtered(lambda t: t.line_type == "payment"))
        self.assertNotIn("SU PAGO EN PESOS", statement.transaction_ids.mapped("description"))
        totals = {total.currency_id.name: total for total in statement.total_ids}
        self.assertEqual((totals["ARS"].previous_balance, totals["ARS"].payments), (1000.0, -1000.0))
        self.assertEqual(totals["USD"].payments, -5.0)
        self.assertTrue(statement.totals_balanced)
        self.assertEqual(statement.ai_log_ids.transaction_count, 6)

    def test_reread_removes_payment_lines_of_an_earlier_reading(self):
        statement = self._create_statement()
        self._read(statement)
        old = self._old_payment_line(statement)
        self._read(statement)
        self.assertFalse(old.exists())
        self.assertFalse(statement.transaction_ids.filtered(lambda t: not t.in_last_reading))
        self.assertTrue(statement.totals_balanced)
        self.assertTrue(statement.message_ids.filtered(
            lambda m: "Payments of the previous statement removed" in (m.body or "")
        ))

    def test_migration_moves_payment_lines_to_the_totals(self):
        statement = self._create_statement()
        self._read(statement)
        statement.action_start_process()
        ars_total = statement.total_ids.filtered(lambda t: t.currency_id == self.ars)
        ars_total.sudo().payments = 0.0
        old = self._old_payment_line(statement)
        self.assertTrue(ars_total.is_balanced)
        statement._move_payment_lines_to_totals()
        self.assertFalse(old.exists())
        self.assertEqual(ars_total.payments, -1000.0)
        self.assertTrue(statement.totals_balanced)


class TestStatementTotalsAndCount(CreditCardCommon):
    """Transactions button, list column and total to pay (D-T41)."""

    def test_transactions_button_counts_only_card_transactions(self):
        statement = self._create_statement()
        self._read(statement)
        # 6 lines: 4 of the cards and the account fee and tax (bank charges).
        self.assertEqual(len(statement.transaction_ids), 6)
        self.assertEqual(statement.transaction_count, 4)
        action = statement.action_open_card_transactions()
        lines = self.env["credit.card.transaction"].search(action["domain"])
        self.assertEqual(len(lines), 4)
        self.assertFalse(lines.filtered(lambda t: t.line_type in ("fee", "tax", "interest", "payment")))
        # A card line whose holder is unknown still counts; a tax printed
        # under a card does not.
        fee = statement.transaction_ids.filtered(lambda t: t.line_type == "fee")
        fee.sudo().extracted_card_digits = "6811"
        unknown = statement.transaction_ids.filtered(lambda t: t.description == "AUTOPISTA TEST")
        unknown.sudo().write({"card_account_id": False, "extracted_card_digits": "9999"})
        self.assertEqual(statement.transaction_count, 4)
        self.assertIn(unknown, self.env["credit.card.transaction"].search(action["domain"]))

    def test_total_to_pay_local_and_foreign(self):
        statement = self._create_statement()
        self._read(statement)
        printed = {"ARS": 921.0, "USD": 3.98}
        local = statement.company_id.currency_id
        self.assertEqual(statement.amount_to_pay, printed.get(local.name, 0.0))
        foreign = "USD" if local.name != "USD" else "ARS"
        self.assertEqual(statement.foreign_currency_id.name, foreign)
        self.assertEqual(statement.amount_to_pay_foreign, printed[foreign])
        # Dashboard: the last statement of the brand.
        self.brand.invalidate_recordset()
        self.assertEqual(self.brand.last_statement_id, statement)
        self.assertEqual(self.brand.last_amount_to_pay, statement.amount_to_pay)
        self.assertEqual(self.brand.last_amount_to_pay_foreign, statement.amount_to_pay_foreign)


class TestDeletionKeepsTotals(CreditCardCommon):
    """Deleting transactions keeps the totals right (D-T46)."""

    def _old_payment(self, statement):
        # A payment of the previous statement read as a transaction (before
        # 19.0.1.9.0 the reading brought them to the grid).
        return self.env["credit.card.transaction"].sudo().create({
            "statement_id": statement.id, "key": "old-payment", "sequence": 99, "date": "2026-09-21",
            "description": "SU PAGO EN PESOS", "line_type": "other", "amount": -1000.0,
            "currency_id": self.ars.id, "in_last_reading": True,
        })

    def test_deleted_line_of_the_printed_total_goes_to_payments(self):
        statement = self._create_statement()
        self._read(statement)
        ars_total = statement.total_ids.filtered(lambda t: t.currency_id == self.ars)
        ars_total.sudo().payments = 0.0
        line = self._old_payment(statement)
        self.assertTrue(statement.totals_balanced)
        line.with_user(self.cc_user).unlink()
        self.assertEqual(ars_total.payments, -1000.0)
        self.assertTrue(statement.totals_balanced)
        self.assertTrue(statement.message_ids.filtered(
            lambda m: "went to Payments and adjustments" in (m.body or "")
        ))

    def test_deleted_line_read_twice_leaves_the_totals(self):
        statement = self._create_statement()
        self._read(statement)
        fee = statement.transaction_ids.filtered(lambda t: t.line_type == "fee")
        twice = fee.sudo().copy({"key": "fee-twice", "in_last_reading": True})
        self.assertFalse(statement.totals_balanced)
        payments = statement.total_ids.mapped("payments")
        twice.with_user(self.cc_user).unlink()
        self.assertEqual(statement.total_ids.mapped("payments"), payments)
        self.assertTrue(statement.totals_balanced)

    def test_restore_deleted_payments_from_the_ai_answer(self):
        statement = self._create_statement()
        self._read(statement)
        statement.action_start_process()
        # As in zinapsia: payment lines deleted before they reached the totals.
        statement.total_ids.sudo().write({"payments": 0.0})
        self.assertFalse(statement.totals_balanced)
        statement._restore_deleted_payments()
        amounts = {t.currency_id.name: t.payments for t in statement.total_ids}
        self.assertEqual(amounts, {"ARS": -1000.0, "USD": -5.0})
        self.assertTrue(statement.totals_balanced)
        self.assertTrue(statement.message_ids.filtered(lambda m: "restored in the totals" in (m.body or "")))
        # Idempotent, and never touches a total that already has its payments.
        statement._restore_deleted_payments()
        self.assertEqual({t.currency_id.name: t.payments for t in statement.total_ids}, amounts)

