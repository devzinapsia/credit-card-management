import re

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
            document = self.env["documents.document"].sudo().create(vals)
            self._credit_card_rename_pdf()
            return document
        return self.env["documents.document"]

    def _credit_card_pdf_name(self):
        """File name of the statement PDF (D-T38):
        ``AAAA_MM_DD_Resumen_Tarjeta_<BANK>_<Brand>.pdf`` with the closing
        date. The words are the client's format, in Spanish on purpose. A
        second statement of the same brand and month (number ending in -2)
        gets ``_2``. False while the closing date is unknown."""
        self.ensure_one()
        if not self.closing_date or not self.brand_id:
            return False
        bank = self.bank_id
        brand = dict(self.brand_id._fields["brand"].selection).get(self.brand_id.brand) or ""
        parts = [self.closing_date.strftime("%Y_%m_%d"), "Resumen_Tarjeta", (bank.code or bank.name or "").upper(), brand]
        # Only the -N after the year-month (GALICIA/VISA/2026-11-2), not the month.
        suffix = re.search(r"\d{4}-\d{2}-(\d+)$", self.name or "")
        if suffix:
            parts.append(suffix.group(1))
        return "_".join(re.sub(r"[^\w-]+", "_", part).strip("_") for part in parts if part) + ".pdf"

    def _credit_card_rename_pdf(self):
        """Give the statement PDF (attachment and document) its name.

        As superuser: the callers already passed the statement rights, and
        the document lives in a folder users only view.
        """
        Document = self.env["documents.document"].sudo()
        for statement in self.filtered("attachment_id"):
            name = statement._credit_card_pdf_name()
            attachment = statement.sudo().attachment_id
            if not name or attachment.name == name:
                continue
            attachment.name = name
            documents = Document.search([("attachment_id", "=", attachment.id)])
            documents.write({"name": name})
            # The document name is translatable: the same file name in every language.
            langs = [code for code, _name in self.env["res.lang"].get_installed()]
            for document in documents:
                document.update_field_translations("name", {code: name for code in langs})

    def write(self, vals):
        result = super().write(vals)
        if {"closing_date", "brand_id", "name"} & set(vals):
            self._credit_card_rename_pdf()
        return result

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
