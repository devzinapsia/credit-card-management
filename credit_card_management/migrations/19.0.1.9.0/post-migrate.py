from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Move the payment lines of open statements into their totals (D-T40).

    Payments and adjustments of the previous statement are no longer
    transactions. In draft and in process statements their sum per currency
    goes to the statement total and the lines are removed; done statements
    are read only and keep them (their totals still balance).
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["credit.card.statement"].search([("state", "in", ("draft", "in_process"))])._move_payment_lines_to_totals()
