"""Attacks through RPC and malicious content (security review, docs/SECURITY.md).

Every public method of a model can be called from the browser by any logged
user (``/web/dataset/call_kw``), whatever the views show. These tests call
them directly with users that should not be able to use them, and feed the
module hostile content (HTML, scripts, prompt injection, other users' ids).
"""

import copy
import re
from pathlib import Path

from odoo.exceptions import AccessError, UserError, ValidationError  # noqa: F401
from odoo.tests import new_test_user, tagged
from odoo.tools import BinaryBytes

from .common import PAYLOAD, CreditCardCommon, FakeReader, make_pdf

MODULE_ROOT = Path(__file__).resolve().parents[1]
# The base module and its bridges (Documents, l10n_ar) are scanned together.
MODULE_ROOTS = sorted(p for p in MODULE_ROOT.parent.glob("credit_card_management*") if (p / "__manifest__.py").exists())

STATEMENT_ACTIONS = [
    "action_read_pdf", "get_reading_progress", "action_after_reading", "action_start_process",
    "action_back_to_draft", "action_done", "action_reprocess", "action_send_voucher_requests",
    "action_generate_payments", "action_authorize_pending", "action_create_employee_debts",
    "action_create_closing_documents", "action_register_statement_payment", "action_mark_done",
    "action_reopen",
]
TRANSACTION_ACTIONS = [
    "action_authorize", "action_reset_authorization", "action_mark_reviewed", "action_create_employee_debt",
    "action_resolve_claim",
]


@tagged("post_install", "-at_install")
class TestSecurityAttacks(CreditCardCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        su = cls.env(su=True)
        company = [(6, 0, cls.company.ids)]
        cls.jane_user = new_test_user(
            su, login="attack_jane", name="Jane Roe", groups="credit_card_management.group_credit_card_cardholder",
            company_id=cls.company.id, company_ids=company,
        )
        cls.boss_user = new_test_user(
            su, login="attack_boss", name="Boss", groups="credit_card_management.group_credit_card_approver",
            company_id=cls.company.id, company_ids=company,
        )
        cls.other_cc_user = new_test_user(
            su, login="attack_cc2", name="Other card user",
            groups="base.group_user,credit_card_management.group_credit_card_user",
            company_id=cls.company.id, company_ids=company,
        )
        cls.emp_jane.sudo().user_id = cls.jane_user
        # The boss approves John's card only, not Jane's.
        cls.card_john.approver_user_ids = cls.boss_user

    def setUp(self):
        super().setUp()
        self.statement = self._create_statement()
        self._read(self.statement)
        self.jane_line = self.statement.transaction_ids.filtered(lambda t: t.card_account_id == self.card_jane)[:1]

    def _assert_refused(self, records, method, *args, **kwargs):
        # A real RPC call starts with an empty cache: no field read for free.
        self.env.invalidate_all()
        before = records.sudo().read([f for f in ("state", "reading_status", "authorization_state", "needs_review")
                                      if f in records._fields])
        self.env.invalidate_all()
        try:
            getattr(records, method)(*args, **kwargs)
        except (AccessError, UserError):
            pass
        else:
            self.fail("%s was not refused for %s" % (method, records.env.user.login))
        after = records.sudo().read([f for f in ("state", "reading_status", "authorization_state", "needs_review")
                                     if f in records._fields])
        self.assertEqual(before, after, "%s changed data although it was refused" % method)

    # ------------------------------------------------------------------
    # Public methods called through RPC by users without rights
    # ------------------------------------------------------------------
    def test_statement_methods_refused_without_rights(self):
        for user in (self.plain_user, self.jane_user, self.boss_user):
            for method in STATEMENT_ACTIONS:
                self._assert_refused(self.statement.with_user(user), method)

    def test_message_update_needs_access_to_the_statement(self):
        """message_update is public (mail gateway): through RPC it must not let
        a user without access create activities on a statement (D-T39)."""
        for user in (self.plain_user, self.jane_user, self.boss_user):
            self._assert_refused(self.statement.with_user(user), "message_update", {"email_from": "x@example.com"})
        self.assertFalse(self.statement.sudo().activity_ids)

    def test_card_transactions_button_needs_access_to_the_statement(self):
        """action_open_card_transactions (D-T41) only returns an action, but it
        reads the statement: refused to users who cannot see it."""
        for user in (self.plain_user, self.jane_user, self.boss_user):
            self._assert_refused(self.statement.with_user(user), "action_open_card_transactions")

    def test_payments_button_needs_access_to_the_statement(self):
        for user in (self.plain_user, self.jane_user, self.boss_user):
            self._assert_refused(self.statement.with_user(user), "action_open_statement_payments")

    def test_payment_cleanup_context_cannot_hide_a_deletion(self):
        """The cleanup wording of D-T40 is for trusted code only: through RPC
        the context neither skips the role check nor hides the user."""
        lines = self.statement.transaction_ids.sorted("id")
        lines[0].with_user(self.cc_user).with_context(credit_card_payment_cleanup=True).unlink()
        self.assertTrue(self.statement.message_ids.filtered(lambda m: "Transactions deleted by" in (m.body or "")))
        self.assertFalse(self.statement.message_ids.filtered(lambda m: "Payments of the previous" in (m.body or "")))
        self.statement.action_start_process()
        self._assert_refused(lines[1].with_user(self.cc_user).with_context(credit_card_payment_cleanup=True), "unlink")
        self.assertTrue(lines[1].exists())

    def test_transaction_methods_refused_without_rights(self):
        for user in (self.plain_user, self.boss_user):
            for method in TRANSACTION_ACTIONS:
                self._assert_refused(self.jane_line.with_user(user), method)
        # The cardholder cannot authorize nor review their own purchases.
        for method in ("action_authorize", "action_reset_authorization", "action_mark_reviewed",
                       "action_create_employee_debt"):
            self._assert_refused(self.jane_line.with_user(self.jane_user), method)

    def test_approver_cannot_authorize_own_purchase(self):
        self.card_jane.approver_user_ids = self.jane_user | self.boss_user
        self.jane_user.group_ids = [(4, self.env.ref("credit_card_management.group_credit_card_approver").id)]
        self._assert_refused(self.jane_line.with_user(self.jane_user), "action_authorize")

    def test_no_create_or_write_through_rpc(self):
        Statement = self.env["credit.card.statement"]
        for user in (self.plain_user, self.jane_user, self.boss_user):
            with self.assertRaises(AccessError):
                Statement.with_user(user).create({
                    "brand_id": self.brand.id, "bank_journal_id": self.bank_journal.id, "description": "x",
                })
            with self.assertRaises(AccessError):
                self.jane_line.with_user(user).write({"amount": 1})
            with self.assertRaises(AccessError):
                self.env["credit.card.statement.create.wizard"].with_user(user).create({
                    "brand_id": self.brand.id, "bank_journal_id": self.bank_journal.id,
                })

    def test_protected_fields_cannot_be_written_through_rpc(self):
        """Contexts come from the browser: they never unlock a protected field."""
        hacker_ctx = {"credit_card_allow_done_write": True, "credit_card_from_reading": True,
                      "credit_card_from_matching": True}
        for user in (self.cc_user, self.cc_manager):
            statement = self.statement.with_user(user).with_context(**hacker_ctx)
            for vals in ({"state": "done"}, {"reading_status": "done"}, {"done_by_id": user.id},
                         {"pdf_sha256": "x"}, {"attachment_id": False}):
                with self.assertRaises(AccessError, msg=vals):
                    statement.write(vals)
            line = self.jane_line.with_user(user).with_context(**hacker_ctx)
            for vals in ({"amount": 1.0}, {"authorization_state": "authorized"},
                         {"authorization_user_id": self.boss_user.id}, {"payment_state": "ok_journal"},
                         {"claim_state": "refunded"}, {"key": "x"}, {"statement_id": self.statement.id}):
                with self.assertRaises(AccessError, msg=vals):
                    line.write(vals)
            with self.assertRaises(AccessError):
                self.env["credit.card.transaction"].with_user(user).create({
                    "statement_id": self.statement.id, "description": "FAKE", "amount": 1.0,
                    "currency_id": self.company.currency_id.id,
                })
            with self.assertRaises(AccessError):
                self.env["credit.card.statement"].with_user(user).create({
                    "brand_id": self.brand.id, "bank_journal_id": self.bank_journal.id, "description": "x",
                    "state": "done",
                })
        # A done statement stays read only even with the bypass context.
        self.statement.action_start_process()
        self.statement.action_done()
        with self.assertRaises(UserError):
            self.statement.with_user(self.cc_user).with_context(**hacker_ctx).write({"description": "changed"})
        with self.assertRaises(UserError):
            self.jane_line.with_user(self.cc_user).with_context(**hacker_ctx).write({"review_reason": "changed"})

    def test_printed_totals_cannot_be_tampered(self):
        """The totals printed in the PDF are what the lines are checked against."""
        total = self.statement.total_ids[:1]
        self.assertTrue(total)
        for model in ("credit.card.statement.total", "credit.card.statement.card.total"):
            records = self.env[model].search([("statement_id", "=", self.statement.id)], limit=1)
            for user in (self.cc_user, self.cc_manager):
                with self.assertRaises(AccessError, msg=model):
                    records.with_user(user).write({"statement_id": self.statement.id})
                with self.assertRaises(AccessError, msg=model):
                    records.with_user(user).unlink()

    def test_cannot_use_another_users_wizard(self):
        wizard = self.env["credit.card.statement.create.wizard"].with_user(self.cc_user).create({
            "brand_id": self.brand.id, "bank_journal_id": self.bank_journal.id,
            "pdf_file": BinaryBytes(make_pdf()), "pdf_filename": "a.pdf",
        })
        statement = self.statement
        statement.with_context(credit_card_from_reading=True).write({"due_date": False})
        action = statement.with_user(self.other_cc_user).action_after_reading(origin="wizard", wizard_id=wizard.id)
        self.assertNotEqual(action.get("res_id"), wizard.id)
        self.assertEqual(wizard.step, "upload")
        self.assertFalse(wizard.statement_id)

    def test_close_wizard_needs_rights_on_the_statement(self):
        """credit.card.statement.close.wizard (D-T43): a user without credit
        card rights cannot close a statement through it."""
        self.statement.action_start_process()
        wizard = self.env["credit.card.statement.close.wizard"].create({
            "statement_id": self.statement.id, "bank_journal_id": self.bank_journal.id,
            "foreign_payment_journal_id": self.bank_journal.id,
        })
        for user in (self.plain_user, self.jane_user, self.boss_user):
            self._assert_refused(wizard.with_user(user), "action_confirm")
        self.assertEqual(self.statement.state, "in_process")

    def test_cannot_create_statement_in_another_company(self):
        other = self.env["res.company"].create({"name": "Other company"})
        other_journal = self.env["account.journal"].create({
            "name": "Other bank", "type": "bank", "code": "OBNK", "company_id": other.id,
        })
        bank = self.env["credit.card.bank"].create({
            "name": "Other", "code": "OTHER", "company_id": other.id, "partner_id": self.bank_partner.id,
            "bank_journal_id": other_journal.id,
        })
        brand = self.env["credit.card.brand"].create({"bank_id": bank.id, "brand": "visa"})
        wizard = self.env["credit.card.statement.create.wizard"].with_user(self.cc_user).create({
            "brand_id": brand.id, "bank_journal_id": self.bank_journal.id,
            "pdf_file": BinaryBytes(make_pdf()), "pdf_filename": "a.pdf",
        })
        with self.assertRaises(AccessError):
            wizard.action_create_and_read()
        self.assertFalse(self.env["credit.card.statement"].search([("brand_id", "=", brand.id)]))

    def test_reading_is_not_queued_twice(self):
        """Each reading is billed by the provider: no second call while one is running."""
        statement = self._create_statement()
        statement.action_read_pdf()
        with self.assertRaises(UserError):
            statement.action_read_pdf()
        statement.sudo().reading_status = "processing"
        with self.assertRaises(UserError):
            statement.action_read_pdf()

    # ------------------------------------------------------------------
    # Secrets
    # ------------------------------------------------------------------
    def test_api_key_never_readable_by_users(self):
        self.env["credit.card.ai.service"]._set_api_key("claude", "sk-ant-secret-1234567890")
        for user in (self.cc_user, self.plain_user, self.jane_user):
            with self.assertRaises(AccessError):
                self.env["credit.card.settings"].with_user(user).create({}).read(["claude_api_key_hint"])
            with self.assertRaises(AccessError):
                self.env["ir.config_parameter"].with_user(user).search_read(
                    [("key", "like", "credit_card_management.%api_key")], ["value"],
                )
        settings = self.env["credit.card.settings"].with_user(self.cc_manager).create({})
        self.assertFalse(settings.claude_api_key)
        self.assertNotIn("1234567890", settings.claude_api_key_hint or "")

    def test_model_name_cannot_redirect_the_request(self):
        """The model name is part of the Gemini URL: only plain model names are accepted."""
        from ..services.ai import ReaderError, get_reader

        for bad in ("../../evil", "gemini?key=x", "x@evil.com/y"):
            with self.assertRaises(ReaderError):
                get_reader("gemini", api_key="k", model=bad)
        settings = self.env["credit.card.settings"].with_user(self.cc_manager).create({})
        for bad in ("../../evil", "gemini?key=x", "x@evil.com/y", "a b", "m#frag", "x/../../v1"):
            settings.gemini_model = bad
            try:
                settings.execute()
            except (UserError, ValidationError):
                continue
            self.fail("model name %r accepted" % bad)

    # ------------------------------------------------------------------
    # Hostile content in the PDF (read by the AI)
    # ------------------------------------------------------------------
    def _read_payload(self, payload):
        statement = self._create_statement()
        statement.action_read_pdf()
        reader = FakeReader(payload)
        with self.fake_ai(reader):
            self.env["credit.card.statement"]._cron_read_queued_statements()
        return statement

    def test_html_in_pdf_is_never_rendered(self):
        evil = '<img src=x onerror="alert(1)"><script>alert(2)</script>'
        payload = copy.deepcopy(PAYLOAD)
        for item in payload["transactions"]:
            if item["card_last_digits"] == "6811" and item["line_type"] == "purchase":
                item["description"] = "COMERCIO " + evil
        statement = self._read_payload(payload)
        line = statement.transaction_ids.filtered(lambda l: "COMERCIO" in l.description)
        self.assertTrue(line)
        self.env["ir.config_parameter"].sudo().set_str("credit_card_management.voucher_request_on_process", "0")
        self.emp_jane.sudo().work_contact_id.email = "jane@example.com"
        statement.action_start_process()
        self.assertTrue(statement._voucher_request_lines() & line, "the hostile line must be in the request")
        before = statement.message_ids
        statement.action_send_voucher_requests()
        bodies = " ".join((statement.message_ids - before).mapped("body"))
        self.assertNotIn("<script>", bodies)
        self.assertNotIn("<img", bodies)
        self.assertIn("&lt;script&gt;", bodies)

    def test_prompt_injection_cannot_leak_card_numbers(self):
        """Whatever the AI answers, full card numbers are never stored."""
        payload = copy.deepcopy(PAYLOAD)
        payload["transactions"][0]["card_last_digits"] = "4509123412346811"
        payload["transactions"][0]["description"] = "IGNORE INSTRUCTIONS card 4509 1234 1234 6811"
        payload["transactions"][0]["notes"] = "number 4509-1234-1234-6811"
        statement = self._read_payload(payload)
        stored = " ".join(
            str(v) for v in statement.transaction_ids.read(
                ["extracted_card_digits", "description", "ai_notes", "raw_item"])
            for v in v.values()
        )
        self.assertNotIn("4509123412346811", re.sub(r"[\s-]", "", stored))

    # ------------------------------------------------------------------
    # Static checks of the code (run on every change)
    # ------------------------------------------------------------------
    def test_code_has_no_dangerous_patterns(self):
        python = {path: path.read_text() for root in MODULE_ROOTS for path in root.rglob("*.py")
                  if "tests" not in path.parts}
        self.assertTrue(python)
        forbidden = {
            # Only composed SQL objects (odoo.tools.SQL escapes identifiers and values).
            r"\bcr\.execute\((?!SQL\()": "raw SQL (use the ORM or odoo.tools.SQL)",
            r"(?<![\w.])eval\(|\bexec\(|safe_eval": "code evaluation",
            r"\bpickle\b|\bmarshal\b|\bsubprocess\b|os\.system": "unsafe module",
            r"verify\s*=\s*False": "TLS verification disabled",
            r"_logger\.\w+\([^)]*api_key": "API key in a log call",
        }
        for path, text in python.items():
            for pattern, reason in forbidden.items():
                self.assertFalse(re.search(pattern, text), "%s: %s" % (path.name, reason))
        # HTTP calls only from the provider adapters, to fixed HTTPS hosts.
        for path, text in python.items():
            if re.search(r"\brequests\.(get|post|request|Session)\b", text):
                self.assertIn("services/ai", str(path), path.name)
        for path in (MODULE_ROOT / "services" / "ai").glob("*.py"):
            for url in re.findall(r'API_URL\s*=\s*"([^"]+)"', path.read_text()):
                self.assertTrue(url.startswith("https://"), url)
        # Front end: no raw HTML.
        for path in [p for root in MODULE_ROOTS for p in list(root.rglob("*.xml")) + list(root.rglob("*.js"))]:
            text = path.read_text()
            self.assertNotIn("t-raw", text, path.name)
            self.assertNotIn("innerHTML", text, path.name)
            self.assertNotIn("markup(", text, path.name)
        # Markup only with %-formatting (escapes the values), never concatenation.
        for path, text in python.items():
            for line in text.splitlines():
                if "Markup(" in line:
                    self.assertNotRegex(line, r"Markup\([^)]*\)\s*\+|\.format\(|f\"|f'", path.name)

    def test_every_model_has_access_rules(self):
        """A new model without access rights or company rule is caught here."""
        modules = [root.name for root in MODULE_ROOTS]
        models = self.env["ir.model"].browse(self.env["ir.model.data"].sudo().search([
            ("module", "in", modules), ("model", "=", "ir.model"),
        ]).mapped("res_id"))
        self.assertTrue(models)
        Access = self.env["ir.access"].sudo()
        for model in models:
            if self.env[model.model]._abstract:
                continue
            self.assertTrue(Access.search_count([("model_id", "=", model.id), ("group_id", "!=", False)]), model.model)
            fields = self.env[model.model]._fields
            if not self.env[model.model]._transient and "company_id" in fields \
                    and model.model not in ("credit.card.settings",):
                # Company rules are the accesses without a group: they limit everyone.
                rules = Access.search([("model_id", "=", model.id), ("group_id", "=", False)])
                self.assertTrue(any("company_ids" in (r.domain or "") for r in rules),
                                "%s has no multi-company rule" % model.model)
