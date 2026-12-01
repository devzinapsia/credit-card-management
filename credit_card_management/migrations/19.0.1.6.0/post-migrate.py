from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Statement numbers become <BANK>/<BRAND>/<YYYY-MM>[-n] (D-T31).

    The user asked to rename the existing statements too, done ones
    included, so the whole history follows one numbering.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["credit.card.statement"]._renumber_statements()
