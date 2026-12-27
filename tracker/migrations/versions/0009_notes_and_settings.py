"""a note for each exercise, and settings

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-27 19:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('exercises', sa.Column('note', sa.String(200), nullable=False, server_default=''))
    op.create_table('settings', sa.Column('name', sa.String(40), primary_key=True),
                    sa.Column('value', sa.String(200), nullable=False))


def downgrade() -> None:
    op.drop_table('settings')
    op.drop_column('exercises', 'note')
