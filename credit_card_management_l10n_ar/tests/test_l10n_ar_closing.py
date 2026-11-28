from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.credit_card_management.tests.common import CreditCardCommon
from odoo.tests import tagged


@tagged("post_install", "post_install_l10n", "-at_install")
class TestL10nArClosing(CreditCardCommon):

    @classmethod
    @AccountTestInvoicingCommon.setup_chart_template("ar_ri")
    def setUpClass(cls):
        super().setUpClass()
        cls.doc_39 = cls.env.ref("l10n_ar.dc_a_o_rg1415")
        purchase = cls.company_data["default_journal_purchase"]
        cls.non_fiscal = cls.env["account.journal"].create({
            "name": "Gastos No Fiscales", "type": "purchase", "code": "GNFT", "l10n_latam_use_documents": False,
        })
        cls.bank_partner.write({
            "l10n_ar_afip_responsibility_type_id": cls.env.ref("l10n_ar.res_IVARI").id,
            "l10n_latam_identification_type_id": cls.env.ref("l10n_ar.it_cuit").id,
            "vat": "30500001735",
        })
        cls.bank.write({
            "create_closing_documents": True,
            "consumption_journal_id": cls.non_fiscal.id,
            "charges_journal_id": purchase.id,
            "charges_account_id": cls.company_data["default_account_expense"].id,
        })

    def test_charges_document_type_39(self):
        self.assertEqual(self.bank.charges_document_type_id, self.doc_39)
        statement = self._create_statement()
        self._read(statement)
        statement.action_start_process()
        statement.action_done()
        charges = statement.closing_move_ids.filtered(lambda m: m.credit_card_document_kind == "charges")
        consumption = statement.closing_move_ids.filtered(lambda m: m.credit_card_document_kind == "consumption")
        self.assertTrue(charges)
        self.assertTrue(charges.l10n_latam_use_documents)
        self.assertEqual(charges.l10n_latam_document_type_id, self.doc_39)
        self.assertEqual(charges.state, "draft")
        self.assertEqual(len(consumption), 2)  # pesos and dollars
        self.assertFalse(any(consumption.mapped("l10n_latam_use_documents")))
        self.assertFalse(consumption.l10n_latam_document_type_id)
