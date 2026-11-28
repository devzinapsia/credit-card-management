from odoo import fields, models


class CreditCardBank(models.Model):
    _inherit = "credit.card.bank"

    documents_folder_id = fields.Many2one(
        "documents.document", string="Documents folder", readonly=True, copy=False,
        help="Subfolder of the card statements of this bank. Created automatically.",
    )

    def _credit_card_documents_folder(self):
        """Subfolder of the bank inside the company's card statements folder."""
        self.ensure_one()
        folder = self.sudo().documents_folder_id
        if folder and folder.active:
            return folder
        root = self.company_id._credit_card_documents_root()
        folder = self.env["documents.document"].sudo().create({
            "name": self.name,
            "type": "folder",
            "folder_id": root.id,
            "company_id": self.company_id.id,
            "owner_id": False,
        })
        self.sudo().documents_folder_id = folder
        return folder
