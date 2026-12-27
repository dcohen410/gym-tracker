"""Write every exercise's weight increment into its row

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-28 07:45:00.000000

0006 added the column without rewriting the rows. They read back fine, but SQLite's own check calls their increment
missing, which would make a good backup look damaged.
"""
from alembic import op


revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute('UPDATE exercises SET increment = increment')


def downgrade() -> None:
    pass
