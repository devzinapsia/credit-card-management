from odoo import api, fields, models


class CreditCardStatementTotal(models.Model):
    """Totals printed on the statement, per currency, against the lines read."""

    _name = "credit.card.statement.total"
    _description = "Credit card statement total"
    _order = "statement_id, currency_id"

    statement_id = fields.Many2one("credit.card.statement", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="statement_id.company_id", store=True)
    currency_id = fields.Many2one("res.currency", required=True)
    previous_balance = fields.Monetary(string="Previous balance", readonly=True)
    payments = fields.Monetary(
        string="Payments and adjustments", readonly=True,
        help="Payments and adjustments of the previous statement read in the PDF. They are not transactions "
             "of this statement: they only take part in the check of the total.",
    )
    amount_reported = fields.Monetary(string="Total to pay", readonly=True)
    amount_extracted = fields.Monetary(string="Previous balance + payments + lines", compute="_compute_difference")
    difference = fields.Monetary(compute="_compute_difference")
    is_balanced = fields.Boolean(string="Balanced", compute="_compute_difference")

    @api.depends(
        "previous_balance", "payments", "amount_reported",
        "statement_id.transaction_ids.amount", "statement_id.transaction_ids.in_last_reading",
        "statement_id.bank_id.amount_tolerance",
    )
    def _compute_difference(self):
        for total in self:
            lines = total.statement_id.transaction_ids.filtered(
                lambda t: t.in_last_reading and t.currency_id == total.currency_id
            )
            total.amount_extracted = total.previous_balance + total.payments + sum(lines.mapped("amount"))
            total.difference = total.amount_reported - total.amount_extracted
            tolerance = total.statement_id.bank_id.amount_tolerance or 0.0
            total.is_balanced = abs(total.difference) <= tolerance + 1e-9


class CreditCardStatementCardTotal(models.Model):
    """Subtotal printed per card and currency, against the lines read."""

    _name = "credit.card.statement.card.total"
    _description = "Credit card statement subtotal per card"
    _order = "statement_id, card_last_digits, currency_id"

    statement_id = fields.Many2one("credit.card.statement", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="statement_id.company_id", store=True)
    card_last_digits = fields.Char(string="Card digits", readonly=True)
    holder_name = fields.Char(string="Holder on statement", readonly=True)
    card_account_id = fields.Many2one("credit.card.account", string="Card", readonly=True)
    currency_id = fields.Many2one("res.currency", required=True)
    amount_reported = fields.Monetary(string="Subtotal printed", readonly=True)
    amount_extracted = fields.Monetary(string="Sum of lines", compute="_compute_difference")
    difference = fields.Monetary(compute="_compute_difference")
    is_balanced = fields.Boolean(string="Balanced", compute="_compute_difference")

    @api.depends(
        "amount_reported", "statement_id.transaction_ids.amount",
        "statement_id.transaction_ids.extracted_card_digits", "statement_id.bank_id.amount_tolerance",
    )
    def _compute_difference(self):
        for total in self:
            lines = total.statement_id.transaction_ids.filtered(
                lambda t: t.in_last_reading
                and t.currency_id == total.currency_id
                and t.extracted_card_digits == total.card_last_digits
            )
            total.amount_extracted = sum(lines.mapped("amount"))
            total.difference = total.amount_reported - total.amount_extracted
            tolerance = total.statement_id.bank_id.amount_tolerance or 0.0
            total.is_balanced = abs(total.difference) <= tolerance + 1e-9
