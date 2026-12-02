from collections import defaultdict

from odoo import Command, _, api, fields, models
from odoo.tools import format_amount
from odoo.exceptions import AccessError, UserError, ValidationError

from ..services.payments import create_payments
from .credit_card_account import normalize_tokens

CONSUMPTION_TYPES = ("purchase", "installment", "refund", "direct_debit")
CHARGE_TYPES = ("fee", "tax", "interest")


class AccountMove(models.Model):
    _inherit = "account.move"

    credit_card_statement_id = fields.Many2one(
        "credit.card.statement", string="Credit card statement", readonly=True, copy=False,
        index="btree_not_null", help="Card statement that created this document.",
    )
    credit_card_document_kind = fields.Selection(
        [("consumption", "Consumption"), ("charges", "Charges and taxes")],
        string="Card statement document", readonly=True, copy=False,
    )


class CreditCardBank(models.Model):
    """Closing settings per bank (FRD 4.2 step 11, 5.8, 6.2, 6.3; D-08, D-09, D-10)."""

    _inherit = "credit.card.bank"

    create_closing_documents = fields.Boolean(
        string="Create closing documents",
        help="When the statement is done, create the vendor documents of the bank: one for the consumption "
             "and one for the charges and taxes, per currency.",
    )
    post_closing_documents = fields.Boolean(
        string="Post closing documents", help="Otherwise they stay in draft for accounting.",
    )
    consumption_journal_id = fields.Many2one(
        "account.journal", string="Consumption journal",
        domain="[('type', '=', 'purchase'), ('company_id', 'in', [company_id, False])]",
        help="Purchase journal of the consumption documents (e.g. non fiscal expenses).",
    )
    charges_journal_id = fields.Many2one(
        "account.journal", string="Charges journal",
        domain="[('type', '=', 'purchase'), ('company_id', 'in', [company_id, False])]",
        help="Purchase journal of the bank charges and taxes document (fiscal document).",
    )
    charges_account_id = fields.Many2one(
        "account.account", string="Bank charges account",
        help="Account of the charges line of the charges document: commissions, renewals, maintenance, "
             "interest and the lines no tax rule recognizes (D-T44).",
    )
    foreign_journal_id = fields.Many2one(
        "account.journal", string="Foreign currency journal",
        domain="[('type', 'in', ('bank', 'cash')), ('currency_id', '!=', False), ('company_id', 'in', [company_id, False])]",
        help="Bank journal in foreign currency (dollars) that pays the foreign currency part of the statements. "
             "Leave it empty when the company has no dollar account: the dollars are then paid in pesos from the "
             "bank journal (D-T43).",
    )
    payment_grouping = fields.Selection(
        [("none", "Do not register"), ("per_currency", "One payment per currency")],
        string="Statement payment", default="none", required=True,
        help="Payments registered from the bank journal for the closing documents. The bank debits pesos "
             "(consumption and charges) and dollars separately.",
    )


class CreditCardBrand(models.Model):
    _inherit = "credit.card.brand"

    # Per card brand: each brand of a bank has its own statement (D-T44).
    charge_rule_ids = fields.One2many("credit.card.charge.rule", "brand_id", string="Charge rules")


class CreditCardChargeRule(models.Model):
    """How a line of the statement foot is booked, recognized by a word of its description.

    The charges document has one line (fees, interest and the lines no tax
    rule recognizes) carrying the taxes: "VAT of the charges" and
    "Perception" add the rule tax with the amount printed in the statement,
    never the computed one (D-18, D-T42, D-T44). Rules belong to the card
    brand, whose statement they read.
    """

    _name = "credit.card.charge.rule"
    _description = "Credit card charge rule"
    _order = "brand_id, sequence, id"

    brand_id = fields.Many2one("credit.card.brand", string="Card brand", required=True, ondelete="cascade",
                               index=True)
    company_id = fields.Many2one(related="brand_id.company_id", store=True)
    sequence = fields.Integer(default=10)
    keyword = fields.Char(
        required=True, help="Text searched in the line description, e.g. IVA, PERCEP, IIBB, SELLOS.",
    )
    line_type = fields.Selection(
        [("any", "Any"), ("fee", "Fee"), ("tax", "Tax"), ("interest", "Interest")],
        string="Applies to", default="any", required=True,
    )
    booking = fields.Selection(
        [("line", "Line"), ("vat", "VAT of the charges"), ("perception", "Perception")],
        string="Book as", default="line", required=True,
        help="Line: the amount goes into the charges line of the document. VAT of the charges and "
             "Perception: the rule tax is added to the charges line with the amount printed in the statement.",
    )
    tax_id = fields.Many2one(
        "account.tax", string="Tax",
        domain="[('type_tax_use', '=', 'purchase'), ('company_id', '=', company_id)]",
        help="Tax added to the charges line, with the printed amount; its account is the one of the tax.",
    )
    include_foreign_payment = fields.Boolean(
        string="Include when paid in foreign currency", default=True,
        help="Clear it for the charges the bank does not apply when the foreign currency part is paid with a "
             "foreign currency account (e.g. the perception on purchases in dollars paid in pesos).",
    )

    @api.constrains("booking", "tax_id")
    def _check_booking(self):
        for rule in self:
            if rule.booking != "line":
                if not rule.tax_id:
                    raise ValidationError(_("The rule %s adds a tax to the document: choose the tax.", rule.keyword))
                if rule.tax_id.amount_type in ("percent", "fixed", "division") and not rule.tax_id.amount:
                    raise ValidationError(_(
                        "The tax %(tax)s of the rule %(rule)s has no amount: Odoo creates no tax line for it.",
                        tax=rule.tax_id.name, rule=rule.keyword,
                    ))

    def _matches(self, line):
        self.ensure_one()
        if self.line_type != "any" and self.line_type != line.line_type:
            return False
        return self.keyword.strip().lower() in (line.description or "").lower()


class CreditCardTransaction(models.Model):
    """Installments (FRD 5.7, UAT-12; D-07 open)."""

    _inherit = "credit.card.transaction"

    installment_origin_id = fields.Many2one(
        "credit.card.transaction", string="Original purchase", readonly=True, copy=False,
        index="btree_not_null", help="Transaction of a previous statement this installment belongs to.",
    )
    def _needs_voucher(self):
        self.ensure_one()
        if self.line_type == "installment":
            return self.in_last_reading and bool(self.card_account_id)
        return super()._needs_voucher()

    def _installment_words(self):
        self.ensure_one()
        return {w for w in normalize_tokens(self.description) if len(w) > 2 and not w.isdigit()}

    def _find_installment_origin(self, config):
        """Hook: the previous installment of the same purchase, in older statements."""
        self.ensure_one()
        candidates = self.search([
            ("id", "!=", self.id),
            ("statement_id", "!=", self.statement_id.id),
            ("card_account_id", "=", self.card_account_id.id),
            ("line_type", "=", "installment"),
            ("installment_total", "=", self.installment_total),
            ("installment_number", "<", self.installment_number),
            ("currency_id", "=", self.currency_id.id),
            ("amount", ">=", self.amount - config["amount_tolerance"]),
            ("amount", "<=", self.amount + config["amount_tolerance"]),
        ], order="installment_number desc, date desc")
        words = self._installment_words()
        if words:
            candidates = candidates.filtered(lambda c: words & c._installment_words())
        return candidates[:1]

    def _installment_purchase_amount(self):
        """Hook: amount of the voucher of an installment purchase (D-07).

        Default: the purchase was documented for its full amount (installment
        amount times installments). With the per-installment mode each
        installment has its own document.
        """
        self.ensure_one()
        mode = self.env["credit.card.ai.service"]._param("installment_voucher_mode")
        if mode == "per_installment":
            return self.amount
        return self.amount * (self.installment_total or 1)

    def _find_voucher(self, config, used_vouchers, used_payments):
        self.ensure_one()
        if self.line_type != "installment":
            return super()._find_voucher(config, used_vouchers, used_payments)
        Move = self.env["account.move"]
        mode = self.env["credit.card.ai.service"]._param("installment_voucher_mode")
        if self.installment_number > 1 and mode != "per_installment":
            origin = self._find_installment_origin(config)
            if not origin:
                return Move, _(
                    "Installment %(n)s/%(total)s: the previous installment was not found. Check it by hand; "
                    "no document nor payment is created.",
                    n=self.installment_number, total=self.installment_total,
                )
            self.sudo().with_context(credit_card_from_matching=True).write({
                "installment_origin_id": (origin.installment_origin_id or origin).id,
            })
            if origin.voucher_move_id:
                return origin.voucher_move_id, False
            return Move, _("Installment of %s, which has no voucher yet.", origin.statement_id.name)
        # First installment (or one document per installment): search the
        # purchase document for the full amount, never pay it automatically.
        amount = self._installment_purchase_amount()
        documents = Move.search(self._voucher_document_domain(config, amount=amount)) - used_vouchers
        if len(documents) > 1:
            documents = self._narrow_by_partner(documents, lambda m: m.partner_id)
        return documents, False


class CreditCardStatement(models.Model):
    """Closing: documents for the bank and payment of the statement."""

    _inherit = "credit.card.statement"

    closing_move_ids = fields.One2many(
        "account.move", "credit_card_statement_id", string="Closing documents", readonly=True,
    )
    closing_move_count = fields.Integer(compute="_compute_closing_move_count", string="Number of documents")
    statement_payment_count = fields.Integer(compute="_compute_closing_move_count", string="Number of payments")
    show_register_payment = fields.Boolean(
        compute="_compute_closing_move_count", string="Can register the payment",
        help="The bank registers the statement payment and some closing document is still unpaid.",
    )
    statement_payment_ids = fields.Many2many(
        "account.payment", "credit_card_statement_payment_rel", "statement_id", "payment_id",
        string="Statement payments", readonly=True, copy=False,
    )
    create_closing_documents = fields.Boolean(related="bank_id.create_closing_documents")
    foreign_payment_journal_id = fields.Many2one(
        "account.journal", string="Foreign currency payment journal",
        compute="_compute_foreign_payment_journal_id", store=True, readonly=False, tracking=True,
        domain="[('type', 'in', ('bank', 'cash')), ('company_id', 'in', [company_id, False])]",
        help="Journal that pays the foreign currency (dollars) part of the statement: the foreign currency "
             "journal of the bank, or the bank journal of the statement to pay the dollars in pesos (D-T43).",
    )
    show_create_closing_documents = fields.Boolean(
        compute="_compute_show_create_closing_documents", string="Can create closing documents",
    )
    paid_in_foreign_currency = fields.Boolean(
        compute="_compute_paid_in_foreign_currency", string="Foreign part paid in foreign currency",
    )
    payment_grouping = fields.Selection(related="bank_id.payment_grouping")

    @api.depends("bank_id", "bank_journal_id")
    def _compute_foreign_payment_journal_id(self):
        for statement in self:
            if not statement.foreign_payment_journal_id:
                statement.foreign_payment_journal_id = (
                    statement.bank_id.foreign_journal_id or statement.bank_journal_id
                )

    @api.depends("state", "bank_id.create_closing_documents", "closing_move_ids.state",
                 "closing_move_ids.credit_card_document_kind", "closing_move_ids.currency_id")
    def _compute_show_create_closing_documents(self):
        """The button only when it can still create something: a done
        statement without its documents (none created, or one cancelled and
        not created again)."""
        for statement in self:
            # In process the documents are created by "Mark as done" (after
            # the payment choice); "Back to in process" deletes them (D-T50).
            show = statement.state == "done" and statement.bank_id.create_closing_documents
            if show:
                active = statement.closing_move_ids.filtered(lambda m: m.state != "cancel")
                kept = {(m.credit_card_document_kind, m.currency_id) for m in active}
                cancelled = statement.closing_move_ids.filtered(
                    lambda m: m.state == "cancel" and (m.credit_card_document_kind, m.currency_id) not in kept
                )
                show = not active or bool(cancelled)
            statement.show_create_closing_documents = show

    @api.depends("foreign_payment_journal_id", "company_id")
    def _compute_paid_in_foreign_currency(self):
        for statement in self:
            currency = statement.foreign_payment_journal_id.currency_id
            statement.paid_in_foreign_currency = bool(currency) and currency != statement.company_id.currency_id

    def write(self, vals):
        # The journal decides what the charges document holds (D-T43): it
        # cannot change once the documents exist. Checked on a real change
        # only (a recompute to the same value is fine).
        if "foreign_payment_journal_id" in vals:
            for statement in self:
                if statement.foreign_payment_journal_id.id != vals["foreign_payment_journal_id"] \
                        and statement.closing_move_ids.filtered(lambda m: m.state != "cancel"):
                    raise ValidationError(_(
                        "The closing documents of %s already exist: the foreign currency payment journal cannot "
                        "change, the documents would not follow.", statement.name,
                    ))
        return super().write(vals)

    @api.depends("state", "closing_move_ids.state", "closing_move_ids.payment_state",
                 "closing_move_ids.matched_payment_ids", "statement_payment_ids", "bank_id.payment_grouping")
    def _compute_closing_move_count(self):
        for statement in self:
            statement.closing_move_count = len(statement.closing_move_ids)
            statement.statement_payment_count = len(statement._all_statement_payments())
            # Only on a done statement, and gone once every document is paid
            # (D-T49, D-T50).
            unpaid = statement.closing_move_ids.filtered(
                lambda m: m.state != "cancel" and m.payment_state not in ("paid", "in_payment", "reversed")
            )
            statement.show_register_payment = (
                statement.state == "done" and statement.bank_id.payment_grouping == "per_currency" and bool(unpaid)
            )

    def _all_statement_payments(self):
        """Payments of the statement: the ones registered from it and the ones
        made by hand from its closing documents (D-T50)."""
        self.ensure_one()
        documents = self.closing_move_ids.filtered(lambda m: m.state != "cancel").sudo()
        payments = self.statement_payment_ids.sudo() | documents.matched_payment_ids | documents._get_reconciled_payments()
        if documents:
            # Payments not posted yet are not reconciled: they point to the
            # documents (Odoo: invoice_ids; ADHOC payment pro: the lines to pay).
            Payment = self.env["account.payment"].sudo()
            domain = [("invoice_ids", "in", documents.ids)]
            if "to_pay_move_line_ids" in Payment._fields:
                domain = ["|", ("to_pay_move_line_ids.move_id", "in", documents.ids)] + domain
            payments |= Payment.search(domain + [("state", "!=", "canceled")])
        return payments.with_env(self.env)

    # ------------------------------------------------------------------
    # Lines of each document
    # ------------------------------------------------------------------
    def _closing_lines(self, kind):
        """Hook: lines of the statement that go to each closing document.

        Consumption: purchases, installments and refunds of every card
        (authorized or not: the company pays the whole statement). Charges:
        fees, taxes and interest, except the ones the bank does not apply
        when the foreign currency part is paid in foreign currency (D-T43).
        Payments and the previous balance are never booked again.
        """
        self.ensure_one()
        types = CONSUMPTION_TYPES if kind == "consumption" else CHARGE_TYPES
        lines = self.transaction_ids.filtered(lambda l: l.in_last_reading and l.line_type in types)
        if kind == "charges":
            lines = lines.filtered(lambda l: not self._charge_excluded(l))
        return lines

    def _charge_excluded(self, line):
        """A charge left out because the foreign part is paid in foreign currency (D-T43)."""
        self.ensure_one()
        if not self.paid_in_foreign_currency:
            return False
        rule = self._charge_rule(line)
        return bool(rule) and not rule.include_foreign_payment

    def _charge_rule(self, line):
        self.ensure_one()
        return self.brand_id.charge_rule_ids.filtered(lambda r: r._matches(line))[:1]

    def _charge_document_split(self, lines):
        """Split the charge lines: charges line and document taxes (D-T42, D-T44).

        Returns (base lines, {tax: (booking, printed amount)}). Lines of the
        VAT and perception rules are not part of the charges line: their
        printed amounts are summed per tax. With no base line to carry the
        taxes, every line is returned as base and the taxes are booked as
        lines on their tax accounts instead.
        """
        self.ensure_one()
        base = self.env["credit.card.transaction"]
        document_taxes = {}
        for line in lines:
            rule = self._charge_rule(line)
            if rule and rule.booking != "line":
                booking, amount = document_taxes.get(rule.tax_id, (rule.booking, 0.0))
                document_taxes[rule.tax_id] = (booking, amount + line.amount)
            else:
                base |= line
        if not base:
            return lines, {}
        return base, document_taxes

    @api.model
    def _tax_account(self, tax):
        """Account of the tax amount of a purchase invoice tax."""
        return tax.invoice_repartition_line_ids.filtered(
            lambda r: r.repartition_type == "tax" and r.account_id
        )[:1].account_id

    def _charges_invoice_lines(self, lines, sign):
        """Lines of the charges document: one charges line with every tax (D-T44)."""
        self.ensure_one()
        base, document_taxes = self._charge_document_split(lines)
        if document_taxes:
            names = list(dict.fromkeys(base.mapped("description")))
            return [Command.create({
                "name": "; ".join(n for n in names if n) or _("Card charges"),
                "account_id": self.bank_id.charges_account_id.id,
                "quantity": 1,
                "price_unit": sign * sum(base.mapped("amount")),
                "tax_ids": [Command.set([tax.id for tax in document_taxes])],
            })]
        # No charges line to carry the taxes (or no taxes at all): taxes of
        # the rules become lines on their tax accounts, the rest one line.
        invoice_lines = []
        rest = self.env["credit.card.transaction"]
        for line in base:
            rule = self._charge_rule(line)
            account = rule and rule.booking != "line" and self._tax_account(rule.tax_id)
            if account:
                invoice_lines.append(Command.create({
                    "name": line.description, "account_id": account.id, "quantity": 1,
                    "price_unit": sign * line.amount, "tax_ids": [Command.clear()],
                }))
            else:
                rest |= line
        if rest:
            names = list(dict.fromkeys(rest.mapped("description")))
            invoice_lines.insert(0, Command.create({
                "name": "; ".join(n for n in names if n) or _("Card charges"),
                "account_id": self.bank_id.charges_account_id.id,
                "quantity": 1,
                "price_unit": sign * sum(rest.mapped("amount")),
                "tax_ids": [Command.clear()],
            }))
        return invoice_lines

    def _prepare_closing_document_vals(self, kind, currency, lines):
        """Hook: values of one closing document (bridges add fiscal data)."""
        self.ensure_one()
        bank, brand = self.bank_id, self.brand_id
        total = sum(lines.mapped("amount"))
        refund = total < 0
        sign = -1 if refund else 1
        if kind == "consumption":
            label = _("%(brand)s statement in %(currency)s", brand=brand.name, currency=currency.name)
            invoice_lines = [Command.create({
                "name": label,
                "account_id": brand.liability_account_id.id,
                "quantity": 1,
                "price_unit": sign * total,
                "tax_ids": [Command.clear()],
            })]
            journal = bank.consumption_journal_id
            ref = _("%(brand)s consumption in %(currency)s - %(statement)s",
                    brand=brand.name, currency=currency.name, statement=self.name)
        else:
            invoice_lines = self._charges_invoice_lines(lines, sign)
            journal = bank.charges_journal_id
            ref = _("%(brand)s charges and taxes in %(currency)s - %(statement)s",
                    brand=brand.name, currency=currency.name, statement=self.name)
        return {
            "move_type": "in_refund" if refund else "in_invoice",
            "partner_id": bank.partner_id.id,
            "journal_id": journal.id,
            "currency_id": currency.id,
            "invoice_date": self.closing_date,
            "date": self.closing_date,
            "invoice_payment_term_id": False,
            "invoice_date_due": self.due_date,
            "ref": ref,
            "invoice_origin": self.name,
            "credit_card_statement_id": self.id,
            "credit_card_document_kind": kind,
            "invoice_line_ids": invoice_lines,
        }

    def _apply_printed_taxes(self, move, lines):
        """Book the VAT and perceptions with the amounts printed (D-T42).

        Odoo computes the taxes of the document; the statement is what the
        bank charged, so each tax line takes the printed amount, whatever
        the type of the tax (percent or fixed). Applied last, after the
        bridges prepared the document.
        """
        self.ensure_one()
        base, document_taxes = self._charge_document_split(lines)
        # Taxes no rule recognizes go into the charges line (D-T44): say so,
        # accounting may want a rule for them.
        unknown = base.filtered(lambda l: l.line_type == "tax" and not self._charge_rule(l))
        if unknown:
            self.message_post(body=_(
                "Charges document %(doc)s: taxes without a rule of the card brand, added to the charges line: "
                "%(lines)s.", doc=move.ref, lines="; ".join(unknown.mapped("description")),
            ))
        if not document_taxes:
            if any(rule.booking != "line" for rule in map(self._charge_rule, base) if rule):
                self.message_post(body=_(
                    "The charges document %s has no charges line to carry the VAT and perceptions: they were "
                    "booked as lines on the accounts of their taxes.", move.ref,
                ))
            return
        notes = []
        with move._sync_dynamic_line(
            existing_key_fname="term_key", needed_vals_fname="needed_terms",
            needed_dirty_fname="needed_terms_dirty", line_type="payment_term", container={"records": move},
        ):
            for tax, (booking, printed) in document_taxes.items():
                tax_lines = move.line_ids.filtered(lambda l, tax=tax: l.tax_line_id == tax)
                if not tax_lines:
                    notes.append(_("%s: no tax line in the document.", tax.name))
                    continue
                computed = sum(tax_lines.mapped("amount_currency"))
                if booking == "vat" and not move.currency_id.is_zero(computed - printed):
                    notes.append(_(
                        "%(tax)s: computed %(computed)s, printed %(printed)s; the printed amount was booked.",
                        tax=tax.name, computed=computed, printed=printed,
                    ))
                tax_lines[0].amount_currency += printed - computed
            move._compute_amount()
        if notes:
            self.message_post(body=_("Charges document %(doc)s: %(notes)s", doc=move.ref, notes=" ".join(notes)))

    def _totals_mismatch_message(self):
        """What does not match, by how much and what to do (Totals tab).

        The closing documents are built from the lines, so they must add up
        to what the bank printed; the user needs the currency or card and
        the difference to find the cause.
        """
        self.ensure_one()

        def amount(value, currency):
            return format_amount(self.env, value, currency)

        details = []
        payment_missing = False
        for total in self.total_ids.filtered(lambda t: not t.is_balanced):
            cur = total.currency_id
            lines = total.amount_extracted - total.previous_balance - total.payments
            details.append(_(
                "%(currency)s: total to pay printed %(printed)s; previous balance %(previous)s + payments and "
                "adjustments %(payments)s + lines %(lines)s = %(read)s; difference %(diff)s.",
                currency=cur.name, printed=amount(total.amount_reported, cur), previous=amount(total.previous_balance, cur),
                payments=amount(total.payments, cur), lines=amount(lines, cur), read=amount(total.amount_extracted, cur),
                diff=amount(total.difference, cur),
            ))
            payment_missing = payment_missing or (
                bool(total.previous_balance) and cur.is_zero(total.payments)
                and cur.compare_amounts(total.difference, -total.previous_balance) == 0
            )
        for total in self.card_total_ids.filtered(lambda t: not t.is_balanced):
            cur = total.currency_id
            details.append(_(
                "Card %(digits)s (%(currency)s): subtotal printed %(printed)s; sum of its lines %(read)s; "
                "difference %(diff)s.",
                digits=total.card_last_digits or "-", currency=cur.name, printed=amount(total.amount_reported, cur),
                read=amount(total.amount_extracted, cur), diff=amount(total.difference, cur),
            ))
        message = _("The totals of the statement do not match the lines read (Totals tab):")
        if payment_missing:
            # The difference is exactly the previous balance with no payment:
            # the payment lines were deleted before they went to the totals.
            hint = _("The payment of the previous statement is missing (payments and adjustments are zero): it "
                     "was probably deleted from the transactions. Read the PDF again (Back to draft, Read PDF) to "
                     "bring it back to the totals; the manual decisions are kept.")
        else:
            hint = _("Check in the chatter whether lines were deleted; if a line of the PDF is missing or was read "
                     "wrong, read the PDF again (Back to draft, Read PDF).")
        return "\n".join([str(message)] + ["  * %s" % d for d in details] + [str(hint)])

    def _check_closing_configuration(self):
        self.ensure_one()
        bank = self.bank_id
        missing = []
        if not bank.consumption_journal_id:
            missing.append(_("consumption journal"))
        if not bank.charges_journal_id:
            missing.append(_("charges journal"))
        if not bank.charges_account_id:
            missing.append(_("bank charges account"))
        if not self.brand_id.liability_account_id:
            missing.append(_("liability account of the card brand"))
        if missing:
            raise UserError(_("Complete the closing settings of %(bank)s: %(missing)s.",
                              bank=bank.name, missing=", ".join(str(m) for m in missing)))

    def _create_closing_documents(self):
        """Create the missing documents for the bank; idempotent (UAT-13, UAT-14, UAT-15)."""
        moves = self.env["account.move"]
        for statement in self:
            statement._check_closing_configuration()
            existing = statement.closing_move_ids.filtered(lambda m: m.state != "cancel")
            for kind in ("consumption", "charges"):
                groups = defaultdict(lambda: self.env["credit.card.transaction"])
                for line in statement._closing_lines(kind):
                    groups[line.currency_id] |= line
                for currency, lines in groups.items():
                    if not lines or currency.is_zero(sum(lines.mapped("amount"))):
                        continue
                    if existing.filtered(lambda m: m.credit_card_document_kind == kind and m.currency_id == currency):
                        continue
                    move = self.env["account.move"].sudo().create(
                        statement._prepare_closing_document_vals(kind, currency, lines)
                    )
                    if kind == "charges":
                        statement._apply_printed_taxes(move, lines)
                    if statement.bank_id.post_closing_documents:
                        move.action_post()
                    moves |= move
            if moves:
                statement.message_post(body=_("Closing documents created: %s.", ", ".join(
                    m.name if m.name and m.name != "/" else m.ref for m in moves)))
        return moves

    def action_create_closing_documents(self):
        self._check_user_rights()
        for statement in self:
            if statement.state == "draft":
                raise UserError(_("Start the process of the statement first."))
            if not statement.bank_id.create_closing_documents:
                raise UserError(_("The bank %s does not create closing documents.", statement.bank_id.name))
            if not statement.totals_balanced:
                raise UserError(statement._totals_mismatch_message())
        self.with_context(credit_card_allow_done_write=True)._create_closing_documents()
        return True

    def action_open_closing_documents(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Closing documents"),
            "res_model": "account.move",
            "view_mode": "list,form",
            "domain": [("credit_card_statement_id", "=", self.id)],
            "context": {"default_move_type": "in_invoice"},
        }

    def action_open_statement_payments(self):
        """Smart button: the payments registered for the statement (D-T49)."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Statement payments"),
            "res_model": "account.payment",
            "view_mode": "list,form",
            "domain": [("id", "in", self._all_statement_payments().ids)],
            "context": {"create": False},
        }

    # ------------------------------------------------------------------
    # Payment of the statement (FRD 6.2; D-10)
    # ------------------------------------------------------------------
    def action_register_statement_payment(self):
        self._check_user_rights()
        if not self.env.user.has_group("credit_card_management.group_credit_card_manager"):
            raise AccessError(_("Only credit card administrators can register the statement payment."))
        for statement in self:
            if statement.bank_id.payment_grouping != "per_currency":
                raise UserError(_("The bank %s does not register the statement payment.", statement.bank_id.name))
            documents = statement.closing_move_ids.filtered(lambda m: m.state != "cancel")
            if not documents:
                raise UserError(_("Create the closing documents first."))
            if documents.filtered(lambda m: m.state != "posted"):
                raise UserError(_("Post the closing documents before paying them."))
            to_pay = documents.filtered(lambda m: m.payment_state not in ("paid", "in_payment", "reversed"))
            if not to_pay:
                raise UserError(_("The closing documents are already paid."))
            payments = self.env["account.payment"]
            local = statement.company_id.currency_id
            for currency in to_pay.currency_id:
                group = to_pay.filtered(lambda m: m.currency_id == currency)
                journal = statement.bank_journal_id if currency == local else statement.foreign_payment_journal_id
                journal = journal or statement.bank_journal_id
                # D-T43: the foreign part paid from a peso journal is a peso
                # debit (pesified); from a foreign currency journal, a payment
                # in that currency.
                payment_currency = journal.currency_id or local
                wizard = self.env["account.payment.register"].with_context(
                    active_model="account.move", active_ids=group.ids,
                ).create({
                    "journal_id": journal.id,
                    "payment_date": statement.due_date,
                    "group_payment": True,
                    "currency_id": payment_currency.id,
                })
                payments |= create_payments(wizard)
            statement.sudo().with_context(credit_card_allow_done_write=True).write({
                "statement_payment_ids": [Command.link(p.id) for p in payments],
            })
            statement.message_post(body=_("Statement payments registered: %s.", ", ".join(payments.mapped("name"))))
        return True

    # ------------------------------------------------------------------
    # Closing (FRD 5.8; D-17)
    # ------------------------------------------------------------------
    def _check_can_close(self):
        errors = super()._check_can_close()
        service = self.env["credit.card.ai.service"]
        lines = self.transaction_ids.filtered("in_last_reading")
        if service._flag("close_requires_payment_review"):
            wrong = lines.filtered(lambda l: l.payment_state == "wrong_journal" and l.needs_review)
            if wrong:
                errors.append(_("%s transaction(s) paid with another journal are not reviewed.", len(wrong)))
        if service._flag("close_requires_vouchers"):
            pending = lines.filtered(lambda l: l._needs_voucher() and l.voucher_state != "found")
            if pending:
                errors.append(_("%s transaction(s) have no voucher.", len(pending)))
        if self.bank_id.create_closing_documents:
            if not self.totals_balanced:
                errors.append(self._totals_mismatch_message())
            try:
                self._check_closing_configuration()
            except UserError as error:
                errors.append(error.args[0])
        return errors

    def action_reopen(self):
        """Back from Done to In process (D-T48).

        The closing documents and the statement payments are reset to draft
        and deleted, so the statement can be corrected and closed again.
        Only credit card administrators; the accounting operations run with
        the user's own accounting rights (no sudo), and nothing is done when
        a document or payment is inside a locked period (fiscal lock dates):
        then accounting reverses them instead.
        """
        self._check_user_rights()
        if not self.env.user.has_group("credit_card_management.group_credit_card_manager"):
            raise AccessError(_("Only credit card administrators can reopen a done statement."))
        for statement in self:
            if statement.state != "done":
                raise UserError(_("Only done statements can go back to in process."))
            payments = statement._all_statement_payments()
            # A payment made by hand may pay other bills too: deleting it would
            # unpay them, so accounting must split it first.
            others = []
            for payment in payments.sudo():
                paid = payment.reconciled_bill_ids | payment.reconciled_invoice_ids | payment.invoice_ids
                if "to_pay_move_line_ids" in payment._fields:
                    paid |= payment.to_pay_move_line_ids.move_id
                if paid - statement.closing_move_ids:
                    others.append(payment.name or str(payment.id))
            if others:
                raise UserError(_(
                    "The statement %(name)s cannot go back to in process: these payments also pay documents of "
                    "other statements or bills: %(payments)s. Accounting must take them back to draft first.",
                    name=statement.name, payments=", ".join(others),
                ))
            moves = statement.closing_move_ids | payments.move_id
            locked = []
            for move in moves.filtered(lambda m: m.state == "posted"):
                journal = move.journal_id
                violations = move.company_id._get_lock_date_violations(
                    move.date, fiscalyear=True, sale=journal.type == "sale", purchase=journal.type == "purchase",
                    tax=False, hard=True,
                )
                if violations:
                    locked.append("%s (%s)" % (move.name or move.ref, move.date.strftime("%d/%m/%Y")))
            if locked:
                raise UserError(_(
                    "The statement %(name)s cannot go back to in process: these documents are in a locked period "
                    "(fiscal lock date): %(moves)s. Accounting must reverse them instead.",
                    name=statement.name, moves=", ".join(locked),
                ))
            names = [m.name if m.name and m.name != "/" else m.ref for m in statement.closing_move_ids]
            names += payments.mapped("name")
            posted_payments = payments.filtered(lambda p: p.state != "draft")
            if posted_payments:
                posted_payments.action_draft()
            payments.unlink()
            documents = statement.closing_move_ids
            documents.filtered(lambda m: m.state in ("posted", "cancel")).button_draft()
            documents.unlink()
            statement.sudo().with_context(credit_card_allow_done_write=True).write({
                "state": "in_process", "done_by_id": False, "done_date": False,
            })
            statement.message_post(body=_(
                "Statement back to in process by %(user)s. Closing documents and payments reset to draft and "
                "deleted: %(docs)s.", user=self.env.user.name, docs=", ".join(n for n in names if n) or "-",
            ))
        return True

    def _needs_payment_choice(self):
        """The statement has a foreign currency part to pay (D-T43)."""
        self.ensure_one()
        local = self.company_id.currency_id
        lines = self._closing_lines("consumption") | self._closing_lines("charges")
        return self.bank_id.create_closing_documents and bool(lines.filtered(lambda l: l.currency_id != local))

    def action_mark_done(self):
        """"Mark as done" button: asks how the foreign currency part is paid
        when there is one, then closes (D-T43). action_done() stays callable
        with the journals stored in the statement."""
        self.ensure_one()
        self._check_user_rights()
        if self.state != "in_process":
            raise UserError(_("Only statements in process can be done."))
        if not self._needs_payment_choice():
            return self.action_done()
        errors = self._check_can_close()
        if errors:
            raise UserError(_("The statement %(name)s cannot be done:\n%(errors)s",
                              name=self.name, errors="\n".join("- %s" % e for e in errors)))
        wizard = self.env["credit.card.statement.close.wizard"].create({
            "statement_id": self.id,
            "bank_journal_id": self.bank_journal_id.id,
            "foreign_payment_journal_id": (self.foreign_payment_journal_id or self.bank_journal_id).id,
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Mark as done"),
            "res_model": wizard._name,
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_done(self):
        result = super().action_done()
        to_book = self.filtered(lambda s: s.bank_id.create_closing_documents)
        if to_book:
            to_book.with_context(credit_card_allow_done_write=True)._create_closing_documents()
        return result
