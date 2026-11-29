import base64
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class CreditCardStatementCreateWizard(models.TransientModel):
    """"New card statement" wizard (FRD 4.2 steps 1-3, 5.1)."""

    _name = "credit.card.statement.create.wizard"
    _description = "New card statement"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    brand_id = fields.Many2one(
        "credit.card.brand", string="Bank and card brand", required=True,
        domain="[('company_id', '=', company_id)]",
    )
    bank_id = fields.Many2one(related="brand_id.bank_id")
    date_from = fields.Date(string="Period from", required=True)
    date_to = fields.Date(string="Period to", required=True)
    description = fields.Char(required=True)
    bank_journal_id = fields.Many2one(
        "account.journal", string="Bank journal", required=True,
        domain="[('type', '=', 'bank'), ('company_id', 'in', [company_id, False])]",
    )
    closing_date = fields.Date(string="Closing date", required=True)
    due_date = fields.Date(string="Due date", required=True)
    pdf_file = fields.Binary(string="Statement PDF", required=True)
    pdf_filename = fields.Char(string="PDF name")

    @api.onchange("brand_id")
    def _onchange_brand_id(self):
        if not self.brand_id:
            return
        self.company_id = self.brand_id.company_id
        self.bank_journal_id = self.brand_id.bank_id.bank_journal_id
        last = self.env["credit.card.statement"].search(
            [("brand_id", "=", self.brand_id.id)], order="closing_date desc", limit=1,
        )
        if last and not self.date_from:
            self.date_from = last.closing_date + timedelta(days=1)
        self._onchange_closing_date()

    @api.onchange("closing_date")
    def _onchange_closing_date(self):
        if self.closing_date:
            self.date_to = self.date_to or self.closing_date
            if self.brand_id and not self.description:
                self.description = _(
                    "%(brand)s statement %(month)s",
                    brand=self.brand_id.name, month=self.closing_date.strftime("%m/%Y"),
                )

    def _check_values(self):
        self.ensure_one()
        if self.brand_id.company_id and self.company_id != self.brand_id.company_id:
            self.company_id = self.brand_id.company_id
        if self.date_from > self.date_to:
            raise UserError(_("The period start must be before its end."))
        if self.due_date < self.closing_date:
            raise UserError(_("The due date cannot be before the closing date."))
        pdf = base64.b64decode(self.pdf_file or b"")
        if not pdf.startswith(b"%PDF"):
            raise UserError(_("The file must be a PDF."))
        return pdf

    def _create_statement(self):
        pdf = self._check_values()
        statement = self.env["credit.card.statement"].create({
            "company_id": self.company_id.id,
            "brand_id": self.brand_id.id,
            "description": self.description,
            "bank_journal_id": self.bank_journal_id.id,
            "date_from": self.date_from,
            "date_to": self.date_to,
            "closing_date": self.closing_date,
            "due_date": self.due_date,
        })
        statement._set_pdf(pdf, self.pdf_filename or "statement.pdf")
        return statement

    def _open(self, statement):
        return {
            "type": "ir.actions.act_window",
            "res_model": "credit.card.statement",
            "res_id": statement.id,
            "view_mode": "form",
        }

    def action_create(self):
        return self._open(self._create_statement())

    def action_create_and_read(self):
        statement = self._create_statement()
        statement.action_read_pdf()
        return self._open(statement)
