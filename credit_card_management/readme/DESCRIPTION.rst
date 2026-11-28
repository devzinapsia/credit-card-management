Manages the corporate credit card statements of the company.

* Settings for the issuing banks, their card brands and the physical cards,
  each one linked to its credit card journal and to the employee who holds
  it. Only the last digits of a card are stored, never the full number.
* Automatic setup following the Zinapsia standard: banks, brands and cards
  are proposed from the credit card journals named
  ``Tarjeta de crédito - Brand - Bank - Holder (digits)``, together with the
  bank partner and the bank journal, for the user to review and confirm.
* "New card statement" wizard: bank and brand, statement period, description,
  bank journal, closing date, due date and the PDF of the statement.
* Reading of the PDF with an AI service (Claude, Gemini or OpenAI, selectable
  in the settings). The answer is validated against a schema, the totals per
  currency and the subtotals per card are checked, and every doubtful line
  is flagged for review. Every reading is logged (provider, model, date,
  result, errors) and the raw answer is kept with card numbers masked.
* Transactions grid grouped by physical card, with the voucher, payment and
  authorization indicators and the filters of the functional scope.
* Reading a statement again never duplicates lines and keeps the manual
  decisions.
* Replaced cards (loss, theft or renewal): when a statement shows new digits
  for a known holder, the module proposes the new card journal and creates it
  only after the user confirms.
* Statement states: Draft, In process and Done. A done statement is read only.

This first version creates no journal entries, invoices nor payments.

**Privacy notice:** to read a statement, its PDF is sent to the third-party
AI service selected in the settings (Anthropic, Google or OpenAI), under the
terms of the account the company contracted with that provider. Do not use
the AI reading if that is not acceptable for your documents.
