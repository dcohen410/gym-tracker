from alembic import command

from tracker import training
from tracker.db import Session, alembic_config, make_engine


def test_starters_are_added_once_and_leave_existing_exercises_alone():
    engine = make_engine(":memory:")
    with engine.begin() as conn:
        command.upgrade(alembic_config(conn), "0001")
        # Plain SQL: the models have moved on since then.
        for sql in ("INSERT INTO exercises (id, name, key, hidden) VALUES (1, 'squat', 0, 0)",
                    "INSERT INTO muscle_groups (id, name) VALUES (1, 'Legs')", "INSERT INTO exercise_groups VALUES (1, 1)"):
            conn.exec_driver_sql(sql)
    with engine.begin() as conn:
        command.upgrade(alembic_config(conn), "head")
    with Session(engine) as db:
        made = {e.name: [g.name for g in e.groups] for e, _ in training.exercises(db)}
        assert len(made) == 18 and made["squat"] == ["Legs"] and made["Bench Press"] == ["Chest", "Shoulders", "Triceps"]
        assert not {"Bench", "Tri Pulldown", "Dumbbell Curls"} & set(made)   # renamed, not doubled up
        saved = {s.name: [e.name for e in s.exercises] for s in training.saved_workouts(db)}
        assert saved["Chest/Tri Workout"] == ["Bench Press", "Chest Fly", "Dumbbell Press", "Tricep Pushdown",
                                              "Single Handed Tricep Pushdown"]
        assert [s.focus for s in training.saved_workouts(db)] == ["Chest, Arms", "Back, Arms", "Legs"]
        assert [len(names) for names in saved.values()] == [5, 6, 7] and saved["Leg Workout"][0] == "squat"
        training.delete_exercise(db, next(e for e, _ in training.exercises(db) if e.name == "Bench Press"))
        db.commit()
    with engine.begin() as conn:
        command.upgrade(alembic_config(conn), "head")
    with Session(engine) as db:
        assert "Bench Press" not in [e.name for e, _ in training.exercises(db)]
