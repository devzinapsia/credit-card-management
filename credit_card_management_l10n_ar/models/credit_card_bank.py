from odoo import fields, models


class CreditCardBank(models.Model):
    _inherit = "credit.card.bank"

    def _default_charges_document_type(self):
        # Documented circuit: document 39 (R.G. 1415) until the bank issues its
        # own settlement document (D-09).
        return self.env.ref("l10n_ar.dc_a_o_rg1415", raise_if_not_found=False)

    charges_document_type_id = fields.Many2one(
        "l10n_latam.document.type", string="Charges document type",
        default=_default_charges_document_type,
        domain="[('country_id.code', '=', 'AR'), ('internal_type', '=', 'invoice')]",
        help="Document type of the bank charges and taxes document, when its journal uses documents.",
    )
    consumption_document_type_id = fields.Many2one(
        "l10n_latam.document.type", string="Consumption document type",
        domain="[('country_id.code', '=', 'AR'), ('internal_type', '=', 'invoice')]",
        help="Only used when the consumption journal uses documents.",
    )
