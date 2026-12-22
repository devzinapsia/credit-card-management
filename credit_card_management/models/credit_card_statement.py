import hashlib
import io
import json
import logging
import time
from collections import Counter
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models, modules
from odoo.exceptions import AccessError, UserError
from odoo.tools import BinaryBytes

from ..services.ai import ReaderError
from ..services.sanitize import dumps_sanitized, mask_pan, mask_secret
from ..services.statement_schema import (
    SCHEMA_VERSION, STATEMENT_JSON_SCHEMA, SchemaError, build_prompt, validate_and_normalize,
)
from .credit_card_transaction import CARD_LINE_TYPES, MATERIAL_AI_FIELDS

_logger = logging.getLogger(__name__)

READING_STATUS = [
    ("pending", "Not read"),
    ("queued", "Queued"),
    ("processing", "Reading"),
    ("done", "Read"),
    ("needs_review", "Read, to review"),
    ("error", "Reading error"),
]

# Fields that can still change on a done statement (chatter and activities).
# Set by the module actions only (after their rights checks, as superuser);
# never written directly through RPC, whatever the context says.
PROTECTED_FIELDS = frozenset({
    "state", "done_by_id", "done_date", "reading_status", "reading_message", "read_by_id",
    "voucher_request_user_id",
    "attachment_id", "pdf_sha256", "statement_payment_ids",
})
DONE_WRITABLE_FIELDS = {
    "message_main_attachment_id", "message_follower_ids", "activity_ids",
}


def _same_value(stored, new):
    """Compare a stored field value with a value read by the AI."""
    empty = (None, False, "")
    if stored in empty and new in empty:
        return True
    if isinstance(stored, (int, float)) and isinstance(new, (int, float)) and not isinstance(new, bool):
        return abs(stored - new) < 0.005
    return stored == new


class CreditCardStatement(models.Model):
    _name = "credit.card.statement"
    _description = "Credit card statement"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "closing_date desc, id desc"

    name = fields.Char(compute="_compute_name", store=True, readonly=True, index="trigram")
    description = fields.Char(required=True, tracking=True)
    brand_id = fields.Many2one(
        "credit.card.brand", string="Card brand", required=True, tracking=True, index=True,
        ondelete="restrict",
    )
    bank_id = fields.Many2one(related="brand_id.bank_id", store=True, index=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, index=True,
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    bank_journal_id = fields.Many2one(
        "account.journal", string="Bank journal", required=True, tracking=True,
        domain="[('type', '=', 'bank'), ('company_id', 'in', [company_id, False])]",
    )
    # The dates are read from the PDF: empty until the first reading, and
    # required to put the statement in process (asked by the wizard when the
    # PDF does not show them).
    date_from = fields.Date(string="Period from", tracking=True)
    date_to = fields.Date(string="Period to", tracking=True)
    closing_date = fields.Date(string="Closing date", tracking=True)
    due_date = fields.Date(string="Due date", tracking=True)
    attachment_id = fields.Many2one("ir.attachment", string="Statement PDF", readonly=True, copy=False)
    pdf_filename = fields.Char(related="attachment_id.name", string="PDF name")
    pdf_sha256 = fields.Char(string="PDF fingerprint", readonly=True, copy=False)
    state = fields.Selection(
        [("draft", "Draft"), ("in_process", "In process"), ("done", "Done")],
        string="Status", default="draft", required=True, readonly=True, tracking=True, copy=False,
    )
    reading_status = fields.Selection(
        READING_STATUS, string="Reading status", default="pending", required=True, readonly=True,
        tracking=True, copy=False,
    )
    reading_message = fields.Text(string="Reading message", readonly=True, copy=False)
    read_by_id = fields.Many2one("res.users", string="Reading requested by", readonly=True, copy=False)
    transaction_ids = fields.One2many("credit.card.transaction", "statement_id", string="Transactions")
    total_ids = fields.One2many("credit.card.statement.total", "statement_id", string="Totals")
    card_total_ids = fields.One2many("credit.card.statement.card.total", "statement_id", string="Subtotals per card")
    ai_log_ids = fields.One2many("credit.card.ai.log", "statement_id", string="AI readings")
    transaction_count = fields.Integer(
        compute="_compute_counts", string="Number of transactions",
        help="Transactions of the cards, whether their holder is known or not. Bank charges (fees, taxes, "
             "interest) and payments are not counted.",
    )
    review_count = fields.Integer(compute="_compute_counts", string="To review")
    unidentified_count = fields.Integer(compute="_compute_counts", string="Without card")
    ai_log_count = fields.Integer(compute="_compute_counts", string="Number of AI readings")
    totals_balanced = fields.Boolean(compute="_compute_totals_balanced", string="Totals balanced")
    amount_to_pay = fields.Monetary(
        compute="_compute_amount_to_pay", store=True, string="Total to pay",
        help="Total to pay in the company currency, as printed in the statement.",
    )
    foreign_currency_id = fields.Many2one(
        "res.currency", compute="_compute_amount_to_pay", store=True, string="Foreign currency",
    )
    amount_to_pay_foreign = fields.Monetary(
        compute="_compute_amount_to_pay", store=True, string="Total to pay (foreign currency)",
        currency_field="foreign_currency_id",
        help="Total to pay in foreign currency (usually US dollars), as printed in the statement.",
    )
    done_by_id = fields.Many2one("res.users", string="Closed by", readonly=True, copy=False)
    done_date = fields.Datetime(string="Closed on", readonly=True, copy=False)

    @api.constrains("date_from", "date_to", "closing_date", "due_date")
    def _check_dates(self):
        for statement in self:
            if statement.date_from and statement.date_to and statement.date_from > statement.date_to:
                raise UserError(_("The period start must be before its end."))
            if statement.closing_date and statement.due_date and statement.due_date < statement.closing_date:
                raise UserError(_("The due date cannot be before the closing date."))

    def _missing_dates(self):
        """Labels of the dates still empty (the PDF did not show them)."""
        self.ensure_one()
        return [self._fields[name].get_description(self.env)["string"]
                for name in ("closing_date", "due_date", "date_from", "date_to") if not self[name]]

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends("brand_id", "brand_id.bank_id.code", "closing_date")
    def _compute_name(self):
        for statement in self:
            if statement.state != "draft" and statement.name:
                # The number is frozen once the statement leaves draft: a
                # later change of the bank (code, new brand) never renames
                # statements in process or done.
                statement.name = statement.name
                continue
            statement.name = statement._get_statement_name()

    def _get_statement_name(self):
        """Hook: statement number ``<BANK>/<BRAND>/<YYYY-MM>`` of the closing month (D-T31).

        The brand is always there, so adding a brand to the bank never
        changes the numbering. A second statement of the same brand and
        month gets ``-2`` (then ``-3``...), the first one has no suffix.
        """
        self.ensure_one()
        if not self.brand_id or not self.closing_date:
            return _("New")
        base = self._statement_base_name()
        month_start = self.closing_date.replace(day=1)
        others = self.search([
            ("brand_id", "=", self.brand_id.id), ("closing_date", ">=", month_start),
            ("closing_date", "<", month_start + relativedelta(months=1)),
        ], order="id") - self._origin
        # Numbers of statements out of draft are frozen: never reuse them.
        taken = set(others.filtered(lambda s: s.state != "draft").mapped("name"))
        position = 1 + len(others.filtered(lambda s: not self._origin.id or s.id < self._origin.id))
        name = self._statement_name_with_suffix(base, position)
        while name in taken:
            position += 1
            name = self._statement_name_with_suffix(base, position)
        return name

    def _statement_base_name(self):
        self.ensure_one()
        bank = self.brand_id.bank_id
        return "%s/%s/%s" % (
            (bank.code or bank.name or "").upper(), self.brand_id.brand.upper(), self.closing_date.strftime("%Y-%m"),
        )

    @api.model
    def _statement_name_with_suffix(self, base, position):
        return base if position == 1 else "%s-%s" % (base, position)

    @api.model
    def _renumber_statements(self):
        """Give every statement, done ones included, the current numbering.

        Run once by the migration to 19.0.1.6.0 (user request, D-T31): the
        first statement of each brand and month (by creation) keeps the
        plain number, the next ones get -2, -3...
        """
        counter = Counter()
        statements = self.with_context(active_test=False).search(
            [("brand_id", "!=", False), ("closing_date", "!=", False)], order="id",
        )
        for statement in statements:
            base = statement._statement_base_name()
            counter[(statement.brand_id.id, base)] += 1
            name = self._statement_name_with_suffix(base, counter[(statement.brand_id.id, base)])
            if statement.name != name:
                statement.sudo().with_context(credit_card_allow_done_write=True).write({"name": name})
        return statements

    @api.depends("total_ids.amount_reported", "total_ids.currency_id", "company_id")
    def _compute_amount_to_pay(self):
        """Total to pay printed in the statement, local and foreign (D-T41)."""
        usd = self.env.ref("base.USD", raise_if_not_found=False)
        for statement in self:
            local = statement.company_id.currency_id
            totals = statement.total_ids
            statement.amount_to_pay = sum(totals.filtered(lambda t: t.currency_id == local).mapped("amount_reported"))
            foreign = totals.currency_id - local
            # Argentine statements have one foreign column (dollars).
            currency = foreign & usd if usd and usd in foreign else foreign[:1]
            statement.foreign_currency_id = currency or usd
            statement.amount_to_pay_foreign = sum(
                totals.filtered(lambda t: t.currency_id == currency).mapped("amount_reported")
            ) if currency else 0.0

    @api.depends(
        "transaction_ids.needs_review", "transaction_ids.card_account_id", "transaction_ids.line_type",
        "transaction_ids.extracted_card_digits", "ai_log_ids",
    )
    def _compute_counts(self):
        for statement in self:
            lines = statement.transaction_ids
            statement.transaction_count = len(lines.filtered(lambda t: t._is_card_transaction()))
            statement.review_count = len(lines.filtered("needs_review"))
            statement.unidentified_count = len(
                lines.filtered(lambda t: t.in_last_reading and not t.card_account_id and t._needs_card())
            )
            statement.ai_log_count = len(statement.ai_log_ids)

    @api.depends("total_ids.is_balanced", "card_total_ids.is_balanced")
    def _compute_totals_balanced(self):
        for statement in self:
            statement.totals_balanced = all(statement.total_ids.mapped("is_balanced")) and all(
                statement.card_total_ids.mapped("is_balanced")
            )

    @api.onchange("brand_id")
    def _onchange_brand_id(self):
        if self.brand_id and not self.bank_journal_id:
            self.bank_journal_id = self.brand_id.bank_id.bank_journal_id

    # ------------------------------------------------------------------
    # Lock of closed statements
    # ------------------------------------------------------------------
    def _check_protected_fields(self, field_names):
        protected = set(field_names) & PROTECTED_FIELDS
        if protected and not self.env.su:
            raise AccessError(_(
                "These fields of the statement are set by the module only: %s.", ", ".join(sorted(protected)),
            ))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_protected_fields(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._check_protected_fields(vals)
        allow_done = self.env.su and self.env.context.get("credit_card_allow_done_write")
        if not allow_done and not set(vals) <= DONE_WRITABLE_FIELDS:
            if self.filtered(lambda s: s.state == "done"):
                raise UserError(_("A done statement is read only. Corrections need a reversal or adjustment."))
        return super().write(vals)

    def unlink(self):
        if self.filtered(lambda s: s.state != "draft"):
            raise UserError(_("Only draft statements can be deleted."))
        return super().unlink()

    # ------------------------------------------------------------------
    # PDF
    # ------------------------------------------------------------------
    def _set_pdf(self, pdf_bytes, filename):
        """Attach the original PDF; it is kept for audit (FRD 3.1)."""
        self.ensure_one()
        attachment = self.env["ir.attachment"].create({
            # File names sometimes carry account or card numbers.
            "name": mask_pan(filename or "statement.pdf"),
            "raw": BinaryBytes(pdf_bytes),
            "mimetype": "application/pdf",
            "res_model": self._name,
            "res_id": self.id,
        })
        self.sudo().write({
            "attachment_id": attachment.id,
            "pdf_sha256": hashlib.sha256(pdf_bytes).hexdigest(),
            "reading_status": "pending",
        })
        return attachment

    def _get_pdf_info(self, pdf_bytes, config):
        """Check the PDF before sending it; returns the page count."""
        # Odoo's PDF layer: works with PyPDF2 (odoo.sh) and pypdf alike.
        from odoo.tools.pdf import PdfReader, PdfReadError

        size_mb = len(pdf_bytes) / (1024 * 1024)
        if size_mb > config["max_file_mb"]:
            raise ReaderError("too_large", _(
                "The PDF has %(size).1f MB; the maximum allowed is %(max)s MB.",
                size=size_mb, max=config["max_file_mb"],
            ))
        try:
            pages = len(PdfReader(io.BytesIO(pdf_bytes), strict=False).pages)
        except (PdfReadError, ValueError, OSError, KeyError, TypeError):
            raise ReaderError("invalid_pdf", _("The file is not a readable PDF.")) from None
        if pages > config["max_pages"]:
            raise ReaderError("too_large", _(
                "The PDF has %(pages)s pages; the maximum allowed is %(max)s.",
                pages=pages, max=config["max_pages"],
            ))
        return pages

    # ------------------------------------------------------------------
    # Reading with AI
    # ------------------------------------------------------------------
    def action_read_pdf(self):
        """Queue the AI reading; the cron reads it outside the web request."""
        self._check_user_rights()
        for statement in self:
            if statement.reading_status in ("queued", "processing"):
                # Every reading is billed by the provider: never two at once.
                raise UserError(_("The PDF of %s is already being read.", statement.name))
            if statement.state != "draft":
                raise UserError(_("The PDF can only be read while the statement is in draft."))
            if not statement.attachment_id:
                raise UserError(_("Attach the statement PDF first."))
        self.sudo().write({"reading_status": "queued", "reading_message": False, "read_by_id": self.env.user.id})
        self.env.ref("credit_card_management.ir_cron_read_statements")._trigger()
        if len(self) == 1:
            return self._reading_wait_action(origin="form")
        return True

    def _reading_wait_action(self, origin, wizard=None):
        """Client action showing a dialog while the cron reads the PDF."""
        self.ensure_one()
        return {
            "type": "ir.actions.client",
            "tag": "credit_card_statement_reading",
            "params": {
                "statement_id": self.id,
                "origin": origin,
                "wizard_id": wizard.id if wizard else False,
            },
        }

    def get_reading_progress(self):
        """Polled by the reading dialog."""
        self.ensure_one()
        self.check_access("read")
        return {
            "reading_status": self.reading_status,
            "finished": self.reading_status not in ("queued", "processing"),
        }

    def action_after_reading(self, origin="form", wizard_id=False):
        """Next screen once the reading ended (or the user stopped waiting).

        Missing dates are asked in the "New card statement" wizard; otherwise
        the statement is shown (reloaded when the reading started from it).
        """
        self.ensure_one()
        self.check_access("read")
        if self.state == "draft" and self.reading_status not in ("queued", "processing") and self._missing_dates():
            Wizard = self.env["credit.card.statement.create.wizard"]
            # Only the wizard of this user and statement: an id sent by the
            # browser could point to the wizard of someone else.
            wizard = Wizard.search([
                ("id", "=", int(wizard_id or 0)), ("create_uid", "=", self.env.uid),
                ("statement_id", "=", self.id),
            ], limit=1)
            return (wizard or Wizard)._open_complete_step(self)
        if origin == "form":
            return {"type": "ir.actions.client", "tag": "soft_reload"}
        return self._open_form()

    def _open_form(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            # Also returned through orm.call (reading dialog): the web client
            # needs the views there.
            "views": [(False, "form")],
            "target": "current",
        }

    @api.model
    def _cron_read_queued_statements(self, limit=10):
        testing = modules.module.current_test
        self._fail_stale_readings()
        statements = self.search([("reading_status", "=", "queued")], limit=limit, order="id")
        margin = self.env["credit.card.ai.service"]._get_config()["timeout"] + 60
        for index, statement in enumerate(statements, start=1):
            # Messages and issues are stored as text: write them in the
            # language of the user who asked for the reading.
            lang = statement.read_by_id.lang or statement.company_id.partner_id.lang or self.env.lang
            statement.with_context(lang=lang)._read_pdf_now(commit=not testing)
            if not testing:
                # One statement per transaction; also reports the cron progress.
                time_left = self.env["ir.cron"]._commit_progress(1, remaining=len(statements) - index)
                if time_left < margin:
                    # Not enough time for another call: the cron runs again.
                    self.env.ref("credit_card_management.ir_cron_read_statements")._trigger()
                    break

    @api.model
    def _fail_stale_readings(self, minutes=60):
        """Readings interrupted (worker killed, server restart) end in error.

        They are never re-sent automatically: the provider may have billed
        the call already. The user decides whether to read the PDF again.
        """
        limit = fields.Datetime.subtract(fields.Datetime.now(), minutes=minutes)
        stale = self.env["credit.card.ai.log"].sudo().search([
            ("status", "=", "running"), ("date_start", "<", limit),
        ])
        if not stale:
            return
        message = _("The reading was interrupted before finishing. Read the PDF again if needed.")
        stale.write({"status": "error", "error_message": message, "date_end": fields.Datetime.now()})
        stale.statement_id.filtered(lambda s: s.reading_status == "processing").write({
            "reading_status": "error", "reading_message": message,
        })

    def _read_pdf_now(self, commit=False):
        """Read the PDF with the configured AI provider and store the lines.

        Every attempt is logged in ``credit.card.ai.log``. The log row is
        created (and committed when ``commit``) before calling the provider,
        so an interrupted call still leaves an audit trail. The business part
        runs in a savepoint: on any error it is rolled back but the error
        status and the log are still saved (UAT-03).
        """
        self.ensure_one()
        service = self.env["credit.card.ai.service"]
        config = service._get_config()
        pdf_bytes = self.attachment_id.raw.content
        clock = time.monotonic()
        log = self.env["credit.card.ai.log"].sudo().create({
            "statement_id": self.id,
            "user_id": (self.read_by_id or self.env.user).id,
            "provider": config["provider"] if config["provider"] in ("claude", "gemini", "openai") else False,
            "model_name": config["model"],
            "date_start": fields.Datetime.now(),
            "status": "running",
            "schema_version": SCHEMA_VERSION,
            "pdf_sha256": hashlib.sha256(pdf_bytes).hexdigest(),
            "pdf_size": len(pdf_bytes),
        })
        self.sudo().write({"reading_status": "processing"})
        if commit:
            self.env.cr.commit()
        log_vals = {}
        result = None
        try:
            with self.env.cr.savepoint():
                log_vals["page_count"] = self._get_pdf_info(pdf_bytes, config)
                reader = service._get_reader(config)
                result = reader.read(pdf_bytes, build_prompt(self.brand_id.ai_instructions), STATEMENT_JSON_SCHEMA)
                log_vals.update(
                    model_name=result.model or config["model"],
                    input_tokens=result.input_tokens or 0,
                    output_tokens=result.output_tokens or 0,
                )
                data, issues = validate_and_normalize(result.payload)
                # The reading is a system process: it writes the lines read
                # (protected fields) as superuser.
                stats = self.sudo()._apply_reading(data, issues, config)
                self.sudo().transaction_ids._match_vouchers()
            status = "needs_review" if stats["needs_review"] else "done"
            log_vals.update(
                status="needs_review" if stats["needs_review"] else "success",
                error_message=stats["message"],
                transaction_count=stats["read"],
                created_count=stats["created"],
                updated_count=stats["updated"],
                missing_count=stats["missing"],
            )
            message = stats["message"]
        except (ReaderError, SchemaError) as err:
            status = "error"
            message = self._safe_error(err)
            log_vals.update(
                status="invalid_response" if isinstance(err, SchemaError)
                or getattr(err, "kind", "") in ("invalid_response", "truncated") else "error",
                error_message=message,
            )
        except UserError as err:
            status = "error"
            message = self._safe_error(err)
            log_vals.update(status="error", error_message=message)
        except Exception:  # noqa: BLE001 - any failure must be logged, never crash the cron
            _logger.exception("Unexpected error reading credit card statement %s", self.id)
            status = "error"
            message = _("Unexpected error while reading the statement. See the server log.")
            log_vals.update(status="error", error_message=message)

        log_vals.update(date_end=fields.Datetime.now(), duration=round(time.monotonic() - clock, 2))
        log.write(log_vals)
        if result is not None:
            payload = result.payload if result.payload is not None else mask_pan(result.raw_text or "")
            log.response_attachment_id = self.env["ir.attachment"].sudo().create({
                "name": "ai_response_%s.json" % log.id,
                "raw": BinaryBytes(dumps_sanitized(payload).encode()),
                "mimetype": "application/json",
                "res_model": log._name,
                "res_id": log.id,
            })
        self.sudo().write({"reading_status": status, "reading_message": message})
        self.message_post(body=_(
            "PDF read with %(provider)s (%(model)s): %(status)s. %(message)s",
            provider=log.provider or "-", model=log.model_name or "-",
            status=dict(self._fields["reading_status"]._description_selection(self.env))[status],
            message=message or "",
        ))
        return log

    def _safe_error(self, error):
        service = self.env["credit.card.ai.service"]
        secrets = [service._get_api_key(p) for p in ("claude", "gemini", "openai")]
        text = getattr(error, "message", None) or (error.args[0] if error.args else str(error))
        return mask_secret(str(text), secrets=secrets)

    # ------------------------------------------------------------------
    # Header dates read from the PDF
    # ------------------------------------------------------------------
    def _default_description(self):
        self.ensure_one()
        if self.closing_date:
            return _("%(brand)s statement %(month)s", brand=self.brand_id.name,
                     month=self.closing_date.strftime("%m/%Y"))
        return _("%s statement", self.brand_id.name)

    def _fill_header_dates(self, header):
        """Fill the empty dates with the ones read; never overwrite a date.

        Closing and due date come from the PDF. The period ends on the
        closing date and starts the day after the previous closing date
        (printed in the PDF, else the previous statement of the brand).
        Returns the messages about the dates the PDF did not show.
        """
        self.ensure_one()
        vals = {}
        auto_description = self.description == self._default_description()
        if not self.closing_date and header.get("closing_date"):
            vals["closing_date"] = header["closing_date"]
        if not self.due_date and header.get("due_date"):
            vals["due_date"] = header["due_date"]
        closing = vals.get("closing_date") or self.closing_date
        if not self.date_to and closing:
            vals["date_to"] = closing
        if not self.date_from:
            previous = header.get("previous_closing_date")
            if not previous:
                previous = self._previous_closing_date_before(closing)
            if previous and (not closing or previous < closing):
                vals["date_from"] = previous + timedelta(days=1)
        # Inconsistent values (due before closing...) are left for the user.
        if vals.get("due_date") and closing and vals["due_date"] < closing:
            vals.pop("due_date")
        if vals:
            self.write(vals)
            if auto_description:
                self.description = self._default_description()
            self._after_header_dates()
        missing = self._missing_dates()
        if missing:
            return [_("Could not read from the PDF: %s. Complete them on the statement.", ", ".join(missing))]
        return []

    def _previous_closing_date_before(self, closing):
        """Closing date of the previous statement of the same card brand."""
        self.ensure_one()
        domain = [("brand_id", "=", self.brand_id.id), ("id", "!=", self.id), ("closing_date", "!=", False)]
        if closing:
            domain.append(("closing_date", "<", closing))
        return self.search(domain, order="closing_date desc", limit=1).closing_date

    def _after_header_dates(self):
        """Hook: the dates of the statement were filled (reading or wizard)."""

    def _out_of_period(self, line_date, line_type):
        self.ensure_one()
        return bool(
            line_date and self.date_from and self.date_to
            and not (self.date_from <= line_date <= self.date_to)
            and line_type not in ("installment", "payment")
        )

    def _flag_out_of_period_lines(self):
        """Flag the lines outside the period once the period is known."""
        reason = _("Date outside the statement period.")
        for statement in self:
            for line in statement.transaction_ids.filtered(
                lambda l: statement._out_of_period(l.date, l.line_type) and reason not in (l.ai_review_reason or "")
            ):
                line.sudo().with_context(credit_card_from_reading=True, credit_card_from_matching=True).write({
                    "ai_review_reason": "\n".join(filter(None, [line.ai_review_reason, reason])),
                    "needs_review": True,
                })

    # ------------------------------------------------------------------
    # Idempotent upsert of the lines read (FRD 5.5, UAT-15, D-T03)
    # ------------------------------------------------------------------
    @api.model
    def _line_base_key(self, line):
        """Identity of a line: card, date, amount and currency.

        The merchant text is left out on purpose: the AI may spell it
        differently on each reading ("AUTOPISTA" / "AUTOPISTAS URBAN"), which
        would duplicate the line. A different text is an update of the line.
        """
        return "|".join([
            line["card_last_digits"] or "",
            line["date"].isoformat() if line["date"] else "",
            "%.2f" % line["amount"],
            line["currency"],
        ])

    def _compute_line_keys(self, lines):
        """Stable key per line: same data + ordinal among identical lines."""
        seen = Counter()
        keys = []
        for line in lines:
            base = self._line_base_key(line)
            seen[base] += 1
            keys.append(hashlib.sha1(("%s#%s" % (base, seen[base])).encode()).hexdigest())
        return keys

    def _get_currency(self, code, cache):
        if code not in cache:
            cache[code] = self.env["res.currency"].with_context(active_test=False).search(
                [("name", "=", code)], limit=1,
            )
        return cache[code]

    def _apply_reading(self, data, issues, config):
        self.ensure_one()
        Card = self.env["credit.card.account"]
        currencies = {}
        messages = [issue.message for issue in issues if issue.index is None]
        line_issues = {}
        for issue in issues:
            if issue.index is not None:
                line_issues.setdefault(issue.index, []).append(issue.message)

        header = data["statement"]
        messages += self._fill_header_dates(header)
        if header.get("closing_date") and header["closing_date"] != self.closing_date:
            messages.append(_(
                "The closing date read (%(read)s) differs from the one entered (%(entered)s).",
                read=header["closing_date"], entered=self.closing_date,
            ))
        if header.get("due_date") and header["due_date"] != self.due_date:
            messages.append(_(
                "The due date read (%(read)s) differs from the one entered (%(entered)s).",
                read=header["due_date"], entered=self.due_date,
            ))

        # Payments and adjustments of the previous statement are not
        # transactions of this one (D-T40): only their sum is kept, for the
        # check of the total. Filtered here, whatever the AI was told.
        payments = Counter()
        lines = []
        for line in data["transactions"]:
            if line["line_type"] == "payment":
                currency = self._get_currency(line["currency"], currencies)
                if currency:
                    payments[currency.id] += line["amount"]
                continue
            lines.append(line)
        keys = self._compute_line_keys(lines)
        existing = {line.key: line for line in self.transaction_ids}
        created = updated = 0
        new_vals = []
        match_cache = {}
        for sequence, (line, key) in enumerate(zip(lines, keys), start=1):
            currency = self._get_currency(line["currency"], currencies)
            if not currency:
                messages.append(_("Line %(n)s skipped: unknown currency %(code)s.", n=sequence, code=line["currency"]))
                continue
            converted = line["converted_currency"] and self._get_currency(line["converted_currency"], currencies)
            reasons = list(line["issues"]) + line_issues.get(line["index"], [])
            digits, holder = line["card_last_digits"], line["holder_name"]
            cache_key = (digits, holder)
            if cache_key not in match_cache:
                match_cache[cache_key] = Card._match_card_account(self.brand_id, digits, holder)
            card, match = match_cache[cache_key]
            if match != "matched":
                # A replacement candidate is only a suggestion for the user.
                card = Card.browse()
            needs_card = line["line_type"] in CARD_LINE_TYPES or digits
            card_reason = None
            if needs_card and match != "matched":
                card_reason = {
                    "ambiguous": _("Several cards match the digits read."),
                    "replacement": _("Unknown card digits for a known holder: replaced card?"),
                    "not_found": _("Card not identified."),
                }[match]
            if line["confidence"] < config["min_confidence"]:
                reasons.append(_("Low AI confidence (%s).", round(line["confidence"], 2)))
            if self._out_of_period(line["date"], line["line_type"]):
                reasons.append(_("Date outside the statement period."))
            ai_vals = {
                "sequence": sequence,
                "extracted_card_digits": digits,
                "extracted_holder_name": holder,
                "date": line["date"],
                "description": line["description"],
                "reference": line["reference"],
                "line_type": line["line_type"],
                "amount": line["amount"],
                "currency_id": currency.id,
                "converted_amount": line["converted_amount"],
                "converted_currency_id": converted.id if converted else False,
                "installment_number": line["installment_number"] or 0,
                "installment_total": line["installment_total"] or 0,
                "confidence": round(line["confidence"], 2),
                "ai_notes": line["notes"],
                "raw_item": json.dumps(
                    {k: v for k, v in line.items() if k not in ("issues", "index")},
                    default=str, ensure_ascii=False,
                ),
                "in_last_reading": True,
            }
            record = existing.pop(key, None)
            if record:
                # The card of a line set by hand is a manual decision: no card
                # warning for it, and the reading never replaces it.
                if card_reason and not (record.card_manually_set and record.card_account_id):
                    reasons.append(card_reason)
                ai_vals["ai_review_reason"] = "\n".join(str(r) for r in reasons) or False
                changed = {
                    field: value for field, value in ai_vals.items()
                    if not _same_value(record._fields[field].convert_to_write(record[field], record), value)
                }
                if not record.card_manually_set and card and record.card_account_id != card:
                    changed["card_account_id"] = card.id
                if set(changed) & set(MATERIAL_AI_FIELDS) and reasons:
                    changed["needs_review"] = True
                if changed:
                    record.with_context(credit_card_from_reading=True).write(changed)
                    if set(changed) - {"sequence", "raw_item"}:
                        updated += 1
                continue
            if card_reason:
                reasons.append(card_reason)
            new_vals.append(dict(
                ai_vals,
                statement_id=self.id,
                key=key,
                card_account_id=card.id if card else False,
                needs_review=bool(reasons),
                ai_review_reason="\n".join(str(r) for r in reasons) or False,
            ))
        if new_vals:
            self.env["credit.card.transaction"].with_context(credit_card_from_reading=True).create(new_vals)
            created = len(new_vals)
        missing = self.env["credit.card.transaction"].concat(*existing.values())
        # Payment lines of an earlier reading are not transactions anymore
        # (D-T40): remove them instead of asking for a review.
        old_payments = missing.filtered(lambda line: line.line_type == "payment")
        if old_payments:
            old_payments.sudo().with_context(credit_card_payment_cleanup=True).unlink()
            missing -= old_payments
        for record in missing.filtered("in_last_reading"):
            record.with_context(credit_card_from_reading=True).write({
                "in_last_reading": False,
                "needs_review": True,
                "ai_review_reason": _("This line is not in the last reading of the PDF."),
            })

        self._store_totals(data, currencies, payments)
        unbalanced = [
            "%s %s %.2f" % (_("statement"), total.currency_id.name, total.difference)
            for total in self.total_ids.filtered(lambda t: not t.is_balanced)
        ] + [
            "%s %s %s %.2f" % (_("card"), total.card_last_digits or "-", total.currency_id.name, total.difference)
            for total in self.card_total_ids.filtered(lambda t: not t.is_balanced)
        ]
        if unbalanced:
            messages.append(_("Totals do not match the lines read: %s.", ", ".join(unbalanced)))
        if not self.total_ids:
            messages.append(_("The AI did not return the statement totals: they could not be checked."))
        needs_review = bool(messages) or bool(self.transaction_ids.filtered("needs_review"))
        return {
            "read": len(lines),
            "created": created,
            "updated": updated,
            "missing": len(missing),
            "needs_review": needs_review,
            "message": "\n".join(str(m) for m in messages),
        }

    def _totals_after_deletion(self, lines):
        """Keep the totals right when transactions are deleted (D-T46).

        A deleted line that is part of the total printed (a payment of the
        previous statement read as a transaction, a line that is not a
        consumption) goes to "Payments and adjustments", so the total still
        matches. A line that is not part of it (read twice, or not in the PDF)
        just goes away. Per currency, the choice is the one that leaves the
        total closest to the printed one. Returns a note for the chatter.
        """
        self.ensure_one()
        moved = []
        for currency in lines.currency_id:
            group = lines.filtered(lambda l: l.in_last_reading and l.currency_id == currency)
            amount = sum(group.mapped("amount"))
            total = self.total_ids.filtered(lambda t: t.currency_id == currency)[:1]
            if not total or currency.is_zero(amount):
                continue
            difference = total.difference
            if currency.compare_amounts(abs(difference + amount), abs(difference)) < 0:
                continue  # not part of the printed total: deleting it fixes the total
            total.sudo().payments += amount
            moved.append("%s %s" % (currency.name, amount))
        if not moved:
            return ""
        return _("Their amount went to Payments and adjustments of the totals (%s), so the total to pay still "
                 "matches the statement.", ", ".join(moved))

    def _restore_deleted_payments(self):
        """Repair the totals of statements whose payment lines were deleted
        by hand before they went to the totals (D-T46, 19.0.1.13.0).

        The payments come from the last AI answer stored in the statement;
        a total is only changed when that makes it match the printed one.
        """
        for statement in self.filtered(lambda s: s.state != "done"):
            logs = statement.ai_log_ids.filtered(
                lambda l: l.response_attachment_id and l.status in ("success", "needs_review")
            ).sorted("id")
            if not logs:
                continue
            try:
                payload = json.loads(logs[-1].response_attachment_id.raw.content or b"{}")
            except ValueError:
                continue
            payments = Counter()
            for item in (payload.get("transactions") if isinstance(payload, dict) else None) or []:
                if isinstance(item, dict) and item.get("line_type") == "payment":
                    try:
                        payments[str(item.get("currency"))] += float(item.get("amount") or 0.0)
                    except (TypeError, ValueError):
                        continue
            restored = []
            for total in statement.total_ids:
                currency = total.currency_id
                amount = currency.round(payments.get(currency.name, 0.0))
                if currency.is_zero(amount) or not currency.is_zero(total.payments) \
                        or currency.compare_amounts(total.difference, amount) != 0:
                    continue
                total.sudo().payments = amount
                restored.append("%s %s" % (currency.name, amount))
            if restored:
                statement.message_post(body=_(
                    "Payments of the previous statement restored in the totals from the AI reading (%s): they had "
                    "been deleted from the transactions.", ", ".join(restored),
                ))

    def _move_payment_lines_to_totals(self):
        """Turn the payment lines of earlier readings into totals (D-T40).

        Used by the migration: their amount is added to the total of their
        currency and the lines are removed, as a new reading would do.
        """
        for statement in self:
            payments = statement.transaction_ids.filtered(lambda line: line.line_type == "payment")
            if not payments:
                continue
            for total in statement.total_ids:
                amount = sum(payments.filtered(
                    lambda line: line.in_last_reading and line.currency_id == total.currency_id
                ).mapped("amount"))
                if amount:
                    total.sudo().payments += amount
            payments.sudo().with_context(credit_card_payment_cleanup=True).unlink()

    def _store_totals(self, data, currencies, payments=None):
        """Replace the totals printed on the statement (pure AI data).

        ``payments`` maps a currency id to the payments and adjustments of
        the previous statement read in the PDF (not stored as lines).

        Users only read them: the lines are checked against these figures,
        so they are written by the reading alone (as superuser).
        """
        self.sudo().total_ids.unlink()
        self.sudo().card_total_ids.unlink()
        Card = self.env["credit.card.account"]
        total_vals = []
        for total in data["statement"]["totals"]:
            currency = self._get_currency(total["currency"], currencies)
            if currency and total["total_to_pay"] is not None:
                total_vals.append({
                    "statement_id": self.id,
                    "currency_id": currency.id,
                    "previous_balance": total["previous_balance"] or 0.0,
                    "payments": (payments or {}).get(currency.id, 0.0),
                    "amount_reported": total["total_to_pay"],
                })
        card_vals = []
        for card_total in data["cards"]:
            card, match = Card._match_card_account(
                self.brand_id, card_total["card_last_digits"], card_total["holder_name"],
            )
            for total in card_total["totals"]:
                currency = self._get_currency(total["currency"], currencies)
                if not currency:
                    continue
                card_vals.append({
                    "statement_id": self.id,
                    "card_last_digits": card_total["card_last_digits"],
                    "holder_name": card_total["holder_name"],
                    "card_account_id": card.id if match == "matched" else False,
                    "currency_id": currency.id,
                    "amount_reported": total["amount"],
                })
        self.env["credit.card.statement.total"].sudo().create(total_vals)
        self.env["credit.card.statement.card.total"].sudo().create(card_vals)

    # ------------------------------------------------------------------
    # States (FRD 4.3)
    # ------------------------------------------------------------------
    def _check_user_rights(self):
        if not self.env.user.has_group("credit_card_management.group_credit_card_user"):
            _logger.warning(
                "User %s tried to change the state of credit card statements %s without rights",
                self.env.user.id, self.ids,
            )
            raise AccessError(_("You are not allowed to change the state of credit card statements."))

    def action_start_process(self):
        self._check_user_rights()
        for statement in self:
            if statement.state != "draft":
                raise UserError(_("Only draft statements can be put in process."))
            if statement.reading_status not in ("done", "needs_review"):
                raise UserError(_("Read the PDF successfully before putting the statement in process."))
            missing = statement._missing_dates()
            if missing:
                raise UserError(_("Complete the dates of the statement first: %s.", ", ".join(missing)))
        self.sudo().write({"state": "in_process"})
        # Voucher request emails (FRD 4.2 step 7) arrive in phase 2 (D-16).
        return True

    def action_back_to_draft(self):
        self._check_user_rights()
        if self.filtered(lambda s: s.state != "in_process"):
            raise UserError(_("Only statements in process can go back to draft."))
        self.sudo().write({"state": "draft"})
        return True

    def _check_can_close(self):
        """Hook: closing validations (FRD 5.8, D-17). Returns a list of errors.

        Phase 1 rule agreed with the customer: the reading finished without
        error and every line that belongs to a card has its card identified.
        Later phases add their own checks here.
        """
        self.ensure_one()
        errors = []
        if self.reading_status not in ("done", "needs_review"):
            errors.append(_("The PDF reading did not finish successfully."))
        if self.unidentified_count:
            errors.append(_("%s transaction(s) have no card identified.", self.unidentified_count))
        return errors

    def action_done(self):
        self._check_user_rights()
        for statement in self:
            if statement.state != "in_process":
                raise UserError(_("Only statements in process can be done."))
            errors = statement._check_can_close()
            if errors:
                raise UserError(_("The statement %(name)s cannot be done:\n%(errors)s",
                                  name=statement.name, errors="\n".join("- %s" % e for e in errors)))
        self.sudo().write({"state": "done", "done_by_id": self.env.user.id, "done_date": fields.Datetime.now()})
        return True

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------
    def action_open_transactions(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id(
            "credit_card_management.action_credit_card_transaction"
        )
        context = {"default_statement_id": self.id, "search_default_group_card": 1}
        # Smart buttons pass extra search filters in their context.
        context.update({k: v for k, v in self.env.context.items() if k.startswith("search_default_")})
        action.update(
            domain=[("statement_id", "=", self.id)],
            context=context,
            name=_("Transactions of %s", self.name),
        )
        return action

    def action_open_card_transactions(self):
        """Transactions button: only the card transactions (D-T41)."""
        action = self.action_open_transactions()
        action["domain"] = action["domain"] + self.env["credit.card.transaction"]._card_transaction_domain()
        return action

    def action_open_review(self):
        action = self.action_open_transactions()
        action["context"] = dict(action["context"], search_default_to_review=1)
        return action

    def action_open_ai_logs(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id("credit_card_management.action_credit_card_ai_log")
        action["domain"] = [("statement_id", "=", self.id)]
        return action
