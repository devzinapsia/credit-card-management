============================================
Gestión de tarjetas de crédito - Argentina
============================================

Argentine localization of *Gestión de tarjetas de crédito*.

When a card statement is closed and its documents for the bank are created,
the document type of AFIP is set on the documents whose journal uses
documents: by default, document 39 *Otros comprobantes que cumplen con la
R.G. 1415* for the bank charges and taxes, until the bank issues its own
settlement document. The number of a document 39 is filled from its date,
0YYYY-0000MMDD (one more digit at the end when that number already exists
for the bank).

In the bank form each document type follows its journal (consumption, then
charges). When the journal does not use documents (e.g. non fiscal
expenses), its document type is cleared and cannot be edited; a charges
journal with documents gets the 39 back.

The module installs itself when both *Gestión de tarjetas de crédito* and
the Argentine localization are installed.

This version of the module is for Odoo 20.0.

**Table of contents**

.. contents::
   :local:

Configuration
=============

In each bank of *Credit cards > Settings > Banks*, tab *Closing*, check the
**Charges document type** (default: 39) and, only if the consumption journal
uses documents, the **Consumption document type**.

Usage
=====

Nothing new to do: the closing documents of the statement come with the
document type. Enter the document number of the bank before posting them.

Bug Tracker
===========

Bugs are tracked on `GitHub Issues
<https://github.com/devzinapsia/credit-card-management/issues>`_.

Credits
=======

Authors
-------

* Zinapsia
