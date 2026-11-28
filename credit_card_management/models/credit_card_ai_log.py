from odoo import fields, models


class CreditCardAiLog(models.Model):
    """Audit trail of every statement reading (FRD 5.3, 3.1).

    Written by the system only; nobody can edit or delete it from the UI.
    Messages are masked: they never contain the credential nor full card
    numbers.
    """

    _name = "credit.card.ai.log"
    _description = "Credit card AI reading log"
    _order = "date_start desc, id desc"

    statement_id = fields.Many2one("credit.card.statement", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="statement_id.company_id", store=True, index=True)
    user_id = fields.Many2one("res.users", string="Requested by", readonly=True)
    provider = fields.Selection(
        [("claude", "Claude"), ("gemini", "Gemini"), ("openai", "OpenAI")], readonly=True,
    )
    model_name = fields.Char(string="AI model", readonly=True)
    date_start = fields.Datetime(string="Started", readonly=True)
    date_end = fields.Datetime(string="Finished", readonly=True)
    duration = fields.Float(string="Duration (s)", readonly=True)
    status = fields.Selection(
        [
            ("running", "Running"),
            ("success", "Success"),
            ("needs_review", "Read with warnings"),
            ("invalid_response", "Invalid response"),
            ("error", "Error"),
        ],
        readonly=True,
    )
    error_message = fields.Text(string="Message", readonly=True)
    schema_version = fields.Char(string="Schema version", readonly=True)
    pdf_sha256 = fields.Char(string="PDF fingerprint", readonly=True)
    pdf_size = fields.Integer(string="PDF size (bytes)", readonly=True)
    page_count = fields.Integer(string="Pages", readonly=True)
    input_tokens = fields.Integer(string="Input tokens", readonly=True)
    output_tokens = fields.Integer(string="Output tokens", readonly=True)
    transaction_count = fields.Integer(string="Lines read", readonly=True)
    created_count = fields.Integer(string="Lines created", readonly=True)
    updated_count = fields.Integer(string="Lines updated", readonly=True)
    missing_count = fields.Integer(string="Lines no longer read", readonly=True)
    response_attachment_id = fields.Many2one(
        "ir.attachment", string="AI response", readonly=True,
        help="Structured response returned by the AI, with card numbers masked.",
    )
