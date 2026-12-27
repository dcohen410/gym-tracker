"""archiving saved workouts

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-27 17:20:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('saved_workouts', sa.Column('archived', sa.Boolean(), nullable=False, server_default='0'))


def downgrade() -> None:
    op.drop_column('saved_workouts', 'archived')
