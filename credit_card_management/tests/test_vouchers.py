from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import CreditCardCommon


def _line(digits, holder, day, description, amount, currency, line_type="purchase"):
    return {
        "card_last_digits": digits, "holder_name": holder, "date": day, "description": description,
        "reference": None, "line_type": line_type, "amount": amount, "currency": currency,
        "converted_amount": None, "converted_currency": None, "installment_number": None,
        "installment_total": None, "confidence": 0.95, "notes": None,
    }


@tagged("post_install", "-at_install")
class TestVouchers(CreditCardCommon):
    """Phase 2: voucher matching, payment control, requests and payments."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cur = cls.company.currency_id.name
        cls.toll = cls.env["res.partner"].create({"name": "AUTOPISTA TEST SA", "supplier_rank": 1})
        cls.shop = cls.env["res.partner"].create({"name": "TIENDA TEST SRL", "supplier_rank": 1})
        cls.books = cls.env["res.partner"].create({"name": "LIBRERIA CENTRAL", "supplier_rank": 1})
        cls.other_a = cls.env["res.partner"].create({"name": "ALFA SA", "supplier_rank": 1})
        cls.other_b = cls.env["res.partner"].create({"name": "BETA SA", "supplier_rank": 1})
        cls.emp_jane.sudo().work_contact_id.email = "jane@example.com"
        cls.emp_john.sudo().work_contact_id.email = False
        cls.bill_toll = cls._bill(cls.toll, "2026-09-19", 500.0)
        cls.bill_shop = cls._bill(cls.shop, "2026-09-15", 300.0)
        cls.bill_books = cls._bill(cls.books, "2026-09-17", 120.0)
        cls.bill_a = cls._bill(cls.other_a, "2026-09-26", 50.0)
        cls.bill_b = cls._bill(cls.other_b, "2026-09-26", 50.0)
        cls.pay_toll = cls._pay(cls.bill_toll, cls.journal_jane, "2026-09-20")
        cls.pay_shop = cls._pay(cls.bill_shop, cls.company_data["default_journal_bank"], "2026-09-15")
        lines = [
            _line("6811", "ROE JANE", "2026-09-20", "AUTOPISTA TEST", 500.0, cls.cur),
            _line("6829", "DOE JOHN", "2026-09-15", "TIENDA TEST", 300.0, cls.cur),
            _line("6829", "DOE JOHN", "2026-09-18", "LIBRERIA CENTRAL", 120.0, cls.cur),
            _line("6811", "ROE JANE", "2026-09-25", "SIN COMPROBANTE", 77.0, cls.cur),
            _line("6811", "ROE JANE", "2026-09-26", "DOBLE GAMMA", 50.0, cls.cur),
        ]
        cls.payload = {
            "statement": {
                "bank_name": "Test", "card_brand": "VISA", "closing_date": "2026-10-08",
                "due_date": "2026-10-19", "previous_closing_date": None,
                "totals": [{"currency": cls.cur, "previous_balance": 0.0,
                            "total_to_pay": sum(l["amount"] for l in lines)}],
            },
            "cards": [],
            "transactions": lines,
        }

    @classmethod
    def _bill(cls, partner, day, amount):
        return cls.init_invoice("in_invoice", partner=partner, invoice_date=day, amounts=[amount], taxes=[], post=True)

    @classmethod
    def _pay(cls, bill, journal, day):
        wizard = cls.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=bill.ids,
        ).create({"journal_id": journal.id, "payment_date": day})
        return wizard._create_payments()

    def _statement(self):
        statement = self._create_statement()
        self._read(statement, self.payload)
        return statement

    def _line_of(self, statement, description):
        return statement.transaction_ids.filtered(lambda t: t.description == description)

    def test_uat_05_08_voucher_found_paid_with_card_journal(self):
        statement = self._statement()
        line = self._line_of(statement, "AUTOPISTA TEST")
        self.assertEqual(line.voucher_move_id, self.bill_toll)
        self.assertEqual((line.voucher_state, line.voucher_match), ("found", "auto"))
        self.assertEqual(line.payment_state, "ok_journal")
        self.assertIn(self.pay_toll, line.payment_ids)
        self.assertFalse(line.voucher_difference)

    def test_uat_09_paid_with_wrong_journal_is_reported_not_changed(self):
        statement = self._statement()
        line = self._line_of(statement, "TIENDA TEST")
        self.assertEqual(line.voucher_move_id, self.bill_shop)
        self.assertEqual(line.payment_state, "wrong_journal")
        self.assertTrue(line.needs_review)
        self.assertIn("not changed", line.control_message)
        self.assertEqual(self.pay_shop.journal_id, self.company_data["default_journal_bank"])
        self.assertIn(self.pay_shop.state, ("in_process", "paid"))
        self.assertEqual(statement.wrong_journal_count, 1)

    def test_uat_06_no_voucher_and_ambiguous(self):
        statement = self._statement()
        missing = self._line_of(statement, "SIN COMPROBANTE")
        self.assertEqual(missing.voucher_state, "not_found")
        double = self._line_of(statement, "DOBLE GAMMA")
        self.assertEqual(double.voucher_state, "to_review")
        self.assertEqual(double.voucher_candidate_ids, self.bill_a | self.bill_b)
        self.assertFalse(double.voucher_move_id)

    def test_suggest_only_when_auto_link_disabled(self):
        self.env["ir.config_parameter"].sudo().set_param("credit_card_management.voucher_auto_link", "0")
        statement = self._statement()
        books = self._line_of(statement, "LIBRERIA CENTRAL")
        self.assertEqual((books.voucher_state, books.voucher_match), ("to_review", "suggested"))
        self.assertEqual(books.voucher_candidate_ids, self.bill_books)

    def test_uat_07_new_voucher_then_reprocess_keeps_manual(self):
        statement = self._statement()
        statement.action_start_process()
        missing = self._line_of(statement, "SIN COMPROBANTE")
        double = self._line_of(statement, "DOBLE GAMMA")
        double.voucher_move_id = self.bill_b  # manual decision
        self.assertEqual((double.voucher_match, double.voucher_state), ("manual", "found"))
        new_bill = self._bill(self.other_a, "2026-09-24", 77.0)
        ids_before = set(statement.transaction_ids.ids)
        statement.action_reprocess()
        self.assertEqual(missing.voucher_move_id, new_bill)
        self.assertEqual(double.voucher_move_id, self.bill_b)
        self.assertEqual(double.voucher_match, "manual")
        self.assertEqual(set(statement.transaction_ids.ids), ids_before)

    def test_uat_15_reprocess_twice_changes_nothing(self):
        statement = self._statement()
        statement.action_reprocess()
        snapshot = [(l.id, l.voucher_move_id.id, l.voucher_state, l.payment_state, l.write_date)
                    for l in statement.transaction_ids]
        statement.action_reprocess()
        self.assertEqual(snapshot, [(l.id, l.voucher_move_id.id, l.voucher_state, l.payment_state, l.write_date)
                                    for l in statement.transaction_ids])

    def test_voucher_not_used_twice(self):
        statement = self._statement()
        second = self._create_statement()
        self._read(second, self.payload)
        self.assertFalse(self._line_of(second, "AUTOPISTA TEST").voucher_move_id)

    def test_manual_voucher_difference(self):
        statement = self._statement()
        missing = self._line_of(statement, "SIN COMPROBANTE")
        missing.voucher_move_id = self.bill_a  # 50 instead of 77
        self.assertAlmostEqual(missing.voucher_difference, 27.0)
        self.assertIn("Difference", missing.control_message)

    def test_uat_10_generate_payment_only_when_enabled(self):
        statement = self._statement()
        statement.action_start_process()
        books = self._line_of(statement, "LIBRERIA CENTRAL")
        self.assertEqual(books.payment_state, "pending")
        with self.assertRaises(UserError):
            statement.action_generate_payments()
        self.env["ir.config_parameter"].sudo().set_param("credit_card_management.payment_generation", "1")
        with self.assertRaises(AccessError):
            statement.with_user(self.cc_user).action_generate_payments()
        statement.action_generate_payments()
        payment = books.generated_payment_id
        self.assertTrue(payment)
        self.assertEqual(payment.journal_id, self.journal_john)
        self.assertEqual(books.payment_state, "generated")
        self.assertIn(self.bill_books.payment_state, ("paid", "in_payment"))
        # The wrong journal payment is never replaced.
        shop = self._line_of(statement, "TIENDA TEST")
        self.assertFalse(shop.generated_payment_id)
        self.assertEqual(shop.payment_state, "wrong_journal")
        # Running it again creates nothing more, and says why.
        count = self.env["account.payment"].search_count([])
        result = statement.action_generate_payments()
        self.assertEqual(self.env["account.payment"].search_count([]), count)
        message = result["params"]["message"]
        self.assertIn("No payment was generated.", message)
        self.assertIn("already paid", message)
        self.assertIn("without linked voucher", message)
        self.assertEqual(result["params"]["type"], "warning")

    def _delete_payment(self, payment):
        payment.action_draft()
        payment.unlink()

    def test_generate_payment_after_the_payment_was_deleted(self):
        """User test in zinapsia: delete the card payment of a linked bill,
        then Generate payments must create it again."""
        self.env["ir.config_parameter"].sudo().set_param("credit_card_management.payment_generation", "1")
        statement = self._statement()
        statement.action_start_process()
        toll = self._line_of(statement, "AUTOPISTA TEST")
        self.assertEqual((toll.voucher_move_id, toll.payment_state), (self.bill_toll, "ok_journal"))
        self._delete_payment(self.pay_toll)
        result = statement.action_generate_payments()
        self.assertEqual(result["tag"], "display_notification")
        self.assertIn("2 payment(s) generated", result["params"]["message"])  # also LIBRERIA CENTRAL
        self.assertIn(toll.generated_payment_id.name, result["params"]["message"])
        self.assertEqual(toll.voucher_move_id, self.bill_toll)
        self.assertTrue(toll.generated_payment_id)
        self.assertEqual(toll.payment_state, "generated")

    def test_generate_payment_bill_booked_before_the_period(self):
        """The bill was found through its card payment (booked before the
        period); once the payment is deleted the link must not be lost."""
        self.env["ir.config_parameter"].sudo().set_param("credit_card_management.payment_generation", "1")
        shop = self.env["res.partner"].create({"name": "SERVICIO PREVIO SA", "supplier_rank": 1})
        bill = self.init_invoice("in_invoice", partner=shop, invoice_date="2026-09-01", amounts=[61.5], taxes=[], post=True)
        payment = self._pay(bill, self.journal_jane, "2026-09-15")
        statement = self._with_lines(_line("6811", "ROE JANE", "2026-09-20", "SERVICIO DEB AUT", 61.5, self.cur, "direct_debit"))
        statement.action_start_process()
        line = self._line_of(statement, "SERVICIO DEB AUT")
        self.assertEqual((line.voucher_move_id, line.payment_state), (bill, "ok_journal"))
        self._delete_payment(payment)
        statement.action_generate_payments()
        self.assertEqual(line.voucher_move_id, bill)
        self.assertEqual(line.payment_state, "generated")

    def test_identical_bills_told_apart_by_card_journal(self):
        """Two equal bills of one vendor in a foreign currency, each paid in local currency with its card."""
        eur = self.setup_other_currency("EUR")
        vendor = self.env["res.partner"].create({"name": "ANTHROPIC TEST PBC", "supplier_rank": 1})
        bills = {}
        for key, journal, day in (("jane", self.journal_jane, "2026-09-21"), ("john", self.journal_john, "2026-09-23")):
            bill = self.init_invoice("in_invoice", partner=vendor, invoice_date=day, amounts=[20.0], taxes=[],
                                     currency=eur, post=True)
            self.env["account.payment.register"].with_context(active_model="account.move", active_ids=bill.ids).create({
                "journal_id": journal.id, "payment_date": day, "currency_id": self.company.currency_id.id,
            })._create_payments()
            bills[key] = bill
        lines = [
            _line("6811", "ROE JANE", "2026-09-22", "ANTHROPIC CLAUDE", 20.0, "EUR"),
            _line("6829", "DOE JOHN", "2026-09-23", "ANTHROPIC CLAUDE", 20.0, "EUR"),
        ]
        payload = dict(self.payload, transactions=lines, statement=dict(
            self.payload["statement"], totals=[{"currency": "EUR", "previous_balance": 0.0, "total_to_pay": 40.0}],
        ))
        statement = self._create_statement()
        self._read(statement, payload)
        for key, card in (("jane", self.card_jane), ("john", self.card_john)):
            line = statement.transaction_ids.filtered(lambda l: l.card_account_id == card)
            self.assertEqual(line.voucher_move_id, bills[key], key)
            self.assertEqual((line.voucher_state, line.payment_state), ("found", "ok_journal"), key)
            self.assertFalse(line.needs_review, key)

    def test_resolved_voucher_clears_the_review_flag(self):
        statement = self._statement()
        statement.action_start_process()
        double = self._line_of(statement, "DOBLE GAMMA")
        self.assertTrue(double.needs_review)
        # Reprocessing finds a single voucher: the line is fine.
        self.bill_b.button_draft()
        self.bill_b.button_cancel()
        statement.action_reprocess()
        self.assertEqual((double.voucher_move_id, double.voucher_state), (self.bill_a, "found"))
        self.assertFalse(double.needs_review)

    def test_manual_voucher_clears_the_review_flag_unless_other_reason(self):
        statement = self._statement()
        double = self._line_of(statement, "DOBLE GAMMA")
        double.voucher_move_id = self.bill_b
        self.assertFalse(double.needs_review)
        # A line with a reading reason stays flagged.
        double.voucher_move_id = False
        double.with_context(credit_card_from_matching=True).write({"voucher_state": "to_review", "needs_review": True})
        double.sudo().with_context(credit_card_from_reading=True).write({"ai_review_reason": "Low AI confidence."})
        double.voucher_move_id = self.bill_a
        self.assertTrue(double.needs_review)

    def test_controller_who_is_a_holder_gets_the_email(self):
        self.env["ir.config_parameter"].sudo().set_param("credit_card_management.voucher_request_on_process", "1")
        self.cc_user.partner_id.email = "card.user@example.com"
        self.emp_jane.sudo().user_id = self.cc_user
        self.emp_jane.sudo().work_contact_id = self.cc_user.partner_id
        statement = self._statement()
        before = statement.message_ids
        statement.with_user(self.cc_user).action_start_process()
        request = (statement.message_ids - before).filtered(lambda m: self.cc_user.partner_id in m.partner_ids)
        self.assertEqual(len(request), 1)
        notified = self.env["mail.notification"].sudo().search([("mail_message_id", "=", request.id)])
        self.assertIn(self.cc_user.partner_id, notified.res_partner_id)

    def test_uat_06_voucher_request_email(self):
        statement = self._statement()
        statement.action_start_process()
        messages_before = statement.message_ids
        statement.action_send_voucher_requests()
        new = statement.message_ids - messages_before
        request = new.filtered(lambda m: self.emp_jane.work_contact_id in m.partner_ids)
        self.assertEqual(len(request), 1)
        self.assertIn("SIN COMPROBANTE", request.body)
        self.assertIn("DOBLE GAMMA", request.body)
        self.assertNotIn("AUTOPISTA TEST", request.body)
        self.assertNotIn("fa-", request.body)
        self.assertNotIn("data:image/svg", request.body)
        # John has every voucher: nothing is sent to him.
        self.assertFalse(new.filtered(lambda m: self.emp_john.work_contact_id in m.partner_ids))
        self.assertEqual(self._line_of(statement, "SIN COMPROBANTE").voucher_request_count, 1)
        # Without a work email the request is reported, not sent.
        self.emp_jane.sudo().work_contact_id.email = False
        before = statement.message_ids
        statement.action_send_voucher_requests()
        self.assertTrue((statement.message_ids - before).filtered(lambda m: "no work email" in (m.body or "")))
        self.assertEqual(self._line_of(statement, "SIN COMPROBANTE").voucher_request_count, 1)

    def test_request_asks_every_voucher_the_closing_needs(self):
        """Direct debits, installments and refunds are asked like purchases."""
        payload = dict(self.payload, transactions=self.payload["transactions"] + [
            _line("6811", "ROE JANE", "2026-09-27", "MOVISTAR TEST DEB AUT", 40.0, self.cur, "direct_debit"),
            dict(_line("6811", "ROE JANE", "2026-09-28", "CUOTA TEST", 30.0, self.cur, "installment"),
                 installment_number=1, installment_total=3),
            _line("6811", "ROE JANE", "2026-09-29", "DEVOLUCION TEST", -20.0, self.cur, "refund"),
        ])
        statement = self._create_statement()
        self._read(statement, payload)
        statement.action_start_process()
        before = statement.message_ids
        statement.action_send_voucher_requests()
        request = (statement.message_ids - before).filtered(lambda m: self.emp_jane.work_contact_id in m.partner_ids)
        self.assertEqual(len(request), 1)
        for description in ("SIN COMPROBANTE", "MOVISTAR TEST DEB AUT", "CUOTA TEST", "DEVOLUCION TEST"):
            self.assertIn(description, request.body)
        # Exactly the lines the closing rule "all vouchers found" waits for.
        closing_pending = statement.transaction_ids.filtered(
            lambda l: l._needs_voucher() and l.voucher_state != "found"
        )
        self.assertEqual(statement._voucher_request_lines(), closing_pending)
        self.assertEqual(self._line_of(statement, "MOVISTAR TEST DEB AUT").voucher_request_count, 1)

    def _with_lines(self, *extra):
        payload = dict(self.payload, transactions=self.payload["transactions"] + list(extra))
        statement = self._create_statement()
        self._read(statement, payload)
        return statement

    def test_payment_in_the_period_found_before_the_charge(self):
        """A bill paid with the card journal 19 days before the bank charges it
        (direct debit) is found: payments in the statement period, bills by
        accounting date in the period, no merchant/vendor word needed (D-T32)."""
        phone = self.env["res.partner"].create({"name": "TELEFONICA TEST SA", "supplier_rank": 1})
        bill = self.init_invoice("in_invoice", partner=phone, invoice_date="2026-09-05", amounts=[143.61], taxes=[])
        bill.date = date(2026, 9, 12)
        bill.action_post()
        payment = self._pay(bill, self.journal_jane, "2026-09-12")
        statement = self._with_lines(
            _line("6811", "ROE JANE", "2026-10-01", "MOVISTAR DA TEST", 143.61, self.cur, "direct_debit"),
        )
        line = self._line_of(statement, "MOVISTAR DA TEST")
        self.assertEqual((statement.date_from, statement.date_to), (date(2026, 9, 11), date(2026, 10, 8)))
        self.assertEqual((line.voucher_move_id, line.voucher_state), (bill, "found"))
        self.assertEqual(line.payment_state, "ok_journal")
        self.assertIn(payment, line.payment_ids)

    def test_voucher_outside_the_period_is_not_searched(self):
        bill = self.init_invoice("in_invoice", partner=self.books, invoice_date="2026-09-08", amounts=[88.88], taxes=[])
        bill.action_post()
        self._pay(bill, self.journal_jane, "2026-09-08")
        statement = self._with_lines(_line("6811", "ROE JANE", "2026-09-12", "LIBRERIA FUERA", 88.88, self.cur))
        line = self._line_of(statement, "LIBRERIA FUERA")
        self.assertFalse(line.voucher_move_id)
        self.assertEqual(line.voucher_state, "not_found")

    def test_voucher_used_in_a_previous_statement_cannot_be_chosen(self):
        previous = self._statement()
        self.assertEqual(self._line_of(previous, "AUTOPISTA TEST").voucher_move_id, self.bill_toll)
        current = self._statement()
        line = self._line_of(current, "AUTOPISTA TEST")
        self.assertFalse(line.voucher_move_id, "the automatic search skips used vouchers")
        with self.assertRaises(ValidationError):
            line.voucher_move_id = self.bill_toll
        free_bill = self._bill(self.toll, "2026-09-20", 500.0)
        line.voucher_move_id = free_bill
        self.assertEqual(line.voucher_match, "manual")

    def test_request_text_and_reply_creates_activity(self):
        """Email text with card and period, and a reply by email creates an
        activity for the user who sent the request (D-T39)."""
        statement = self._statement()
        statement.action_start_process()
        before = statement.message_ids
        statement.with_user(self.cc_user).action_send_voucher_requests()
        request = (statement.message_ids - before).filtered(lambda m: self.emp_jane.work_contact_id in m.partner_ids)
        self.assertIn("Hello, ROE, JANE. Please answer this email before", request.body)
        self.assertIn("your card TEST-VISA-6811 of the period 2026-10", request.body)
        self.assertNotIn("My transactions", request.body)
        self.assertEqual(statement.voucher_request_user_id, self.cc_user)
        self.assertFalse(statement.activity_ids, "sending the request creates no activity")
        raw = (
            "Return-Path: <jane@example.com>\n"
            "From: Jane Roe <jane@example.com>\n"
            "To: catchall@example.com\n"
            "Subject: Re: Vouchers pending\n"
            "Message-ID: <reply-vouchers-1@example.com>\n"
            "In-Reply-To: %(ref)s\n"
            "References: %(ref)s\n"
            "Date: Tue, 01 Dec 2026 10:00:00 +0000\n"
            "MIME-Version: 1.0\n"
            "Content-Type: text/plain; charset=utf-8\n\n"
            "Adjunto los comprobantes.\n"
        ) % {"ref": request.message_id}
        # The mail gateway processes incoming mail as superuser.
        self.env["mail.thread"].sudo().message_process("credit.card.statement", raw)
        activity = statement.activity_ids
        self.assertEqual(len(activity), 1)
        self.assertEqual(activity.user_id, self.cc_user)
        self.assertEqual(activity.summary, "Vouchers received by email")
        self.assertIn("jane@example.com", activity.note)
        self.assertTrue(statement.message_ids.filtered(lambda m: "Adjunto los comprobantes" in (m.body or "")))

    def test_uat_04_request_on_process_setting(self):
        self.env["ir.config_parameter"].sudo().set_param("credit_card_management.voucher_request_on_process", "1")
        statement = self._statement()
        before = statement.message_ids
        statement.action_start_process()
        self.assertTrue((statement.message_ids - before).filtered(
            lambda m: self.emp_jane.work_contact_id in m.partner_ids
        ))

    def test_done_statement_cannot_be_reprocessed(self):
        statement = self._statement()
        statement.action_start_process()
        statement.action_done()
        with self.assertRaises(UserError):
            statement.action_reprocess()
