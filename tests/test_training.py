from datetime import date

import pytest

from tracker import training
from tracker.training import Problem

DAY = date(2026, 12, 23)   # a Wednesday


def test_exercises_are_offered_by_general_area(db):
    for name, groups in {"Press": ["Chest", "Shoulders", "Triceps"], "Row": ["Lats", "Biceps"], "Curl": ["Biceps"],
                         "Overhead": ["Shoulders", "Triceps"], "Deadlift": ["Lower back", "Glutes"],
                         "Grip": ["Hands"]}.items():
        training.save_exercise(db, None, name, groups)
    assert {e.name: set(e.areas) for e, _ in training.exercises(db)} == {
        "Press": {"Chest"}, "Row": {"Back"}, "Curl": {"Arms"}, "Overhead": {"Shoulders"},
        "Deadlift": {"Back", "Legs"}, "Grip": {"Hands"}}
    assert training.areas(db) == ["Chest", "Back", "Shoulders", "Arms", "Legs", "Hands"]
    assert training.focus_text(db, ["quads", "Calves", "arms", "hands"]) == "Legs, Arms, Hands"
    with pytest.raises(Problem):
        training.focus_text(db, ["Wings"])


def test_most_used_come_first(db, gym, train):
    train(DAY, (gym["Squat"], "low", 100))
    train(DAY, (gym["Squat"], "low", 100), (gym["Fly"], "high", 10))
    assert [(e.name, n) for e, n in training.exercises(db)] == [("Squat", 2), ("Fly", 1), ("Bench press", 0)]


def test_bests_are_kept_for_each_range(db, gym, train):
    bench = gym["Bench press"]
    train(DAY, (bench, "low", 100))
    train(DAY, (bench, "low", 90))
    train(DAY, (bench, "high", 60))
    assert training.bests(db, [bench.id])[bench.id] == {"low": 100, "high": 60}


def test_last_time_is_the_one_before_in_each_range(db, gym, train):
    bench = gym["Bench press"]
    first = train(date(2026, 3, 2), (bench, "low", 60))
    train(date(2026, 3, 9), (bench, "low", 55))
    train(date(2026, 3, 16), (bench, "high", 30))
    w = training.start(db, [bench.id], day=date(2026, 3, 20))
    training.log(db, w.entries[0], "low", 3, 70, None)   # this workout isn't last time
    assert training.earlier(db, w)[0] == {bench.id: {"low": 55, "high": 30}}
    assert training.earlier(db, first) == ({}, {})


def test_new_best_only_when_an_earlier_one_is_beaten(db, gym, train):
    bench = gym["Bench press"]
    entry = training.start(db, [bench.id]).entries[0]
    assert training.log(db, entry, "low", 3, 80, None) is False   # the first ever
    assert training.log(db, entry, "low", 3, 85, None) is False   # correcting the same entry
    training.finish(db, entry.workout)
    entry = training.start(db, [bench.id]).entries[0]
    assert training.log(db, entry, "low", 3, 85, None) is False
    assert training.log(db, entry, "low", 3, 87.5, None) is True
    assert training.log(db, entry, "low", 3, None, 100) is False


def test_finishing_leaves_out_what_was_not_done(db, gym):
    w = training.start(db, [gym["Squat"].id, gym["Fly"].id])
    with pytest.raises(Problem):
        training.finish(db, w)
    training.log(db, w.entries[1], "high", 2, None, None)
    training.finish(db, w)
    assert [e.exercise.name for e in w.entries] == ["Fly"]


def test_one_workout_at_a_time_on_the_last_range(db, gym, train):
    train(DAY, (gym["Squat"], "low", 100))
    w = training.start(db, [gym["Squat"].id, gym["Fly"].id])
    assert [e.rep_range for e in w.entries] == ["low", "medium"]
    with pytest.raises(Problem):
        training.start(db, [gym["Fly"].id])


@pytest.mark.parametrize("sets, weight", [(0, 10), (2.5, 10), (True, 10), (3, -5), (3, 5000), (3, "9"),
                                          (3, float("nan"))])
def test_impossible_numbers_are_refused(db, gym, sets, weight):
    entry = training.start(db, [gym["Fly"].id]).entries[0]
    with pytest.raises(Problem):
        training.log(db, entry, "low", sets, weight, None)


def test_deleted_exercise_stays_in_past_workouts_and_can_come_back(db, gym, train):
    w = train(DAY, (gym["Squat"], "low", 100))
    training.delete_exercise(db, gym["Squat"])
    db.commit()
    assert "Squat" not in [e.name for e, _ in training.exercises(db)]
    assert "Legs" not in [g.name for g in training.groups(db)]
    assert w.entries[0].exercise.name == "Squat"
    assert training.save_exercise(db, None, "squat", ["Legs"]).id == gym["Squat"].id


def test_stats(db, gym, train, monkeypatch):
    monkeypatch.setattr(training, "today", lambda: DAY)
    for day in (date(2025, 6, 1), date(2026, 12, 8), date(2026, 12, 14), date(2026, 12, 18), date(2026, 12, 21)):
        train(day, (gym["Fly"], "high", 10))
    s = training.stats(db)
    assert (s["this_week"], s["this_month"], s["this_year"], s["all_time"]) == (1, 4, 4, 5)
    assert (s["weeks"], s["weeks_trained"], s["streak"]) == (12, 3, 3)


def test_stats_measure_a_beginner_over_the_weeks_since_they_began(db, gym, train, monkeypatch):
    monkeypatch.setattr(training, "today", lambda: DAY)
    train(date(2026, 12, 15), (gym["Fly"], "high", 10))
    s = training.stats(db)
    assert (s["weeks"], s["weeks_trained"], s["per_week"], s["streak"]) == (1, 1, 1, 1)   # nothing yet this week isn't a miss
    train(DAY, (gym["Fly"], "high", 10))
    train(date(2026, 11, 30), (gym["Fly"], "high", 10))
    s = training.stats(db)
    assert (s["weeks"], s["weeks_trained"], s["per_week"], s["streak"]) == (4, 3, 0.8, 2)


def test_stats_with_nothing_logged(db, gym):
    s = training.stats(db)
    assert (s["weeks"], s["weeks_trained"], s["per_week"], s["streak"]) == (1, 0, 0, 0)
