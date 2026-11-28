from odoo import api, models, tools

from ..services import crypto
from ..services.ai import get_reader

PARAM_PREFIX = "credit_card_management."
PROVIDERS = ("claude", "gemini", "openai")
DEFAULTS = {
    "ai_provider": "claude",
    "claude_model": "claude-sonnet-5-5",
    "gemini_model": "gemini-3.8-flash",
    "openai_model": "gpt-6.2-sol",
    "ai_timeout": "300",
    "ai_max_retries": "2",
    "ai_max_file_mb": "20",
    "ai_max_pages": "100",
    "ai_max_output_tokens": "32000",
    "ai_min_confidence": "0.8",
}


class CreditCardAiService(models.AbstractModel):
    """Access to the AI settings and the encrypted provider credentials.

    The credentials are stored encrypted in system parameters and are only
    decrypted server side, right before calling the provider. Nothing here
    returns a credential to the web client.
    """

    _name = "credit.card.ai.service"
    _description = "Credit card AI service"

    @api.model
    def _param_key(self, key):
        return PARAM_PREFIX + key

    @api.model
    def _param(self, key):
        value = self.env["ir.config_parameter"].sudo().get_param(PARAM_PREFIX + key)
        return value if value not in (None, False, "") else DEFAULTS.get(key, "")

    @api.model
    def _encryption_secret(self):
        return tools.config.get("credit_card_management_key") or (
            self.env["ir.config_parameter"].sudo().get_param("database.secret")
        )

    @api.model
    def _set_api_key(self, provider, value):
        assert provider in PROVIDERS
        token = crypto.encrypt(value.strip(), self._encryption_secret()) if value else ""
        self.env["ir.config_parameter"].sudo().set_param(PARAM_PREFIX + provider + "_api_key", token)

    @api.model
    def _get_api_key(self, provider):
        assert provider in PROVIDERS
        token = self.env["ir.config_parameter"].sudo().get_param(PARAM_PREFIX + provider + "_api_key")
        return crypto.decrypt(token, self._encryption_secret())

    @api.model
    def _get_api_key_hint(self, provider):
        return crypto.mask(self._get_api_key(provider))

    @api.model
    def _get_config(self):
        provider = self._param("ai_provider")
        return {
            "provider": provider,
            "model": self._param(provider + "_model") if provider in PROVIDERS else "",
            "timeout": int(self._param("ai_timeout")),
            "max_retries": int(self._param("ai_max_retries")),
            "max_file_mb": float(self._param("ai_max_file_mb")),
            "max_pages": int(self._param("ai_max_pages")),
            "max_output_tokens": int(self._param("ai_max_output_tokens")),
            "min_confidence": float(self._param("ai_min_confidence")),
        }

    @api.model
    def _get_reader(self, config):
        """Hook: build the provider adapter. Tests replace it with a fake."""
        provider = config["provider"]
        return get_reader(
            provider,
            api_key=self._get_api_key(provider) if provider in PROVIDERS else "",
            model=config["model"],
            timeout=config["timeout"],
            max_retries=config["max_retries"],
            max_output_tokens=config["max_output_tokens"],
        )
