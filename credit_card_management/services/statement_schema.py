"""Structured response expected from the AI and its validation.

The JSON schema sent to the providers only uses the keywords every provider
accepts in structured output mode (objects with ``additionalProperties:
false``, every property required, nullability through ``anyOf`` with
``null``, ``enum``). Claude accepts at most 16 nullable (union) properties,
so optional free text uses "" and the installment numbers use 0 instead
of null; the validation turns them back into "no value". Ranges, lengths and dates are checked here in Python
because the providers' schema subsets do not enforce them.
"""

import re
from datetime import date

from .sanitize import last_digits, mask_pan

SCHEMA_VERSION = "3"

LINE_TYPES = [
    "purchase",
    "installment",
    "fee",
    "tax",
    "interest",
    "payment",
    "refund",
    "direct_debit",
    "other",
]


def _nullable(schema):
    return {"anyOf": [schema, {"type": "null"}]}


def _obj(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


_STR = {"type": "string"}
_NUM = {"type": "number"}
_INT = {"type": "integer"}

_CURRENCY_AMOUNT = _obj({"currency": _STR, "amount": _NUM})

STATEMENT_JSON_SCHEMA = _obj({
    "statement": _obj({
        "bank_name": _nullable(_STR),
        "card_brand": _nullable(_STR),
        "closing_date": _nullable(_STR),
        "due_date": _nullable(_STR),
        "previous_closing_date": _nullable(_STR),
        "totals": {
            "type": "array",
            "items": _obj({
                "currency": _STR,
                "previous_balance": _nullable(_NUM),
                "total_to_pay": _nullable(_NUM),
            }),
        },
    }),
    "cards": {
        "type": "array",
        "items": _obj({
            "card_last_digits": _nullable(_STR),
            "holder_name": _nullable(_STR),
            "totals": {"type": "array", "items": _CURRENCY_AMOUNT},
        }),
    },
    "transactions": {
        "type": "array",
        "items": _obj({
            "card_last_digits": _nullable(_STR),
            "holder_name": _nullable(_STR),
            "date": _nullable(_STR),
            "description": _STR,
            "reference": _STR,
            "line_type": {"type": "string", "enum": LINE_TYPES},
            "amount": _NUM,
            "currency": _STR,
            "converted_amount": _nullable(_NUM),
            "converted_currency": _STR,
            "installment_number": _INT,
            "installment_total": _INT,
            "confidence": _NUM,
            "notes": _STR,
        }),
    },
})

PROMPT = """You read corporate credit card statements issued by Argentine banks.
Extract every line of the attached PDF statement into the JSON schema.

Rules:
- Dates in ISO format YYYY-MM-DD. Statements print dates as DD-MM-YY,
  DD/MM/YY or DD-Mon-YY; the century is 20YY.
- Amounts as JSON numbers with a dot as decimal separator. The PDF uses
  "." for thousands and "," for decimals: "21.840.550,32" is 21840550.32.
  A trailing minus or a leading minus means a negative amount.
- Charges are positive; payments ("SU PAGO"), credits and refunds negative.
- currency: ISO 4217 code ("ARS" for the pesos column, "USD" for the
  dollars / U$S column). One transaction per amount: if a line has an
  amount in both columns, emit two transactions.
- card_last_digits: ONLY the last digits the statement shows for the card
  (for example "TARJETA 0418" -> "0418", "TARJETA (4821)" -> "4821").
  Never return a full card number. Use null for lines that belong to the
  whole account (previous balance, payments, account fees and taxes).
  Some banks print the card subtotal line ("TARJETA nnnn Total Consumos
  de NAME") AFTER the card's lines: assign those lines to that card.
- holder_name: the holder printed for the card, as written.
- installments: "C.03/06" or "CUOTA 3/6" -> installment_number 3,
  installment_total 6, line_type "installment". Lines that are not
  installments: installment_number 0 and installment_total 0.
- reference, notes and converted_currency: empty string "" when there is
  nothing to put.
- line_type: purchase, installment, fee (commissions, renewals,
  maintenance), tax (VAT, perceptions, stamp, income tax withholdings),
  interest, payment, refund, direct_debit (automatic debits charged to the
  card: insurance, subscriptions, services, usually marked "DEBITO
  AUTOMATICO", "DEB AUT" or "SEGURO"), other.
- For tax lines that print a base amount and the tax amount, use the tax
  amount (the one included in the total to pay) and put the base in notes.
- Statements start with the account summary of the previous statement:
  "SALDO ANTERIOR", "SU PAGO", "SU PAGO EN PESOS / EN USD", "PAGO",
  "Sus pagos y ajustes realizados". These are not transactions of this
  statement. Never emit the previous balance as a transaction: put it in
  statement.totals.previous_balance per currency. Emit each payment or
  adjustment of the previous statement ONCE, as line_type "payment", even
  when the statement prints it twice (in the summary and again under
  "Sus pagos y ajustes realizados"). Credits and refunds of purchases of
  this period are not payments: use line_type "refund".
- statement.totals: one entry per currency with the previous balance and
  the total to pay of THIS statement ("TOTAL A PAGAR" / the final
  "SALDO ACTUAL", not the balance of the previous statement).
- cards: one entry per card with the subtotal per currency the statement
  prints for it ("Total Consumos de ...").
- confidence: 0 to 1, how sure you are of the line. Use notes for anything
  ambiguous.
- Ignore legal text, interest rate tables and advertising.
"""


class ValidationIssue:
    def __init__(self, message, index=None):
        self.message = message
        self.index = index

    def __repr__(self):
        return "ValidationIssue(%r, %r)" % (self.message, self.index)


class SchemaError(ValueError):
    """The AI payload does not follow the expected structure at all."""


def build_prompt(extra_instructions=None):
    prompt = PROMPT
    if extra_instructions:
        prompt += "\nBank specific notes:\n" + extra_instructions.strip() + "\n"
    return prompt


def _parse_date(value):
    if not value:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise ValueError("invalid date %r" % (value,))
    return date.fromisoformat(value.strip())


def _num(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("%s is not a number" % field)
    return float(value)


def _opt_num(value, field):
    return None if value is None else _num(value, field)


def _currency(value):
    code = (value or "").strip().upper()
    aliases = {"U$S": "USD", "US$": "USD", "U$D": "USD", "$": "ARS", "PESOS": "ARS", "DOLARES": "USD"}
    code = aliases.get(code, code)
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise ValueError("invalid currency %r" % (value,))
    return code


def _text(value, size=None):
    if value is None:
        return None
    text = mask_pan(str(value).strip())
    if not text:
        return None
    return text[:size] if size else text


def validate_and_normalize(payload):
    """Validate the AI payload and return ``(data, issues)``.

    ``data`` is a normalized dict (dates as ``date``, currencies as ISO
    codes, card digits truncated to 4). ``issues`` lists the problems found
    on individual lines; those lines are kept and flagged for review.
    Raises :class:`SchemaError` when the payload cannot be used at all.
    """
    if not isinstance(payload, dict):
        raise SchemaError("The response is not a JSON object.")
    for key in ("statement", "transactions"):
        if key not in payload:
            raise SchemaError("The response has no %r key." % key)
    if not isinstance(payload["transactions"], list):
        raise SchemaError("'transactions' is not a list.")
    statement = payload.get("statement") or {}
    if not isinstance(statement, dict):
        raise SchemaError("'statement' is not an object.")

    issues = []
    header = {
        "bank_name": _text(statement.get("bank_name"), 128),
        "card_brand": _text(statement.get("card_brand"), 64),
        "totals": [],
    }
    for field in ("closing_date", "due_date", "previous_closing_date"):
        try:
            header[field] = _parse_date(statement.get(field))
        except ValueError as err:
            header[field] = None
            issues.append(ValidationIssue("Statement %s: %s" % (field, err)))
    for total in statement.get("totals") or []:
        try:
            header["totals"].append({
                "currency": _currency(total.get("currency")),
                "previous_balance": _opt_num(total.get("previous_balance"), "previous_balance"),
                "total_to_pay": _opt_num(total.get("total_to_pay"), "total_to_pay"),
            })
        except (ValueError, AttributeError) as err:
            issues.append(ValidationIssue("Statement total: %s" % err))

    cards = []
    for card in payload.get("cards") or []:
        try:
            digits, truncated = last_digits(card.get("card_last_digits"))
            totals = [
                {"currency": _currency(t.get("currency")), "amount": _num(t.get("amount"), "amount")}
                for t in card.get("totals") or []
            ]
        except (ValueError, AttributeError) as err:
            issues.append(ValidationIssue("Card subtotal: %s" % err))
            continue
        cards.append({
            "card_last_digits": digits or None,
            "holder_name": _text(card.get("holder_name"), 128),
            "totals": totals,
            "truncated": truncated,
        })

    lines = []
    for index, item in enumerate(payload["transactions"]):
        line_issues = []
        if not isinstance(item, dict):
            issues.append(ValidationIssue("Line is not an object.", index))
            continue
        try:
            amount = _num(item.get("amount"), "amount")
            currency = _currency(item.get("currency"))
        except ValueError as err:
            issues.append(ValidationIssue("Line skipped: %s" % err, index))
            continue
        digits, truncated = last_digits(item.get("card_last_digits"))
        if truncated:
            line_issues.append("The AI returned more than the last 4 card digits; truncated.")
        try:
            line_date = _parse_date(item.get("date"))
        except ValueError as err:
            line_date = None
            line_issues.append(str(err))
        line_type = item.get("line_type")
        if line_type not in LINE_TYPES:
            line_issues.append("Unknown line type %r." % (line_type,))
            line_type = "other"
        number, total = item.get("installment_number"), item.get("installment_total")
        # 0 (or null) means "not an installment" (schema v3 avoids nullables).
        if number in (0, None) and total in (0, None):
            number = total = None
        if not (isinstance(number, int) and isinstance(total, int) and 1 <= number <= total):
            if number is not None or total is not None:
                line_issues.append("Inconsistent installment %s/%s." % (number, total))
            number = total = None
        confidence = item.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
            confidence = 0.0
        confidence = min(max(float(confidence), 0.0), 1.0)
        converted_currency = None
        if item.get("converted_currency"):
            try:
                converted_currency = _currency(item.get("converted_currency"))
            except ValueError as err:
                line_issues.append(str(err))
        try:
            converted_amount = _opt_num(item.get("converted_amount"), "converted_amount")
        except ValueError as err:
            converted_amount = None
            line_issues.append(str(err))
        lines.append({
            "index": index,
            "card_last_digits": digits or None,
            "holder_name": _text(item.get("holder_name"), 128),
            "date": line_date,
            "description": _text(item.get("description"), 256) or "/",
            "reference": _text(item.get("reference"), 64),
            "line_type": line_type,
            "amount": amount,
            "currency": currency,
            "converted_amount": converted_amount,
            "converted_currency": converted_currency,
            "installment_number": number,
            "installment_total": total,
            "confidence": confidence,
            "notes": _text(item.get("notes"), 512),
            "issues": line_issues,
        })
    return {"statement": header, "cards": cards, "transactions": lines}, issues
