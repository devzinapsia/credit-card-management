================================
Gestión de tarjetas de crédito
================================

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

**Table of contents**

.. contents::
   :local:

Configuration
=============

#. Give the users one of the *Credit cards* access rights: **User** (creates
   and processes statements) or **Administrator** (also banks, brands, cards,
   settings and the automatic setup). Employees who hold a card get
   *Credit card holders* **Cardholder**; the people who authorize purchases
   get **Approver** and are set as approvers of the cards (by default the
   user of the cardholder's manager).
#. As a credit card administrator, go to *Credit cards > Settings > Settings*:

   * choose the **AI provider** (Claude, Gemini or OpenAI);
   * check the **model** (defaults: ``claude-sonnet-5-5``,
     ``gemini-3.8-flash``, ``gpt-6.2-sol``; any model of the provider that
     reads PDFs and returns structured JSON can be used);
   * paste the provider **API key**. It is stored encrypted and is never shown
     again, only its last 4 characters. Optionally set the server option
     ``credit_card_management_key`` in the Odoo configuration file so the
     encryption key lives outside the database;
   * adjust the limits (PDF size and pages, timeout, retries) and the minimum
     confidence below which a line is flagged for review;
   * vouchers and payments: date window and amount tolerance of the voucher
     search, automatic linking, voucher requests when a statement starts
     its process, deadline of the requests and whether missing payments can
     be generated (disabled by default);
   * authorization: whether a statement can only be done once every purchase
     is authorized or not, and what to do with the not authorized ones (only
     report, or a journal entry with the employee receivable and recovery
     accounts, in draft or posted).

#. Run *Settings > Automatic setup*. It reads the credit card journals named
   ``Tarjeta de crédito - Brand - Bank - Holder (digits)`` and proposes the
   banks (with their bank partner and **bank journal**), the card brands
   (with their liability account) and the cards with their holder. Review the
   proposal and confirm; running it again only completes what is missing.
   Banks, brands and cards can also be maintained by hand in *Settings*.
#. Optionally, in each card brand, add **reading notes** that describe the
   layout of that bank's statements.
#. To book the closing, open each bank, tab **Closing**: enable **Create
   closing documents**, choose the consumption journal (e.g. non fiscal
   expenses), the charges journal (fiscal vendor bills), the bank charges
   account, the default taxes account and the keyword rules of the taxes
   (e.g. ``IVA`` to the VAT credit account, ``PERCEP`` to the perceptions
   account). Choose **One payment per currency** to register the statement
   payment from the bank journal.
#. In the settings, choose how installment purchases are documented and the
   closing rules (wrong journal payments reviewed, every voucher found, open
   claims, claimed consumption left out of the closing documents).

Usage
=====

#. From the *Dashboard* or *New statement*, open the "New card statement"
   wizard, choose bank and brand (the bank journal is proposed), attach the
   PDF and click **Create and read**.
#. The statement is created in **Draft** and a dialog shows the reading
   progress (a scheduled action reads the PDF in the background; **Continue
   in the background** closes the dialog). The closing date, the due date and
   the period are taken from the PDF: the period ends on the closing date and
   starts the day after the previous closing date (printed in the PDF, or the
   previous statement of the brand). Dates already entered are never
   overwritten. When a date cannot be read, the same wizard asks for it
   before showing the statement.
#. When the reading ends, the statement shows the transactions, the totals
   per currency against the printed totals and the subtotals per card.
#. Review the lines flagged **To review** (card not identified, low
   confidence, totals that do not match...). Assign the card by hand when
   needed, write observations and mark them as reviewed. If a statement shows
   the new digits of a replaced card, a credit card administrator can use
   **Replaced card** to create the new card journal.
#. **Read PDF again** is safe: existing lines are updated, nothing is
   duplicated and manual decisions are kept. Lines that are no longer read
   are flagged, never deleted.
#. After each reading the vouchers and payments are checked. Use
   **Reprocess** after loading more vouchers: it searches again without
   duplicating anything and keeps the vouchers chosen by hand. When a voucher
   has to be chosen by hand, **Search more** lists the vendor of each bill. Lines paid
   with another journal are flagged; correct those payments with a reversal.
#. In process, **Request vouchers** emails each cardholder the transactions
   without voucher (purchases, direct debits, installments and refunds), and **Generate payments** (administrators, when enabled)
   pays the linked vouchers with the card journal.
#. Approvers use *To authorize*; credit card users can also authorize from
   the statement (**Authorize pending**). **Not authorized** asks for the
   reason; **Create employee debts** creates the receivable entries.
   Cardholders follow their purchases in *My transactions*.
#. Click **Start process** to move the statement to **In process**, and
   **Mark as done** once every line has its card identified. A done
   statement can no longer be changed.
#. When the bank creates closing documents, **Mark as done** creates them
   (or use **Create closing documents** before). Accounting completes and
   posts them; then **Register statement payment** pays them from the bank
   journal, one payment per currency.
#. A consumption the holder does not recognize is marked with **Unknown
   consumption** (claim reference and notes) and followed until **Resolve
   claim**: recognized, rejected or refunded by the bank, choosing the
   refund line of a later statement. Claims can be followed after the
   statement is done.
#. Every AI reading is logged in *Settings > AI readings*.

Bug Tracker
===========

Bugs are tracked on `GitHub Issues
<https://github.com/devzinapsia/credit-card-management/issues>`_.

Credits
=======

Authors
-------

* Zinapsia
