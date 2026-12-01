from odoo import Command, models


class CreditCardStatement(models.Model):
    """The statement PDF also lives in Documents (FRD 2: documents / attachments)."""

    _name = "credit.card.statement"
    _inherit = ["credit.card.statement", "documents.mixin"]

    def _set_pdf(self, pdf_bytes, filename):
        # The document is created below, as superuser: credit card users only
        # view the folder. Chatter attachments never go to Documents.
        attachment = super(CreditCardStatement, self.with_context(no_document=True))._set_pdf(pdf_bytes, filename)
        self._credit_card_store_in_documents(attachment)
        return attachment

    def _credit_card_store_in_documents(self, attachment):
        """Publish the statement PDF in the bank folder; the file stays linked to the statement."""
        self.ensure_one()
        self.company_id._credit_card_sync_documents_access()
        statement = self.sudo().with_context(credit_card_statement_pdf=True)
        vals = statement._get_document_vals(attachment)
        if vals:
            return self.env["documents.document"].sudo().create(vals)
        return self.env["documents.document"]

    def _after_header_dates(self):
        # The PDF is stored before it is read: add the year tag once the
        # closing date is known. Tags added by people are kept (link only).
        super()._after_header_dates()
        Document = self.env["documents.document"].sudo()
        for statement in self.filtered("attachment_id"):
            documents = Document.search([("attachment_id", "=", statement.attachment_id.id)])
            tags = statement.sudo()._get_document_tags()
            if documents and tags:
                documents.write({"tag_ids": [Command.link(tag.id) for tag in tags]})

    def _check_create_documents(self):
        return bool(self.env.context.get("credit_card_statement_pdf")) and super()._check_create_documents()

    def _get_document_folder(self):
        if not self.bank_id:
            return self.env["documents.document"]
        return self.bank_id._credit_card_documents_folder()

    def _get_document_partner(self):
        return self.bank_id.partner_id

    def _get_document_tags(self):
        Tag = self.env["documents.tag"].sudo()
        names = [self.brand_id.name]
        if self.closing_date:
            names.append(str(self.closing_date.year))
        tags = Tag.browse()
        for name in filter(None, names):
            tags |= Tag.search([("name", "=", name)], limit=1) or Tag.create({"name": name})
        return tags
