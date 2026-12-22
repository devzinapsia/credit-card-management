import base64
from unittest.mock import patch

from odoo.tests import HttpCase, tagged

from .common import CreditCardCommon, make_pdf

# Runs a scenario in the page: until() waits for a condition, and any error
# is reported as a failure of the test.
BROWSER_CODE = """
(async () => {
    const until = async (check, what) => {
        for (let attempt = 0; attempt < 200; attempt++) {
            const result = check();
            if (result) {
                return result;
            }
            await new Promise((resolve) => setTimeout(resolve, 50));
        }
        throw new Error("Timeout: " + what);
    };
    const byText = (selector, text) =>
        [...document.querySelectorAll(selector)].find((el) => el.textContent.includes(text));
    try {
        %s
        console.log("test successful");
    } catch (error) {
        console.error("Scenario failed: " + error.message);
    }
})();
"""


@tagged("post_install", "-at_install")
class TestOdoo20(CreditCardCommon):

    def test_views_load(self):
        views = self.env["ir.ui.view"].browse(self.env["ir.model.data"].sudo().search([
            ("module", "=", "credit_card_management"), ("model", "=", "ir.ui.view"),
        ]).mapped("res_id"))
        self.assertTrue(views)
        for view in views.filtered("model"):
            root = view.inherit_id or view
            self.env[view.model].get_view(root.id, root.type)

    def test_access_rights(self):
        operations = ("read", "write", "create", "unlink")
        for model in ("credit.card.bank", "credit.card.brand", "credit.card.account", "credit.card.charge.rule"):
            records = self.env[model]
            for operation in operations:
                self.assertTrue(records.with_user(self.cc_manager).has_access(operation), model)
                self.assertEqual(records.with_user(self.cc_user).has_access(operation), operation == "read", model)
                self.assertFalse(records.with_user(self.plain_user).has_access(operation), model)
        for operation in operations:
            self.assertTrue(self.env["credit.card.statement"].with_user(self.cc_user).has_access(operation))
            self.assertFalse(self.env["credit.card.statement"].with_user(self.plain_user).has_access(operation))

    def test_pdf_sent_by_the_browser(self):
        """The web client sends the file as base64 text."""
        pdf = make_pdf()
        Wizard = self.env["credit.card.statement.create.wizard"].with_user(self.cc_user)
        saved = Wizard.web_save({
            "brand_id": self.brand.id, "bank_journal_id": self.bank_journal.id,
            "pdf_file": base64.b64encode(pdf).decode(), "pdf_filename": "statement.pdf",
        }, {})
        statement = Wizard.browse(saved[0]["id"])._create_statement()
        self.assertEqual(statement.attachment_id.raw.content, pdf)

    def test_setup_finds_the_journal_by_its_bank_account(self):
        journal = self.env["account.journal"].create({"name": "Current account", "type": "bank", "code": "CACC"})
        journal.bank_account_id = self.env["res.partner.bank"].create({
            "account_number": "0001-123", "partner_id": self.company.partner_id.id, "bank_name": "Quillbank SA",
        })
        self._create_card_journal("Tarjeta de crédito - Visa - Quillbank - Jane Roe (7711)", "TCQ1")
        wizard = self.env["credit.card.setup.wizard"].create({})
        line = wizard.bank_line_ids.filtered(lambda bank: bank.name == "Quillbank")
        self.assertEqual(line.bank_journal_id, journal)


@tagged("post_install", "-at_install")
class TestScreens(CreditCardCommon, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for user in cls.cc_user | cls.cc_manager:
            if "color_scheme" in user._fields:  # Enterprise only
                user.sudo().res_users_settings_id.color_scheme = "light"

    def _open(self, url, scenario, login):
        self.browser_js(url, BROWSER_CODE % scenario, ready="!!document.querySelector('.o_form_view')", login=login)

    def test_reading_dialog(self):
        """The dialog waits for the reading and then shows the statement."""
        statement = self._create_statement()
        answers = iter(["queued", "processing"])

        def progress(record):
            status = next(answers, "done")
            return {"reading_status": status, "finished": status == "done"}

        with patch.object(self.registry["credit.card.statement"], "get_reading_progress", progress):
            self._open("/odoo/credit.card.statement/%s" % statement.id, """
                if (document.querySelector(".o-mail-Form-chatter.o-aside")) {
                    throw new Error("the chatter must be below the transactions");
                }
                (await until(() => document.querySelector("button[name=action_read_pdf]"), "read button")).click();
                await until(() => byText(".modal", "Waiting for the reading to start"), "dialog");
                await until(() => byText(".modal", "The AI service is reading the PDF"), "processing");
                await until(() => !document.querySelector(".modal"), "dialog closed");
                await until(() => document.querySelector(".o_form_view"), "statement");
            """, "cc_user")
        self.assertEqual(statement.reading_status, "queued")

    def test_reading_dialog_in_background(self):
        statement = self._create_statement()
        self._open("/odoo/credit.card.statement/%s" % statement.id, """
            (await until(() => document.querySelector("button[name=action_read_pdf]"), "read button")).click();
            (await until(() => byText(".modal button", "Continue in the background"), "dialog")).click();
            await until(() => !document.querySelector(".modal"), "dialog closed");
        """, "cc_user")

    def test_settings_show_the_field_help(self):
        self._open("/odoo/action-credit_card_management.action_credit_card_settings", """
            const mark = await until(
                () => document.querySelector(".o_form_label sup[data-tooltip-info]"), "field help");
            if (!JSON.parse(mark.dataset.tooltipInfo).field.help) {
                throw new Error("the help is empty");
            }
        """, "cc_manager")
