import re
import unicodedata

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


def normalize_tokens(text):
    """Lowercase, accent-free word set of a person name ("PEREZ/JUAN CARLOS")."""
    if not text:
        return set()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char)).lower()
    return {token for token in re.split(r"[^a-z0-9]+", text) if len(token) > 1}


def names_match(name_a, name_b):
    """True when every word of the shorter name appears in the other one."""
    tokens_a, tokens_b = normalize_tokens(name_a), normalize_tokens(name_b)
    if not tokens_a or not tokens_b:
        return False
    shorter, longer = sorted((tokens_a, tokens_b), key=len)
    return shorter <= longer


def digits_match(card_digits, read_digits):
    """Compare card endings by suffix: "418" matches "0418"."""
    if not card_digits or not read_digits:
        return False
    card_digits, read_digits = card_digits.lstrip("0"), read_digits.lstrip("0")
    return bool(card_digits) and (card_digits.endswith(read_digits) or read_digits.endswith(card_digits))


class CreditCardAccount(models.Model):
    _name = "credit.card.account"
    _description = "Credit card"
    _order = "brand_id, employee_id, last_digits"
    _rec_names_search = ["journal_id", "last_digits", "card_alias", "employee_id"]

    company_id = fields.Many2one(
        "res.company", required=True, index=True, default=lambda self: self.env.company,
        help="Company you are working in: the card journal and the cardholder belong to it.",
    )
    bank_id = fields.Many2one(
        "credit.card.bank", string="Bank", compute="_compute_bank_id", store=True, readonly=False,
        index=True, domain="[('company_id', '=', company_id)]",
        help="Issuing bank. Choose it first: the card brands are filtered by bank, "
             "so two Visa cards of different banks are not confused.",
    )
    brand_id = fields.Many2one(
        "credit.card.brand", string="Card brand", required=True, ondelete="restrict", index=True,
        domain="[('bank_id', '=?', bank_id), ('company_id', '=', company_id)]",
        help="Brand of the card for this bank, e.g. Galicia Visa.",
    )
    journal_id = fields.Many2one(
        "account.journal",
        string="Card journal",
        required=True,
        ondelete="restrict",
        domain="[('type', '=', 'credit'), ('company_id', '=', company_id)]",
        help="Journal of type credit card used to pay vendor bills with this card.",
    )
    employee_id = fields.Many2one(
        "hr.employee", string="Cardholder", required=True, index=True,
        domain="[('company_id', 'in', [company_id, False])]",
        help="Employee who holds the card, of the company you are working in.",
    )
    user_id = fields.Many2one(related="employee_id.user_id", store=True, string="Cardholder user")
    last_digits = fields.Char(
        string="Last digits", required=True,
        size=4,
        help="Last 3 or 4 digits of the card. Never store the full card number.",
    )
    card_alias = fields.Char(
        string="Alias", help="Optional short name to recognise the card, e.g. 'Visa sales team'.",
    )
    holder_name = fields.Char(
        string="Name on the statement",
        help="Holder name as printed on the bank statement; used to break ties.",
    )
    replaced_card_id = fields.Many2one(
        "credit.card.account", string="Replaces card", help="Previous card this one replaced (loss, theft or renewal).",
    )
    active = fields.Boolean(default=True)

    _journal_uniq = models.Constraint(
        "UNIQUE (journal_id)",
        "A journal can be linked to only one card.",
    )

    @api.depends("brand_id")
    def _compute_bank_id(self):
        for card in self:
            if card.brand_id:
                card.bank_id = card.brand_id.bank_id

    @api.onchange("bank_id")
    def _onchange_bank_id(self):
        if self.brand_id and self.brand_id.bank_id != self.bank_id:
            self.brand_id = False

    @api.depends("brand_id.name", "last_digits", "employee_id.name", "card_alias")
    def _compute_display_name(self):
        for card in self:
            parts = [
                card.brand_id.name,
                "****%s" % card.last_digits if card.last_digits else False,
                card.card_alias or card.employee_id.name,
            ]
            # A new card has no digits yet: no "****" in the breadcrumb.
            card.display_name = " ".join(p for p in parts if p) or False

    @api.constrains("company_id", "journal_id", "brand_id")
    def _check_company(self):
        for card in self:
            if card.journal_id.company_id and card.journal_id.company_id != card.company_id:
                raise ValidationError(_("The card journal %s belongs to another company.", card.journal_id.name))
            if card.brand_id.company_id and card.brand_id.company_id != card.company_id:
                raise ValidationError(_("The card brand %s belongs to another company.", card.brand_id.name))

    @api.constrains("last_digits")
    def _check_last_digits(self):
        for card in self:
            if not re.fullmatch(r"\d{3,4}", card.last_digits or ""):
                raise ValidationError(_("The card digits must be the last 3 or 4 digits of the card, only numbers."))

    # Two cards of the same brand may share their last digits (it happens in
    # real data): no uniqueness constraint. The statement lines are then
    # assigned by the holder name, or left for review (_match_card_account).
    same_digits_card_ids = fields.Many2many(
        "credit.card.account", string="Cards with the same digits", compute="_compute_same_digits_card_ids",
        help="Other active cards of this brand with the same last digits: their statement lines are told "
             "apart by the holder name.",
    )

    @api.depends("brand_id", "last_digits")
    def _compute_same_digits_card_ids(self):
        for card in self:
            if not (card.brand_id and card.last_digits):
                card.same_digits_card_ids = False
                continue
            card.same_digits_card_ids = self.search([
                ("id", "not in", card.ids),
                ("brand_id", "=", card.brand_id.id),
                ("last_digits", "=", card.last_digits),
            ])

    @api.constrains("journal_id")
    def _check_journal_type(self):
        for card in self:
            if card.journal_id.type != "credit":
                raise ValidationError(_("The card journal must be of type Credit Card."))

    def _voucher_request_label(self):
        """``BANK-BRAND-digits`` of each card, e.g. GALICIA-VISA-7595 (voucher requests)."""
        return [
            "-".join(filter(None, [
                (card.bank_id.code or card.bank_id.name or "").upper(),
                (card.brand_id.brand or "").upper(),
                card.last_digits,
            ]))
            for card in self
        ]

    def _holder_names(self):
        self.ensure_one()
        return [name for name in (self.holder_name, self.employee_id.name, self.card_alias) if name]

    @api.model
    def _match_card_account(self, brand, digits, holder_name=None):
        """Identify the card of a statement line (FRD 4.2 step 5, D-01).

        Returns ``(card, status)``; ``status`` is one of:

        * ``matched``: one active card of the brand ends with ``digits``
          (ties broken by the holder name).
        * ``ambiguous``: several cards match and the name does not decide.
        * ``replacement``: no card has those digits but exactly one card of
          the brand belongs to the same holder; ``card`` is that previous card.
        * ``not_found``: nothing matches.

        The AI identification is never trusted alone: only the digits read
        and the configured cards decide.
        """
        cards = self.search([("brand_id", "=", brand.id)])
        if digits:
            candidates = cards.filtered(lambda c: digits_match(c.last_digits, digits))
            if len(candidates) > 1 and holder_name:
                by_name = candidates.filtered(
                    lambda c: any(names_match(name, holder_name) for name in c._holder_names())
                )
                candidates = by_name or candidates
            if len(candidates) == 1:
                return candidates, "matched"
            if len(candidates) > 1:
                return self.browse(), "ambiguous"
        if holder_name:
            same_holder = cards.filtered(
                lambda c: any(names_match(name, holder_name) for name in c._holder_names())
            )
            if digits and len(same_holder) == 1:
                return same_holder, "replacement"
        return self.browse(), "not_found"
