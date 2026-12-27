import pytest

from tracker import create_app, training
from tracker.db import get_db
from tracker.models import Exercise, MuscleGroup, SavedWorkout

TOKEN = "t" * 40


@pytest.fixture
def app():
    app = create_app({"TESTING": True, "DATABASE_PATH": ":memory:", "PUBLIC_URL": "http://localhost:8020",
                      "DEV_LOGIN": True, "MCP_TOKEN": TOKEN, "WTF_CSRF_ENABLED": False})
    with app.app_context():
        for row in [*get_db().query(SavedWorkout), *get_db().query(Exercise), *get_db().query(MuscleGroup)]:   # tests bring their own exercises
            get_db().delete(row)
        get_db().commit()
        yield app


@pytest.fixture
def db(app):
    return get_db()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def gym(db):
    """Bench, fly and squat, by name."""
    made = {name: training.save_exercise(db, None, name, groups) for name, groups in
            {"Bench press": ["Chest", "Triceps"], "Fly": ["Chest"], "Squat": ["Legs"]}.items()}
    db.commit()
    return made


@pytest.fixture
def train(db):
    """Logs a finished workout: train(day, (exercise, range, weight), ...)."""
    def _train(day, *lifts):
        w = training.start(db, [x.id for x, _, _ in lifts], day=day)
        for entry, (_, rep_range, weight) in zip(w.entries, lifts):
            training.log(db, entry, rep_range, 3, weight, None)
        training.finish(db, w)
        db.commit()
        return w
    return _train
