from odoo import models


class CreditCardStatement(models.Model):
    _inherit = "credit.card.statement"

    def _prepare_closing_document_vals(self, kind, currency, lines):
        vals = super()._prepare_closing_document_vals(kind, currency, lines)
        journal = self.env["account.journal"].browse(vals.get("journal_id"))
        doc_type = (
            self.bank_id.charges_document_type_id if kind == "charges" else self.bank_id.consumption_document_type_id
        )
        if journal.l10n_latam_use_documents and doc_type:
            # The document number is entered by accounting: the document is
            # created in draft unless the bank posts them.
            vals["l10n_latam_document_type_id"] = doc_type.id
        return vals
