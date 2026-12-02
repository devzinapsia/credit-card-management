from collections import Counter
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from ..services.payments import create_payments
from .credit_card_account import normalize_tokens

# Lines matched against vendor documents in this phase. Installments are
# matched against their original purchase (phase 4).
VOUCHER_LINE_TYPES = ("purchase", "refund", "direct_debit")
VALID_PAYMENT_STATES = ("in_process", "paid")


class CreditCardTransaction(models.Model):
    """Voucher matching and payment control (FRD 5.4, 5.5, 9.4; UAT-05..10).

    Nothing here changes an existing payment or document: a voucher paid
    with another journal is reported, never corrected (FRD 5.4).
    """

    _inherit = "credit.card.transaction"

    voucher_move_id = fields.Many2one(
        "account.move", string="Voucher document", index="btree_not_null", tracking=True,
        domain="[('move_type', 'in', ('in_invoice', 'in_receipt', 'in_refund')), ('state', '=', 'posted'),"
               " ('company_id', '=', company_id)]",
        help="Vendor bill or receipt of the purchase.",
    )
    voucher_match = fields.Selection(
        [("auto", "Automatic"), ("suggested", "Suggested"), ("manual", "Manual")],
        string="Voucher match", readonly=True, copy=False,
    )
    voucher_candidate_ids = fields.Many2many(
        "account.move", "credit_card_transaction_voucher_candidate_rel", "transaction_id", "move_id",
        string="Possible vouchers", readonly=True, copy=False,
    )
    voucher_amount = fields.Monetary(string="Voucher amount", compute="_compute_voucher_difference")
    voucher_difference = fields.Monetary(
        string="Difference with voucher", compute="_compute_voucher_difference",
        help="Transaction amount minus voucher amount, in the transaction currency.",
    )
    payment_ids = fields.Many2many(
        "account.payment", "credit_card_transaction_payment_rel", "transaction_id", "payment_id",
        string="Voucher payments", readonly=True, copy=False,
    )
    generated_payment_id = fields.Many2one(
        "account.payment", string="Generated payment", readonly=True, copy=False, index="btree_not_null",
    )
    control_message = fields.Text(
        string="Control results", readonly=True,
        help="Result of the last voucher and payment control.",
    )
    voucher_request_count = fields.Integer(string="Voucher requests", readonly=True, copy=False)
    voucher_request_date = fields.Datetime(string="Last voucher request", readonly=True, copy=False)

    @api.depends("voucher_move_id", "amount", "currency_id")
    def _compute_voucher_difference(self):
        for line in self:
            voucher = line.voucher_move_id
            if voucher and voucher.currency_id == line.currency_id:
                sign = -1 if voucher.move_type == "in_refund" else 1
                line.voucher_amount = sign * voucher.amount_total
                line.voucher_difference = line.amount - line.voucher_amount
            else:
                line.voucher_amount = line.voucher_difference = 0.0

    def write(self, vals):
        manual_pick = "voucher_move_id" in vals and not self.env.context.get("credit_card_from_matching")
        to_review = self.filtered(lambda l: l.voucher_state == "to_review") if manual_pick else self.browse()
        if manual_pick:
            # A voucher chosen by a person is a manual decision (FRD 5.5).
            vals = dict(
                vals,
                voucher_match="manual" if vals["voucher_move_id"] else False,
                voucher_state="found" if vals["voucher_move_id"] else "not_found",
                voucher_candidate_ids=[(5, 0, 0)],
            )
        if manual_pick and vals["voucher_move_id"]:
            self._check_voucher_not_used(vals["voucher_move_id"])
        result = super().write(vals)
        if manual_pick:
            self._refresh_payment_control()
            to_review._clear_resolved_voucher_review()
        return result

    def _check_voucher_not_used(self, voucher_id):
        """A voucher documents one transaction only, whatever the statement
        (D-T32). The installments of one purchase share its voucher.

        The automatic search never proposes a used voucher; this guards the
        manual choice. Searched as superuser: the line using it may belong
        to a card the user cannot see.
        """
        families = {line.installment_origin_id or line for line in self}
        if len(families) > 1:
            raise ValidationError(_("One voucher cannot document several transactions."))
        family = next(iter(families))
        users = self.sudo().search([("voucher_move_id", "=", voucher_id), ("id", "not in", self.ids)]).filtered(
            lambda other: (other.installment_origin_id or other) != family
        )
        if users:
            other = users[0]
            raise ValidationError(_(
                "The voucher %(voucher)s is already used by the transaction %(line)s of the statement "
                "%(statement)s. A voucher documents one transaction only (the installments of one purchase "
                "share it).",
                voucher=other.voucher_move_id.display_name, line=other.description or other.id,
                statement=other.statement_id.name,
            ))

    def _needs_voucher(self):
        self.ensure_one()
        return self.in_last_reading and self.line_type in VOUCHER_LINE_TYPES and bool(self.card_account_id)

    # ------------------------------------------------------------------
    # Matching
    # ------------------------------------------------------------------
    def _used_records(self, field):
        """Vouchers or payments already linked to other transactions."""
        others = self.search([(field, "!=", False), ("id", "not in", self.ids)])
        return others.mapped(field)

    def _narrow_by_partner(self, records, partner_getter):
        """Keep the records whose partner shares a word with the merchant."""
        self.ensure_one()
        words = {w for w in normalize_tokens(self.description) if len(w) > 2}
        if not words:
            return records
        narrowed = records.filtered(lambda r: words & normalize_tokens(partner_getter(r).name))
        return narrowed or records

    def _narrow_by_card_journal(self, moves):
        """Keep the documents already paid with the journal of this card.

        Bills in a foreign currency are usually paid in local currency, so
        the payment is not found by amount; but each card has its own
        journal, which tells apart identical bills of the same vendor.
        """
        self.ensure_one()
        paid = moves.filtered(lambda m: self.journal_id in (
            m._get_reconciled_payments() | m.matched_payment_ids
        ).filtered(lambda p: p.state in VALID_PAYMENT_STATES).journal_id)
        return paid or moves

    def _voucher_period(self):
        """Dates where the voucher and its payment are searched (D-T32).

        The statement period when its dates are known: a bill paid with the
        card journal days before the bank charges it (a direct debit) is
        still found. Installments are matched apart (their purchase may be
        older), and without a period the date window of the settings is
        used around the transaction date.
        """
        self.ensure_one()
        statement = self.statement_id
        if self.line_type != "installment" and statement.date_from and statement.date_to:
            return statement.date_from, statement.date_to
        return False

    def _voucher_payment_domain(self, config):
        self.ensure_one()
        window = timedelta(days=config["date_window"])
        period = self._voucher_period()
        date_from, date_to = period or (self.date - window, self.date + window)
        amount = abs(self.amount)
        return [
            ("journal_id", "=", self.journal_id.id),
            ("state", "in", VALID_PAYMENT_STATES),
            ("payment_type", "=", "outbound" if self.amount > 0 else "inbound"),
            ("currency_id", "=", self.currency_id.id),
            ("amount", ">=", amount - config["amount_tolerance"]),
            ("amount", "<=", amount + config["amount_tolerance"]),
            ("date", ">=", date_from),
            ("date", "<=", date_to),
        ]

    def _voucher_document_domain(self, config, amount=None):
        self.ensure_one()
        window = timedelta(days=config["date_window"])
        signed = self.amount if amount is None else amount
        amount = abs(signed)
        period = self._voucher_period()
        # In the period: accounting date (a bill issued before the period can
        # be booked in it). Around the transaction: invoice date.
        date_domain = [("date", ">=", period[0]), ("date", "<=", period[1])] if period else [
            ("invoice_date", ">=", self.date - window), ("invoice_date", "<=", self.date + window),
        ]
        return [
            ("move_type", "in", ("in_invoice", "in_receipt") if signed > 0 else ("in_refund",)),
            ("state", "=", "posted"),
            ("company_id", "=", self.company_id.id),
            ("currency_id", "=", self.currency_id.id),
            ("amount_total", ">=", amount - config["amount_tolerance"]),
            ("amount_total", "<=", amount + config["amount_tolerance"]),
            *date_domain,
        ]

    def _find_voucher(self, config, used_vouchers, used_payments):
        """Hook: find the voucher of a card line. Returns ``(vouchers, note)``.

        1. A payment made with the journal of this card for the same amount
           in the statement period (the documented circuit: bills paid with
           the journal of the card) gives its bill.
        2. Otherwise, posted vendor documents for the same amount, booked in
           the statement period.
        Without period dates, a window around the transaction date is used.
        A voucher or payment used by another transaction (of any statement)
        is never proposed.
        Several results are narrowed first to the documents paid with the
        card journal, then by the merchant name.
        """
        self.ensure_one()
        Move = self.env["account.move"]
        payments = self.env["account.payment"].search(self._voucher_payment_domain(config)) - used_payments
        if len(payments) > 1:
            payments = self._narrow_by_partner(payments, lambda p: p.partner_id)
        if len(payments) == 1:
            bills = (payments.reconciled_bill_ids | payments.invoice_ids).filtered(
                lambda m: m.state == "posted" and m not in used_vouchers
            )
            if not bills:
                return Move, _("Paid with the card journal (%s) but the payment has no voucher.", payments.name)
            return bills, False
        if payments:
            bills = (payments.reconciled_bill_ids | payments.invoice_ids).filtered(
                lambda m: m.state == "posted" and m not in used_vouchers
            )
            return bills, _("Several payments of the card journal match.")
        documents = Move.search(self._voucher_document_domain(config)) - used_vouchers
        if len(documents) > 1:
            documents = self._narrow_by_card_journal(documents)
        if len(documents) > 1:
            documents = self._narrow_by_partner(documents, lambda m: m.partner_id)
        return documents, False

    def _match_vouchers(self, config=None):
        """Find the voucher of every line without a manual decision.

        Idempotent: running it twice gives the same result and only writes
        what changed. Manual links are never touched (FRD 5.5, UAT-07).
        """
        config = config or self.env["credit.card.ai.service"]._get_voucher_config()
        lines = self.filtered(lambda line: line._needs_voucher() and line.voucher_match != "manual")
        to_review = lines.filtered(lambda l: l.voucher_state == "to_review")
        used_vouchers = lines._used_records("voucher_move_id")
        used_payments = lines._used_records("payment_ids")
        for line in lines.sorted(lambda l: (l.date or fields.Date.today(), l.id)):
            vals = {}
            if not line.date:
                vouchers, note = self.env["account.move"], _("No date: the voucher cannot be searched.")
            elif line._keeps_auto_voucher(config, used_vouchers):
                # A voucher found before stays linked while it is still valid:
                # deleting its payment must not lose it (it may have been found
                # only through that payment).
                vouchers, note = line.voucher_move_id, False
            else:
                vouchers, note = line._find_voucher(config, used_vouchers, used_payments)
            if len(vouchers) == 1 and config["auto_link"] and not note:
                vals.update(
                    voucher_move_id=vouchers.id, voucher_match="auto", voucher_state="found",
                    voucher_candidate_ids=[(6, 0, [])],
                )
                used_vouchers |= vouchers
            elif vouchers:
                vals.update(
                    voucher_move_id=False, voucher_match="suggested", voucher_state="to_review",
                    voucher_candidate_ids=[(6, 0, vouchers.ids)],
                )
                note = note or (
                    _("Several vouchers match: choose the right one.") if len(vouchers) > 1
                    else _("One voucher matches: confirm it.")
                )
            else:
                vals.update(
                    voucher_move_id=False, voucher_match=False,
                    voucher_state="to_review" if note else "not_found",
                    voucher_candidate_ids=[(6, 0, [])],
                )
            vals["control_message"] = note or False
            line._write_if_changed(vals)
        self._refresh_payment_control()
        to_review._clear_resolved_voucher_review()

    def _keeps_auto_voucher(self, config, used_vouchers):
        self.ensure_one()
        voucher = self.voucher_move_id
        return bool(
            self.voucher_match == "auto" and voucher and self.line_type != "installment"
            and voucher.state == "posted" and voucher not in used_vouchers
            and voucher.currency_id == self.currency_id
            and abs(voucher.amount_total - abs(self.amount)) <= config["amount_tolerance"]
        )

    def _clear_resolved_voucher_review(self):
        """Unflag the lines whose only reason to review was their voucher.

        A line flagged because its voucher was ambiguous is fine once the
        voucher is found (by reprocessing or chosen by a person) and paid
        with the card journal or pending. Lines with another reason (AI
        reading, claim, refund of a claim) stay flagged for a person.
        """
        lines = self.filtered(lambda l: (
            l.needs_review
            and l.voucher_state == "found"
            and l.payment_state != "wrong_journal"
            and not l.ai_review_reason
            and l.claim_state == "none"
            and not l.refund_origin_id
        ))
        if lines:
            lines.with_context(credit_card_from_matching=True, credit_card_from_reading=True).write(
                {"needs_review": False}
            )

    def _write_if_changed(self, vals):
        self.ensure_one()
        changed = {}
        for field_name, value in vals.items():
            field = self._fields[field_name]
            if field.type == "many2many":
                new_ids = set(value[0][2]) if value and value[0][0] == 6 else set()
                if set(self[field_name].ids) != new_ids:
                    changed[field_name] = value
            elif field.type == "many2one":
                if self[field_name].id != (value or False):
                    changed[field_name] = value
            elif (self[field_name] or False) != (value or False):
                changed[field_name] = value
        if changed.get("voucher_state") == "to_review" or changed.get("payment_state") == "wrong_journal":
            changed["needs_review"] = True
        if changed:
            # Matching results (payment control...) are protected fields: the
            # callers are the reading or actions that checked the rights.
            self.sudo().with_context(credit_card_from_matching=True, credit_card_from_reading=True).write(changed)
        return changed

    # ------------------------------------------------------------------
    # Payment control (FRD 4.2 step 9, 5.4; UAT-08, UAT-09)
    # ------------------------------------------------------------------
    def _voucher_payments(self):
        self.ensure_one()
        voucher = self.voucher_move_id
        if not voucher:
            return self.env["account.payment"]
        payments = voucher._get_reconciled_payments() | voucher.matched_payment_ids
        return payments.filtered(lambda p: p.state in VALID_PAYMENT_STATES)

    def _refresh_payment_control(self):
        for line in self.filtered("voucher_move_id"):
            payments = line._voucher_payments()
            good = payments.filtered(lambda p: p.journal_id == line.journal_id)
            notes = []
            if line.generated_payment_id and line.generated_payment_id in payments:
                state = "generated"
            elif good:
                state = "ok_journal"
            elif payments:
                state = "wrong_journal"
                notes = [_(
                    "The voucher was paid with %(journals)s instead of the card journal %(card)s. "
                    "The payment is not changed: correct it with a reversal if needed.",
                    journals=", ".join(payments.journal_id.mapped("name")), card=line.journal_id.name,
                )]
            else:
                state = "pending"
            if line.voucher_difference and abs(line.voucher_difference) > 0.005:
                notes.append(_("Difference with the voucher: %s.", round(line.voucher_difference, 2)))
            line._write_if_changed({
                "payment_state": state,
                "payment_ids": [(6, 0, payments.ids)],
                "control_message": "\n".join(str(n) for n in notes) or False,
            })
        for line in self.filtered(lambda l: not l.voucher_move_id and l.payment_state != "pending"):
            line._write_if_changed({"payment_state": "pending", "payment_ids": [(6, 0, [])]})

    # ------------------------------------------------------------------
    # Payment generation (FRD 4.2 step 9; UAT-10; D-04)
    # ------------------------------------------------------------------
    @api.model
    def _payment_skip_reasons(self):
        return [
            ("paid", _("already paid")),
            ("no_voucher", _("without linked voucher")),
            ("installment", _("installments (their voucher is the whole purchase)")),
            ("refund", _("refunds")),
            ("not_posted", _("voucher not posted")),
            ("currency", _("voucher in another currency")),
            ("no_balance", _("voucher without amount due")),
            ("amount", _("amount due of the voucher different from the transaction")),
            ("no_journal", _("card without journal")),
        ]

    def _payment_skip_reason(self, config):
        """Why no payment is generated for this line (False: it can be)."""
        self.ensure_one()
        voucher = self.voucher_move_id
        if self.payment_state != "pending" or self.generated_payment_id:
            return "paid"
        if not voucher:
            return "no_voucher"
        if voucher.move_type not in ("in_invoice", "in_receipt") or self.line_type == "refund":
            return "refund"
        if voucher.state != "posted":
            return "not_posted"
        if voucher.currency_id != self.currency_id:
            return "currency"
        if voucher.amount_residual <= 0:
            return "no_balance"
        if abs(voucher.amount_residual - self.amount) > config["amount_tolerance"]:
            return "installment" if self.line_type == "installment" else "amount"
        if not self.journal_id:
            return "no_journal"
        return False

    def _can_generate_payment(self, config):
        self.ensure_one()
        return self.statement_id.state == "in_process" and not self._payment_skip_reason(config)

    def _generate_payment(self):
        """Pay the voucher with the card journal; traceable to the line."""
        self.ensure_one()
        wizard = self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=self.voucher_move_id.ids,
        ).create({
            "journal_id": self.journal_id.id,
            "payment_date": self.date,
            "amount": self.voucher_move_id.amount_residual,
            "communication": _("%(statement)s - %(line)s", statement=self.statement_id.name, line=self.description),
        })
        payment = create_payments(wizard)
        self.sudo().with_context(credit_card_from_matching=True).write({"generated_payment_id": payment.id})
        self._refresh_payment_control()
        self.message_post(body=_("Payment %s generated with the card journal.", payment.name))
        return payment


class CreditCardStatement(models.Model):
    _inherit = "credit.card.statement"

    voucher_pending_count = fields.Integer(string="Without voucher", compute="_compute_control_counts")
    voucher_request_user_id = fields.Many2one(
        "res.users", string="Vouchers requested by", readonly=True, copy=False,
        help="User who sent the last voucher request: an email answering it creates an activity for this user.",
    )
    wrong_journal_count = fields.Integer(string="Paid with another journal", compute="_compute_control_counts")
    payment_generation_enabled = fields.Boolean(string="Payment generation enabled", compute="_compute_control_counts")

    @api.depends("transaction_ids.voucher_state", "transaction_ids.payment_state")
    def _compute_control_counts(self):
        enabled = self.env["credit.card.ai.service"]._get_voucher_config()["payment_generation"]
        for statement in self:
            lines = statement.transaction_ids.filtered(lambda l: l._needs_voucher())
            statement.voucher_pending_count = len(lines.filtered(lambda l: l.voucher_state != "found"))
            statement.wrong_journal_count = len(lines.filtered(lambda l: l.payment_state == "wrong_journal"))
            statement.payment_generation_enabled = enabled

    def action_reprocess(self):
        """Look again for vouchers and payments (FRD 5.5, UAT-07, UAT-15)."""
        self._check_user_rights()
        for statement in self:
            if statement.state == "done":
                raise UserError(_("A done statement cannot be reprocessed."))
            before = {line.id: (line.voucher_state, line.payment_state) for line in statement.transaction_ids}
            statement.transaction_ids._match_vouchers()
            changed = sum(
                1 for line in statement.transaction_ids
                if before.get(line.id) != (line.voucher_state, line.payment_state)
            )
            statement.message_post(body=_(
                "Vouchers and payments checked again: %(changed)s line(s) changed, %(pending)s without voucher, "
                "%(wrong)s paid with another journal.",
                changed=changed, pending=statement.voucher_pending_count, wrong=statement.wrong_journal_count,
            ))
        return True

    def action_start_process(self):
        result = super().action_start_process()
        if self.env["credit.card.ai.service"]._get_voucher_config()["request_on_process"]:
            self._send_voucher_requests()
        return result

    def action_send_voucher_requests(self):
        self._check_user_rights()
        if self.filtered(lambda s: s.state != "in_process"):
            raise UserError(_("Voucher requests are sent while the statement is in process."))
        return self._send_voucher_requests()

    def _voucher_request_lines(self):
        """Every line the closing will ask a voucher for (purchases, direct
        debits, installments and refunds): a holder is never blocked at the
        closing by a voucher nobody asked them (D-T30)."""
        self.ensure_one()
        return self.transaction_ids.filtered(lambda l: l._needs_voucher() and l.voucher_state != "found")

    def _send_voucher_requests(self):
        """Email each cardholder the transactions without voucher (FRD 4.2 step 7, UAT-06)."""
        config = self.env["credit.card.ai.service"]._get_voucher_config()
        for statement in self:
            lines = statement._voucher_request_lines()
            skipped = []
            sent = 0
            for employee in lines.employee_id:
                partner = employee.sudo().work_contact_id
                employee_lines = lines.filtered(lambda l: l.employee_id == employee)
                if not partner.email:
                    skipped.append(employee.name)
                    continue
                deadline = fields.Date.today() + timedelta(days=config["request_days"])
                statement.message_post(
                    subject=_("Vouchers pending for card statement %s", statement.name),
                    body=statement._voucher_request_body(employee, employee_lines, deadline),
                    partner_ids=partner.ids,
                    subtype_xmlid="mail.mt_comment",
                    email_layout_xmlid="mail.mail_notification_light",
                    # Odoo never emails the author: the user who starts the
                    # process may be a cardholder too and must get theirs.
                    notify_author=partner == self.env.user.partner_id,
                )
                employee_lines.with_context(credit_card_from_matching=True).write({
                    "voucher_request_date": fields.Datetime.now(),
                })
                for line in employee_lines:
                    line.with_context(credit_card_from_matching=True).write({
                        "voucher_request_count": line.voucher_request_count + 1,
                    })
                sent += 1
            if sent:
                # Replies by email create an activity for this user (D-T39).
                statement.sudo().voucher_request_user_id = self.env.user
            if skipped:
                statement.message_post(body=_(
                    "No voucher request sent to %s: the employee has no work email.", ", ".join(skipped),
                ))
            if not lines:
                statement.message_post(body=_("No transaction is waiting for a voucher."))
        return True

    def _voucher_request_body(self, employee, lines, deadline):
        """Plain HTML for third-party mail clients: no icon fonts nor SVG.

        Written in the language of the cardholder (D-T39): the holder is asked
        to answer the email with the vouchers attached.
        """
        from markupsafe import Markup, escape

        from odoo.tools import format_amount

        lang = employee.sudo().work_contact_id.lang or self.env.lang
        env = self.with_context(lang=lang).env

        rows = Markup("").join(
            Markup(
                '<tr><td style="padding:4px;border:1px solid #ccc">%s</td>'
                '<td style="padding:4px;border:1px solid #ccc">%s</td>'
                '<td style="padding:4px;border:1px solid #ccc;text-align:right">%s %s</td>'
                '<td style="padding:4px;border:1px solid #ccc">****%s</td></tr>'
            ) % (
                line.date and line.date.strftime("%d/%m/%Y") or "",
                line.description or "",
                format_amount(self.env, line.amount, line.currency_id, lang_code=lang),
                "",
                line.card_account_id.last_digits or line.extracted_card_digits or "",
            )
            for line in lines.sorted("date")
        )
        header = Markup(
            '<tr><th style="padding:4px;border:1px solid #ccc">%s</th><th style="padding:4px;border:1px solid #ccc">%s</th>'
            '<th style="padding:4px;border:1px solid #ccc">%s</th><th style="padding:4px;border:1px solid #ccc">%s</th></tr>'
        ) % (env._("Date"), env._("Merchant"), env._("Amount"), env._("Card"))
        intro = env._(
            "Hello, %(name)s. Please answer this email before %(deadline)s, attaching the vouchers listed below "
            "for the transactions of your card %(cards)s of the period %(period)s, as they have not been "
            "recorded yet.",
            name=employee.name, deadline=deadline.strftime("%d/%m/%Y"),
            cards=", ".join(lines.card_account_id._voucher_request_label()) or "-",
            period=(self.closing_date or self.date_to or fields.Date.today()).strftime("%Y-%m"),
        )
        return Markup("<p>%s</p><table style=\"border-collapse:collapse\">%s%s</table>") % (
            escape(intro), header, rows,
        )

    def message_update(self, msg_dict, update_vals=None):
        """An email answering the statement (a voucher request reply)
        creates an activity to follow it (D-T39). Only incoming emails reach
        this method: messages posted from Odoo never do. Public method: a
        user calling it through RPC must at least read the statement (the
        activity is then created as superuser)."""
        self.check_access("read")
        result = super().message_update(msg_dict, update_vals=update_vals)
        self._schedule_voucher_reply_activity(msg_dict)
        return result

    def _schedule_voucher_reply_activity(self, msg_dict):
        from markupsafe import escape

        # The sender comes from outside: escaped, the note is HTML.
        sender = msg_dict.get("email_from") or ""
        attachments = len(msg_dict.get("attachments") or [])
        for statement in self:
            user = statement.voucher_request_user_id or statement.create_uid
            if not user or not user.active or user.share:
                continue
            env = statement.with_context(lang=user.lang).env
            statement.sudo().activity_schedule(
                "mail.mail_activity_data_todo",
                user_id=user.id,
                summary=env._("Vouchers received by email"),
                note=escape(env._(
                    "%(sender)s answered the voucher request with %(count)s attachment(s). Check them in the "
                    "chatter and link the vouchers to the transactions.",
                    sender=sender, count=attachments,
                )),
            )

    def action_generate_payments(self):
        """Generate the missing payments, only when the setting allows it (D-04, UAT-10).

        Ends with a notification (and a chatter message) telling what was
        done: the payments created and why the other lines were skipped.
        """
        config = self.env["credit.card.ai.service"]._get_voucher_config()
        if not config["payment_generation"]:
            raise UserError(_("Payment generation is disabled in the settings."))
        if not self.env.user.has_group("credit_card_management.group_credit_card_manager"):
            raise AccessError(_("Only credit card administrators can generate payments."))
        if self.filtered(lambda s: s.state != "in_process"):
            raise UserError(_("Payments are generated while the statement is in process."))
        all_payments = self.env["account.payment"]
        all_skipped = Counter()
        for statement in self:
            statement.transaction_ids._match_vouchers(config)
            payments = self.env["account.payment"]
            skipped = Counter()
            for line in statement.transaction_ids.filtered(lambda l: l._needs_voucher()):
                reason = line._payment_skip_reason(config)
                if reason:
                    skipped[reason] += 1
                else:
                    payments |= line._generate_payment()
            summary = self._payment_generation_summary(payments, skipped)
            statement.message_post(body=summary)
            all_payments |= payments
            all_skipped.update(skipped)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Generate payments"),
                "message": self._payment_generation_summary(all_payments, all_skipped),
                "type": "success" if all_payments else "warning",
                "sticky": True,
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    @api.model
    def _payment_generation_summary(self, payments, skipped):
        if payments:
            text = _("%(count)s payment(s) generated with the card journals: %(names)s.",
                     count=len(payments), names=", ".join(payments.mapped("name")))
        else:
            text = _("No payment was generated.")
        if skipped:
            labels = dict(self.env["credit.card.transaction"]._payment_skip_reasons())
            text += " " + _("Not generated: %s.", ", ".join(
                "%s %s" % (count, labels[reason]) for reason, count in sorted(skipped.items(), key=lambda i: -i[1])
            ))
        return text
