from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged, new_test_user

from .common import CreditCardCommon


@tagged("post_install", "-at_install")
class TestAuthorization(CreditCardCommon):
    """Phase 3: authorization, employee debt, cardholder and approver access."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        su = cls.env(su=True)
        company = [(6, 0, cls.company.ids)]
        cls.jane_user = new_test_user(
            su, login="jane", name="Jane Roe", groups="credit_card_management.group_credit_card_cardholder",
            company_id=cls.company.id, company_ids=company,
        )
        cls.boss_user = new_test_user(
            su, login="boss", name="Boss", groups="credit_card_management.group_credit_card_approver",
            company_id=cls.company.id, company_ids=company,
        )
        cls.emp_jane.sudo().user_id = cls.jane_user
        cls.card_jane.approver_user_ids = cls.boss_user
        cls.statement = cls._create_statement(cls)

    def setUp(self):
        super().setUp()
        self._read(self.statement)
        self.jane_line = self.statement.transaction_ids.filtered(lambda t: t.card_account_id == self.card_jane)
        self.john_lines = self.statement.transaction_ids.filtered(lambda t: t.card_account_id == self.card_john)

    def test_cardholder_sees_only_own_transactions(self):
        lines = self.env["credit.card.transaction"].with_user(self.jane_user).search([])
        self.assertEqual(lines, self.jane_line)
        with self.assertRaises(AccessError):
            self.john_lines[0].with_user(self.jane_user).read(["amount"])
        statements = self.env["credit.card.statement"].with_user(self.jane_user).search([])
        self.assertEqual(statements, self.statement)
        # Cardholders answer voucher requests in the line (D-03).
        self.jane_line.with_user(self.jane_user).message_post(body="Voucher attached")
        with self.assertRaises(AccessError):
            self.jane_line.with_user(self.jane_user).action_authorize()
        with self.assertRaises(AccessError):
            self.jane_line.with_user(self.jane_user).write({"review_reason": "x"})

    def test_approver_authorizes_only_assigned_cards(self):
        visible = self.env["credit.card.transaction"].with_user(self.boss_user).search([])
        self.assertEqual(visible, self.jane_line)
        self.jane_line.with_user(self.boss_user).action_authorize()
        self.assertEqual(self.jane_line.authorization_state, "authorized")
        self.assertEqual(self.jane_line.authorization_user_id, self.boss_user)
        self.assertTrue(self.jane_line.authorization_date)
        with self.assertRaises(AccessError):
            self.john_lines[0].with_user(self.boss_user).action_authorize()

    def test_approver_cannot_authorize_own_card(self):
        self.emp_jane.sudo().user_id = self.boss_user
        self.jane_line.invalidate_recordset()
        with self.assertRaises(AccessError):
            self.jane_line.with_user(self.boss_user).action_authorize()

    def test_user_with_cardholder_group_still_sees_everything(self):
        self.cc_user.group_ids = [(4, self.env.ref("credit_card_management.group_credit_card_cardholder").id)]
        lines = self.env["credit.card.transaction"].with_user(self.cc_user).search(
            [("statement_id", "=", self.statement.id)]
        )
        self.assertEqual(lines, self.statement.transaction_ids)

    def test_default_approver_is_manager(self):
        manager = self.env["hr.employee"].sudo().create({"name": "Manager", "user_id": self.boss_user.id})
        employee = self.env["hr.employee"].sudo().create({"name": "Worker", "parent_id": manager.id})
        journal = self._create_card_journal("Tarjeta de crédito - Visa - Test - Worker (1234)", "TCT9")
        card = self.env["credit.card.account"].create({
            "brand_id": self.brand.id, "journal_id": journal.id, "employee_id": employee.id, "last_digits": "1234",
        })
        self.assertEqual(card.approver_user_ids, self.boss_user)

    def test_uat_11_not_authorized_requires_reason_and_is_tracked(self):
        with self.assertRaises(UserError):
            self.jane_line._set_authorization("not_authorized")
        action = self.jane_line.with_user(self.boss_user).action_not_authorize()
        wizard = Form(self.env["credit.card.authorization.wizard"].with_user(self.boss_user).with_context(action["context"]))
        wizard.reason = "Personal purchase"
        wizard.save().action_confirm()
        self.assertEqual(self.jane_line.authorization_state, "not_authorized")
        self.assertEqual(self.jane_line.authorization_note, "Personal purchase")
        self.assertTrue(self.jane_line.message_ids.filtered(lambda m: "Personal purchase" in (m.body or "")))
        self.assertEqual(self.statement.not_authorized_count, 1)

    def test_uat_11_employee_debt_only_when_configured(self):
        self.jane_line._set_authorization("not_authorized", "Personal")
        with self.assertRaises(UserError):
            self.jane_line.action_create_employee_debt()
        receivable = self.env["account.account"].create({
            "name": "Employees receivable", "code": "119991", "account_type": "asset_receivable", "reconcile": True,
        })
        recovery = self.env["account.account"].create({
            "name": "Recovery", "code": "419991", "account_type": "income_other",
        })
        self.company.write({
            "credit_card_debt_mode": "entry",
            "credit_card_debt_journal_id": self.company_data["default_journal_misc"].id,
            "credit_card_debt_account_id": receivable.id,
            "credit_card_recovery_account_id": recovery.id,
        })
        self.statement.action_create_employee_debts()
        move = self.jane_line.employee_debt_move_id
        self.assertEqual(move.state, "draft")
        debit = move.line_ids.filtered(lambda l: l.debit)
        self.assertEqual(debit.account_id, receivable)
        self.assertEqual(debit.partner_id, self.emp_jane.work_contact_id)
        self.assertAlmostEqual(debit.debit, self.jane_line.amount)
        # Idempotent
        self.jane_line.action_create_employee_debt()
        self.assertEqual(self.jane_line.employee_debt_move_id, move)
        # Authorized again: the draft debt disappears.
        self.jane_line._set_authorization("authorized")
        self.assertFalse(self.jane_line.employee_debt_move_id)
        self.assertFalse(move.exists())
        # Posted debt: reversed, never modified.
        self.company.credit_card_debt_auto_post = True
        self.jane_line._set_authorization("not_authorized", "Personal again")
        self.jane_line.action_create_employee_debt()
        posted = self.jane_line.employee_debt_move_id
        self.assertEqual(posted.state, "posted")
        self.jane_line._set_authorization("pending")
        self.assertEqual(posted.state, "posted")
        self.assertTrue(self.jane_line.employee_debt_reversal_id)
        self.assertEqual(self.jane_line.employee_debt_reversal_id.reversed_entry_id, posted)

    def test_close_requires_authorization(self):
        self.env["ir.config_parameter"].sudo().set_param("credit_card_management.close_requires_authorization", "1")
        self.statement.action_start_process()
        with self.assertRaises(UserError):
            self.statement.action_done()
        self.statement.action_authorize_pending()
        self.assertFalse(self.statement.authorization_pending_count)
        self.statement.action_done()
        self.assertEqual(self.statement.state, "done")
        with self.assertRaises(UserError):
            self.jane_line._set_authorization("not_authorized", "late")
