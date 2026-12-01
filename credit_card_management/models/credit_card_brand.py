from odoo import api, fields, models

BRANDS = [
    ("visa", "Visa"),
    ("mastercard", "Mastercard"),
    ("amex", "American Express"),
    ("cabal", "Cabal"),
    ("naranja", "Naranja"),
    ("other", "Other"),
]


class CreditCardBrand(models.Model):
    _name = "credit.card.brand"
    _description = "Credit card brand of a bank"
    _order = "bank_id, brand"

    name = fields.Char(compute="_compute_name", store=True)
    bank_id = fields.Many2one("credit.card.bank", required=True, ondelete="restrict", index=True)
    brand = fields.Selection(BRANDS, required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(related="bank_id.company_id", store=True, index=True)
    liability_account_id = fields.Many2one(
        "account.account",
        string="Liability account",
        domain="[('account_type', '=', 'liability_credit_card')]",
        help="Account that holds the debt of the cards of this brand.",
    )
    ai_instructions = fields.Text(
        string="Reading notes",
        help="Notes about the layout of this bank's statements, added to the AI instructions.",
    )
    card_ids = fields.One2many("credit.card.account", "brand_id", string="Cards")
    statement_ids = fields.One2many("credit.card.statement", "brand_id", string="Statements")
    card_count = fields.Integer(compute="_compute_dashboard", string="Number of cards")
    statement_draft_count = fields.Integer(compute="_compute_dashboard", string="Statements in draft")
    statement_in_process_count = fields.Integer(compute="_compute_dashboard", string="Statements in process")
    review_count = fields.Integer(compute="_compute_dashboard", string="Transactions to review")
    last_statement_id = fields.Many2one("credit.card.statement", compute="_compute_dashboard", string="Last statement")
    # Computed with the dashboard (not related to the computed last
    # statement, which Odoo cannot use as a recompute trigger).
    last_currency_id = fields.Many2one(
        "res.currency", compute="_compute_dashboard", string="Last statement currency",
    )
    last_foreign_currency_id = fields.Many2one(
        "res.currency", compute="_compute_dashboard", string="Last statement foreign currency",
    )
    last_amount_to_pay = fields.Monetary(
        compute="_compute_dashboard", string="Total to pay of the last statement",
        currency_field="last_currency_id",
    )
    last_amount_to_pay_foreign = fields.Monetary(
        compute="_compute_dashboard", string="Total to pay of the last statement (foreign currency)",
        currency_field="last_foreign_currency_id",
    )
    color = fields.Integer()

    _bank_brand_uniq = models.Constraint(
        "UNIQUE (bank_id, brand)",
        "A bank can have each card brand only once.",
    )

    @api.depends("bank_id.name", "brand")
    def _compute_name(self):
        labels = dict(BRANDS)
        for record in self:
            record.name = " ".join(filter(None, [record.bank_id.name, labels.get(record.brand)]))

    def _compute_dashboard(self):
        Statement = self.env["credit.card.statement"]
        for brand in self:
            statements = Statement.search([("brand_id", "=", brand.id)], order="closing_date desc nulls last, id desc")
            brand.card_count = len(brand.card_ids)
            brand.statement_draft_count = len(statements.filtered(lambda s: s.state == "draft"))
            brand.statement_in_process_count = len(statements.filtered(lambda s: s.state == "in_process"))
            brand.review_count = sum(statements.filtered(lambda s: s.state != "done").mapped("review_count"))
            last = statements[:1]
            brand.last_statement_id = last
            brand.last_currency_id = last.currency_id
            brand.last_foreign_currency_id = last.foreign_currency_id
            brand.last_amount_to_pay = last.amount_to_pay
            brand.last_amount_to_pay_foreign = last.amount_to_pay_foreign

    def action_new_statement(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id(
            "credit_card_management.action_credit_card_statement_create_wizard"
        )
        action["context"] = {"default_brand_id": self.id}
        return action

    def _action_statements(self, domain=None):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id(
            "credit_card_management.action_credit_card_statement"
        )
        action["domain"] = [("brand_id", "=", self.id)] + (domain or [])
        action["context"] = {"default_brand_id": self.id}
        return action

    def action_open_statements(self):
        return self._action_statements()

    def action_open_draft_statements(self):
        return self._action_statements([("state", "=", "draft")])

    def action_open_in_process_statements(self):
        return self._action_statements([("state", "=", "in_process")])

    def action_open_review(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id(
            "credit_card_management.action_credit_card_transaction"
        )
        action["domain"] = [
            ("statement_id.brand_id", "=", self.id),
            ("statement_id.state", "!=", "done"),
            ("needs_review", "=", True),
        ]
        return action
