from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from ..services.statement_schema import LINE_TYPES

LINE_TYPE_SELECTION = [
    ("purchase", "Purchase"),
    ("installment", "Installment"),
    ("fee", "Fee"),
    ("tax", "Tax"),
    ("interest", "Interest"),
    ("payment", "Payment"),
    ("refund", "Refund"),
    ("direct_debit", "Direct debit"),
    ("other", "Other"),
]
assert [key for key, _label in LINE_TYPE_SELECTION] == LINE_TYPES

# Lines that belong to a card; the others (payments, account taxes...) can
# legitimately have no card.
CARD_LINE_TYPES = ("purchase", "installment", "refund", "direct_debit")
# Lines of the account, not of a card: bank charges (fees, taxes, interest)
# and payments, even when the bank prints them under a card.
ACCOUNT_LINE_TYPES = ("fee", "tax", "interest", "payment")

# Fields written by the AI reading. Everything else (card set by hand,
# observations, review flag, authorization...) is a manual decision that a
# new reading never overwrites.
AI_FIELDS = (
    "sequence", "extracted_card_digits", "extracted_holder_name", "date", "description",
    "reference", "line_type", "amount", "currency_id", "converted_amount",
    "converted_currency_id", "installment_number", "installment_total", "confidence",
    "ai_notes", "raw_item", "in_last_reading", "ai_review_reason",
)
# A change in one of these fields means the bank line itself changed, so the
# line is flagged for review again. Other AI fields (position, confidence,
# notes...) are refreshed silently.
MATERIAL_AI_FIELDS = (
    "extracted_card_digits", "date", "description", "line_type", "amount", "currency_id",
    "installment_number", "installment_total",
)


# Written by the module only (reading, matching, authorization, claims,
# payments). Users change them through the actions, which check the rights
# and then write as superuser: a direct write through RPC is refused, whatever
# context the browser sends (contexts are not a security boundary).
PROTECTED_FIELDS = frozenset(AI_FIELDS) | {
    "statement_id", "key", "authorization_state", "authorization_user_id", "authorization_date",
    "authorization_note", "claim_state", "claim_reference", "claim_note", "claim_date", "claim_user_id",
    "claim_resolution_date", "employee_debt_move_id", "employee_debt_reversal_id", "generated_payment_id",
    "payment_state", "payment_ids", "refund_origin_id", "installment_origin_id",
}


class CreditCardTransaction(models.Model):
    _name = "credit.card.transaction"
    _description = "Credit card transaction"
    _inherit = ["mail.thread"]
    _order = "statement_id desc, card_account_id, sequence, id"
    _rec_name = "description"

    statement_id = fields.Many2one(
        "credit.card.statement", required=True, ondelete="cascade", index=True, readonly=True,
    )
    statement_state = fields.Selection(related="statement_id.state", string="Statement status")
    # Read as superuser (related field): cardholders see the statement name
    # without having access to the statement itself.
    statement_name = fields.Char(related="statement_id.name", string="Statement name")
    company_id = fields.Many2one(related="statement_id.company_id", store=True, index=True)
    company_currency_id = fields.Many2one(related="company_id.currency_id", string="Company currency")
    bank_id = fields.Many2one(related="statement_id.bank_id", store=True, index=True)
    brand_id = fields.Many2one(related="statement_id.brand_id", store=True, index=True)
    date_from = fields.Date(related="statement_id.date_from", store=True, string="Period from")
    date_to = fields.Date(related="statement_id.date_to", store=True, string="Period to")
    sequence = fields.Integer(readonly=True)
    key = fields.Char(
        string="Key", readonly=True, copy=False, index=True,
        help="Stable identifier of the line inside the statement, used to update it on a new reading.",
    )

    # Card identification
    card_account_id = fields.Many2one(
        "credit.card.account", string="Card", index=True, tracking=True,
        domain="[('brand_id', '=', brand_id)]",
    )
    card_manually_set = fields.Boolean(string="Card set manually", readonly=True, copy=False)
    employee_id = fields.Many2one(related="card_account_id.employee_id", store=True, string="Cardholder")
    user_id = fields.Many2one(related="card_account_id.user_id", store=True, string="Cardholder user")
    journal_id = fields.Many2one(related="card_account_id.journal_id", store=True, string="Card journal")
    extracted_card_digits = fields.Char(string="Card digits read", readonly=True, size=4)
    extracted_holder_name = fields.Char(string="Holder read", readonly=True)

    # Data read from the statement
    date = fields.Date(readonly=True)
    description = fields.Char(string="Merchant / description", readonly=True)
    reference = fields.Char(readonly=True)
    line_type = fields.Selection(LINE_TYPE_SELECTION, string="Type", readonly=True, default="purchase")
    amount = fields.Monetary(readonly=True)
    currency_id = fields.Many2one("res.currency", required=True, readonly=True)
    converted_amount = fields.Monetary(
        string="Converted amount (bank)", currency_field="converted_currency_id", readonly=True,
        help="Converted amount printed by the bank in the statement, if any.",
    )
    converted_currency_id = fields.Many2one("res.currency", string="Converted currency (bank)", readonly=True)
    amount_company_currency = fields.Monetary(
        string="Converted amount", currency_field="company_currency_id",
        compute="_compute_amount_company_currency", store=True,
        help="Amount in the company currency, with the last rate up to the closing date of the statement "
             "(the transaction date while the statement has no closing date).",
    )
    installment_number = fields.Integer(string="Installment number", readonly=True)
    installment_total = fields.Integer(string="Number of installments", readonly=True)
    installment_label = fields.Char(string="Installment", compute="_compute_installment_label")
    confidence = fields.Float(readonly=True, digits=(3, 2))
    ai_notes = fields.Text(string="AI notes", readonly=True)
    raw_item = fields.Text(string="Line read", readonly=True, help="Line as returned by the AI, card numbers masked.")
    in_last_reading = fields.Boolean(
        string="In last reading", default=True, readonly=True,
        help="Unchecked when a new reading of the PDF no longer returns this line.",
    )

    # Review
    needs_review = fields.Boolean(string="To review", tracking=True)
    ai_review_reason = fields.Text(
        string="Issues detected", readonly=True,
        help="Problems found by the system when reading the line. Updated on every reading.",
    )
    review_reason = fields.Text(string="Observations", help="Notes of the people who review the line.")

    # FRD 4.4 indicators; their logic arrives in phases 2 and 3 (D-T08)
    voucher_state = fields.Selection(
        [("not_found", "Not found"), ("found", "Found"), ("to_review", "To review")],
        string="Voucher", default="not_found", readonly=True, tracking=True,
    )
    payment_state = fields.Selection(
        [
            ("pending", "Pending"),
            ("ok_journal", "Paid with the card journal"),
            ("wrong_journal", "Paid with another journal"),
            ("generated", "Payment generated"),
        ],
        string="Payment", default="pending", readonly=True, tracking=True,
    )
    authorization_state = fields.Selection(
        [("pending", "Pending"), ("authorized", "Authorized"), ("not_authorized", "Not authorized")],
        string="Authorization", default="pending", readonly=True, tracking=True,
    )

    _key_uniq = models.Constraint(
        "UNIQUE (statement_id, key)",
        "A statement cannot contain the same line twice.",
    )

    @api.depends("installment_number", "installment_total")
    def _compute_installment_label(self):
        for line in self:
            line.installment_label = (
                "%s/%s" % (line.installment_number, line.installment_total) if line.installment_total else False
            )

    def _needs_card(self):
        self.ensure_one()
        return self.line_type in CARD_LINE_TYPES or bool(self.extracted_card_digits)

    def _is_card_transaction(self):
        """Transaction of a card (D-T41), its holder known or not.

        Bank charges and payments are left out: the statement counts and
        opens only these in its "Transactions" button and list column.
        """
        self.ensure_one()
        return self.line_type not in ACCOUNT_LINE_TYPES and self._needs_card()

    @api.model
    def _card_transaction_domain(self):
        """Search domain matching :meth:`_is_card_transaction`."""
        return [
            ("line_type", "not in", ACCOUNT_LINE_TYPES),
            "|", ("line_type", "in", CARD_LINE_TYPES), ("extracted_card_digits", "!=", False),
        ]

    # ------------------------------------------------------------------
    # Lock of closed statements (FRD 3.1, 4.3)
    # ------------------------------------------------------------------
    def _check_statement_open(self):
        if self.env.su and self.env.context.get("credit_card_allow_done_write"):
            return
        if self.filtered(lambda line: line.statement_state == "done"):
            raise UserError(_("The statement is done: its transactions can no longer be changed."))

    def _check_protected_fields(self, field_names):
        protected = set(field_names) & PROTECTED_FIELDS
        if protected and not self.env.su:
            raise AccessError(_(
                "These fields of the transactions are set by the module only: %s.", ", ".join(sorted(protected)),
            ))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            # Transactions come from the PDF reading only.
            raise AccessError(_("Transactions are created by the PDF reading only."))
        statements = self.env["credit.card.statement"].browse(
            {vals["statement_id"] for vals in vals_list if vals.get("statement_id")}
        )
        if statements.filtered(lambda s: s.state == "done"):
            raise UserError(_("The statement is done: no transaction can be added."))
        return super().create(vals_list)

    def write(self, vals):
        self._check_protected_fields(vals)
        mail_only = set(vals) <= {"message_main_attachment_id", "message_follower_ids", "activity_ids"}
        if not mail_only:
            self._check_statement_open()
        if "card_account_id" in vals and not self.env.context.get("credit_card_from_reading"):
            vals = dict(vals, card_manually_set=True)
        return super().write(vals)

    @api.depends("amount", "currency_id", "company_id", "statement_id.closing_date", "date")
    def _compute_amount_company_currency(self):
        for line in self:
            company = line.company_id or self.env.company
            if not line.currency_id:
                line.amount_company_currency = 0.0
                continue
            # Last rate on or before the closing date (Odoo's rate rule).
            day = line.statement_id.closing_date or line.date or fields.Date.context_today(line)
            line.amount_company_currency = line.currency_id._convert(line.amount, company.currency_id, company, day)

    def unlink(self):
        """Delete transactions read by mistake (D-T35).

        In draft, any credit card user. In process, credit card
        administrators only. Never in a done statement, nor a line that
        already produced something (employee debt, generated payment,
        claim) or that other lines point to (installments, refunds). The
        deletion is recorded in the statement chatter.
        """
        if self.filtered(lambda line: line.statement_state == "done"):
            raise UserError(_("A done statement is read only: its transactions cannot be deleted."))
        # Trusted code (sudo) may clean lines of a statement in process: the
        # payment lines moved to the totals (D-T40).
        if not self.env.su and self.filtered(lambda line: line.statement_state != "draft") and not self.env.user.has_group(
            "credit_card_management.group_credit_card_manager"
        ):
            raise AccessError(_("Only credit card administrators can delete transactions of a statement in process."))
        linked = self.sudo().search([
            "|", ("installment_origin_id", "in", self.ids), ("refund_origin_id", "in", self.ids),
            ("id", "not in", self.ids),
        ])
        for line in self:
            if line.employee_debt_move_id or line.generated_payment_id or line.claim_state != "none" \
                    or line in linked.installment_origin_id | linked.refund_origin_id:
                raise UserError(_(
                    "The transaction %s cannot be deleted: it has an employee debt, a generated payment or a claim, "
                    "or other transactions refer to it.", line.description or line.id,
                ))
        cleanup = self.env.su and self.env.context.get("credit_card_payment_cleanup")
        for statement in self.statement_id:
            lines = self.filtered(lambda l: l.statement_id == statement)
            # The cleanup of payment lines puts their amounts in the totals
            # itself; any other deletion keeps the totals right here (D-T46).
            totals_note = "" if cleanup else statement._totals_after_deletion(lines)
            summary = "; ".join("%s %s %s %s" % (
                l.date and l.date.strftime("%d/%m/%Y") or "", l.description or "", l.amount, l.currency_id.name or "",
            ) for l in lines)
            # Only trusted code removing payment lines gets this wording: a
            # user deletion always names the user.
            if self.env.su and self.env.context.get("credit_card_payment_cleanup") \
                    and set(lines.mapped("line_type")) == {"payment"}:
                body = _(
                    "Payments of the previous statement removed from the transactions (kept in the totals): %s.",
                    summary,
                )
            else:
                body = _("Transactions deleted by %(user)s: %(lines)s.", user=self.env.user.name, lines=summary)
                if totals_note:
                    body = "%s %s" % (body, totals_note)
            statement.message_post(body=body)
        return super().unlink()

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_mark_reviewed(self):
        self._check_statement_open()
        self.write({"needs_review": False})

    def action_replace_card(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id(
            "credit_card_management.action_credit_card_card_replace_wizard"
        )
        action["context"] = {"default_transaction_id": self.id}
        return action
