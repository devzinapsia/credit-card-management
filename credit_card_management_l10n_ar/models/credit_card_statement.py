from odoo import fields, models


class CreditCardStatement(models.Model):
    _inherit = "credit.card.statement"

    def _prepare_closing_document_vals(self, kind, currency, lines):
        vals = super()._prepare_closing_document_vals(kind, currency, lines)
        journal = self.env["account.journal"].browse(vals.get("journal_id"))
        doc_type = (
            self.bank_id.charges_document_type_id if kind == "charges" else self.bank_id.consumption_document_type_id
        )
        if journal.l10n_latam_use_documents and doc_type:
            vals["l10n_latam_document_type_id"] = doc_type.id
            if doc_type.code == "39":
                # The bank issues no number for document 39: it is built from
                # the document date, as accounting does (D-T47).
                vals["l10n_latam_document_number"] = self._document_39_number(doc_type, vals)
        return vals

    def _document_39_number(self, doc_type, vals):
        """Number of a document 39: 0YYYY-0000MMDD; when it already exists for
        the bank and type, one more digit is added at the end (0000MMDD1,
        0000MMDD2...), e.g. 02026-00001126, then 02026-00011261."""
        self.ensure_one()
        day = fields.Date.to_date(vals.get("invoice_date")) or self.closing_date or fields.Date.context_today(self)
        partner = self.env["res.partner"].browse(vals.get("partner_id")).commercial_partner_id
        base = day.strftime("%m%d")
        Move = self.env["account.move"].sudo()
        for suffix in [""] + [str(n) for n in range(1, 1000)]:
            number = "%05d-%08d" % (day.year, int(base + suffix))
            taken = Move.search_count([
                ("commercial_partner_id", "=", partner.id),
                ("l10n_latam_document_type_id", "=", doc_type.id),
                # The number is not stored: it is the end of the name
                # ("OC-A 02026-00001126").
                "|", ("name", "=", number), ("name", "=like", "%% %s" % number),
                ("company_id", "=", self.company_id.id),
                ("state", "!=", "cancel"),
                ("move_type", "in", ("in_invoice", "in_refund")),
            ], limit=1)
            if not taken:
                return number
        return False
