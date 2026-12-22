import difflib
import re
from collections import Counter, defaultdict

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError

from ..models.credit_card_account import names_match, normalize_tokens
from ..models.credit_card_brand import BRANDS

# Zinapsia naming standard for card journals:
# "Tarjeta de crédito - <Brand> - <Bank> - <Holder> (<last digits>)"
JOURNAL_NAME_RE = re.compile(
    r"^\s*tarjeta\s+de\s+cr[eé]dito\s*-\s*(?P<brand>[^-]+?)\s*-\s*(?P<bank>[^-]+?)\s*-\s*"
    r"(?P<holder>.+?)\s*\((?P<digits>\d{3,4})\)\s*$",
    re.IGNORECASE,
)
DIGITS_RE = re.compile(r"\((\d{3,4})\)\s*$")


def parse_brand(text):
    text = (text or "").strip().lower()
    for prefix, brand in (("visa", "visa"), ("master", "mastercard"), ("amex", "amex"),
                          ("american", "amex"), ("cabal", "cabal"), ("naranja", "naranja")):
        if text.startswith(prefix):
            return brand
    return "other" if text else False


def parse_journal_name(name):
    """Split a card journal name following the Zinapsia standard."""
    match = JOURNAL_NAME_RE.match(name or "")
    if match:
        brand_text, bank_text = match["brand"], match["bank"]
        # Some journals are named "Bank - Brand" instead of "Brand - Bank":
        # when only the second part is a known brand, swap them.
        if parse_brand(brand_text) == "other" and parse_brand(bank_text) not in ("other", False):
            brand_text, bank_text = bank_text, brand_text
        return {
            "brand": parse_brand(brand_text),
            "bank_name": bank_text.strip(),
            "holder": match["holder"].strip(),
            "digits": match["digits"],
        }
    digits = DIGITS_RE.search(name or "")
    return {"brand": False, "bank_name": False, "holder": False, "digits": digits[1] if digits else False}


class CreditCardSetupWizard(models.TransientModel):
    """Automatic setup following the Zinapsia standard (D-T13).

    Reads the credit card journals, proposes banks, brands and cards with
    their holder, bank partner and bank journal. Nothing is created until
    the user reviews the proposal and confirms. Running it again only fills
    what is missing.
    """

    _name = "credit.card.setup.wizard"
    _description = "Credit cards automatic setup"

    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company,
        help="Company you are working in: its credit card journals are read.",
    )
    journal_count = fields.Integer(string="Credit card journals", readonly=True)
    bank_line_ids = fields.One2many("credit.card.setup.wizard.bank", "wizard_id", string="Banks")
    card_line_ids = fields.One2many("credit.card.setup.wizard.card", "wizard_id", string="Cards")

    @api.model
    def _credit_journals(self, company):
        return self.env["account.journal"].search(
            [("type", "=", "credit"), ("company_id", "=", company.id)], order="code",
        )

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        company = self.env["res.company"].browse(values.get("company_id")) or self.env.company
        values.update(self._proposal_values(company, fields_list))
        return values

    @api.model
    def _proposal_values(self, company, fields_list=("bank_line_ids", "card_line_ids", "journal_count")):
        bank_lines, card_lines = self._propose(company)
        values = {}
        if "bank_line_ids" in fields_list:
            values["bank_line_ids"] = [Command.clear()] + [Command.create(vals) for vals in bank_lines]
        if "card_line_ids" in fields_list:
            values["card_line_ids"] = [Command.clear()] + [Command.create(vals) for vals in card_lines]
        if "journal_count" in fields_list:
            values["journal_count"] = len(card_lines)
        return values

    # ------------------------------------------------------------------
    # Proposal
    # ------------------------------------------------------------------
    @api.model
    def _propose(self, company):
        journals = self._credit_journals(company)
        employees = self.env["hr.employee"].search([("company_id", "in", [company.id, False])])
        Card = self.env["credit.card.account"].with_context(active_test=False)
        card_lines = []
        for journal in journals:
            parsed = parse_journal_name(journal.name)
            card = Card.search([("journal_id", "=", journal.id)], limit=1)
            employee = card.employee_id or self._propose_employee(parsed["holder"], employees)
            notes = []
            if not parsed["bank_name"]:
                notes.append(_("The journal name does not follow the standard: complete bank and brand."))
            if parsed["holder"] and not employee:
                notes.append(_("No single employee matches the holder name."))
            card_lines.append({
                "journal_id": journal.id,
                "bank_name": parsed["bank_name"],
                "brand": parsed["brand"],
                "last_digits": card.last_digits or parsed["digits"],
                "holder_name": parsed["holder"],
                "employee_id": employee.id,
                "liability_account_id": journal.default_account_id.id,
                "card_id": card.id,
                "selected": bool(parsed["bank_name"] and (parsed["digits"] or card) and employee),
                "note": "\n".join(notes),
            })
        self._flag_data_issues(card_lines)
        used_names = {line["bank_name"].lower(): line["bank_name"] for line in card_lines if line["bank_name"]}
        bank_lines = [self._propose_bank(name, company) for name in sorted(used_names.values())]
        return bank_lines, card_lines

    @api.model
    def _flag_data_issues(self, card_lines):
        """Detect naming mistakes in the journals before anything is created.

        * A bank name very close to a more used one is probably a typo
          ("Creidcoop" vs "Credicoop"): the cards are proposed with the right
          name but left unselected, to be checked.
        * Two journals with the same digits in the same bank and brand are
          suspicious: they are left unselected with a warning. If both are
          right the user selects them; their statement lines are told apart
          by the holder name.
        """
        counts = Counter(line["bank_name"] for line in card_lines if line["bank_name"])
        for name in list(counts):
            others = [other for other in counts if other != name and counts[other] > counts[name]]
            close = difflib.get_close_matches(name.lower(), [o.lower() for o in others], n=1, cutoff=0.75)
            if not close:
                continue
            right = next(o for o in others if o.lower() == close[0])
            for line in card_lines:
                if line["bank_name"] == name:
                    line["bank_name"] = right
                    line["selected"] = False
                    line["note"] = "\n".join(filter(None, [line["note"], _(
                        "The journal says bank '%(typo)s', probably '%(right)s': check it and fix the journal name.",
                        typo=name, right=right,
                    )]))
        groups = defaultdict(list)
        for line in card_lines:
            if line["bank_name"] and line["last_digits"]:
                groups[(line["bank_name"].lower(), line["brand"], line["last_digits"].lstrip("0"))].append(line)
        journals = self.env["account.journal"]
        for lines in groups.values():
            if len(lines) < 2:
                continue
            for line in lines:
                others = journals.browse([o["journal_id"] for o in lines if o is not line])
                line["selected"] = False
                line["note"] = "\n".join(filter(None, [line["note"], _(
                    "Same digits as %(journals)s: check the journal names. If both are right, select them: "
                    "their statement lines will be told apart by the holder name.",
                    journals=", ".join(others.mapped("code")),
                )]))

    @api.model
    def _propose_employee(self, holder, employees):
        if not holder:
            return self.env["hr.employee"]
        candidates = employees.filtered(lambda e: names_match(e.name, holder))
        return candidates if len(candidates) == 1 else self.env["hr.employee"]

    @api.model
    def _propose_bank(self, bank_name, company):
        bank = self.env["credit.card.bank"].search(
            [("name", "=ilike", bank_name), ("company_id", "=", company.id)], limit=1,
        )
        notes = []
        partner = bank.partner_id
        if not partner:
            # Not "is_company": Odoo computes it from the tax ID, and a bank may
            # have been created without one.
            partners = self.env["res.partner"].search(
                [("name", "ilike", bank_name), ("parent_id", "=", False)],
                order="supplier_rank desc, id",
            )
            partners = partners.filtered(lambda p: "banco" in normalize_tokens(p.name) or len(partners) == 1)
            partner = partners[:1]
            if len(partners) > 1:
                notes.append(_("Several partners match the bank: check the proposed one."))
        journal = bank.bank_journal_id
        if not journal:
            journals = self.env["account.journal"].search([
                ("type", "=", "bank"),
                ("company_id", "=", company.id),
                "|", ("name", "ilike", bank_name), ("bank_account_id.bank_name", "ilike", bank_name),
            ], order="code")
            local = journals.filtered(lambda j: not j.currency_id or j.currency_id == company.currency_id)
            journal = (local or journals)[:1]
            if len(local) > 1:
                notes.append(_("Several bank journals match: check the proposed one."))
        if not journal:
            notes.append(_("Choose the bank journal the statements are paid from."))
        return {
            "name": bank_name,
            "bank_id": bank.id,
            "code": bank.code or bank_name.upper().replace(" ", "")[:16],
            "partner_id": partner.id,
            "bank_journal_id": journal.id,
            "note": "\n".join(notes),
        }

    # ------------------------------------------------------------------
    # Confirmation
    # ------------------------------------------------------------------
    def action_refresh(self):
        """Read the journals again (after renaming a journal, creating an
        employee, ...) and show a new proposal. Changes made in this one
        are discarded."""
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id("credit_card_management.action_credit_card_setup_wizard")
        action["context"] = dict(self.env.context)
        return action

    def action_confirm(self):
        self.ensure_one()
        cards = self.card_line_ids.filtered("selected")
        if not cards:
            raise UserError(_("Select at least one card to configure."))
        bank_lines = {line.name.lower(): line for line in self.bank_line_ids}
        errors = []
        for card in cards:
            if not card.bank_name or card.bank_name.lower() not in bank_lines:
                errors.append(_("%s: the bank is not in the bank list.", card.journal_id.name))
            if not card.brand:
                errors.append(_("%s: choose the card brand.", card.journal_id.name))
            if not card.employee_id:
                errors.append(_("%s: choose the cardholder.", card.journal_id.name))
            if not card.last_digits:
                errors.append(_("%s: enter the last digits.", card.journal_id.name))
        used_banks = {card.bank_name.lower() for card in cards if card.bank_name}
        for key in used_banks & set(bank_lines):
            line = bank_lines[key]
            if not line.partner_id or not line.bank_journal_id:
                errors.append(_("%s: choose the bank partner and the bank journal.", line.name))
        if errors:
            raise UserError("\n".join(str(e) for e in errors))

        Bank = self.env["credit.card.bank"]
        Brand = self.env["credit.card.brand"].with_context(active_test=False)
        banks = {}
        for key in used_banks:
            line = bank_lines[key]
            bank = line.bank_id
            vals = {
                "name": line.name,
                "code": line.code,
                "partner_id": line.partner_id.id,
                "bank_journal_id": line.bank_journal_id.id,
                "company_id": self.company_id.id,
            }
            if bank:
                bank.write({k: v for k, v in vals.items() if k != "company_id"})
            else:
                bank = Bank.create(vals)
            banks[key] = bank
        created = updated = 0
        for line in cards:
            bank = banks[line.bank_name.lower()]
            brand = Brand.search([("bank_id", "=", bank.id), ("brand", "=", line.brand)], limit=1)
            if not brand:
                brand = Brand.create({"bank_id": bank.id, "brand": line.brand})
            if not brand.liability_account_id and line.liability_account_id:
                brand.liability_account_id = line.liability_account_id
            vals = {
                "company_id": self.company_id.id,
                "brand_id": brand.id,
                "journal_id": line.journal_id.id,
                "employee_id": line.employee_id.id,
                "last_digits": line.last_digits,
                "holder_name": line.holder_name,
            }
            if line.card_id:
                line.card_id.write({k: v for k, v in vals.items() if not line.card_id[k]})
                updated += 1
            else:
                self.env["credit.card.account"].create(vals)
                created += 1
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Credit cards configured"),
                "message": _(
                    "%(banks)s bank(s), %(created)s card(s) created, %(updated)s updated.",
                    banks=len(banks), created=created, updated=updated,
                ),
                "type": "success",
                "next": {"type": "ir.actions.act_window_close"},
            },
        }


class CreditCardSetupWizardBank(models.TransientModel):
    _name = "credit.card.setup.wizard.bank"
    _description = "Credit cards automatic setup: bank"

    wizard_id = fields.Many2one("credit.card.setup.wizard", required=True, ondelete="cascade")
    name = fields.Char(string="Bank", required=True)
    bank_id = fields.Many2one("credit.card.bank", string="Existing bank")
    code = fields.Char(required=True)
    partner_id = fields.Many2one("res.partner", string="Bank partner")
    bank_journal_id = fields.Many2one("account.journal", string="Bank journal", domain="[('type', '=', 'bank')]")
    note = fields.Text()


class CreditCardSetupWizardCard(models.TransientModel):
    _name = "credit.card.setup.wizard.card"
    _description = "Credit cards automatic setup: card"

    wizard_id = fields.Many2one("credit.card.setup.wizard", required=True, ondelete="cascade")
    selected = fields.Boolean(string="Configure")
    journal_id = fields.Many2one("account.journal", string="Card journal", required=True)
    bank_name = fields.Char(string="Bank")
    brand = fields.Selection(BRANDS)
    last_digits = fields.Char(string="Last digits", size=4)
    holder_name = fields.Char(string="Holder in journal name")
    employee_id = fields.Many2one("hr.employee", string="Cardholder")
    liability_account_id = fields.Many2one("account.account", string="Liability account")
    card_id = fields.Many2one("credit.card.account", string="Existing card")
    note = fields.Text()
