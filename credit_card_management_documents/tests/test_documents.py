from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged
from odoo.tools import BinaryBytes

from odoo.addons.credit_card_management.tests.common import CreditCardCommon


@tagged("post_install", "-at_install")
class TestStatementDocuments(CreditCardCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cardholder = new_test_user(
            cls.env(su=True), login="holder_docs", name="Holder",
            groups="credit_card_management.group_credit_card_cardholder",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )

    def _document_of(self, statement):
        return self.env["documents.document"].sudo().search([("attachment_id", "=", statement.attachment_id.id)])

    def test_pdf_goes_to_the_bank_folder(self):
        statement = self._create_statement(env=self.env(user=self.cc_user))
        document = self._document_of(statement)
        self.assertEqual(len(document), 1)
        self.assertEqual(document.folder_id, self.bank.documents_folder_id)
        root = self.company.credit_card_documents_folder_id
        self.assertEqual(document.folder_id.folder_id, root)
        self.assertEqual(document.folder_id.name, self.bank.name)
        self.assertEqual(set(document.tag_ids.mapped("name")), {self.brand.name, "2026"})
        self.assertEqual(document.partner_id, self.bank_partner)
        # The file is not duplicated and stays linked to the statement.
        self.assertEqual(statement.attachment_id.res_model, "credit.card.statement")
        self.assertEqual(statement.attachment_id.res_id, statement.id)
        second = self._create_statement()
        self.assertEqual(self._document_of(second).folder_id, document.folder_id)
        self.assertEqual(len(root.children_ids.filtered(lambda f: f.type == "folder")), 1)

    def test_year_tag_added_when_the_reading_fills_the_date(self):
        from odoo.addons.credit_card_management.tests.common import FakeReader, PAYLOAD, make_pdf

        wizard = self.env["credit.card.statement.create.wizard"].create({
            "brand_id": self.brand.id, "bank_journal_id": self.bank_journal.id,
            "pdf_file": BinaryBytes(make_pdf()), "pdf_filename": "statement.pdf",
        })
        action = wizard.action_create_and_read()
        statement = self.env["credit.card.statement"].browse(action["params"]["statement_id"])
        self.assertNotIn("2026", self._document_of(statement).tag_ids.mapped("name"))
        with self.fake_ai(FakeReader(PAYLOAD)):
            self.env["credit.card.statement"]._cron_read_queued_statements()
        self.assertIn("2026", self._document_of(statement).tag_ids.mapped("name"))

    def test_pdf_named_with_closing_date_bank_and_brand(self):
        """AAAA_MM_DD_Resumen_Tarjeta_<BANK>_<Brand>.pdf once the closing date is read (D-T38)."""
        from odoo.addons.credit_card_management.tests.common import FakeReader, PAYLOAD, make_pdf

        self.env["res.lang"]._activate_lang("es_AR")
        # Uploaded by a user working in Spanish, read in English: the name must
        # change in both languages.
        wizard = self.env["credit.card.statement.create.wizard"].with_context(lang="es_AR").create({
            "brand_id": self.brand.id, "bank_journal_id": self.bank_journal.id,
            "pdf_file": BinaryBytes(make_pdf()), "pdf_filename": "statement.pdf",
        })
        action = wizard.action_create_and_read()
        statement = self.env["credit.card.statement"].browse(action["params"]["statement_id"])
        self.assertEqual(self._document_of(statement).name, "statement.pdf", "no closing date yet")
        with self.fake_ai(FakeReader(PAYLOAD)):
            self.env["credit.card.statement"]._cron_read_queued_statements()
        expected = "2026_10_08_Resumen_Tarjeta_TEST_Visa.pdf"
        self.assertEqual(self._document_of(statement).name, expected)
        # Same name for a user working in Spanish (translatable document name).
        self.assertEqual(self._document_of(statement).with_context(lang="es_AR").name, expected)
        self.assertEqual(statement.attachment_id.name, expected)
        # A second statement of the same brand and month: _2, like its number (-2).
        second = self._create_statement()
        self.assertTrue(second.name.endswith("-2"))
        self.assertEqual(self._document_of(second).name, "2026_10_08_Resumen_Tarjeta_TEST_Visa_2.pdf")

    def test_folder_only_for_credit_card_users(self):
        statement = self._create_statement()
        root = self.company.credit_card_documents_folder_id
        self.assertEqual(root.access_internal, "none")
        self.assertEqual(root.access_via_link, "none")
        roles = {access.partner_id: access.role for access in root.access_ids if access.role}
        self.assertEqual(roles.get(self.cc_user.partner_id), "view")
        self.assertEqual(roles.get(self.cc_manager.partner_id), "edit")
        self.assertNotIn(self.plain_user.partner_id, roles)
        self.assertNotIn(self.cardholder.partner_id, roles)
        document = self._document_of(statement)
        self.assertTrue(document.with_user(self.cc_user).read(["name"]))
        for user in (self.plain_user, self.cardholder):
            self.assertFalse(self.env["documents.document"].with_user(user).search([("id", "=", document.id)]))
            with self.assertRaises(AccessError):
                document.with_user(user).read(["name"])

    def test_chatter_attachments_stay_out(self):
        statement = self._create_statement()
        statement.message_post(body="note", attachments=[("note.txt", b"hello")])
        documents = self.env["documents.document"].sudo().search([
            ("res_model", "=", "credit.card.statement"), ("res_id", "=", statement.id),
        ])
        self.assertEqual(documents, self._document_of(statement))

    def test_members_follow_the_groups(self):
        self._create_statement()
        root = self.company.credit_card_documents_folder_id
        self.cc_user.sudo().group_ids = [(3, self.env.ref("credit_card_management.group_credit_card_user").id)]
        self.company._credit_card_sync_documents_access()
        self.assertNotIn(self.cc_user.partner_id, root.access_ids.filtered("role").partner_id)
        settings = self.env["credit.card.settings"].with_user(self.cc_manager).create({"ai_provider": "claude"})
        settings.action_credit_card_sync_documents()

    def test_views_load(self):
        views = self.env["ir.ui.view"].browse(self.env["ir.model.data"].sudo().search([
            ("module", "=", "credit_card_management_documents"), ("model", "=", "ir.ui.view"),
        ]).mapped("res_id"))
        self.assertTrue(views)
        for view in views:
            root = view.inherit_id or view
            self.env[view.model].get_view(root.id, root.type)

    def test_group_shared_by_hand_is_removed(self):
        """Odoo 20 can share a folder with a whole group: the statements stay closed."""
        self._create_statement()
        root = self.company.credit_card_documents_folder_id
        group = self.env["res.group.functional"].sudo().create({"name": "Everybody"})
        root.sudo().action_update_access_rights(groups={group: ("view", False)})
        self.assertIn(group, root.access_ids.group_id)
        self.company._credit_card_sync_documents_access()
        self.assertFalse(root.access_ids.group_id)
