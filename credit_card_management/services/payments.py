def create_payments(wizard):
    """Create and post the payments of an ``account.payment.register`` wizard.

    With ADHOC payment pro (Argentina, ``company.use_payment_pro``), payments
    posted straight by the standard wizard take the journal's last sequence
    instead of their receiptbook (supplier payments came out numbered with
    the customer receipt sequence, RE-X instead of OP-X). There the payments
    are created in draft and then posted, as ADHOC's own "create draft"
    flow does, so the receiptbook numbers them and reconciles the lines to
    pay. Otherwise the standard wizard is used.
    """
    company = wizard.company_id
    if "use_payment_pro" in company._fields and company.use_payment_pro:
        payments = wizard.with_context(payment_pro_draft=True)._create_payments()
        payments.action_post()
        return payments
    return wizard._create_payments()
