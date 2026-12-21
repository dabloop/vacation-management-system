"""add people operations tables: requeue audit, reconciliation, worker heartbeat

Revision ID: c5e8a7d21f60
Revises: b3d1f0a94c27
Create Date: 2026-12-19 18:10:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c5e8a7d21f60'
down_revision: Union[str, None] = 'b3d1f0a94c27'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'people_deduction_requeues',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('deduction_id', sa.Integer(), nullable=False),
        sa.Column('operator_id', sa.Integer(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('previous_error_code', sa.String(length=50), nullable=True),
        sa.Column('previous_error', sa.Text(), nullable=True),
        sa.Column('previous_attempts', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("trim(reason) <> ''", name=op.f('ck_people_deduction_requeues_reason_not_blank')),
        sa.ForeignKeyConstraint(['deduction_id'], ['people_deductions.id'],
                                name=op.f('fk_people_deduction_requeues_deduction_id_people_deductions'),
                                ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['operator_id'], ['users.id'],
                                name=op.f('fk_people_deduction_requeues_operator_id_users'), ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_people_deduction_requeues')),
    )
    op.create_index(op.f('ix_people_deduction_requeues_deduction_id'), 'people_deduction_requeues', ['deduction_id'])

    op.create_table(
        'people_reconciliations',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('vacation_request_id', sa.Integer(), nullable=False),
        sa.Column('operator_id', sa.Integer(), nullable=False),
        sa.Column('resolution', sa.String(length=20), nullable=False),
        sa.Column('evidence', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("resolution IN ('already_accounted', 'not_accounted')",
                           name=op.f('ck_people_reconciliations_reconciliation_resolution')),
        sa.CheckConstraint("trim(evidence) <> ''", name=op.f('ck_people_reconciliations_evidence_not_blank')),
        sa.ForeignKeyConstraint(['operator_id'], ['users.id'],
                                name=op.f('fk_people_reconciliations_operator_id_users'), ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['vacation_request_id'], ['vacation_requests.id'],
                                name=op.f('fk_people_reconciliations_vacation_request_id_vacation_requests'),
                                ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_people_reconciliations')),
        sa.UniqueConstraint('vacation_request_id', name=op.f('uq_people_reconciliations_vacation_request_id')),
    )

    op.create_table(
        'worker_heartbeats',
        sa.Column('worker_name', sa.String(length=50), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('worker_name', name=op.f('pk_worker_heartbeats')),
    )


def downgrade() -> None:
    op.drop_table('worker_heartbeats')
    op.drop_table('people_reconciliations')
    op.drop_table('people_deduction_requeues')
