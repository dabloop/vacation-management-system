"""harden people deductions: idempotency key, error code, lease integrity, RESTRICT, indexes

Revision ID: b3d1f0a94c27
Revises: 8ae2bc65d559
Create Date: 2026-12-19 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b3d1f0a94c27'
down_revision: Union[str, None] = '8ae2bc65d559'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

T = 'people_deductions'
FKS = [
    ('fk_people_deductions_employee_id_users', 'users', 'employee_id'),
    ('fk_people_deductions_vacation_request_id_vacation_requests', 'vacation_requests', 'vacation_request_id'),
]


def _recreate_foreign_keys(ondelete: str) -> None:
    for name, target, column in FKS:
        op.drop_constraint(op.f(name), T, type_='foreignkey')
        op.create_foreign_key(op.f(name), T, target, [column], ['id'], ondelete=ondelete)


def upgrade() -> None:
    op.add_column(T, sa.Column('last_error_code', sa.String(length=50), nullable=True))

    # Existing rows keep the key format the first worker version sent. One of
    # them may have reached People and lost the response; a new UUID would make
    # its next retry a second deduction. Only new rows get UUIDs (from the app).
    op.add_column(T, sa.Column('idempotency_key', sa.String(length=64), nullable=True))
    op.execute(f"UPDATE {T} SET idempotency_key = 'vacation-deduction-' || vacation_request_id")
    op.alter_column(T, 'idempotency_key', nullable=False)
    op.create_unique_constraint(op.f('uq_people_deductions_idempotency_key'), T, ['idempotency_key'])

    # Repair rows the old worker could leave behind, then forbid them.
    op.execute(
        f"UPDATE {T} SET status = 'pending', next_attempt_at = now() "
        "WHERE status = 'processing' AND (locked_until IS NULL OR locked_by IS NULL)"
    )
    op.execute(f"UPDATE {T} SET locked_until = NULL, locked_by = NULL WHERE status <> 'processing'")
    op.execute(
        f"UPDATE {T} SET processed_at = next_attempt_at WHERE status = 'completed' AND processed_at IS NULL"
    )
    op.create_check_constraint(
        op.f('ck_people_deductions_lease_matches_status'), T,
        "(status = 'processing') = (locked_until IS NOT NULL) AND (status = 'processing') = (locked_by IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f('ck_people_deductions_completed_has_processed_at'), T,
        "status <> 'completed' OR processed_at IS NOT NULL",
    )

    _recreate_foreign_keys('RESTRICT')

    op.create_index('ix_people_deductions_due', T, ['next_attempt_at', 'id'],
                    postgresql_where=sa.text("status = 'pending'"))
    op.create_index('ix_people_deductions_leases', T, ['locked_until'],
                    postgresql_where=sa.text("status = 'processing'"))
    op.create_index(op.f('ix_people_deductions_employee_id'), T, ['employee_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_people_deductions_employee_id'), table_name=T)
    op.drop_index('ix_people_deductions_leases', table_name=T)
    op.drop_index('ix_people_deductions_due', table_name=T)
    _recreate_foreign_keys('CASCADE')
    op.drop_constraint(op.f('ck_people_deductions_completed_has_processed_at'), T, type_='check')
    op.drop_constraint(op.f('ck_people_deductions_lease_matches_status'), T, type_='check')
    op.drop_column(T, 'idempotency_key')
    op.drop_column(T, 'last_error_code')
