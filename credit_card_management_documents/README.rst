=============================================
Gestión de tarjetas de crédito - Documentos
=============================================

Documents integration of *Gestión de tarjetas de crédito*.

The PDF of every card statement is also published in Documents, in a
folder per bank (``Tarjetas de crédito / <bank>``), tagged with the card
brand and the year. The file is not duplicated: it stays linked to the
statement and the document points to it. Deleting the document never
deletes the statement PDF.

Once the closing date is known (read from the PDF or entered in the
wizard) the file is named ``AAAA_MM_DD_Resumen_Tarjeta_<BANK>_<Brand>.pdf``
with the closing date, e.g. ``2026_11_26_Resumen_Tarjeta_GALICIA_Visa.pdf``;
a second statement of the same brand and month adds ``_2``.

The statement PDF lists the purchases of every cardholder, so the folder is
closed to internal users: its members are the credit card users (view) and
administrators (edit). Cardholders and approvers do not see it. Only the
statement PDF goes to Documents, not the other attachments of the chatter.

The module installs itself when both *Gestión de tarjetas de crédito* and
*Documents* are installed.

This version of the module is for Odoo 20.0.

**Table of contents**

.. contents::
   :local:

Configuration
=============

Nothing to configure: the folders are created with the first statement.
When the credit card access rights of users change, use **Update folder
members** in *Credit cards > Settings > Settings*; the members are also
updated every time a statement PDF is uploaded.

Usage
=====

Upload the statements as usual. Their PDFs appear in *Documents >
Tarjetas de crédito*, in the folder of each bank.

Bug Tracker
===========

Bugs are tracked on `GitHub Issues
<https://github.com/devzinapsia/credit-card-management/issues>`_.

Credits
=======

Authors
-------

* Zinapsia
