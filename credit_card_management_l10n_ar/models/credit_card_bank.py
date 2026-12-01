from odoo import api, fields, models


class CreditCardBank(models.Model):
    _inherit = "credit.card.bank"

    def _default_charges_document_type(self):
        # Documented circuit: document 39 (R.G. 1415) until the bank issues its
        # own settlement document (D-09).
        return self.env.ref("l10n_ar.dc_a_o_rg1415", raise_if_not_found=False)

    consumption_journal_use_documents = fields.Boolean(
        related="consumption_journal_id.l10n_latam_use_documents", string="Consumption journal uses documents",
        help="The consumption document type is only used, and editable, when this is set.",
    )
    charges_journal_use_documents = fields.Boolean(
        related="charges_journal_id.l10n_latam_use_documents", string="Charges journal uses documents",
        help="The charges document type is only used, and editable, when this is set.",
    )
    consumption_document_type_id = fields.Many2one(
        "l10n_latam.document.type", string="Consumption document type",
        compute="_compute_consumption_document_type_id", store=True, readonly=False,
        domain="[('country_id.code', '=', 'AR'), ('internal_type', '=', 'invoice')]",
        help="Only when the consumption journal uses documents; empty otherwise.",
    )
    charges_document_type_id = fields.Many2one(
        "l10n_latam.document.type", string="Charges document type",
        compute="_compute_charges_document_type_id", store=True, readonly=False,
        domain="[('country_id.code', '=', 'AR'), ('internal_type', '=', 'invoice')]",
        help="Document type of the bank charges and taxes document, when its journal uses documents "
             "(39 by default); empty otherwise.",
    )

    @api.depends("consumption_journal_id.l10n_latam_use_documents")
    def _compute_consumption_document_type_id(self):
        # A journal without documents has no document type: cleared, so it
        # never looks set when it is not used.
        for bank in self:
            if not bank.consumption_journal_id.l10n_latam_use_documents:
                bank.consumption_document_type_id = False

    @api.depends("charges_journal_id.l10n_latam_use_documents")
    def _compute_charges_document_type_id(self):
        for bank in self:
            if not bank.charges_journal_id.l10n_latam_use_documents:
                bank.charges_document_type_id = False
            elif not bank.charges_document_type_id:
                bank.charges_document_type_id = bank._default_charges_document_type()
