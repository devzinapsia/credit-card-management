from odoo import _, api, fields, models
from odoo.exceptions import UserError


class CreditCardStatementCloseWizard(models.TransientModel):
    """How the statement is paid, asked when it is marked as done (D-T43).

    The foreign currency part (dollars) is paid with a foreign currency
    journal, or in pesos with a peso journal. The choice changes the charges
    document (charges the bank does not apply when paid in dollars) and the
    payments of the statement, so it is set before the documents exist.
    """

    _name = "credit.card.statement.close.wizard"
    _description = "Credit card statement closing"

    statement_id = fields.Many2one("credit.card.statement", required=True, readonly=True, ondelete="cascade")
    company_id = fields.Many2one(related="statement_id.company_id")
    currency_id = fields.Many2one(related="statement_id.currency_id")
    foreign_currency_id = fields.Many2one(related="statement_id.foreign_currency_id")
    amount_to_pay = fields.Monetary(related="statement_id.amount_to_pay")
    amount_to_pay_foreign = fields.Monetary(
        related="statement_id.amount_to_pay_foreign", currency_field="foreign_currency_id",
    )
    bank_journal_id = fields.Many2one(
        "account.journal", string="Peso payment journal", required=True,
        domain="[('type', 'in', ('bank', 'cash')), ('company_id', 'in', [company_id, False])]",
        help="Journal that pays the part in the company currency.",
    )
    foreign_payment_journal_id = fields.Many2one(
        "account.journal", string="Foreign currency payment journal", required=True,
        domain="[('type', 'in', ('bank', 'cash')), ('company_id', 'in', [company_id, False])]",
        help="A foreign currency journal pays the dollars in dollars; a peso journal pays them in pesos.",
    )
    payment_summary = fields.Text(compute="_compute_payment_summary", string="How it is paid")

    @api.depends("bank_journal_id", "foreign_payment_journal_id")
    def _compute_payment_summary(self):
        for wizard in self:
            statement = wizard.statement_id
            local = statement.company_id.currency_id
            foreign_currency = wizard.foreign_payment_journal_id.currency_id
            in_foreign = bool(foreign_currency) and foreign_currency != local
            if in_foreign:
                text = _("Two payments: the pesos with %(pesos)s and the dollars in dollars with %(foreign)s.",
                         pesos=wizard.bank_journal_id.name or "-", foreign=wizard.foreign_payment_journal_id.name)
                excluded = statement.brand_id.charge_rule_ids.filtered(lambda r: not r.include_foreign_payment)
                if excluded:
                    text += "\n" + _("Charges left out of the charges document: %s.",
                                     ", ".join(excluded.mapped("keyword")))
            elif wizard.foreign_payment_journal_id == wizard.bank_journal_id:
                text = _("Two debits from %s: one for the pesos and one for the dollars paid in pesos.",
                         wizard.bank_journal_id.name or "-")
            else:
                text = _("Two payments in pesos: the pesos with %(pesos)s and the dollars paid in pesos with "
                         "%(foreign)s.", pesos=wizard.bank_journal_id.name or "-",
                         foreign=wizard.foreign_payment_journal_id.name or "-")
            wizard.payment_summary = text

    def action_confirm(self):
        self.ensure_one()
        statement = self.statement_id
        statement._check_user_rights()
        if statement.state != "in_process":
            raise UserError(_("Only statements in process can be done."))
        statement.write({
            "bank_journal_id": self.bank_journal_id.id,
            "foreign_payment_journal_id": self.foreign_payment_journal_id.id,
        })
        statement.message_post(body=_(
            "Payment of the statement: pesos with %(pesos)s, foreign currency with %(foreign)s.",
            pesos=self.bank_journal_id.name, foreign=self.foreign_payment_journal_id.name,
        ))
        statement.action_done()
        return {"type": "ir.actions.act_window_close"}
