import base64

from odoo import _, api, fields, models
from odoo.exceptions import UserError

DATE_FIELDS = ("closing_date", "due_date", "date_from", "date_to")


class CreditCardStatementCreateWizard(models.TransientModel):
    """"New card statement" wizard (FRD 4.2 steps 1-3, 5.1).

    Step "upload": bank and brand, bank journal and PDF. "Create and read"
    creates the statement and reads it; the dates (closing, due date and
    period) come from the PDF. Step "complete": after the reading, the dates
    the PDF did not show are asked in this same wizard.
    """

    _name = "credit.card.statement.create.wizard"
    _description = "New card statement"

    step = fields.Selection([("upload", "Upload"), ("complete", "Complete")], default="upload", required=True)
    statement_id = fields.Many2one("credit.card.statement", string="Statement", readonly=True)
    reading_status = fields.Selection(related="statement_id.reading_status")
    reading_message = fields.Text(related="statement_id.reading_message")
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    brand_id = fields.Many2one(
        "credit.card.brand", string="Bank and card brand", required=True,
        domain="[('company_id', '=', company_id)]",
    )
    bank_id = fields.Many2one(related="brand_id.bank_id")
    date_from = fields.Date(string="Period from")
    date_to = fields.Date(string="Period to")
    description = fields.Char()
    bank_journal_id = fields.Many2one(
        "account.journal", string="Bank journal", required=True,
        domain="[('type', '=', 'bank'), ('company_id', 'in', [company_id, False])]",
    )
    closing_date = fields.Date(string="Closing date")
    due_date = fields.Date(string="Due date")
    pdf_file = fields.Binary(string="Statement PDF")
    pdf_filename = fields.Char(string="PDF name")

    @api.onchange("brand_id")
    def _onchange_brand_id(self):
        if not self.brand_id:
            return
        self.company_id = self.brand_id.company_id
        self.bank_journal_id = self.brand_id.bank_id.bank_journal_id

    def _check_dates(self):
        self.ensure_one()
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise UserError(_("The period start must be before its end."))
        if self.closing_date and self.due_date and self.due_date < self.closing_date:
            raise UserError(_("The due date cannot be before the closing date."))

    def _check_values(self):
        self.ensure_one()
        # Ids sent through RPC are not filtered by the view domains: the brand
        # and the bank journal must be visible to the user (company rules).
        self.brand_id.check_access("read")
        self.bank_journal_id.check_access("read")
        if self.brand_id.company_id and self.company_id != self.brand_id.company_id:
            self.company_id = self.brand_id.company_id
        self._check_dates()
        pdf = base64.b64decode(self.pdf_file or b"")
        if not pdf.startswith(b"%PDF"):
            raise UserError(_("The file must be a PDF."))
        return pdf

    def _create_statement(self):
        """Create the statement with its PDF. Dates given here (if any) are
        kept: the reading never overwrites them."""
        pdf = self._check_values()
        Statement = self.env["credit.card.statement"]
        statement = Statement.create({
            "company_id": self.company_id.id,
            "brand_id": self.brand_id.id,
            "description": self.description or _("%s statement", self.brand_id.name),
            "bank_journal_id": self.bank_journal_id.id,
            **{name: self[name] for name in DATE_FIELDS if self[name]},
        })
        statement._set_pdf(pdf, self.pdf_filename or "statement.pdf")
        return statement

    def action_create_and_read(self):
        self.ensure_one()
        statement = self._create_statement()
        statement.action_read_pdf()
        self.statement_id = statement
        return statement._reading_wait_action(origin="wizard", wizard=self)

    # ------------------------------------------------------------------
    # Step "complete": dates the PDF did not show
    # ------------------------------------------------------------------
    def _open_complete_step(self, statement):
        """Show the read values and ask the missing dates (same wizard when possible)."""
        vals = {
            "step": "complete",
            "statement_id": statement.id,
            "company_id": statement.company_id.id,
            "brand_id": statement.brand_id.id,
            "bank_journal_id": statement.bank_journal_id.id,
            "description": statement.description,
            "pdf_file": False,
            **{name: statement[name] for name in DATE_FIELDS},
        }
        wizard = self[:1]
        if wizard:
            wizard.write(vals)
        else:
            wizard = self.create(vals)
        return {
            "type": "ir.actions.act_window",
            "name": _("New card statement"),
            "res_model": self._name,
            "res_id": wizard.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
        }

    def action_confirm_dates(self):
        self.ensure_one()
        statement = self.statement_id
        if self.step != "complete" or not statement:
            raise UserError(_("Create the statement first."))
        if statement.state != "draft":
            raise UserError(_("The dates can only be completed while the statement is in draft."))
        missing = [self._fields[name].get_description(self.env)["string"] for name in DATE_FIELDS if not self[name]]
        if missing:
            raise UserError(_("Complete: %s.", ", ".join(missing)))
        self._check_dates()
        auto_description = not self.description or self.description == statement._default_description()
        statement.write({
            "bank_journal_id": self.bank_journal_id.id,
            "description": self.description,
            **{name: self[name] for name in DATE_FIELDS},
        })
        if auto_description:
            statement.description = statement._default_description()
        statement._after_header_dates()
        statement._flag_out_of_period_lines()
        # The vouchers are searched in the period, now that it is known.
        statement.transaction_ids._match_vouchers()
        return statement._open_form()

    def action_open_statement(self):
        """Leave the missing dates for later."""
        self.ensure_one()
        return self.statement_id._open_form()
