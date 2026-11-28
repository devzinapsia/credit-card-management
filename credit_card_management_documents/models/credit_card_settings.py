from odoo import _, fields, models


class CreditCardSettings(models.TransientModel):
    _inherit = "credit.card.settings"

    documents_folder_id = fields.Many2one(
        related="company_id.credit_card_documents_folder_id", string="Statements folder",
    )

    def action_credit_card_sync_documents(self):
        self._check_manager()
        self.company_id._credit_card_documents_root()
        self.company_id._credit_card_sync_documents_access()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Documents"),
                "message": _("The members of the card statements folder were updated."),
                "type": "success",
            },
        }
