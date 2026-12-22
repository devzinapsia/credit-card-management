Manages the corporate credit card statements of the company.

* Settings for the issuing banks, their card brands and the physical cards,
  each one linked to its credit card journal and to the employee who holds
  it. Only the last digits of a card are stored, never the full number.
* Automatic setup following the Zinapsia standard: banks, brands and cards
  are proposed from the credit card journals named
  ``Tarjeta de crédito - Brand - Bank - Holder (digits)``, together with the
  bank partner and the bank journal, for the user to review and confirm.
* "New card statement" wizard: bank and brand, bank journal and the PDF of the
  statement; closing date, due date and period are read from the PDF, and
  the ones it does not show are asked after the reading.
* Reading of the PDF with an AI service (Claude, Gemini or OpenAI, selectable
  in the settings). The answer is validated against a schema, the totals per
  currency and the subtotals per card are checked, and every doubtful line
  is flagged for review. Every reading is logged (provider, model, date,
  result, errors) and the raw answer is kept with card numbers masked.
  The previous balance and the payments and adjustments of the previous
  statement are not transactions: they are kept in the totals only, for
  the check of the total to pay.
* Transactions grid grouped by physical card, with the voucher, payment and
  authorization indicators and the filters of the functional scope. The
  "Transactions" button of a statement counts and opens only the card
  transactions (holder known or not), without bank charges or payments.
* Total to pay in local and foreign currency (as printed in the PDF) in
  the statements list and, for the last statement of each brand, in the
  dashboard.
* Reading a statement again never duplicates lines and keeps the manual
  decisions.
* Replaced cards (loss, theft or renewal): when a statement shows new digits
  for a known holder, the module proposes the new card journal and creates it
  only after the user confirms.
* Voucher control: each card purchase is matched with its vendor bill,
  first through the payments made with the card journal (the documented
  circuit), then by amount and accounting date, both within the statement
  period (installments apart). A unique match is linked, several matches
  are suggested for review, and manual choices are never changed by a new
  search. A voucher documents one transaction only, of any statement; the
  installments of one purchase share it.
* Transactions grid: the statement is the first column, and each line shows
  its amount in the company currency (last rate up to the closing date).
  Lines read by mistake can be deleted (administrators, while the statement
  is in process), recorded in the statement chatter; the totals follow: a
  deleted line that is part of the printed total goes to payments and
  adjustments, so the check against the statement stays right.
* Payment control: a voucher paid with the card journal is marked as
  correct; a voucher paid with another journal is reported, and the payment
  is never modified. Missing payments can be generated with the card journal
  only when the setting allows it.
* Voucher requests: each cardholder can receive an email with the
  transactions still waiting for a voucher: purchases, direct debits,
  installments and refunds, the same ones the closing asks for. The holder
  answers the email with the vouchers attached, and each answer creates an
  activity for the user who sent the request.
* Authorization: each purchase is authorized or not by the approvers of the
  card (by default the user of the cardholder's manager) or by the credit
  card users, with user, date and reason recorded. A not authorized purchase
  can create the employee receivable as a journal entry (when configured),
  which is reversed, never edited, if the decision changes.
* Self-service: cardholders see only their own transactions and can answer
  voucher requests with the voucher attached; approvers see the cards they
  approve.
* Installments: a later installment is linked to the original purchase of a
  previous statement and reuses its voucher; when the previous installment
  is not found, the line is left for review and nothing is created or paid.
* Closing: when a statement is done, the documents for the bank are created
  per currency, following the circuit documented by Zinapsia: one for the
  consumption of every card (to the liability account of the brand) and one
  for the charges and taxes printed at the foot of the statement (accounts
  by type and by keyword rules). Optionally, the statement payment is
  registered from the bank journal, one payment per currency. Everything is
  disabled by default per bank, documents are created in draft unless
  configured, and creating them twice never duplicates them.
* Special cases: unknown consumption claimed to the bank (reference, user,
  date and result: recognized, rejected or refunded), kept apart from the
  authorization; refunds linked to the original purchase and to the vendor
  credit note; direct debits (insurance, subscriptions) recognized by the
  reading and matched like any purchase. Nothing is booked automatically
  for these cases.
* Charges document as accounting books it: one charges line (fees,
  interest) on the bank charges account, carrying the VAT and the
  perceptions as taxes with the amount printed in the statement, even for
  percentage taxes, so the document can be posted with its VAT. The rules
  that recognize them by keyword belong to each card brand.
* Foreign currency part: optional foreign currency journal per bank.
  When the statement is marked as done, the user chooses how the pesos and
  the dollars are paid: dollars in dollars (two payments, and the charges
  the bank does not apply in that case are left out) or paid in pesos
  (two debits from the peso journal).
* Statement states: Draft, In process and Done. A done statement is read only;
  a credit card administrator can take it back to in process, which resets
  to draft and deletes its closing documents and payments, unless one of
  them is in a locked period.

**Privacy notice:** to read a statement, its PDF is sent to the third-party
AI service selected in the settings (Anthropic, Google or OpenAI), under the
terms of the account the company contracted with that provider. Do not use
the AI reading if that is not acceptable for your documents.

The AI only receives the PDF, fixed reading instructions (plus the "reading
notes" typed for the card brand) and the expected answer format. It has no
access to the Odoo database and cannot call back into it: cards, vouchers,
payments and employees are matched inside Odoo after the reading, and the
answer is validated before anything is stored.

This version of the module is for Odoo 20.0.
