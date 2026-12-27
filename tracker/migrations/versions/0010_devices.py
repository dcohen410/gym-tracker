"""phones that get an alert when a rest is done

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-27 20:35:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('devices', sa.Column('id', sa.Integer(), primary_key=True),
                    sa.Column('endpoint', sa.String(1000), nullable=False, unique=True),
                    sa.Column('p256dh', sa.String(100), nullable=False),
                    sa.Column('auth', sa.String(40), nullable=False))


def downgrade() -> None:
    op.drop_table('devices')
