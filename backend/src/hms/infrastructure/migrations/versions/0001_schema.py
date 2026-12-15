from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    sql = Path(__file__).with_name("0001_schema.sql").read_text(encoding="utf-8")
    op.get_bind().exec_driver_sql(sql, execution_options={"no_parameters": True})


def downgrade() -> None:
    # Destructive by design. Use on a disposable database or restore a backup.
    op.execute("""
        DROP TABLE inbox, outbox, idempotency_record, audit_log, login_limit, session,
        announcement, expense, report, payment, charge_line, charge, invitation,
        membership, staff_grant, account, unit, house, organization, app_user
    """)
