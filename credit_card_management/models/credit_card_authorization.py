from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .credit_card_transaction import CARD_LINE_TYPES


class ResCompany(models.Model):
    _inherit = "res.company"

    # Employee debt for not authorized transactions (FRD 5.6, 6.4; D-06 open)
    credit_card_debt_mode = fields.Selection(
        [("none", "Only report"), ("entry", "Journal entry")],
        string="Employee debt", default="none", required=True,
        help="What to do with the transactions the company does not authorize. "
             "'Only report' keeps them flagged; 'Journal entry' creates the employee receivable.",
    )
    credit_card_debt_journal_id = fields.Many2one(
        "account.journal", string="Employee debt journal",
        domain="[('type', '=', 'general'), ('company_id', '=', id)]",
    )
    credit_card_debt_account_id = fields.Many2one(
        "account.account", string="Employee receivable account",
        help="Debit: what the employee owes the company.",
    )
    credit_card_recovery_account_id = fields.Many2one(
        "account.account", string="Recovery account",
        help="Credit: account defined by accounting for the recovery of the consumption.",
    )
    credit_card_debt_auto_post = fields.Boolean(
        string="Post employee debts", help="Post the entries; otherwise they stay in draft for accounting.",
    )


class CreditCardAccount(models.Model):
    _inherit = "credit.card.account"

    approver_user_ids = fields.Many2many(
        "res.users", "credit_card_account_approver_rel", "card_id", "user_id", string="Approvers",
        help="Users who authorize the transactions of this card. By default, the user of the cardholder's manager.",
    )

    @api.onchange("employee_id")
    def _onchange_employee_approvers(self):
        if self.employee_id and not self.approver_user_ids:
            manager_user = self.employee_id.sudo().parent_id.user_id
            if manager_user:
                self.approver_user_ids = manager_user

    @api.model_create_multi
    def create(self, vals_list):
        cards = super().create(vals_list)
        for card in cards.filtered(lambda c: not c.approver_user_ids):
            manager_user = card.employee_id.sudo().parent_id.user_id
            if manager_user:
                card.approver_user_ids = manager_user
        return cards


class CreditCardTransaction(models.Model):
    """Authorization of each transaction and employee debt (FRD 5.6, UAT-11)."""

    _inherit = "credit.card.transaction"
    # Cardholders answer voucher requests and attach vouchers in the chatter
    # with read access only (D-03: channel still to be defined).
    _mail_post_access = "read"

    can_authorize = fields.Boolean(
        string="Can authorize", compute="_compute_can_authorize", search="_search_can_authorize",
    )
    approver_user_ids = fields.Many2many(
        "res.users", "credit_card_transaction_approver_rel", "transaction_id", "user_id",
        string="Approvers", compute="_compute_approver_user_ids", store=True,
    )
    authorization_user_id = fields.Many2one("res.users", string="Decided by", readonly=True, copy=False)
    authorization_date = fields.Datetime(string="Decided on", readonly=True, copy=False)
    authorization_note = fields.Text(string="Authorization reason", readonly=True, copy=False)
    employee_debt_move_id = fields.Many2one(
        "account.move", string="Employee debt", readonly=True, copy=False, index="btree_not_null",
    )
    employee_debt_reversal_id = fields.Many2one(
        "account.move", string="Employee debt reversal", readonly=True, copy=False,
    )

    @api.depends("card_account_id.approver_user_ids")
    def _compute_approver_user_ids(self):
        for line in self:
            line.approver_user_ids = line.card_account_id.approver_user_ids

    @api.depends_context("uid")
    def _compute_can_authorize(self):
        is_user = self.env.user.has_group("credit_card_management.group_credit_card_user")
        for line in self:
            line.can_authorize = is_user or (
                self.env.user in line.approver_user_ids and line.user_id != self.env.user
            )

    def _search_can_authorize(self, operator, value):
        """"To authorize" queue (D-T33).

        Credit card users (treasury) may authorize any transaction, their
        own included (D-S01, user's decision): every line. Approvers: the
        cards where they are approvers, never their own transactions. The
        record rules still apply on top of this domain.
        """
        # Odoo 19 normalizes ('can_authorize', '=', True) to ('in', {True}).
        if operator not in ("in", "not in"):
            return NotImplemented
        if True in value and False in value:
            return [("id", "!=", False)] if operator == "in" else [("id", "=", False)]
        if self.env.user.has_group("credit_card_management.group_credit_card_user"):
            domain = [("id", "!=", False)]
        else:
            domain = ["&", ("approver_user_ids", "in", [self.env.uid]), ("user_id", "!=", self.env.uid)]
        positive = (True in value) == (operator == "in")
        return domain if positive else ["!"] + domain

    def _needs_authorization(self):
        self.ensure_one()
        return self.in_last_reading and self.line_type in CARD_LINE_TYPES

    def _check_can_authorize(self):
        user = self.env.user
        is_user = user.has_group("credit_card_management.group_credit_card_user")
        for line in self:
            if line.statement_state == "done":
                raise UserError(_("The statement is done: authorizations can no longer change."))
            if is_user:
                continue
            if not user.has_group("credit_card_management.group_credit_card_approver") \
                    or user not in line.approver_user_ids:
                raise AccessError(_("You are not an approver of the card of %s.", line.description))
            if line.user_id == user:
                raise AccessError(_("You cannot authorize your own transactions."))

    def _set_authorization(self, state, note=False):
        self._check_can_authorize()
        if state == "not_authorized" and not note:
            raise UserError(_("Write the reason why the transaction is not authorized."))
        for line in self:
            previous = line.authorization_state
            # Approvers only read transactions: the change is done as
            # superuser after the rights check above, and logged.
            line.sudo().with_context(credit_card_from_matching=True).write({
                "authorization_state": state,
                "authorization_user_id": self.env.user.id,
                "authorization_date": fields.Datetime.now(),
                "authorization_note": note or False,
            })
            line.sudo().message_post(body=_(
                "Authorization: %(previous)s → %(new)s by %(user)s. %(note)s",
                previous=dict(line._fields["authorization_state"].selection)[previous],
                new=dict(line._fields["authorization_state"].selection)[state],
                user=self.env.user.name, note=note or "",
            ))
            if previous == "not_authorized" and state != "not_authorized":
                line.sudo()._cancel_employee_debt()

    def action_authorize(self):
        self._set_authorization("authorized")
        return True

    def action_reset_authorization(self):
        self._set_authorization("pending")
        return True

    def action_not_authorize(self):
        """Ask the reason in a wizard (FRD 5.6)."""
        return {
            "type": "ir.actions.act_window",
            "name": _("Not authorized"),
            "res_model": "credit.card.authorization.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_transaction_ids": [Command.set(self.ids)]},
        }

    # ------------------------------------------------------------------
    # Employee debt (D-06: document still to be defined by the customer)
    # ------------------------------------------------------------------
    def _employee_debt_vals(self):
        """Hook: values of the employee debt entry of a not authorized line."""
        self.ensure_one()
        company = self.company_id
        partner = self.employee_id.sudo().work_contact_id
        amount_currency = self.amount
        balance = self.currency_id._convert(
            amount_currency, company.currency_id, company, self.statement_id.closing_date,
        )
        label = _("Not authorized: %(line)s (%(statement)s)", line=self.description, statement=self.statement_id.name)
        foreign = self.currency_id != company.currency_id
        return {
            "move_type": "entry",
            "journal_id": company.credit_card_debt_journal_id.id,
            "date": self.statement_id.closing_date,
            "ref": label,
            "line_ids": [
                Command.create({
                    "name": label, "account_id": company.credit_card_debt_account_id.id,
                    "partner_id": partner.id, "debit": balance if balance > 0 else 0.0,
                    "credit": -balance if balance < 0 else 0.0,
                    "currency_id": self.currency_id.id,
                    "amount_currency": amount_currency if foreign else balance,
                }),
                Command.create({
                    "name": label, "account_id": company.credit_card_recovery_account_id.id,
                    "partner_id": partner.id, "debit": -balance if balance < 0 else 0.0,
                    "credit": balance if balance > 0 else 0.0,
                    "currency_id": self.currency_id.id,
                    "amount_currency": -amount_currency if foreign else -balance,
                }),
            ],
        }

    def _create_employee_debt(self):
        moves = self.env["account.move"]
        for line in self:
            company = line.company_id
            if line.authorization_state != "not_authorized" or line.employee_debt_move_id:
                continue
            if company.credit_card_debt_mode != "entry":
                raise UserError(_("Employee debts are only reported: choose 'Journal entry' in the settings to create them."))
            if not (company.credit_card_debt_journal_id and company.credit_card_debt_account_id
                    and company.credit_card_recovery_account_id):
                raise UserError(_("Set the employee debt journal and accounts in the settings."))
            if not line.employee_id:
                raise UserError(_("The transaction %s has no cardholder.", line.description))
            move = self.env["account.move"].sudo().create(line._employee_debt_vals())
            if company.credit_card_debt_auto_post:
                move.action_post()
            line.sudo().with_context(credit_card_from_matching=True).write({"employee_debt_move_id": move.id})
            line.sudo().message_post(body=_("Employee debt %s created.", move.name or move.ref))
            moves |= move
        return moves

    def _cancel_employee_debt(self):
        """Undo the debt when a line is authorized again: never edit a posted entry."""
        for line in self.filtered("employee_debt_move_id"):
            move = line.employee_debt_move_id
            if move.state == "draft":
                line.with_context(credit_card_from_matching=True).write({"employee_debt_move_id": False})
                move.unlink()
                line.message_post(body=_("Draft employee debt deleted."))
            elif move.state == "posted" and not line.employee_debt_reversal_id:
                reversal = move._reverse_moves([{
                    "date": fields.Date.context_today(line),
                    "ref": _("Reversal of %s: transaction authorized", move.name),
                }], cancel=True)
                line.with_context(credit_card_from_matching=True).write({"employee_debt_reversal_id": reversal.id})
                line.message_post(body=_("Employee debt %(move)s reversed by %(reversal)s.",
                                         move=move.name, reversal=reversal.name))

    def action_create_employee_debt(self):
        if not self.env.user.has_group("credit_card_management.group_credit_card_user"):
            raise AccessError(_("Only credit card users can create employee debts."))
        if self.statement_id.filtered(lambda s: s.state == "done"):
            raise UserError(_("The statement is done."))
        self._create_employee_debt()
        return True


class CreditCardStatement(models.Model):
    _inherit = "credit.card.statement"

    authorization_pending_count = fields.Integer(
        string="Authorization pending", compute="_compute_authorization_counts",
    )
    not_authorized_count = fields.Integer(string="Not authorized", compute="_compute_authorization_counts")
    employee_debt_count = fields.Integer(string="Employee debts", compute="_compute_authorization_counts")

    @api.depends("transaction_ids.authorization_state", "transaction_ids.employee_debt_move_id")
    def _compute_authorization_counts(self):
        for statement in self:
            lines = statement.transaction_ids.filtered(lambda l: l._needs_authorization())
            statement.authorization_pending_count = len(lines.filtered(lambda l: l.authorization_state == "pending"))
            refused = lines.filtered(lambda l: l.authorization_state == "not_authorized")
            statement.not_authorized_count = len(refused)
            statement.employee_debt_count = len(refused.filtered("employee_debt_move_id"))

    def action_create_employee_debts(self):
        lines = self.transaction_ids.filtered(
            lambda l: l.authorization_state == "not_authorized" and not l.employee_debt_move_id
        )
        if not lines:
            raise UserError(_("There is no not authorized transaction without employee debt."))
        lines.action_create_employee_debt()
        return True

    def action_authorize_pending(self):
        """Authorize every pending line the user may authorize."""
        lines = self.transaction_ids.filtered(
            lambda l: l._needs_authorization() and l.authorization_state == "pending"
        )
        lines._set_authorization("authorized")
        return True

    def action_open_employee_debts(self):
        self.ensure_one()
        moves = self.transaction_ids.employee_debt_move_id | self.transaction_ids.employee_debt_reversal_id
        return {
            "type": "ir.actions.act_window",
            "name": _("Employee debts"),
            "res_model": "account.move",
            "view_mode": "list,form",
            "domain": [("id", "in", moves.ids)],
        }

    def _check_can_close(self):
        errors = super()._check_can_close()
        service = self.env["credit.card.ai.service"]
        if service._flag("close_requires_authorization") and self.authorization_pending_count:
            errors.append(_("%s transaction(s) are waiting for authorization.", self.authorization_pending_count))
        return errors


class CreditCardAuthorizationWizard(models.TransientModel):
    _name = "credit.card.authorization.wizard"
    _description = "Not authorized transactions"

    transaction_ids = fields.Many2many("credit.card.transaction", string="Transactions", required=True)
    reason = fields.Text(required=True)

    def action_confirm(self):
        self.transaction_ids._set_authorization("not_authorized", self.reason)
        return {"type": "ir.actions.act_window_close"}
