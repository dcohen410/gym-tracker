"""the sets and reps to aim for

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-27 21:45:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ('saved_exercises', 'entries'):
        op.add_column(table, sa.Column('target', sa.String(20), nullable=False, server_default=''))


def downgrade() -> None:
    for table in ('saved_exercises', 'entries'):
        op.drop_column(table, 'target')
