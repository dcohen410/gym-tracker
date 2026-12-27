import sqlite3
from threading import Barrier, Thread

import pytest

from tracker import create_app, training
from tracker.models import Workout
from tracker.training import Problem


def test_tapping_start_twice_starts_one_workout(tmp_path):
    path = str(tmp_path / "t.db")
    app = create_app({"DATABASE_PATH": path, "DEV_LOGIN": True, "WTF_CSRF_ENABLED": False})
    together, went = Barrier(2), []

    def tap():
        client = app.test_client()
        together.wait()
        went.append(client.post("/workout/new", data={"exercise": ["1", "2"], "name": "Push"}).location)
    taps = [Thread(target=tap) for _ in range(2)]
    [t.start() for t in taps]
    [t.join() for t in taps]
    assert went == ["/workout/1"] * 2
    assert sqlite3.connect(path).execute("select count(*) from workouts").fetchone() == (1,)


def test_a_finished_workout_only_shows_what_was_done(client, gym, train, db):
    w = train(training.today(), (gym["Fly"], "low", 20))
    client.post(f"/workout/{w.id}/exercises", data={"exercise": [gym["Squat"].id]})
    assert "Squat" not in client.get("/history").text
    assert [e.exercise.name for e in w.done] == ["Fly"] and len(w.entries) == 2


def test_deleting_from_the_history_list(client, gym, train, db):
    w = train(training.today(), (gym["Fly"], "low", 20))
    assert f'action="/workout/{w.id}/delete"' in client.get("/history").text
    assert "Workout deleted" in client.post(f"/workout/{w.id}/delete", follow_redirects=True).text
    assert training.finished(db) == []


def test_a_finished_workout_cannot_be_emptied(client, gym, train, db):
    w = train(training.today(), (gym["Fly"], "low", 20))
    nothing = {"rep_range": "low", "sets": None, "weight": None, "one_rep_max": None}
    answer = client.post(f"/entries/{w.entries[0].id}", json=nothing)
    assert answer.status_code == 422 and "delete the workout" in answer.json["error"]
    db.expire_all()
    assert db.get(Workout, w.id).done[0].weight == 20
    training.log_cardio(db, w, "Walk", 10)
    training.log(db, w.entries[0], "low", None, None, None)   # the cardio is still there
    with pytest.raises(Problem):
        training.log_cardio(db, w, None, None)


def test_the_offline_script_is_open_and_never_kept_by_cloudflare(client):
    answer = client.get("/sw.js")
    assert answer.text.startswith('const VERSION = "') and answer.mimetype == "text/javascript"
    assert answer.headers["Cache-Control"] == "no-store"
