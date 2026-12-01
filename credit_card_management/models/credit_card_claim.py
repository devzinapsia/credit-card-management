from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

CLAIM_STATES = [
    ("none", "No claim"),
    ("open", "Unknown / in claim"),
    ("confirmed", "Recognized"),
    ("rejected", "Claim rejected"),
    ("refunded", "Refunded by the bank"),
]


class CreditCardTransaction(models.Model):
    """Special cases (FRD 9): claims, unknown consumption, refunds.

    Claims and refunds are followed here; how they are booked is still an
    open definition (D-11, D-12), so nothing is booked automatically.
    """

    _inherit = "credit.card.transaction"

    claim_state = fields.Selection(
        CLAIM_STATES, string="Claim", default="none", required=True, readonly=True, tracking=True, copy=False,
        help="An unknown consumption claimed to the bank. Not the same as not authorized (FRD 9.2).",
    )
    claim_reference = fields.Char(string="Claim reference", readonly=True, copy=False)
    claim_date = fields.Date(string="Claim date", readonly=True, copy=False)
    claim_user_id = fields.Many2one("res.users", string="Claimed by", readonly=True, copy=False)
    claim_note = fields.Text(string="Claim notes", readonly=True, copy=False)
    claim_resolution_date = fields.Date(string="Claim resolved on", readonly=True, copy=False)
    refund_origin_id = fields.Many2one(
        "credit.card.transaction", string="Refunded purchase", readonly=True, copy=False,
        index="btree_not_null", help="Original transaction this refund or credit corresponds to.",
    )
    refund_ids = fields.One2many("credit.card.transaction", "refund_origin_id", string="Refunds")

    def _check_claim_rights(self):
        if not self.env.user.has_group("credit_card_management.group_credit_card_user"):
            raise AccessError(_("Only credit card users manage claims."))

    def _write_claim(self, vals):
        self._check_claim_rights()
        # Claims are followed after the statement is done (they take months);
        # only the claim fields change.
        self.sudo().with_context(credit_card_allow_done_write=True, credit_card_from_matching=True).write(vals)

    def action_open_claim(self):
        self._check_claim_rights()
        return {
            "type": "ir.actions.act_window",
            "name": _("Unknown consumption"),
            "res_model": "credit.card.claim.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_transaction_id": self.id, "default_mode": "open"},
        }

    def action_resolve_claim(self):
        self._check_claim_rights()
        return {
            "type": "ir.actions.act_window",
            "name": _("Resolve claim"),
            "res_model": "credit.card.claim.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_transaction_id": self.id, "default_mode": "resolve"},
        }

    def _open_claim(self, reference, note):
        for line in self:
            if line.claim_state == "open":
                raise UserError(_("The transaction %s is already in claim.", line.description))
            line._write_claim({
                "claim_state": "open",
                "claim_reference": reference,
                "claim_note": note,
                "claim_date": fields.Date.context_today(line),
                "claim_user_id": self.env.user.id,
                "claim_resolution_date": False,
            })
            line.message_post(body=_("Claimed to the bank by %(user)s (reference %(ref)s). %(note)s",
                                     user=self.env.user.name, ref=reference or "-", note=note or ""))

    def _resolve_claim(self, result, note, refund_line=None):
        for line in self:
            if line.claim_state != "open":
                raise UserError(_("The transaction %s has no open claim.", line.description))
            vals = {
                "claim_state": result,
                "claim_resolution_date": fields.Date.context_today(line),
                "claim_note": "\n".join(filter(None, [line.claim_note, note])),
            }
            line._write_claim(vals)
            if refund_line:
                refund_line._write_claim({"refund_origin_id": line.id})
            line.message_post(body=_("Claim resolved by %(user)s: %(result)s. %(note)s",
                                     user=self.env.user.name, result=dict(CLAIM_STATES)[result], note=note or ""))
            if result == "refunded":
                line._on_claim_refunded()

    def _on_claim_refunded(self):
        """Hook: the bank gave the money back (FRD 9.1; D-11 open).

        Nothing is booked automatically. When the employee was charged for
        it, the debt is left for accounting to decide, and the line is
        flagged.
        """
        self.ensure_one()
        if self.employee_debt_move_id and not self.employee_debt_reversal_id:
            self._write_claim({
                "needs_review": True,
                "control_message": "\n".join(filter(None, [
                    self.control_message,
                    _("Refunded by the bank: decide whether the employee debt %s must be cancelled.",
                      self.employee_debt_move_id.name or self.employee_debt_move_id.ref),
                ])),
            })

    # ------------------------------------------------------------------
    # Refunds and credits (FRD 9.5)
    # ------------------------------------------------------------------
    def _find_refund_origin(self, config):
        """Hook: purchase of an earlier date refunded by this line."""
        self.ensure_one()
        candidates = self.search([
            ("id", "!=", self.id),
            ("card_account_id", "=", self.card_account_id.id),
            ("line_type", "in", ("purchase", "direct_debit")),
            ("currency_id", "=", self.currency_id.id),
            ("amount", ">=", -self.amount - config["amount_tolerance"]),
            ("amount", "<=", -self.amount + config["amount_tolerance"]),
            ("refund_ids", "=", False),
        ], order="date desc")
        if self.date:
            candidates = candidates.filtered(lambda c: not c.date or c.date <= self.date)
        words = {w for w in self._installment_words()}
        if words and len(candidates) > 1:
            candidates = candidates.filtered(lambda c: words & c._installment_words()) or candidates
        claimed = candidates.filtered(lambda c: c.claim_state == "open")
        return claimed if len(claimed) == 1 else candidates

    def _match_refunds(self, config=None):
        config = config or self.env["credit.card.ai.service"]._get_voucher_config()
        for line in self.filtered(lambda l: l.in_last_reading and l.line_type == "refund"
                                  and l.card_account_id and not l.refund_origin_id and l.amount < 0):
            origins = line._find_refund_origin(config)
            if len(origins) != 1:
                continue
            note = _("Refund of %(line)s (%(statement)s).", line=origins.description, statement=origins.statement_id.name)
            if origins.claim_state == "open":
                note += " " + _("That transaction is in claim: resolve the claim if the bank refunded it.")
            line._write_if_changed({
                "refund_origin_id": origins.id,
                "control_message": "\n".join(filter(None, [line.control_message, note])),
            })

    def _match_vouchers(self, config=None):
        result = super()._match_vouchers(config)
        self._match_refunds()
        return result


class CreditCardStatement(models.Model):
    _inherit = "credit.card.statement"

    open_claim_count = fields.Integer(string="Open claims", compute="_compute_open_claim_count")

    @api.depends("transaction_ids.claim_state")
    def _compute_open_claim_count(self):
        for statement in self:
            statement.open_claim_count = len(statement.transaction_ids.filtered(lambda l: l.claim_state == "open"))

    def _check_can_close(self):
        errors = super()._check_can_close()
        service = self.env["credit.card.ai.service"]
        if not service._flag("close_with_open_claims") and self.open_claim_count:
            errors.append(_("%s transaction(s) are in claim.", self.open_claim_count))
        return errors

    def _closing_lines(self, kind):
        lines = super()._closing_lines(kind)
        if kind == "consumption" and self.env["credit.card.ai.service"]._flag("exclude_claims_from_closing"):
            # D-12: whether a claimed consumption is booked while the claim is open.
            lines = lines.filtered(lambda l: l.claim_state != "open")
        return lines


class CreditCardClaimWizard(models.TransientModel):
    _name = "credit.card.claim.wizard"
    _description = "Credit card claim"

    transaction_id = fields.Many2one("credit.card.transaction", required=True)
    mode = fields.Selection([("open", "Open"), ("resolve", "Resolve")], required=True, default="open")
    reference = fields.Char(string="Claim reference", help="Number given by the bank.")
    result = fields.Selection(
        [("confirmed", "Recognized"), ("rejected", "Claim rejected"), ("refunded", "Refunded by the bank")],
        string="Result",
    )
    refund_line_id = fields.Many2one(
        "credit.card.transaction", string="Refund line",
        domain="[('line_type', '=', 'refund'), ('card_account_id', '=', card_account_id), ('refund_origin_id', '=', False)]",
        help="Line of a later statement where the bank gave the money back.",
    )
    card_account_id = fields.Many2one(related="transaction_id.card_account_id")
    note = fields.Text(string="Notes")

    def action_confirm(self):
        self.ensure_one()
        if self.mode == "open":
            self.transaction_id._open_claim(self.reference, self.note)
        else:
            if not self.result:
                raise UserError(_("Choose the result of the claim."))
            self.transaction_id._resolve_claim(self.result, self.note, self.refund_line_id)
        return {"type": "ir.actions.act_window_close"}
