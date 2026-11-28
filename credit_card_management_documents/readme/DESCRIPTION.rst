Documents integration of *Gestión de tarjetas de crédito*.

The PDF of every card statement is also published in Documents, in a
folder per bank (``Tarjetas de crédito / <bank>``), tagged with the card
brand and the year. The file is not duplicated: it stays linked to the
statement and the document points to it. Deleting the document never
deletes the statement PDF.

The statement PDF lists the purchases of every cardholder, so the folder is
closed to internal users: its members are the credit card users (view) and
administrators (edit). Cardholders and approvers do not see it. Only the
statement PDF goes to Documents, not the other attachments of the chatter.

The module installs itself when both *Gestión de tarjetas de crédito* and
*Documents* are installed.
