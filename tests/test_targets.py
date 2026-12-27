"""The sets and reps to aim for, and the page that sets them."""
from datetime import date

import pytest

from tracker import training
from tracker.training import Problem

from .test_mcp import call


@pytest.mark.parametrize("numbers, text, rep_range", [
    ((3, 8, 10), "3 × 8–10", "medium"), ((5, 5), "5 × 5", "low"), ((4, 5, 6), "4 × 5–6", "low"),
    ((3, 6, 8), "3 × 6–8", "medium"), ((2, 13, 15), "2 × 13–15", "high"), ((3, 8, 8), "3 × 8", "medium")])
def test_targets(numbers, text, rep_range):
    assert training.target(*numbers) == text and training.range_for(text) == rep_range


@pytest.mark.parametrize("numbers", [(3, None), (None, 8), (0, 8), (3, 10, 8), (21, 8), (3, 101), (True, 8), (3, "8"), (2.5, 8)])
def test_targets_that_make_no_sense(numbers):
    with pytest.raises(Problem):
        training.target(*numbers)


def test_editing_a_workout_on_one_page(client, db, gym):
    bench, fly, squat = (gym[n].id for n in ("Bench press", "Fly", "Squat"))
    assert "No saved workouts yet" in client.get("/workouts/edit").text
    client.post("/workouts/edit?new=1", data={"name": "Push", "focus": ["Chest"], "exercise": [bench, fly],
                                              f"sets-{bench}": "3", f"low-{bench}": "5", f"high-{bench}": "",
                                              f"sets-{squat}": "9"})    # not ticked, so left out
    s = training.saved_called(db, "Push")
    assert s.targets == {bench: "3 × 5", fly: ""}

    where = f"/workouts/edit?saved={s.id}"
    page = client.get("/workouts/edit").text
    assert where in page and "Bench press, Fly" in page
    page = client.get(where).text
    assert f'name="low-{bench}" value="5"' in page and "Edit workout<" in page
    data = {"name": "Push day", "focus": ["Chest"], "exercise": [fly, bench], f"sets-{fly}": "3", f"low-{fly}": "x"}
    page = client.post(where, data=data).text
    assert "Fly: Use whole numbers" in page and 'value="x"' in page and 'value="Push day"' in page
    db.expire_all()
    assert s.name == "Push" and s.targets[bench] == "3 × 5"
    client.post(where, data={**data, f"low-{fly}": "13", f"high-{fly}": "15"})
    db.expire_all()
    assert s.name == "Push day" and list(s.targets.items()) == [(fly, "3 × 13–15"), (bench, "")]


def test_a_target_shows_while_training_and_picks_the_range(client, db, gym, train):
    bench, fly = gym["Bench press"].id, gym["Fly"].id
    train(date(2026, 1, 5), (gym["Fly"], "low", 20))
    s = training.save_workout(db, None, "Push", "Chest", [fly, bench], {fly: "2 × 13–15"})
    db.commit()
    where = f"/workout/new?saved={s.id}"
    assert "2 × 13–15" in client.get(where).text
    client.post(where, data={"focus": ["Chest"], "exercise": [fly, bench], "update": "1"})
    w = training.active(db)
    assert [(e.target, e.rep_range) for e in w.entries] == [("2 × 13–15", "high"), ("", "medium")]
    page = client.get(f"/workout/{w.id}").text
    assert page.count("Aim for") == 1 and 'data-field="sets"' not in page
    db.expire_all()
    assert s.targets[fly] == "2 × 13–15"    # saving the order again keeps it

    save = lambda **body: client.post(f"/entries/{w.entries[0].id}", json={"rep_range": "high", "one_rep_max": None, **body}).json
    assert save(weight=0)["done"] is True    # body weight
    client.post(f"/workout/{w.id}/finish")
    assert "Body weight" in client.get(f"/history/{w.id}").text and client.get(f"/stats?exercise={fly}").status_code == 200
    assert "2 × 13–15" in client.get(f"/workout/new?from={w.id}").text


def test_the_sets_in_an_older_workout_are_kept(client, db, gym, train):
    w = train(date(2026, 1, 5), (gym["Fly"], "low", 20), (gym["Squat"], "low", 50))
    e = w.entries[0]
    save = lambda weight: client.post(f"/entries/{e.id}", json={"rep_range": "low", "weight": weight, "one_rep_max": None}).json
    save(25)
    db.expire_all()
    assert (e.sets, e.weight) == (3, 25)
    assert save(None)["done"] is False


def test_targets_through_mcp(client, db, gym):
    bench, fly = gym["Bench press"].id, gym["Fly"].id
    s = call(client, "save_workout", name="Push", exercise_ids=[bench, fly],
             targets=[{"exercise_id": bench, "sets": 3, "reps_from": 6, "reps_to": 8}])
    assert [e["target"] for e in s["exercises"]] == ["3 × 6–8", None]
    s = call(client, "save_workout", saved_workout_id=s["saved_workout_id"], targets=[{"exercise_id": fly, "sets": 2, "reps_from": 15}])
    assert [e["target"] for e in s["exercises"]] == ["3 × 6–8", "2 × 15"]
    assert "isn't in the workout" in call(client, "save_workout", saved_workout_id=s["saved_workout_id"],
                                          targets=[{"exercise_id": gym["Squat"].id, "sets": 2, "reps_from": 5}])
    assert "whole numbers" in call(client, "save_workout", saved_workout_id=s["saved_workout_id"], targets=[{"exercise_id": fly, "sets": 2}])
    w = call(client, "start_workout", saved_workout_id=s["saved_workout_id"], targets=[{"exercise_id": fly, "sets": None}])
    assert [(e["target"], e["rep_range"]) for e in w["exercises"]] == [("3 × 6–8", "medium"), (None, "medium")]
