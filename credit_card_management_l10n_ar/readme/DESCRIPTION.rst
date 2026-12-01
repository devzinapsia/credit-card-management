Argentine localization of *Gestión de tarjetas de crédito*.

When a card statement is closed and its documents for the bank are created,
the document type of AFIP is set on the documents whose journal uses
documents: by default, document 39 *Otros comprobantes que cumplen con la
R.G. 1415* for the bank charges and taxes, until the bank issues its own
settlement document. The document number is entered by accounting before
posting.

In the bank form each document type follows its journal (consumption, then
charges). When the journal does not use documents (e.g. non fiscal
expenses), its document type is cleared and cannot be edited; a charges
journal with documents gets the 39 back.

The module installs itself when both *Gestión de tarjetas de crédito* and
the Argentine localization are installed.
