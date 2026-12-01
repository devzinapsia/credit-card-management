from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Restore the payments deleted by hand before 19.0.1.9.0 (D-T46).

    Payment lines deleted from the grid before they were moved to the totals
    left the totals short by the previous balance. Their amounts are taken
    from the stored AI answer, only when that makes the total match.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["credit.card.statement"].search([("state", "!=", "done")])._restore_deleted_payments()
