from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class CreditCardBank(models.Model):
    _name = "credit.card.bank"
    _description = "Credit card issuing bank"
    _order = "name"

    name = fields.Char(required=True)
    code = fields.Char(
        required=True,
        help="Short name used to number the statements, e.g. GALICIA/2026-10.",
    )
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, index=True,
        help="Company you are working in; the bank journal belongs to it.",
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    partner_id = fields.Many2one(
        "res.partner",
        string="Bank partner",
        required=True,
        help="Vendor that issues the statements; the statement documents are registered to it.",
    )
    bank_journal_id = fields.Many2one(
        "account.journal",
        string="Bank journal",
        required=True,
        domain="[('type', '=', 'bank'), ('company_id', 'in', [company_id, False])]",
        help="Bank journal the statements of this bank are paid from.",
    )
    amount_tolerance = fields.Monetary(
        string="Total tolerance",
        default=0.01,
        help="Maximum difference accepted between the totals printed on the statement and the sum of the extracted lines.",
    )
    brand_ids = fields.One2many("credit.card.brand", "bank_id", string="Card brands")
    brand_count = fields.Integer(compute="_compute_counts", string="Number of brands")
    card_count = fields.Integer(compute="_compute_counts", string="Number of cards")

    _code_company_uniq = models.Constraint(
        "UNIQUE (code, company_id)",
        "The bank code must be unique per company.",
    )

    @api.depends("brand_ids", "brand_ids.card_ids")
    def _compute_counts(self):
        for bank in self:
            bank.brand_count = len(bank.brand_ids)
            bank.card_count = len(bank.brand_ids.card_ids)

    @api.onchange("company_id")
    def _onchange_company_id(self):
        if self.bank_journal_id.company_id and self.bank_journal_id.company_id != self.company_id:
            self.bank_journal_id = False

    @api.constrains("company_id", "bank_journal_id")
    def _check_bank_journal_company(self):
        for bank in self:
            if bank.bank_journal_id.company_id and bank.bank_journal_id.company_id != bank.company_id:
                raise ValidationError(_(
                    "The bank journal %(journal)s belongs to %(journal_company)s, not to %(company)s.",
                    journal=bank.bank_journal_id.name, journal_company=bank.bank_journal_id.company_id.name,
                    company=bank.company_id.name,
                ))

    @api.onchange("name")
    def _onchange_name(self):
        if self.name and not self.code:
            self.code = self.name.split()[-1].upper()[:16]
