import copy

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.credit_card_management.tests.common import PAYLOAD, CreditCardCommon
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
            "country_id": cls.env.ref("base.ar").id,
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

    def test_document_type_only_for_journals_with_documents(self):
        """A journal without documents clears and disables its document type;
        a journal with documents gets the 39 back for the charges."""
        purchase = self.company_data["default_journal_purchase"]
        self.assertTrue(self.bank.charges_journal_use_documents)
        self.assertFalse(self.bank.consumption_journal_use_documents)
        self.assertFalse(self.bank.consumption_document_type_id)
        self.bank.consumption_journal_id = purchase
        self.bank.consumption_document_type_id = self.doc_39
        self.bank.consumption_journal_id = self.non_fiscal
        self.assertFalse(self.bank.consumption_document_type_id)
        self.bank.charges_journal_id = self.non_fiscal
        self.assertFalse(self.bank.charges_journal_use_documents)
        self.assertFalse(self.bank.charges_document_type_id)
        self.bank.charges_journal_id = purchase
        self.assertEqual(self.bank.charges_document_type_id, self.doc_39)

    def test_charges_document_39_with_printed_vat_and_perceptions_posts(self):
        """D-T42: one fee line with VAT 21% and the perceptions, all with the
        printed amounts, as a 39 A that can be posted (synthetic figures)."""
        Chart = self.env["account.chart.template"].with_company(self.company)
        vat21 = Chart.ref("ri_tax_vat_21_compras")
        perc_vat = Chart.ref("ri_tax_percepcion_iva_sufrida")  # fixed tax
        # "PERCEP IVA ..." also contains "IVA": the first rule in order wins,
        # so the perception rule goes first (as the banks print it).
        self.brand.charge_rule_ids = [
            (0, 0, {"sequence": 5, "keyword": "PERCEP", "line_type": "tax", "booking": "perception",
                    "tax_id": perc_vat.id}),
            (0, 0, {"sequence": 10, "keyword": "IVA", "line_type": "tax", "booking": "vat", "tax_id": vat21.id}),
        ]
        payload = copy.deepcopy(PAYLOAD)
        lines = payload["transactions"]
        next(l for l in lines if l["description"] == "DB IVA 21%")["amount"] = 20.95
        lines.append(dict(lines[-1], description="PERCEP IVA RG 3%", amount=3.0, notes="Base 100,00"))
        totals = payload["statement"]["totals"]
        ars = next(t for t in totals if t["currency"] == "ARS")
        ars["total_to_pay"] = round(ars["total_to_pay"] - 21.0 + 20.95 + 3.0, 2)
        statement = self._create_statement()
        self._read(statement, payload)
        statement.action_start_process()
        statement.action_done()
        charges = statement.closing_move_ids.filtered(lambda m: m.credit_card_document_kind == "charges")
        self.assertEqual(charges.l10n_latam_document_type_id, self.doc_39)
        self.assertEqual(charges.invoice_line_ids.tax_ids, vat21 | perc_vat)
        amounts = {l.tax_line_id: l.amount_currency for l in charges.line_ids if l.tax_line_id}
        self.assertEqual(amounts, {vat21: 20.95, perc_vat: 3.0})
        # D-T47: the 39 is numbered from its date (closing 2026-10-08).
        self.assertEqual(charges.l10n_latam_document_number, "02026-00001008")
        charges.action_post()
        self.assertEqual(charges.state, "posted")
        amounts = {l.tax_line_id: l.amount_currency for l in charges.line_ids if l.tax_line_id}
        self.assertEqual(amounts, {vat21: 20.95, perc_vat: 3.0})
        self.assertAlmostEqual(charges.amount_total, 100.0 + 20.95 + 3.0)
        # D-T48: back to in process deletes the posted 39 and the drafts.
        statement.action_reopen()
        self.assertEqual(statement.state, "in_process")
        self.assertFalse(charges.exists())
        self.assertFalse(statement.closing_move_ids)

    def test_document_39_number_from_the_date_and_one_more_digit_when_repeated(self):
        first = self._create_statement()
        self._read(first)
        first.action_start_process()
        first.action_done()
        charges = first.closing_move_ids.filtered(lambda m: m.credit_card_document_kind == "charges")
        self.assertEqual(charges.l10n_latam_document_number, "02026-00001008")
        self.assertTrue(charges.name.endswith("02026-00001008"))
        # Another statement of the bank closed the same day (the first one is
        # still a draft: drafts count too): one more digit.
        second = self._create_statement()
        self._read(second)
        second.action_start_process()
        second.action_done()
        charges2 = second.closing_move_ids.filtered(lambda m: m.credit_card_document_kind == "charges")
        self.assertEqual(charges2.l10n_latam_document_number, "02026-00010081")
        # The consumption documents use a journal without documents: no number.
        consumption = first.closing_move_ids.filtered(lambda m: m.credit_card_document_kind == "consumption")
        self.assertFalse(any(consumption.mapped("l10n_latam_use_documents")))

    def test_views_load(self):
        views = self.env["ir.ui.view"].browse(self.env["ir.model.data"].sudo().search([
            ("module", "=", "credit_card_management_l10n_ar"), ("model", "=", "ir.ui.view"),
        ]).mapped("res_id"))
        self.assertTrue(views)
        for view in views:
            root = view.inherit_id or view
            self.env[view.model].get_view(root.id, root.type)
