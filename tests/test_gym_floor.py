"""Notes, dates, rest times and the summary at the end."""
from datetime import date, timedelta

import pytest

from tracker import training
from tracker.training import Problem

from .test_mcp import call


def test_a_note_stays_with_the_exercise(client, gym, train, db):
    w = training.start(db, [gym["Fly"].id])
    db.commit()
    body = {"rep_range": "low", "sets": None, "weight": None, "one_rep_max": None}
    assert client.post(f"/entries/{w.entries[0].id}", json={**body, "note": " Seat 4 <b> "}).json["done"] is False
    client.post(f"/entries/{w.entries[0].id}", json=body)    # no note sent: it's kept
    assert client.post(f"/entries/{w.entries[0].id}", json={**body, "note": "x" * 201}).status_code == 422
    page = client.get(f"/workout/{w.id}").text
    assert 'value="Seat 4 &lt;b&gt;"' in page and "data-finish" in page and "data-next" not in page
    client.post(f"/exercises/{gym['Fly'].id}", data={"name": "Fly", "group": ["Chest"], "note": "Seat 5"})
    assert call(client, "get_workout")["exercises"][0]["note"] == "Seat 5"
    assert call(client, "update_exercise", exercise_id=gym["Fly"].id, note="")["note"] == ""


def test_changing_a_workouts_date(client, gym, train, db):
    w = train(training.today(), (gym["Fly"], "low", 20))
    change = lambda day: client.post(f"/workout/{w.id}/date", data={"date": day}, follow_redirects=True).text
    assert "Date changed" in change("2026-01-05")
    assert "future" in change(str(training.today() + timedelta(days=1)))
    assert "year" in change("0026-12-27") and "must look like" in change("")
    db.expire_all()
    assert w.date == date(2026, 1, 5)


def test_the_two_rest_times(client, gym, db):
    training.start(db, [gym["Fly"].id])
    db.commit()
    assert training.rest_times(db) == [90, 180]
    client.post("/rest", data={"rest": ["60", "150"]})
    page = client.get("/workout/1").text
    assert ">1:00</button>" in page and ">2:30</button>" in page
    assert 'value="150" selected' in client.get("/rest").text
    for wrong in ([60], [60, 61], [0, 60], [60, 9000]):
        with pytest.raises(Problem):
            training.save_rest_times(db, wrong)
    assert call(client, "set_rest_times", rest_seconds=[90, 120]) == {"rest_seconds": [90, 120]}


def test_the_summary(client, gym, train, db):
    fly, squat = gym["Fly"], gym["Squat"]
    train(date(2026, 3, 2), (fly, "low", 30), (squat, "high", 80))
    train(date(2026, 3, 9), (fly, "low", 25), (squat, "high", 80))
    w = train(date(2026, 3, 16), (fly, "low", 27.5), (squat, "high", 82.5))
    went = training.summary(db, w)
    assert list(went["changes"].values()) == ["Up 2.5 kg from last time", "New best, up 2.5 kg from last time"]
    assert (went["exercises"], went["sets"], went["new_bests"]) == (2, 6, 1)
    page = client.get(f"/history/{w.id}").text
    assert "2 exercises, 6 sets" in page and "1 new best<" in page
    first = training.summary(db, db.get(type(w), 1))
    assert list(first["changes"].values()) == ["First weight at low reps", "First weight at high reps"]


def test_dark_light_and_auto(client, gym, db):
    assert 'data-theme="auto"' in client.get("/").text
    client.post("/appearance", data={"theme": "dark"})
    page = client.get("/extra").text
    assert 'data-theme="dark"' in page and 'value="dark" aria-pressed="true"' in page and "prefers-color-scheme" not in page
    client.post("/appearance", data={"theme": "pink"})
    assert training.theme(db) == "dark" and 'data-theme="dark"' in client.get("/nowhere").text
    assert call(client, "set_appearance", theme="light") == {"theme": "light"}


def test_reordering_a_workout_under_way(client, gym, db):
    fly, squat, bench = gym["Fly"].id, gym["Squat"].id, gym["Bench press"].id
    w = training.start(db, [fly, squat])
    training.log(db, w.entries[0], "low", 3, 20, None)
    db.commit()
    names = lambda: db.expire_all() or [e.exercise.name for e in w.entries]
    page = client.get(f"/workout/{w.id}/exercises").text
    assert page.count("data-move ") == 2 and f'type="hidden" name="exercise" value="{fly}"' in page   # logged ones can move, not go
    client.post(f"/workout/{w.id}/exercises", data={"exercise": [bench, squat, fly]})
    assert names() == ["Bench press", "Squat", "Fly"] and w.entries[2].weight == 20
    assert [e["name"] for e in call(client, "order_workout_exercises", exercise_ids=[fly, bench, squat])["exercises"]] == ["Fly", "Bench press", "Squat"]
    assert names() == ["Fly", "Bench press", "Squat"] and w.entries[0].weight == 20
    call(client, "remove_workout_exercise", exercise_id=bench)
    call(client, "add_workout_exercises", exercise_ids=[bench])
    assert names() == ["Fly", "Squat", "Bench press"]
    assert "Give every exercise" in str(client.post("/mcp", headers={"Authorization": "Bearer " + "t" * 40}, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "order_workout_exercises", "arguments": {"exercise_ids": [fly]}}}).json)
