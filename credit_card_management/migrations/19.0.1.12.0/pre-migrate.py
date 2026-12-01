from odoo.tools import SQL


def migrate(cr, version):
    """Charge rules move from the bank to each card brand (D-T44).

    Each brand of a bank has its own statement, so it gets its own copy of
    the bank rules. Done in SQL before the ORM makes brand_id required;
    rules of a bank without brands have nowhere to go and are dropped. The
    rule account and the bank default tax and taxes account are no longer
    used: the charges document has one line with every tax.
    """
    cr.execute(SQL("""
        SELECT column_name FROM information_schema.columns
         WHERE table_name = 'credit_card_charge_rule'
    """))
    present = {row[0] for row in cr.fetchall()}
    if "bank_id" not in present:
        return
    cr.execute(SQL("ALTER TABLE credit_card_charge_rule ADD COLUMN IF NOT EXISTS brand_id integer"))
    # Columns to copy: the ones this database has (older versions lack the
    # booking ones). Names come from this fixed list, never from data.
    wanted = ["bank_id", "company_id", "sequence", "keyword", "line_type", "booking", "tax_id",
              "include_foreign_payment", "account_id", "create_uid", "create_date", "write_uid", "write_date"]
    columns = [c for c in wanted if c in present]
    # One copy per extra brand of the bank (the first brand keeps the row).
    cr.execute(SQL(
        """
        WITH brands AS (
            SELECT id, bank_id, row_number() OVER (PARTITION BY bank_id ORDER BY id) AS n
              FROM credit_card_brand
        )
        INSERT INTO credit_card_charge_rule (brand_id, %(cols)s)
        SELECT b.id, %(rcols)s
          FROM credit_card_charge_rule r
          JOIN brands b ON b.bank_id = r.bank_id AND b.n > 1
         WHERE r.brand_id IS NULL
        """,
        cols=SQL(", ").join(SQL.identifier(c) for c in columns),
        rcols=SQL(", ").join(SQL.identifier("r", c) for c in columns),
    ))
    cr.execute(SQL("""
        WITH first AS (SELECT DISTINCT ON (bank_id) id, bank_id FROM credit_card_brand ORDER BY bank_id, id)
        UPDATE credit_card_charge_rule r SET brand_id = f.id
          FROM first f
         WHERE r.brand_id IS NULL AND f.bank_id = r.bank_id
    """))
    cr.execute(SQL("DELETE FROM credit_card_charge_rule WHERE brand_id IS NULL"))
    # The old columns stay in the table but the ORM no longer fills them:
    # new rules must not fail on their NOT NULL.
    for column in ("bank_id", "account_id"):
        if column in present:
            cr.execute(SQL("ALTER TABLE credit_card_charge_rule ALTER COLUMN %s DROP NOT NULL",
                           SQL.identifier(column)))
