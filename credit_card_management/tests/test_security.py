import copy

from odoo.exceptions import AccessError
from odoo.tests import tagged

from ..services import crypto
from ..services.sanitize import mask_pan
from .common import FAKE_KEY, PAYLOAD, CreditCardCommon

FULL_PAN = "4509123412346811"


@tagged("post_install", "-at_install")
class TestSecurity(CreditCardCommon):

    def test_full_card_number_never_stored(self):
        payload = copy.deepcopy(PAYLOAD)
        payload["transactions"][2]["card_last_digits"] = FULL_PAN
        payload["transactions"][2]["description"] = "PURCHASE CARD %s" % FULL_PAN
        payload["transactions"][2]["notes"] = "Card 4509 1234 1234 6811"
        payload["cards"][0]["card_last_digits"] = FULL_PAN
        statement = self._create_statement()
        self._read(statement, payload)
        line = statement.transaction_ids.filtered(lambda t: t.extracted_card_digits == "6811")
        self.assertEqual(line.card_account_id, self.card_jane)
        self.assertTrue(line.needs_review)
        self.assertIn("truncated", line.ai_review_reason)
        stored = " ".join(str(v) for v in line.read([
            "description", "ai_notes", "raw_item", "extracted_card_digits", "ai_review_reason",
        ])[0].values())
        self.assertNotIn(FULL_PAN, stored)
        self.assertNotIn("4509 1234 1234 6811", stored)
        raw = statement.ai_log_ids.response_attachment_id.raw.decode()
        self.assertNotIn(FULL_PAN, raw)
        self.assertNotIn("4509 1234 1234 6811", raw)
        self.assertIn("6811", raw)
        self.assertEqual(statement.card_total_ids.filtered(lambda t: t.card_last_digits == "6811").card_account_id,
                         self.card_jane)

    def test_mask_pan_keeps_amounts(self):
        self.assertEqual(mask_pan("total 21.840.550,32"), "total 21.840.550,32")
        self.assertEqual(mask_pan("card 4509-1234-1234-6811"), "card **** **** **** 6811")

    def test_api_key_encrypted_and_never_returned(self):
        Settings = self.env["credit.card.settings"].with_user(self.cc_manager)
        settings = Settings.create({"ai_provider": "claude", "claude_api_key": FAKE_KEY})
        settings.action_save()
        stored = self.env["ir.config_parameter"].sudo().get_param("credit_card_management.claude_api_key")
        self.assertTrue(stored.startswith(crypto.PREFIX))
        self.assertNotIn(FAKE_KEY, stored)
        self.assertNotIn(FAKE_KEY[-12:], stored)
        self.assertEqual(self.env["credit.card.ai.service"]._get_api_key("claude"), FAKE_KEY)
        fresh = Settings.create({"ai_provider": "claude"})
        values = fresh.read(["claude_api_key", "claude_api_key_hint", "claude_model"])[0]
        self.assertFalse(values["claude_api_key"])
        self.assertEqual(values["claude_api_key_hint"], "••••WXYZ")
        self.assertEqual(values["claude_model"], "claude-sonnet-5-5")
        # Saving again without a new key keeps the stored one.
        fresh.write({"claude_model": "claude-haiku-5-5"})
        fresh.action_save()
        self.assertEqual(self.env["credit.card.ai.service"]._get_api_key("claude"), FAKE_KEY)
        self.assertEqual(self.env["credit.card.ai.service"]._get_config()["model"], "claude-haiku-5-5")
        fresh.action_clear_claude_key()
        self.assertEqual(self.env["credit.card.ai.service"]._get_api_key("claude"), "")

    def test_settings_only_for_module_administrators(self):
        with self.assertRaises(AccessError):
            self.env["credit.card.settings"].with_user(self.cc_user).create({"ai_provider": "claude"})
        with self.assertRaises(AccessError):
            self.env["credit.card.settings"].with_user(self.plain_user).create({"ai_provider": "claude"})

    def test_wrong_secret_cannot_decrypt(self):
        token = crypto.encrypt(FAKE_KEY, "secret-a")
        self.assertEqual(crypto.decrypt(token, "secret-a"), FAKE_KEY)
        self.assertEqual(crypto.decrypt(token, "secret-b"), "")

    def test_no_access_without_group(self):
        statement = self._create_statement()
        with self.assertRaises(AccessError):
            statement.with_user(self.plain_user).read(["name"])
        with self.assertRaises(AccessError):
            self.env["credit.card.statement"].with_user(self.plain_user).search([])

    def test_user_cannot_change_configuration(self):
        with self.assertRaises(AccessError):
            self.bank.with_user(self.cc_user).write({"amount_tolerance": 10})
        with self.assertRaises(AccessError):
            self.env["credit.card.account"].with_user(self.cc_user).create({
                "brand_id": self.brand.id, "journal_id": self.journal_jane.id,
                "employee_id": self.emp_jane.id, "last_digits": "1111",
            })
        self.bank.with_user(self.cc_manager).write({"amount_tolerance": 10})
        with self.assertRaises(AccessError):
            self.env["credit.card.ai.log"].with_user(self.cc_manager).create({"statement_id": 1})

    def test_multi_company_rule(self):
        other = self.env["res.company"].create({"name": "Other company"})
        self.cc_user.company_ids = [(4, other.id)]
        statement = self._create_statement()
        statement_other = self._create_statement()
        statement_other.with_context(credit_card_allow_done_write=True).company_id = other
        visible = self.env["credit.card.statement"].with_user(self.cc_user).with_context(
            allowed_company_ids=[self.company.id],
        ).search([("id", "in", (statement | statement_other).ids)])
        self.assertEqual(visible, statement)
