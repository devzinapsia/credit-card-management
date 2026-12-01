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
