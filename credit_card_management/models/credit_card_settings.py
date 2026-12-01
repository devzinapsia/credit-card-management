from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from ..services.ai.base import MODEL_NAME_RE
from .credit_card_ai_service import DEFAULTS, PROVIDERS

# Settings form field -> system parameter key (without prefix).
PARAM_FIELDS = {
    "ai_provider": "ai_provider",
    "claude_model": "claude_model",
    "gemini_model": "gemini_model",
    "openai_model": "openai_model",
    "ai_timeout": "ai_timeout",
    "ai_max_retries": "ai_max_retries",
    "ai_max_file_mb": "ai_max_file_mb",
    "ai_max_pages": "ai_max_pages",
    "ai_min_confidence": "ai_min_confidence",
    "voucher_date_window": "voucher_date_window",
    "voucher_amount_tolerance": "voucher_amount_tolerance",
    "voucher_auto_link": "voucher_auto_link",
    "voucher_request_on_process": "voucher_request_on_process",
    "voucher_request_days": "voucher_request_days",
    "payment_generation": "payment_generation",
    "close_requires_authorization": "close_requires_authorization",
    "installment_voucher_mode": "installment_voucher_mode",
    "close_requires_payment_review": "close_requires_payment_review",
    "close_requires_vouchers": "close_requires_vouchers",
    "close_with_open_claims": "close_with_open_claims",
    "exclude_claims_from_closing": "exclude_claims_from_closing",
}
# Settings form field -> res.company field (per company settings).
COMPANY_FIELDS = {
    "debt_mode": "credit_card_debt_mode",
    "debt_journal_id": "credit_card_debt_journal_id",
    "debt_account_id": "credit_card_debt_account_id",
    "recovery_account_id": "credit_card_recovery_account_id",
    "debt_auto_post": "credit_card_debt_auto_post",
}


class CreditCardSettings(models.TransientModel):
    """Settings of the credit card module (D-T21).

    Managed by the credit card administrators, API keys included, without
    giving them access to the general settings of the other apps. The keys
    are never sent to the browser: the input fields are always empty, a new
    value is encrypted when saved and only a masked hint is displayed.
    """

    _name = "credit.card.settings"
    _description = "Credit card settings"

    ai_provider = fields.Selection(
        [("claude", "Claude (Anthropic)"), ("gemini", "Gemini (Google)"), ("openai", "OpenAI")],
        string="AI provider", required=True,
        help="Service that reads the statement PDFs. The PDF and its content are sent to this third-party "
             "service, under the company account of the API key below.",
    )
    claude_model = fields.Char(
        string="Claude model",
        help="Claude model that reads the PDF, written as in the Anthropic documentation. Keep the proposed "
             "one unless you need another: a cheaper model costs less per statement, a more capable one reads "
             "complex statements better.",
    )
    gemini_model = fields.Char(
        string="Gemini model",
        help="Gemini model that reads the PDF, written as in the Google AI Studio documentation. Keep the "
             "proposed one unless you need another: a cheaper model costs less per statement, a more capable "
             "one reads complex statements better.",
    )
    openai_model = fields.Char(
        string="OpenAI model",
        help="OpenAI model that reads the PDF, written as in the OpenAI documentation. Keep the proposed one "
             "unless you need another: a cheaper model costs less per statement, a more capable one reads "
             "complex statements better.",
    )
    claude_api_key = fields.Char(
        string="New Claude API key", compute="_compute_api_key_inputs", inverse="_inverse_claude_api_key",
        groups="credit_card_management.group_credit_card_manager",
        help="API key of the company account, created in the Anthropic console. Paste it and save: it is "
             "stored encrypted and never shown again, so this field always looks empty. Leave it empty to "
             "keep the saved key.",
    )
    gemini_api_key = fields.Char(
        string="New Gemini API key", compute="_compute_api_key_inputs", inverse="_inverse_gemini_api_key",
        groups="credit_card_management.group_credit_card_manager",
        help="API key of the company account, created in Google AI Studio. Paste it and save: it is stored "
             "encrypted and never shown again, so this field always looks empty. Leave it empty to keep the "
             "saved key.",
    )
    openai_api_key = fields.Char(
        string="New OpenAI API key", compute="_compute_api_key_inputs", inverse="_inverse_openai_api_key",
        groups="credit_card_management.group_credit_card_manager",
        help="API key of the company account, created in the OpenAI platform. Paste it and save: it is "
             "stored encrypted and never shown again, so this field always looks empty. Leave it empty to "
             "keep the saved key.",
    )
    claude_api_key_hint = fields.Char(
        string="Claude key saved", compute="_compute_api_key_hints",
        help="Last characters of the saved key, to know which key is in use. Remove deletes it.",
    )
    gemini_api_key_hint = fields.Char(
        string="Gemini key saved", compute="_compute_api_key_hints",
        help="Last characters of the saved key, to know which key is in use. Remove deletes it.",
    )
    openai_api_key_hint = fields.Char(
        string="OpenAI key saved", compute="_compute_api_key_hints",
        help="Last characters of the saved key, to know which key is in use. Remove deletes it.",
    )
    ai_timeout = fields.Integer(
        string="AI timeout (seconds)",
        help="How long to wait for the provider to answer one statement. Long statements can take a few "
             "minutes. When the time runs out the reading ends with an error and is not retried, since the "
             "provider may still be processing (and charging) it: read the PDF again.",
    )
    ai_max_retries = fields.Integer(
        string="AI retries",
        help="How many more times a reading is tried when the provider is busy, overloaded or cannot be "
             "reached for a moment. An invalid key, a rejected request or a timeout are not retried.",
    )
    ai_max_file_mb = fields.Float(
        string="Maximum PDF size (MB)",
        help="Bigger PDFs are rejected before being sent, to avoid failed or expensive readings.",
    )
    ai_max_pages = fields.Integer(
        string="Maximum PDF pages",
        help="PDFs with more pages are rejected before being sent, to avoid failed or expensive readings.",
    )
    ai_min_confidence = fields.Float(
        string="Minimum AI confidence",
        help="From 0 to 1. The AI rates how sure it is of each line it reads; lines rated below this value "
             "are flagged to review. 0.8 means 80%.",
    )

    voucher_date_window = fields.Integer(
        string="Voucher date window (days)",
        help="Used for installments and for statements without period dates: the voucher (vendor bill) and "
             "its payment are searched this many days before and after the transaction date. Otherwise they are "
             "searched in the statement period.",
    )
    voucher_amount_tolerance = fields.Float(
        string="Voucher amount tolerance",
        help="Maximum difference accepted between the transaction and the bill or payment, in the "
             "transaction currency. Use it for rounding differences.",
    )
    voucher_auto_link = fields.Boolean(
        string="Link vouchers automatically",
        help="When exactly one bill matches a transaction, link it. If unchecked, the bill is only suggested "
             "and a person confirms it.",
    )
    voucher_request_on_process = fields.Boolean(
        string="Request vouchers when the process starts",
        help="When a statement moves to In process, email each cardholder the list of their transactions "
             "without a voucher (purchases, direct debits, installments and refunds). The request can also be "
             "sent at any time with Request vouchers.",
    )
    voucher_request_days = fields.Integer(
        string="Days to send the vouchers",
        help="Days the cardholder has to send the vouchers: the resulting date is written in the request "
             "email. It is informative, nothing is blocked when it passes.",
    )
    payment_generation = fields.Boolean(
        string="Allow payment generation",
        help="Lets credit card administrators create, with the card journal, the payment of a linked bill "
             "that has no payment yet. Off by default: payments are usually registered by accounting.",
    )

    close_requires_authorization = fields.Boolean(
        string="Close only with authorizations resolved",
        help="A statement cannot be marked as done while a purchase is still waiting to be authorized or "
             "not authorized.",
    )
    installment_voucher_mode = fields.Selection(
        [("full", "One document for the whole purchase"), ("per_installment", "One document per installment")],
        string="Installment vouchers",
        help="Purchases in installments: one document for the whole purchase (installments 2, 3... reuse the "
             "bill of the first one) or a separate document for each installment.",
    )
    close_requires_payment_review = fields.Boolean(
        string="Close only with wrong journal payments reviewed",
        help="A statement cannot be marked as done while a bill paid with a journal other than the card's is "
             "not marked as reviewed. The payment itself is never changed.",
    )
    close_requires_vouchers = fields.Boolean(
        string="Close only with every voucher found",
        help="A statement cannot be marked as done while a purchase has no voucher.",
    )
    close_with_open_claims = fields.Boolean(
        string="Allow closing with open claims",
        help="If checked, a statement can be marked as done while some of its transactions are still claimed "
             "to the bank (claims usually take longer than one statement). If unchecked, every claim must be "
             "resolved first.",
    )
    exclude_claims_from_closing = fields.Boolean(
        string="Leave claimed consumption out of the closing documents",
        help="If checked, the claimed transactions are left out of the closing documents. By default they are "
             "included, since the bank charges them until the claim is resolved.",
    )
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, required=True)
    debt_mode = fields.Selection(
        [("none", "Only report"), ("entry", "Journal entry")], string="Employee debt",
        help="What to do with the purchases the company does not authorize: only report them (the debt is "
             "handled outside Odoo) or create a journal entry with what the employee owes. Set per company.",
    )
    debt_journal_id = fields.Many2one(
        "account.journal", string="Employee debt journal",
        domain="[('type', '=', 'general'), ('company_id', '=', company_id)]",
        help="Miscellaneous journal where the employee debt entries are created.",
    )
    debt_account_id = fields.Many2one(
        "account.account", string="Employee receivable account",
        help="Account debited with what the employee owes the company.",
    )
    recovery_account_id = fields.Many2one(
        "account.account", string="Recovery account",
        help="Account credited with the recovery of the consumption, defined by accounting.",
    )
    debt_auto_post = fields.Boolean(
        string="Post employee debts",
        help="Post the employee debt entries when they are created. If unchecked, they stay in draft for "
             "accounting to review.",
    )

    @api.model
    def _check_manager(self):
        if not self.env.user.has_group("credit_card_management.group_credit_card_manager"):
            raise AccessError(_("Only credit card administrators can change these settings."))

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        service = self.env["credit.card.ai.service"]
        for field_name, key in PARAM_FIELDS.items():
            if field_name in fields_list:
                raw = service._param(key)
                field = self._fields[field_name]
                if field.type == "integer":
                    raw = int(float(raw or 0))
                elif field.type == "float":
                    raw = float(raw or 0)
                elif field.type == "boolean":
                    raw = raw in ("1", "True", "true")
                values[field_name] = raw
        company = self.env.company
        for field_name, company_field in COMPANY_FIELDS.items():
            if field_name in fields_list:
                value = company[company_field]
                values[field_name] = value.id if isinstance(value, models.BaseModel) else value
        return values

    def _compute_api_key_inputs(self):
        for settings in self:
            settings.claude_api_key = False
            settings.gemini_api_key = False
            settings.openai_api_key = False

    def _compute_api_key_hints(self):
        service = self.env["credit.card.ai.service"]
        hints = {provider: service._get_api_key_hint(provider) for provider in PROVIDERS}
        for settings in self:
            settings.claude_api_key_hint = hints["claude"]
            settings.gemini_api_key_hint = hints["gemini"]
            settings.openai_api_key_hint = hints["openai"]

    def _store_api_key(self, provider, value):
        if value:
            self._check_manager()
            self.env["credit.card.ai.service"]._set_api_key(provider, value)

    def _inverse_claude_api_key(self):
        for settings in self:
            settings._store_api_key("claude", settings.claude_api_key)

    def _inverse_gemini_api_key(self):
        for settings in self:
            settings._store_api_key("gemini", settings.gemini_api_key)

    def _inverse_openai_api_key(self):
        for settings in self:
            settings._store_api_key("openai", settings.openai_api_key)

    def execute(self):
        """Save the settings; called by the Settings screen (base_settings), like res.config.settings."""
        self.ensure_one()
        self._check_manager()
        for field_name in ("claude_model", "gemini_model", "openai_model"):
            # The model name goes into the request (and into the Gemini URL):
            # plain model names only.
            if self[field_name] and not MODEL_NAME_RE.fullmatch(self[field_name]):
                raise UserError(_("%(field)s: write only the model name, for example %(example)s.",
                                  field=self._fields[field_name].get_description(self.env)["string"],
                                  example=DEFAULTS[field_name]))
        params = self.env["ir.config_parameter"].sudo()
        service = self.env["credit.card.ai.service"]
        for field_name, key in PARAM_FIELDS.items():
            value = self[field_name]
            default = DEFAULTS.get(key, "")
            if self._fields[field_name].type == "boolean":
                params.set_param(service._param_key(key), "1" if value else "0")
                continue
            params.set_param(service._param_key(key), "" if value in (False, None) else str(value) or default)
        self.company_id.sudo().write({
            company_field: (self[field_name].id if isinstance(self[field_name], models.BaseModel) else self[field_name])
            for field_name, company_field in COMPANY_FIELDS.items()
        })
        return self._reopen()

    def _reopen(self):
        """Open the settings again from scratch (no record id in the URL, no pager),
        like the standard Settings screen does after saving."""
        action = self.env["ir.actions.actions"]._for_xml_id("credit_card_management.action_credit_card_settings")
        action["target"] = "main"
        return action

    def _clear_api_key(self, provider):
        self._check_manager()
        self.env["credit.card.ai.service"]._set_api_key(provider, "")
        return self._reopen()

    def action_clear_claude_key(self):
        return self._clear_api_key("claude")

    def action_clear_gemini_key(self):
        return self._clear_api_key("gemini")

    def action_clear_openai_key(self):
        return self._clear_api_key("openai")

    def action_open_setup(self):
        return self.env["ir.actions.actions"]._for_xml_id(
            "credit_card_management.action_credit_card_setup_wizard"
        )
