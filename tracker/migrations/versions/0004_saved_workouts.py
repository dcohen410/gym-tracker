"""saved workouts and cardio

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-27 16:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None

# The first starters (0002) under the names the saved workouts use, so there's one of each.
RENAMED = {"Bench": "Bench Press", "Tri Pulldown": "Tricep Pushdown", "Dumbbell Curls": "Dumbbell Bicep Curl"}

SAVED = {
    "Chest/Tri Workout": ("Chest, Triceps", {
        "Bench Press": ["Chest", "Shoulders", "Triceps"],
        "Chest Fly": ["Chest"],
        "Dumbbell Press": ["Chest", "Shoulders", "Triceps"],
        "Tricep Pushdown": ["Triceps"],
        "Single Handed Tricep Pushdown": ["Triceps"],
    }),
    "Back and Lat Workout": ("Upper back, Lats, Biceps", {
        "Cable Row": ["Upper back", "Lats", "Biceps"],
        "Lat Pulldown": ["Lats", "Upper back", "Biceps"],
        "Back Fly": ["Upper back", "Shoulders"],
        "Single Handed Lat Pulldown": ["Lats", "Biceps"],
        "Dumbbell Bicep Curl": ["Biceps"],
        "Curl Machine": ["Biceps"],
    }),
    "Leg Workout": ("Quads, Hamstrings, Glutes, Calves, Inner thighs, Outer hips", {
        "Squat": ["Quads", "Glutes"],
        "45° Leg Press": ["Quads", "Glutes"],
        "Leg Extension": ["Quads"],
        "Leg Curl": ["Hamstrings"],
        "Standing Calf Raises": ["Calves"],
        "Inner Adductor": ["Inner thighs"],
        "Outer Abductor": ["Outer hips", "Glutes"],
    }),
}

NAME = sa.String(80, collation="NOCASE")
exercises = sa.table("exercises", sa.column("id", sa.Integer), sa.column("name", NAME),
                     sa.column("key", sa.Boolean), sa.column("hidden", sa.Boolean))
groups = sa.table("muscle_groups", sa.column("id", sa.Integer), sa.column("name", NAME))
links = sa.table("exercise_groups", sa.column("exercise_id", sa.Integer), sa.column("group_id", sa.Integer))
saved = sa.table("saved_workouts", sa.column("id", sa.Integer), sa.column("name", NAME), sa.column("focus", sa.String))
items = sa.table("saved_exercises", sa.column("saved_id", sa.Integer), sa.column("exercise_id", sa.Integer),
                 sa.column("sort", sa.Integer))


def upgrade() -> None:
    op.add_column('workouts', sa.Column('name', sa.String(length=80), nullable=False, server_default=''))
    op.add_column('workouts', sa.Column('cardio', sa.String(length=20), nullable=True))
    op.add_column('workouts', sa.Column('cardio_minutes', sa.Integer(), nullable=True))
    op.create_table('saved_workouts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=80, collation='NOCASE'), nullable=False),
    sa.Column('focus', sa.String(length=200), nullable=False),
    sa.Column('last_used', sa.Date(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name')
    )
    op.create_table('saved_exercises',
    sa.Column('saved_id', sa.Integer(), nullable=False),
    sa.Column('exercise_id', sa.Integer(), nullable=False),
    sa.Column('sort', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['exercise_id'], ['exercises.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['saved_id'], ['saved_workouts.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('saved_id', 'exercise_id')
    )
    _add_starters(op.get_bind())


def _add_starters(db) -> None:
    def find(table, name):
        return db.scalar(sa.select(table.c.id).where(table.c.name == name))

    for old, new in RENAMED.items():
        if not find(exercises, new):
            db.execute(exercises.update().where(exercises.c.name == old).values(name=new))
    for title, (focus, wanted) in SAVED.items():
        db.execute(saved.insert().values(name=title, focus=focus))
        for sort, (name, muscles) in enumerate(wanted.items()):
            if not find(exercises, name):
                db.execute(exercises.insert().values(name=name, key=False, hidden=False))
                for muscle in muscles:
                    if not find(groups, muscle):
                        db.execute(groups.insert().values(name=muscle))
                    db.execute(links.insert().values(exercise_id=find(exercises, name), group_id=find(groups, muscle)))
            db.execute(items.insert().values(saved_id=find(saved, title), exercise_id=find(exercises, name), sort=sort))


def downgrade() -> None:
    op.drop_table('saved_exercises')
    op.drop_table('saved_workouts')
    op.drop_column('workouts', 'cardio_minutes')
    op.drop_column('workouts', 'cardio')
    op.drop_column('workouts', 'name')
