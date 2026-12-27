"""focus on general areas, not single muscles

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-27 16:40:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None

AREAS = {
    "Chest": ["Chest"],
    "Back": ["Traps", "Upper back", "Lats", "Lower back"],
    "Shoulders": ["Neck", "Shoulders"],
    "Arms": ["Biceps", "Triceps", "Forearms"],
    "Legs": ["Glutes", "Outer hips", "Inner thighs", "Quads", "Hamstrings", "Calves"],
    "Core": ["Abs", "Obliques"],
}


def upgrade() -> None:
    db = op.get_bind()
    area = {muscle: name for name, muscles in AREAS.items() for muscle in muscles}
    for name in ("workouts", "saved_workouts"):
        table = sa.table(name, sa.column("id", sa.Integer), sa.column("focus", sa.String))
        for row_id, focus in db.execute(sa.select(table.c.id, table.c.focus).where(table.c.focus != "")).all():
            general = ", ".join(dict.fromkeys(area.get(m, m) for m in focus.split(", ")))
            db.execute(table.update().where(table.c.id == row_id).values(focus=general))


def downgrade() -> None:
    """The general areas stay: they can't be turned back into single muscles."""
