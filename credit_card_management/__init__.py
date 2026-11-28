from . import models
from . import wizards


def uninstall_hook(env):
    """Remove the module settings, including the encrypted AI credentials."""
    env["ir.config_parameter"].sudo().search([("key", "=like", "credit_card_management.%")]).unlink()
