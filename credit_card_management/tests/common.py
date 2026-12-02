import base64
import copy
import io
from contextlib import contextmanager
from datetime import date
from unittest.mock import patch

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.tests import new_test_user
from odoo.tools.pdf import PdfWriter

from ..models.credit_card_ai_service import DEFAULTS, PARAM_PREFIX
from ..services.ai import ReadResult

# Synthetic statement: fake holders, fake digits, amounts that balance.
# ARS: 1000 - 1000 + 500 + 300 + 100 + 21 = 921
# USD: 5 - 5 + 1.99 + 1.99 = 3.98
# The payments ("SU PAGO") go to the totals, not to the lines (D-T40).
PAYLOAD = {
    "statement": {
        "bank_name": "Banco Test",
        "card_brand": "VISA BUSINESS",
        "closing_date": "2026-10-08",
        "due_date": "2026-10-19",
        "previous_closing_date": "2026-09-10",
        "totals": [
            {"currency": "ARS", "previous_balance": 1000.0, "total_to_pay": 921.0},
            {"currency": "USD", "previous_balance": 5.0, "total_to_pay": 3.98},
        ],
    },
    "cards": [
        {"card_last_digits": "6811", "holder_name": "ROE JANE", "totals": [{"currency": "ARS", "amount": 500.0}]},
        {"card_last_digits": "6829", "holder_name": "DOE JOHN", "totals": [
            {"currency": "ARS", "amount": 300.0}, {"currency": "USD", "amount": 3.98},
        ]},
    ],
    "transactions": [
        {"card_last_digits": None, "holder_name": None, "date": "2026-09-21", "description": "SU PAGO EN PESOS",
         "reference": None, "line_type": "payment", "amount": -1000.0, "currency": "ARS",
         "converted_amount": None, "converted_currency": None, "installment_number": None,
         "installment_total": None, "confidence": 0.99, "notes": None},
        {"card_last_digits": None, "holder_name": None, "date": "2026-09-21", "description": "SU PAGO EN USD",
         "reference": None, "line_type": "payment", "amount": -5.0, "currency": "USD",
         "converted_amount": None, "converted_currency": None, "installment_number": None,
         "installment_total": None, "confidence": 0.99, "notes": None},
        {"card_last_digits": "6811", "holder_name": "ROE JANE", "date": "2026-09-20", "description": "AUTOPISTA TEST",
         "reference": "000001", "line_type": "purchase", "amount": 500.0, "currency": "ARS",
         "converted_amount": None, "converted_currency": None, "installment_number": None,
         "installment_total": None, "confidence": 0.95, "notes": None},
        {"card_last_digits": "6829", "holder_name": "DOE JOHN", "date": "2026-09-15", "description": "TIENDA TEST",
         "reference": "000555", "line_type": "installment", "amount": 300.0, "currency": "ARS",
         "converted_amount": None, "converted_currency": None, "installment_number": 2,
         "installment_total": 6, "confidence": 0.95, "notes": None},
        {"card_last_digits": "6829", "holder_name": "DOE JOHN", "date": "2026-09-12", "description": "CLOUD STORAGE",
         "reference": "A1", "line_type": "purchase", "amount": 1.99, "currency": "USD",
         "converted_amount": None, "converted_currency": None, "installment_number": None,
         "installment_total": None, "confidence": 0.95, "notes": None},
        {"card_last_digits": "6829", "holder_name": "DOE JOHN", "date": "2026-09-12", "description": "CLOUD STORAGE",
         "reference": "A1", "line_type": "purchase", "amount": 1.99, "currency": "USD",
         "converted_amount": None, "converted_currency": None, "installment_number": None,
         "installment_total": None, "confidence": 0.95, "notes": None},
        {"card_last_digits": None, "holder_name": None, "date": "2026-10-08", "description": "COMISION MANT DE CTA",
         "reference": None, "line_type": "fee", "amount": 100.0, "currency": "ARS",
         "converted_amount": None, "converted_currency": None, "installment_number": None,
         "installment_total": None, "confidence": 0.95, "notes": None},
        {"card_last_digits": None, "holder_name": None, "date": "2026-10-08", "description": "DB IVA 21%",
         "reference": None, "line_type": "tax", "amount": 21.0, "currency": "ARS",
         "converted_amount": None, "converted_currency": None, "installment_number": None,
         "installment_total": None, "confidence": 0.95, "notes": "Base 100,00"},
    ],
}

FAKE_KEY = "sk-ant-test-0123456789abcdefWXYZ"


def make_pdf(pages=1):
    writer = PdfWriter()
    for _index in range(pages):
        writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


class FakeReader:
    """Stands in for a provider adapter: no network, ever."""

    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error
        self.calls = 0
        self.args = None

    def read(self, pdf_bytes, prompt, schema):
        self.calls += 1
        self.args = (pdf_bytes, prompt, schema)
        if self.error:
            raise self.error
        return ReadResult(copy.deepcopy(self.payload), "{}", "fake-model", 1000, 500)


class CreditCardCommon(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Messages are asserted in English whatever the admin language is.
        cls.env = cls.env(context=dict(cls.env.context, lang="en_US"))
        cls.env.user.group_ids = [(4, cls.env.ref("credit_card_management.group_credit_card_manager").id)]
        cls.company = cls.env.company
        # Tests never depend on the settings of the database they run in
        # (zinapsia staging closes only with every voucher found): every
        # setting starts at its default.
        params = cls.env["ir.config_parameter"].sudo()
        for key, value in DEFAULTS.items():
            params.set_param(PARAM_PREFIX + key, value)
        # Closing rules of later phases are switched on by their own tests.
        params.set_param("credit_card_management.close_requires_authorization", "0")
        params.set_param("credit_card_management.close_requires_payment_review", "0")
        # The reading writes its messages in the requester's language.
        cls.env["res.lang"]._activate_lang("en_US")
        (cls.env.user.partner_id | cls.company.partner_id).lang = "en_US"
        cls.ars = cls.env.ref("base.ARS")
        cls.usd = cls.env.ref("base.USD")
        (cls.ars | cls.usd).active = True
        cls.bank_partner = cls.env["res.partner"].create({
            "name": "Banco Test Sociedad Anonima", "is_company": True, "supplier_rank": 3,
        })
        cls.bank_journal = cls.env["account.journal"].create({
            "name": "Banco Test 0001", "type": "bank", "code": "BTST",
        })
        cls.liability = cls.env["account.account"].create({
            "name": "Tarjeta de credito Visa Test a pagar", "code": "219991",
            "account_type": "liability_credit_card",
        })
        cls.emp_jane = cls.env["hr.employee"].sudo().create({"name": "ROE, JANE"})
        cls.emp_john = cls.env["hr.employee"].sudo().create({"name": "DOE, JOHN"})
        cls.journal_jane = cls._create_card_journal("Tarjeta de crédito - Visa - Test - Jane Roe (6811)", "TCT1")
        cls.journal_john = cls._create_card_journal("Tarjeta de crédito - Visa - Test - John Doe (6829)", "TCT2")
        cls.bank = cls.env["credit.card.bank"].create({
            "name": "Test", "code": "TEST", "partner_id": cls.bank_partner.id,
            "bank_journal_id": cls.bank_journal.id,
        })
        cls.brand = cls.env["credit.card.brand"].create({
            "bank_id": cls.bank.id, "brand": "visa", "liability_account_id": cls.liability.id,
        })
        cls.card_jane = cls.env["credit.card.account"].create({
            "brand_id": cls.brand.id, "journal_id": cls.journal_jane.id,
            "employee_id": cls.emp_jane.id, "last_digits": "6811",
        })
        cls.card_john = cls.env["credit.card.account"].create({
            "brand_id": cls.brand.id, "journal_id": cls.journal_john.id,
            "employee_id": cls.emp_john.id, "last_digits": "6829",
        })
        cls.cc_user = new_test_user(cls.env(su=True), login="cc_user", name="Card user",
            groups="base.group_user,credit_card_management.group_credit_card_user",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )
        cls.cc_manager = new_test_user(cls.env(su=True), login="cc_manager", name="Card manager",
            groups="base.group_user,credit_card_management.group_credit_card_manager",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )
        cls.plain_user = new_test_user(
            cls.env(su=True), login="plain_user", name="Plain user", groups="base.group_user",
            company_id=cls.company.id, company_ids=[(6, 0, cls.company.ids)],
        )

    @classmethod
    def _create_card_journal(cls, name, code):
        return cls.env["account.journal"].create({
            "name": name, "type": "credit", "code": code, "default_account_id": cls.liability.id,
        })

    def _create_statement(self, pdf=None, env=None):
        env = env or self.env
        wizard = env["credit.card.statement.create.wizard"].create({
            "brand_id": self.brand.id,
            "bank_journal_id": self.bank_journal.id,
            "description": "Visa test October",
            "date_from": date(2026, 9, 11),
            "date_to": date(2026, 10, 8),
            "closing_date": date(2026, 10, 8),
            "due_date": date(2026, 10, 19),
            "pdf_file": base64.b64encode(pdf or make_pdf()),
            "pdf_filename": "statement.pdf",
        })
        return wizard._create_statement()

    @contextmanager
    def fake_ai(self, reader):
        with patch.object(
            self.registry["credit.card.ai.service"], "_get_reader", lambda _self, config: reader,
        ):
            yield reader

    def _read(self, statement, payload=None, error=None):
        reader = FakeReader(payload if payload is not None else PAYLOAD, error)
        statement.action_read_pdf()
        with self.fake_ai(reader):
            self.env["credit.card.statement"]._cron_read_queued_statements()
        return reader
