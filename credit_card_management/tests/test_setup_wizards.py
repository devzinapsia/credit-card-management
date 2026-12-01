import copy
import re

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged

from ..wizards.setup_wizard import parse_journal_name
from .common import PAYLOAD, CreditCardCommon


@tagged("post_install", "-at_install")
class TestSetupWizard(CreditCardCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.zetabank_partner = cls.env["res.partner"].create({
            "name": "Banco Zetabank Sociedad Anonima", "is_company": True, "supplier_rank": 7,
        })
        cls.zetabank_journal = cls.env["account.journal"].create({
            "name": "Banco Zetabank 0001", "type": "bank", "code": "BGAT",
        })
        cls.liability_zetabank = cls.env["account.account"].create({
            "name": "Tarjeta de credito Visa Zetabank a pagar", "code": "219992",
            "account_type": "liability_credit_card",
        })
        cls.emp_juan = cls.env["hr.employee"].sudo().create({"name": "PEREZ, JUAN CARLOS"})
        cls.emp_ana = cls.env["hr.employee"].sudo().create({"name": "GOMEZ, ANA"})
        cls.j_juan = cls.env["account.journal"].create({
            "name": "Tarjeta de crédito - Visa - Zetabank - Juan Perez (7300)", "type": "credit",
            "code": "TCG1", "default_account_id": cls.liability_zetabank.id,
        })
        cls.j_ana = cls.env["account.journal"].create({
            "name": "Tarjeta de crédito - Visa - Zetabank - Ana (418)", "type": "credit",
            "code": "TCG2", "default_account_id": cls.liability_zetabank.id,
        })
        cls.j_odd = cls.env["account.journal"].create({
            "name": "Corporate card misc", "type": "credit", "code": "TCG3",
        })

    def test_parse_journal_name(self):
        self.assertEqual(
            parse_journal_name("Tarjeta de crédito - Cabal - Credicoop - Juan (4821)"),
            {"brand": "cabal", "bank_name": "Credicoop", "holder": "Juan", "digits": "4821"},
        )
        # Bank before brand is also understood.
        swapped = parse_journal_name("Tarjeta de Crédito - Galicia - Visa - Juan Perez (1325)")
        self.assertEqual((swapped["brand"], swapped["bank_name"], swapped["holder"], swapped["digits"]),
                         ("visa", "Galicia", "Juan Perez", "1325"))
        self.assertEqual(parse_journal_name("Tarjeta de crédito - Patagonia - Galicia - Ana (1111)")["brand"], "other")
        self.assertEqual(parse_journal_name("Card (123)")["digits"], "123")
        self.assertFalse(parse_journal_name("Card")["bank_name"])

    def _wizard(self):
        return self.env["credit.card.setup.wizard"].with_user(self.cc_manager).create({})

    def test_proposal(self):
        wizard = self._wizard()
        zetabank = wizard.bank_line_ids.filtered(lambda b: b.name == "Zetabank")
        self.assertEqual(zetabank.partner_id, self.zetabank_partner)
        self.assertEqual(zetabank.bank_journal_id, self.zetabank_journal)
        juan = wizard.card_line_ids.filtered(lambda c: c.journal_id == self.j_juan)
        self.assertEqual((juan.brand, juan.last_digits, juan.employee_id), ("visa", "7300", self.emp_juan))
        self.assertTrue(juan.selected)
        self.assertEqual(juan.liability_account_id, self.liability_zetabank)
        ana = wizard.card_line_ids.filtered(lambda c: c.journal_id == self.j_ana)
        self.assertEqual(ana.employee_id, self.emp_ana)
        odd = wizard.card_line_ids.filtered(lambda c: c.journal_id == self.j_odd)
        self.assertFalse(odd.selected)
        self.assertTrue(odd.note)
        # Already configured cards are recognised.
        jane = wizard.card_line_ids.filtered(lambda c: c.journal_id == self.journal_jane)
        self.assertEqual(jane.card_id, self.card_jane)

    def test_confirm_creates_and_is_idempotent(self):
        wizard = self._wizard()
        wizard.action_confirm()
        bank = self.env["credit.card.bank"].search([("name", "=", "Zetabank")])
        self.assertEqual(len(bank), 1)
        self.assertEqual(bank.bank_journal_id, self.zetabank_journal)
        self.assertEqual(bank.partner_id, self.zetabank_partner)
        brand = bank.brand_ids
        self.assertEqual(brand.brand, "visa")
        self.assertEqual(brand.liability_account_id, self.liability_zetabank)
        self.assertEqual(set(brand.card_ids.mapped("last_digits")), {"7300", "418"})
        counts = (self.env["credit.card.bank"].search_count([]), self.env["credit.card.account"].search_count([]))
        self._wizard().action_confirm()
        self.assertEqual(
            (self.env["credit.card.bank"].search_count([]), self.env["credit.card.account"].search_count([])),
            counts,
        )

    def test_refresh_reads_the_journals_again(self):
        wizard = Form(self.env["credit.card.setup.wizard"].with_user(self.cc_manager)).save()
        journal = self.env["account.journal"].browse(wizard.card_line_ids[:1].journal_id.id)
        journal.name = "Tarjeta de crédito - Visa - Refreshbank - Ana Gomez (9911)"
        action = wizard.action_refresh()
        self.assertEqual((action["res_model"], action["target"]), ("credit.card.setup.wizard", "new"))
        fresh = Form(self.env["credit.card.setup.wizard"].with_user(self.cc_manager).with_context(action["context"])).save()
        line = fresh.card_line_ids.filtered(lambda l: l.journal_id == journal)
        self.assertEqual((line.bank_name, line.last_digits), ("Refreshbank", "9911"))
        self.assertIn("Refreshbank", fresh.bank_line_ids.mapped("name"))

    def test_confirm_through_the_form(self):
        """Bug: confirming from the screen lost the read-only columns of the lines (journal)."""
        form = Form(self.env["credit.card.setup.wizard"].with_user(self.cc_manager))
        wizard = form.save()
        self.assertTrue(wizard.card_line_ids)
        self.assertTrue(all(wizard.card_line_ids.mapped("journal_id")))
        self.assertTrue(all(wizard.bank_line_ids.mapped("name")))
        wizard.action_confirm()
        self.assertEqual(self.env["credit.card.bank"].search_count([("name", "=", "Zetabank")]), 1)

    def test_confirm_requires_bank_journal(self):
        wizard = self._wizard()
        wizard.bank_line_ids.filtered(lambda b: b.name == "Zetabank").bank_journal_id = False
        with self.assertRaises(UserError):
            wizard.action_confirm()

    def test_typo_and_duplicate_digits_are_flagged(self):
        typo = self.env["account.journal"].create({
            "name": "Tarjeta de crédito - Visa - Zetabnak - Jane (1111)", "type": "credit",
            "code": "TCG4", "default_account_id": self.liability_zetabank.id,
        })
        duplicate = self.env["account.journal"].create({
            "name": "Tarjeta de crédito - Visa - Zetabank - Ana (7300)", "type": "credit",
            "code": "TCG5", "default_account_id": self.liability_zetabank.id,
        })
        wizard = self._wizard()
        typo_line = wizard.card_line_ids.filtered(lambda c: c.journal_id == typo)
        self.assertEqual(typo_line.bank_name, "Zetabank")
        self.assertFalse(typo_line.selected)
        self.assertIn("Zetabnak", typo_line.note)
        self.assertNotIn("Zetabnak", wizard.bank_line_ids.mapped("name"))
        dup_lines = wizard.card_line_ids.filtered(lambda c: c.journal_id in (duplicate | self.j_juan))
        self.assertEqual(len(dup_lines), 2)
        self.assertFalse(any(dup_lines.mapped("selected")))
        # Both journals are right: selecting them is allowed (only a warning).
        wizard.card_line_ids.filtered(lambda c: c.journal_id == typo).bank_name = False
        wizard.card_line_ids.filtered(lambda c: c.journal_id == typo).selected = False
        dup_lines[0].selected = dup_lines[1].selected = True
        wizard.action_confirm()
        cards = self.env["credit.card.account"].search([("journal_id", "in", (duplicate | self.j_juan).ids)])
        self.assertEqual(len(cards), 2)
        self.assertEqual(set(cards.mapped("last_digits")), {"7300"})
        self.assertEqual(cards[0].same_digits_card_ids, cards[1])

    def test_active_company_without_card_journals(self):
        """The wizard reads the active company; without card journals it says so."""
        other = self.env["res.company"].create({"name": "Second company without cards"})
        self.cc_manager.sudo().company_ids = [(4, other.id)]
        wizard = self.env["credit.card.setup.wizard"].with_user(self.cc_manager).with_context(
            allowed_company_ids=[other.id, self.company.id],
        ).create({})
        self.assertEqual(wizard.company_id, other)
        self.assertEqual(wizard.journal_count, 0)
        self.assertFalse(wizard.card_line_ids)
        main = self.env["credit.card.setup.wizard"].with_user(self.cc_manager).create({})
        self.assertEqual(main.company_id, self.company)
        self.assertEqual(main.journal_count, len(main.card_line_ids))
        self.assertTrue(main.card_line_ids)

    def test_bank_company_and_journal(self):
        other = self.env["res.company"].create({"name": "Second company for banks"})
        self.cc_manager.sudo().company_ids = [(4, other.id)]
        Bank = self.env["credit.card.bank"].with_user(self.cc_manager).with_context(
            allowed_company_ids=[other.id, self.company.id],
        )
        self.assertEqual(Form(Bank).company_id, other, "always the company you work in")
        other_journal = self.env["account.journal"].sudo().create({
            "name": "Other bank", "type": "bank", "code": "OBK", "company_id": other.id,
        })
        with self.assertRaises(ValidationError):
            Bank.create({"name": "Mixed", "code": "MIX", "partner_id": self.zetabank_partner.id,
                         "company_id": self.company.id, "bank_journal_id": other_journal.id})

    def test_card_form(self):
        other_bank = self.env["credit.card.bank"].create({
            "name": "Otherbank", "code": "OTHER", "partner_id": self.zetabank_partner.id,
            "bank_journal_id": self.bank_journal.id,
        })
        other_visa = self.env["credit.card.brand"].create({"bank_id": other_bank.id, "brand": "visa"})
        form = Form(self.env["credit.card.account"])
        self.assertEqual(form.company_id, self.company)
        self.assertNotIn("****", self.env["credit.card.account"].new({}).display_name or "")
        form.bank_id = other_bank
        form.brand_id = other_visa
        form.bank_id = self.bank
        self.assertFalse(form.brand_id, "a brand of another bank is cleared")
        form.brand_id = self.brand
        self.assertEqual(form.bank_id, self.bank)
        journal = self._create_card_journal("Tarjeta de crédito - Visa - Test - Worker (4321)", "TCW1")
        form.journal_id = journal
        form.employee_id = self.emp_jane
        form.last_digits = "4321"
        card = form.save()
        self.assertEqual(card.display_name, "%s ****4321 %s" % (self.brand.name, self.emp_jane.name))
        other = self.env["res.company"].create({"name": "Company of a foreign journal"})
        foreign = self.env["account.journal"].sudo().create({
            "name": "Foreign card", "type": "credit", "code": "FCC", "company_id": other.id,
        })
        with self.assertRaises(ValidationError):
            card.journal_id = foreign

    def test_only_managers(self):
        with self.assertRaises(AccessError):
            self.env["credit.card.setup.wizard"].with_user(self.cc_user).create({})


@tagged("post_install", "-at_install")
class TestCardReplacement(CreditCardCommon):

    def test_replaced_card_creates_journal_after_confirmation(self):
        payload = copy.deepcopy(PAYLOAD)
        for line in payload["transactions"][3:6]:
            line["card_last_digits"] = "5555"
        payload["cards"][1]["card_last_digits"] = "5555"
        statement = self._create_statement()
        self._read(statement, payload)
        lines = statement.transaction_ids.filtered(lambda t: t.extracted_card_digits == "5555")
        self.assertEqual(len(lines), 3)
        self.assertFalse(lines.card_account_id)
        self.assertIn("replaced card", lines[0].ai_review_reason)
        journals_before = self.env["account.journal"].search_count([("type", "=", "credit")])

        action = lines[0].with_user(self.cc_manager).action_replace_card()
        form = Form(self.env["credit.card.card.replace.wizard"].with_user(self.cc_manager).with_context(action["context"]))
        self.assertEqual(form.previous_card_id, self.card_john)
        self.assertEqual(form.employee_id, self.emp_john)
        self.assertEqual(form.journal_name, "Tarjeta de crédito - Visa - Test - John Doe (5555)")
        form.archive_previous = True
        form.save().action_confirm()

        self.assertEqual(self.env["account.journal"].search_count([("type", "=", "credit")]), journals_before + 1)
        new_card = lines.card_account_id
        self.assertEqual(len(new_card), 1)
        self.assertEqual(new_card.last_digits, "5555")
        self.assertEqual(new_card.employee_id, self.emp_john)
        self.assertEqual(new_card.replaced_card_id, self.card_john)
        self.assertEqual(new_card.journal_id.type, "credit")
        self.assertEqual(new_card.journal_id.default_account_id, self.liability)
        self.assertEqual(new_card.journal_id.name, "Tarjeta de crédito - Visa - Test - John Doe (5555)")
        self.assertFalse(self.card_john.active)
        self.assertEqual(statement.unidentified_count, 0)

    def test_replacement_only_for_managers(self):
        payload = copy.deepcopy(PAYLOAD)
        payload["transactions"][3]["card_last_digits"] = "5555"
        statement = self._create_statement()
        self._read(statement, payload)
        line = statement.transaction_ids.filtered(lambda t: t.extracted_card_digits == "5555")
        with self.assertRaises(AccessError):
            self.env["credit.card.card.replace.wizard"].with_user(self.cc_user).create({
                "transaction_id": line.id, "new_digits": "5555", "previous_card_id": self.card_john.id,
                "employee_id": self.emp_john.id, "journal_name": "x",
            })

    def test_every_setting_field_has_its_help(self):
        """Each field of the settings form shows its "?" help (patched label)."""
        Settings = self.env["credit.card.settings"]
        arch = Settings.get_views([(False, "form")])["views"]["form"]["arch"]
        names = set(re.findall(r'<field name="(\w+)"', arch)) - {"company_id"}
        self.assertTrue(names)
        missing = sorted(name for name in names if not Settings._fields[name].help)
        self.assertFalse(missing, "Settings fields without help: %s" % missing)
