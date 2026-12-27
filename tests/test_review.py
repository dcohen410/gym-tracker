import sqlite3
from datetime import datetime, timedelta
from threading import Barrier, Thread
from types import SimpleNamespace

import pytest

from tracker import create_app, training
from tracker import db as database
from tracker.models import Workout
from tracker.training import Problem

from .test_mcp import call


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


def test_a_change_from_claude_is_not_overwritten(client, gym, db):
    w = training.start(db, [gym["Fly"].id])
    db.commit()
    at = lambda kg: {"rep_range": "medium", "weight": kg, "one_rep_max": None}
    save = lambda kg, *was: client.post(f"/entries/{w.entries[0].id}", json={**at(kg), "was": [at(k) for k in was]})
    call(client, "log_exercise", exercise_id=gym["Fly"].id, max_weight_kg=24)
    assert save(20, None).status_code == 409
    page = client.get(f"/workout/{w.id}").text
    assert "Fly was changed somewhere else" in page and 'value="24"' in page
    assert save(26, 24).json["now"] == at(26)
    # The answers to these got lost, so the page isn't sure which arrived.
    assert save(30, 26, 28).status_code == save(32, 26, 28, 30).status_code == save(32, 26).status_code == 200

    cardio = lambda minutes, was: client.post(f"/workout/{w.id}/cardio", json={
        "cardio": "Walk", "minutes": minutes, "was": [{"cardio": was and "Walk", "minutes": was}]}).status_code
    call(client, "log_cardio", type="Walk", minutes=10)
    assert cardio(5, None) == 409 and cardio(15, 10) == 200


def test_saving_an_exercise_claude_took_out(client, gym, db):
    w = training.start(db, [gym["Fly"].id, gym["Squat"].id])
    db.commit()
    gone = w.entries[0].id
    call(client, "remove_workout_exercise", exercise_id=gym["Fly"].id)
    assert client.post(f"/entries/{gone}", json={"rep_range": "low", "weight": 20}).status_code == 404
    assert "in the workout any more, so your last change" in client.get(f"/workout/{w.id}").text


def test_busy_days_do_not_push_out_older_backups(tmp_path, monkeypatch):
    app, at = create_app({"DATABASE_PATH": str(tmp_path / "t.db"), "DEV_LOGIN": True}), [None]
    monkeypatch.setattr(database, "datetime", SimpleNamespace(now=lambda: at[0]))
    (tmp_path / "backups").mkdir()
    (tmp_path / "backups" / "before the move.db").touch()   # not one of ours to remove
    for day in range(40):
        for update in range(15 if day > 37 else 1):
            at[0] = datetime(2027, 1, 1, 3) + timedelta(days=day, minutes=update)
            newest = database.backup(app)
    kept = sorted(p.name for p in (tmp_path / "backups").iterdir())
    assert kept[0] == "before the move.db" and len(kept) == 1 + 29 + 10   # a day each, then the last 10
    assert len({name[8:18] for name in kept[1:]}) == 30 and "tracker-2027-02-08-031400.db" in kept   # the last of the first busy day
    assert sqlite3.connect(newest).execute("pragma integrity_check").fetchall() == [("ok",)]


def test_deleting_an_exercise_says_which_saved_workouts_lose_it(client, gym, db):
    training.save_workout(db, None, "Push", "Chest", [gym["Fly"].id, gym["Squat"].id])
    db.commit()
    assert "comes out of these saved workouts: Push." in client.get(f"/exercises/{gym['Fly'].id}").text
    assert "saved workouts" not in client.get(f"/exercises/{gym['Bench press'].id}").text
    assert call(client, "delete_exercise", exercise_id=gym["Fly"].id) == {"deleted": "Fly", "taken_out_of": ["Push"]}


def test_the_edit_page_knows_its_changes_were_not_saved(client, gym):
    assert 'data-editing=""' in client.get("/workouts/edit?new=1").text
    assert 'data-editing="unsaved"' in client.post("/workouts/edit?new=1", data={"name": "Push"}).text
    assert 'aria-current="page"' in client.get("/workouts/edit").text   # Extra, where it's opened from
