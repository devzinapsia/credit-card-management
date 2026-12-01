from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Statement PDFs already stored get the AAAA_MM_DD_Resumen_Tarjeta_<BANK>_<Brand> name (D-T38)."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["credit.card.statement"].with_context(active_test=False).search([])._credit_card_rename_pdf()
