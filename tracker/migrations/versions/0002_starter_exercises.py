"""starter exercises

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-27 09:10:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

STARTERS = {
    "Bench": ["Chest", "Shoulders", "Triceps"],
    "Squat": ["Quads", "Glutes"],
    "Leg Extension": ["Quads"],
    "Tri Pulldown": ["Triceps"],
    "Dumbbell Curls": ["Biceps"],
}

NAME = sa.String(80, collation="NOCASE")
exercises = sa.table("exercises", sa.column("id", sa.Integer), sa.column("name", NAME),
                     sa.column("key", sa.Boolean), sa.column("hidden", sa.Boolean))
groups = sa.table("muscle_groups", sa.column("id", sa.Integer), sa.column("name", NAME))
links = sa.table("exercise_groups", sa.column("exercise_id", sa.Integer), sa.column("group_id", sa.Integer))


def upgrade() -> None:
    """Adds the starters, leaving any exercise that already has the name as it is."""
    db = op.get_bind()

    def find(table, name):
        return db.scalar(sa.select(table.c.id).where(table.c.name == name))

    for name, muscles in STARTERS.items():
        if find(exercises, name):
            continue
        db.execute(exercises.insert().values(name=name, key=False, hidden=False))
        for muscle in muscles:
            if not find(groups, muscle):
                db.execute(groups.insert().values(name=muscle))
            db.execute(links.insert().values(exercise_id=find(exercises, name), group_id=find(groups, muscle)))


def downgrade() -> None:
    """The starters stay: workouts may use them by now."""
