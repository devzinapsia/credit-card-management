import re

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


class CreditCardCardReplaceWizard(models.TransientModel):
    """Replaced card (loss, theft or renewal), D-01.

    A statement line shows digits that match no card, but its holder has a
    card of the same brand. With the user's explicit authorization this
    creates the new card journal (a copy of the previous one with the new
    digits) and the new card, and assigns the statement lines to it.
    """

    _name = "credit.card.card.replace.wizard"
    _description = "Replaced credit card"

    transaction_id = fields.Many2one("credit.card.transaction", required=True, readonly=True)
    statement_id = fields.Many2one(related="transaction_id.statement_id")
    brand_id = fields.Many2one(related="transaction_id.brand_id")
    new_digits = fields.Char(string="New card digits", required=True, size=4)
    holder_read = fields.Char(related="transaction_id.extracted_holder_name", string="Holder read")
    previous_card_id = fields.Many2one(
        "credit.card.account", string="Previous card", required=True,
        domain="[('brand_id', '=', brand_id)]",
    )
    employee_id = fields.Many2one("hr.employee", string="Cardholder", required=True)
    journal_name = fields.Char(string="New journal name", required=True)
    archive_previous = fields.Boolean(
        string="Archive the previous card",
        help="Check it when the previous card no longer exists (loss or theft).",
    )

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        line = self.env["credit.card.transaction"].browse(values.get("transaction_id"))
        if not line:
            return values
        digits = line.extracted_card_digits or ""
        previous, status = self.env["credit.card.account"]._match_card_account(
            line.brand_id, digits, line.extracted_holder_name,
        )
        values["new_digits"] = digits
        if status == "replacement":
            values["previous_card_id"] = previous.id
            values["employee_id"] = previous.employee_id.id
            values["journal_name"] = self._propose_journal_name(previous.journal_id.name, digits)
        return values

    @api.model
    def _propose_journal_name(self, name, digits):
        if re.search(r"\(\d{3,4}\)\s*$", name or ""):
            return re.sub(r"\(\d{3,4}\)\s*$", "(%s)" % digits, name)
        return "%s (%s)" % (name, digits)

    @api.onchange("previous_card_id")
    def _onchange_previous_card_id(self):
        if self.previous_card_id:
            self.employee_id = self.previous_card_id.employee_id
            self.journal_name = self._propose_journal_name(
                self.previous_card_id.journal_id.name, self.new_digits,
            )

    def _create_journal(self):
        """New card journal like the previous one: same liability and payment accounts."""
        old = self.previous_card_id.journal_id
        # Creating a journal needs accounting administration rights; this
        # wizard is restricted to the credit card administrators.
        Journal = self.env["account.journal"].sudo()
        new = Journal.create({
            "name": self.journal_name,
            "type": "credit",
            "code": Journal._get_next_journal_default_code("credit", old.company_id),
            "company_id": old.company_id.id,
            "default_account_id": old.default_account_id.id,
            "currency_id": old.currency_id.id,
        })
        old_lines = old.outbound_payment_method_line_ids | old.inbound_payment_method_line_ids
        for method_line in new.outbound_payment_method_line_ids | new.inbound_payment_method_line_ids:
            source = old_lines.filtered(
                lambda line: line.payment_method_id == method_line.payment_method_id and line.payment_account_id
            )[:1]
            if source and not method_line.payment_account_id:
                method_line.payment_account_id = source.payment_account_id
        return new.sudo(False)

    def action_confirm(self):
        self.ensure_one()
        if not self.env.user.has_group("credit_card_management.group_credit_card_manager"):
            raise AccessError(_("Only credit card administrators can create cards."))
        if not re.fullmatch(r"\d{3,4}", self.new_digits or ""):
            raise UserError(_("The card digits must be the last 3 or 4 digits of the card."))
        if self.statement_id.state == "done":
            raise UserError(_("The statement is done."))
        journal = self._create_journal()
        card = self.env["credit.card.account"].create({
            "company_id": self.previous_card_id.company_id.id,
            "brand_id": self.brand_id.id,
            "journal_id": journal.id,
            "employee_id": self.employee_id.id,
            "last_digits": self.new_digits,
            "holder_name": self.previous_card_id.holder_name or self.holder_read,
            "replaced_card_id": self.previous_card_id.id,
        })
        if self.archive_previous:
            self.previous_card_id.active = False
        lines = self.statement_id.transaction_ids.filtered(
            lambda t: t.extracted_card_digits == self.new_digits and not t.card_account_id
        )
        lines.write({"card_account_id": card.id})
        self.statement_id.message_post(body=_(
            "New card %(card)s created to replace %(previous)s, with journal %(journal)s. %(count)s line(s) assigned.",
            card=card.display_name, previous=self.previous_card_id.display_name,
            journal=journal.name, count=len(lines),
        ))
        return {"type": "ir.actions.act_window_close"}
