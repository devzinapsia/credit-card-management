import json
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import BinaryBytes

from .common import PAYLOAD, CreditCardCommon, FakeReader, make_pdf


@tagged("post_install", "-at_install")
class TestStatementWizard(CreditCardCommon):
    """"New card statement": dates read from the PDF, missing ones asked after reading."""

    def _wizard(self):
        return self.env["credit.card.statement.create.wizard"].create({
            "brand_id": self.brand.id,
            "bank_journal_id": self.bank_journal.id,
            "pdf_file": BinaryBytes(make_pdf()),
            "pdf_filename": "statement.pdf",
        })

    def _payload(self, **header):
        payload = json.loads(json.dumps(PAYLOAD))
        payload["statement"].update(header)
        return payload

    def _create_and_read(self, payload=None, error=None):
        wizard = self._wizard()
        action = wizard.action_create_and_read()
        self.assertEqual(action["tag"], "credit_card_statement_reading")
        statement = self.env["credit.card.statement"].browse(action["params"]["statement_id"])
        self.assertEqual(statement.reading_status, "queued")
        reader = FakeReader(payload if payload is not None else PAYLOAD, error)
        with self.fake_ai(reader):
            self.env["credit.card.statement"]._cron_read_queued_statements()
        return wizard, statement, reader

    def test_dates_are_read_from_the_pdf(self):
        wizard, statement, _reader = self._create_and_read()
        self.assertEqual(statement.closing_date, date(2026, 10, 8))
        self.assertEqual(statement.due_date, date(2026, 10, 19))
        self.assertEqual((statement.date_from, statement.date_to), (date(2026, 9, 11), date(2026, 10, 8)))
        self.assertIn("10/2026", statement.description)
        self.assertTrue(statement.name.endswith("/2026-10"))
        self.assertEqual(statement.get_reading_progress(), {"reading_status": statement.reading_status, "finished": True})
        action = statement.action_after_reading(origin="wizard", wizard_id=wizard.id)
        self.assertEqual((action["res_model"], action["res_id"]), ("credit.card.statement", statement.id))
        self.assertEqual(statement.action_after_reading(origin="form")["tag"], "soft_reload")

    def test_missing_dates_are_asked_in_the_same_wizard(self):
        # Neither due date nor previous closing in the PDF, no previous statement.
        wizard, statement, _reader = self._create_and_read(self._payload(due_date=None, previous_closing_date=None))
        self.assertEqual(statement.closing_date, date(2026, 10, 8))
        self.assertFalse(statement.due_date)
        self.assertFalse(statement.date_from)
        self.assertIn("Could not read from the PDF", statement.reading_message)
        action = statement.action_after_reading(origin="wizard", wizard_id=wizard.id)
        self.assertEqual((action["res_model"], action["res_id"]), (wizard._name, wizard.id))
        self.assertEqual((wizard.step, wizard.statement_id), ("complete", statement))
        self.assertEqual(wizard.closing_date, date(2026, 10, 8))
        with self.assertRaises(UserError):
            wizard.action_confirm_dates()
        with self.assertRaises(UserError):
            statement.action_start_process()
        # A period that leaves the October lines out flags them.
        wizard.write({"due_date": date(2026, 10, 19), "date_from": date(2026, 9, 25), "date_to": date(2026, 10, 8)})
        action = wizard.action_confirm_dates()
        self.assertEqual(action["res_id"], statement.id)
        self.assertEqual(statement.due_date, date(2026, 10, 19))
        self.assertIn("10/2026", statement.description)
        early = statement.transaction_ids.filtered(
            lambda l: l.date and l.date < date(2026, 9, 25) and l.line_type not in ("installment", "payment")
        )
        self.assertTrue(early)
        self.assertTrue(all(early.mapped("needs_review")))
        self.assertTrue(all("outside the statement period" in l.ai_review_reason for l in early))
        statement.action_start_process()
        self.assertEqual(statement.state, "in_process")

    def test_period_starts_after_the_previous_statement(self):
        previous = self._create_statement()  # closing 2026-10-08 in the helper
        previous.closing_date = date(2026, 9, 12)
        previous.date_to = date(2026, 9, 12)
        _wizard, statement, _reader = self._create_and_read(self._payload(previous_closing_date=None))
        self.assertEqual(statement.date_from, date(2026, 9, 13))

    def test_dates_entered_are_never_overwritten(self):
        statement = self._create_statement()  # dates entered by hand
        self._read(statement, self._payload(closing_date="2026-10-09"))
        self.assertEqual(statement.closing_date, date(2026, 10, 8))
        self.assertIn("differs from the one entered", statement.reading_message)

    def test_reading_error_still_lets_enter_the_dates(self):
        from ..services.ai import ReaderError

        wizard, statement, _reader = self._create_and_read(error=ReaderError("auth", "Invalid API key."))
        self.assertEqual(statement.reading_status, "error")
        action = statement.action_after_reading(origin="wizard", wizard_id=wizard.id)
        self.assertEqual(action["res_id"], wizard.id)
        self.assertEqual(wizard.reading_status, "error")

    def test_whole_flow_as_a_treasury_user(self):
        """The real role (credit card user only), not an administrator."""
        user_env = self.env(user=self.cc_user)
        wizard = user_env["credit.card.statement.create.wizard"].create({
            "brand_id": self.brand.id,
            "bank_journal_id": self.bank_journal.id,
            "pdf_file": BinaryBytes(make_pdf()),
            "pdf_filename": "statement.pdf",
        })
        action = wizard.action_create_and_read()
        statement = user_env["credit.card.statement"].browse(action["params"]["statement_id"])
        with self.fake_ai(FakeReader(self._payload(due_date=None))):
            self.env["credit.card.statement"]._cron_read_queued_statements()
        self.env.invalidate_all()
        self.assertTrue(statement.get_reading_progress()["finished"])
        action = statement.action_after_reading(origin="wizard", wizard_id=wizard.id)
        self.assertEqual(action["res_id"], wizard.id)
        wizard.due_date = date(2026, 10, 19)
        wizard.action_confirm_dates()
        self.assertEqual(statement.due_date, date(2026, 10, 19))
        action = statement.action_read_pdf()
        self.assertEqual(action["params"]["origin"], "form")
        statement.sudo().reading_status = "done"
        statement.action_start_process()
        self.assertEqual(statement.state, "in_process")

    def test_voucher_search_shows_the_vendor(self):
        views = self.env["account.move"].with_context(
            list_view_ref="credit_card_management.credit_card_voucher_move_view_list",
        ).get_views([(False, "list")])
        arch = views["views"]["list"]["arch"]
        self.assertIn('name="partner_id"', arch)

    def test_the_ai_only_receives_the_pdf(self):
        """Nothing from the database reaches the AI: only the PDF, fixed
        instructions (plus the brand reading notes) and the schema."""
        self.brand.ai_instructions = "Lines appear before the card subtotal."
        _wizard, statement, reader = self._create_and_read()
        pdf_bytes, prompt, _schema = reader.args
        self.assertEqual(pdf_bytes, statement.attachment_id.raw.content)
        self.assertIn("Lines appear before the card subtotal.", prompt)
        for value in (self.emp_jane.name, self.emp_john.name, self.card_jane.holder_name, self.company.name,
                      self.bank_journal.name, self.brand.name, self.card_jane.journal_id.name):
            if value:
                self.assertNotIn(value, prompt)
