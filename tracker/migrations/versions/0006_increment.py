"""weight increment for each exercise

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-27 16:55:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('exercises', sa.Column('increment', sa.Float(), nullable=False, server_default='2.5'))


def downgrade() -> None:
    op.drop_column('exercises', 'increment')
