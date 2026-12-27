"""Saved workouts, and the cardio a workout can start with."""
import re
from datetime import date

import pytest

from tracker import training
from tracker.training import Problem

from .test_mcp import call


def saved_names(db):
    db.expire_all()
    return {s.name: [e.name for e in s.exercises] for s in training.saved_workouts(db)}


def begin(client, db, where="/workout/new", **data):
    """Starts a workout from the page, notes what's in it, and discards it."""
    client.post(where, data=data)
    db.expire_all()
    w = training.active(db)
    if w is None:
        return None
    was = (w.title, [e.exercise.name for e in w.entries])
    client.post(f"/workout/{w.id}/delete")
    return was


def test_a_new_workout_is_saved_when_it_is_named(client, db, gym):
    bench, fly, squat = (gym[n].id for n in ("Bench press", "Fly", "Squat"))
    assert begin(client, db, name="Push", focus=["Chest"], exercise=[bench, fly])[0] == "Push"
    assert begin(client, db, focus=["Chest"], exercise=[fly])[0] == "Chest"
    assert saved_names(db) == {"Push": ["Bench press", "Fly"]}
    assert begin(client, db, name="push", exercise=[squat]) is None    # the name's taken
    assert "already a saved workout" in client.post("/workout/new", data={"name": "push", "exercise": [squat]}).text
    assert len(saved_names(db)) == 1


def test_the_last_twenty_workouts_can_be_done_again(client, gym, train):
    done = [train(date(2026, 1, day), (gym["Fly"], "high", 10)) for day in range(1, 23)]
    for page in ("/", "/stats"):    # the Workouts page, and the menu's Start
        text = client.get(page).text
        ids = [int(i) for i in re.findall(r'/workout/new\?from=(\d+)', text)]
        assert ids[:20] == [w.id for w in reversed(done[2:])] and "Thu 22 Jan" in text
        assert done[1].id not in ids


def test_loading_and_changing_a_saved_workout(client, db, gym):
    bench, fly, squat = (gym[n].id for n in ("Bench press", "Fly", "Squat"))
    s = training.save_workout(db, None, "Push", "Chest", [fly, bench])
    db.commit()
    where = f"/workout/new?saved={s.id}"
    page = client.get(where).text
    assert page.index("Fly") < page.index("Bench press") < page.index("Add more") < page.index("Squat")

    # Just for today, then for next time too, in the order they were dragged to.
    assert begin(client, db, where, focus=["Chest"], exercise=[fly, squat]) == ("Push", ["Fly", "Squat"])
    assert saved_names(db) == {"Push": ["Fly", "Bench press"]}
    begin(client, db, where, focus=["Chest"], exercise=[fly, squat], update="1")
    assert saved_names(db) == {"Push": ["Fly", "Squat"]}
    assert begin(client, db, where, focus=["Chest"], exercise=[squat, fly], only="1") is None    # saved, not started
    assert saved_names(db) == {"Push": ["Squat", "Fly"]}

    client.post(f"/saved/{s.id}", data={"name": "Chest day"})
    training.delete_exercise(db, gym["Fly"])
    db.commit()
    assert saved_names(db) == {"Chest day": ["Squat"]}
    client.post(f"/saved/{s.id}/delete")
    assert saved_names(db) == {}


def test_archiving_and_unarchiving(client, db, gym):
    s = training.save_workout(db, None, "Push", "Chest", [gym["Fly"].id])
    db.commit()
    link = f"/workout/new?saved={s.id}"
    assert "Archive saved workout" in client.get(link).text and "Nothing's archived" in client.get("/saved/archived").text
    client.post(f"/saved/{s.id}/archive")
    client.get("/")    # shows the message, which names it
    assert link not in client.get("/").text and link not in client.get("/stats").text
    assert "Push" in client.get("/saved/archived").text and "Unarchive saved workout" in client.get(link).text
    assert "an archived workout called Push" in client.post("/workout/new", data={"name": "push", "exercise": [gym["Fly"].id]}).text
    client.post(f"/saved/{s.id}/unarchive")
    assert link in client.get("/").text and saved_names(db) == {"Push": ["Fly"]}

    away = call(client, "save_workout", saved_workout_id=s.id, archived=True)
    assert away["archived"] is True and away["name"] == "Push"
    assert call(client, "list_saved_workouts")["saved_workouts"] == [away]
    assert call(client, "save_workout", saved_workout_id=s.id, archived=False)["archived"] is False


def test_repeating_from_history(client, db, gym, train):
    w = train(training.today(), (gym["Fly"], "high", 10))
    assert client.get(f"/workout/new?from={w.id}").status_code == 200
    assert begin(client, db, f"/workout/new?from={w.id}", exercise=[gym["Fly"].id], name="Flies") == ("Flies", ["Fly"])


def test_cardio_is_optional_and_counts_as_a_workout(client, db, gym):
    client.post("/workout/new", data={"exercise": [gym["Fly"].id]})
    w = training.active(db)
    save = lambda **body: client.post(f"/workout/{w.id}/cardio", json=body)
    assert save(cardio="Walk", minutes=None).json["done"] is False
    client.post(f"/workout/{w.id}/finish")
    assert training.active(db)    # nothing done yet
    assert save(cardio="Swim", minutes=10).status_code == 422
    assert save(cardio=None, minutes=10).status_code == 422
    assert save(cardio="Row", minutes=20).json["done"] is True
    client.post(f"/workout/{w.id}/finish")
    assert "20 min" in client.get(f"/history/{w.id}").text and "Row 20 min" in client.get("/history").text
    assert client.get(f"/workout/{w.id}").status_code == 200
    assert training.stats(db)["all_time"] == 1


@pytest.mark.parametrize("minutes", [0, 601, 1.5, True, "10"])
def test_impossible_times_are_refused(db, gym, minutes):
    w = training.start(db, [gym["Fly"].id])
    with pytest.raises(Problem):
        training.log_cardio(db, w, "Run", minutes)


def test_through_mcp(client, gym):
    bench, fly, squat = (gym[n].id for n in ("Bench press", "Fly", "Squat"))
    s = call(client, "save_workout", name="Push", focus=["Chest"], exercise_ids=[bench, fly])
    call(client, "save_workout", saved_workout_id=s["saved_workout_id"], name="Push day")
    assert call(client, "list_saved_workouts")["saved_workouts"][0] == {**s, "name": "Push day"}
    w = call(client, "start_workout", saved_workout_id=s["saved_workout_id"], leave_out=[bench], exercise_ids=[squat])
    assert w["name"] == "Push day" and [e["name"] for e in w["exercises"]] == ["Fly", "Squat"]
    assert call(client, "log_cardio", type="Run", minutes=25)["cardio"] == {"type": "Run", "minutes": 25}
    assert call(client, "log_cardio", type=None, minutes=None)["cardio"] is None
    call(client, "delete_saved_workout", saved_workout_id=s["saved_workout_id"])
    assert call(client, "list_saved_workouts") == {"saved_workouts": []}
    assert "name" in call(client, "save_workout", exercise_ids=[fly])
