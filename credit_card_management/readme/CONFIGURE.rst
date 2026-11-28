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
