"""one workout under way at a time

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-27 18:20:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Any extra ones are finished rather than lost.
    op.execute("UPDATE workouts SET finished = 1 WHERE finished = 0 AND id < (SELECT max(id) FROM workouts WHERE finished = 0)")
    op.create_index('one_under_way', 'workouts', ['finished'], unique=True, sqlite_where=sa.text('finished = 0'))


def downgrade() -> None:
    op.drop_index('one_under_way', table_name='workouts')
