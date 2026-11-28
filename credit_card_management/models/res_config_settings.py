from odoo import fields, models

from .credit_card_ai_service import DEFAULTS, PARAM_PREFIX


class ResConfigSettings(models.TransientModel):
    """AI settings of the credit card module (system administrators only).

    The API keys are never sent to the browser: the input fields are always
    empty when the page opens, writing one encrypts it into a system
    parameter, and only a masked hint (``••••abcd``) is displayed.
    """

    _inherit = "res.config.settings"

    credit_card_ai_provider = fields.Selection(
        [("claude", "Claude (Anthropic)"), ("gemini", "Gemini (Google)"), ("openai", "OpenAI")],
        string="AI provider",
        config_parameter=PARAM_PREFIX + "ai_provider",
        default=DEFAULTS["ai_provider"],
        groups="base.group_system",
    )
    credit_card_claude_model = fields.Char(
        string="Claude model", config_parameter=PARAM_PREFIX + "claude_model",
        default=DEFAULTS["claude_model"], groups="base.group_system",
    )
    credit_card_gemini_model = fields.Char(
        string="Gemini model", config_parameter=PARAM_PREFIX + "gemini_model",
        default=DEFAULTS["gemini_model"], groups="base.group_system",
    )
    credit_card_openai_model = fields.Char(
        string="OpenAI model", config_parameter=PARAM_PREFIX + "openai_model",
        default=DEFAULTS["openai_model"], groups="base.group_system",
    )
    credit_card_claude_api_key = fields.Char(
        string="New Claude API key", compute="_compute_api_key_inputs", inverse="_inverse_claude_api_key",
        groups="base.group_system",
    )
    credit_card_gemini_api_key = fields.Char(
        string="New Gemini API key", compute="_compute_api_key_inputs", inverse="_inverse_gemini_api_key",
        groups="base.group_system",
    )
    credit_card_openai_api_key = fields.Char(
        string="New OpenAI API key", compute="_compute_api_key_inputs", inverse="_inverse_openai_api_key",
        groups="base.group_system",
    )
    credit_card_claude_api_key_hint = fields.Char(
        string="Claude key saved", compute="_compute_api_key_hints", groups="base.group_system",
    )
    credit_card_gemini_api_key_hint = fields.Char(
        string="Gemini key saved", compute="_compute_api_key_hints", groups="base.group_system",
    )
    credit_card_openai_api_key_hint = fields.Char(
        string="OpenAI key saved", compute="_compute_api_key_hints", groups="base.group_system",
    )
    credit_card_ai_timeout = fields.Integer(
        string="AI timeout (seconds)", config_parameter=PARAM_PREFIX + "ai_timeout",
        default=int(DEFAULTS["ai_timeout"]), groups="base.group_system",
    )
    credit_card_ai_max_retries = fields.Integer(
        string="AI retries", config_parameter=PARAM_PREFIX + "ai_max_retries",
        default=int(DEFAULTS["ai_max_retries"]), groups="base.group_system",
    )
    credit_card_ai_max_file_mb = fields.Float(
        string="Maximum PDF size (MB)", config_parameter=PARAM_PREFIX + "ai_max_file_mb",
        default=float(DEFAULTS["ai_max_file_mb"]), groups="base.group_system",
    )
    credit_card_ai_max_pages = fields.Integer(
        string="Maximum PDF pages", config_parameter=PARAM_PREFIX + "ai_max_pages",
        default=int(DEFAULTS["ai_max_pages"]), groups="base.group_system",
    )
    credit_card_ai_min_confidence = fields.Float(
        string="Minimum AI confidence", config_parameter=PARAM_PREFIX + "ai_min_confidence",
        default=float(DEFAULTS["ai_min_confidence"]), groups="base.group_system",
        help="Lines read with a lower confidence are flagged for review.",
    )

    def _compute_api_key_inputs(self):
        for settings in self:
            settings.credit_card_claude_api_key = False
            settings.credit_card_gemini_api_key = False
            settings.credit_card_openai_api_key = False

    def _compute_api_key_hints(self):
        service = self.env["credit.card.ai.service"]
        hints = {provider: service._get_api_key_hint(provider) for provider in ("claude", "gemini", "openai")}
        for settings in self:
            settings.credit_card_claude_api_key_hint = hints["claude"]
            settings.credit_card_gemini_api_key_hint = hints["gemini"]
            settings.credit_card_openai_api_key_hint = hints["openai"]

    def _store_api_key(self, provider, value):
        if value:
            self.env["credit.card.ai.service"]._set_api_key(provider, value)

    def _inverse_claude_api_key(self):
        for settings in self:
            settings._store_api_key("claude", settings.credit_card_claude_api_key)

    def _inverse_gemini_api_key(self):
        for settings in self:
            settings._store_api_key("gemini", settings.credit_card_gemini_api_key)

    def _inverse_openai_api_key(self):
        for settings in self:
            settings._store_api_key("openai", settings.credit_card_openai_api_key)

    def _clear_api_key(self, provider):
        self.env["credit.card.ai.service"]._set_api_key(provider, "")
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_credit_card_clear_claude_key(self):
        return self._clear_api_key("claude")

    def action_credit_card_clear_gemini_key(self):
        return self._clear_api_key("gemini")

    def action_credit_card_clear_openai_key(self):
        return self._clear_api_key("openai")

    def action_credit_card_setup(self):
        return self.env["ir.actions.actions"]._for_xml_id(
            "credit_card_management.action_credit_card_setup_wizard"
        )
