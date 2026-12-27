"""The weight graph on the Stats page."""
import re
from datetime import date, timedelta

import pytest

from tracker import training
from tracker.pages import _graph

from .test_mcp import call


def test_choosing_an_exercise(client, gym, train, db):
    assert "Finish a workout" in client.get("/stats").text
    fly, squat = gym["Fly"], gym["Squat"]
    train(date(2026, 1, 5), (fly, "high", None))
    assert "Log a weight" in client.get("/stats").text
    train(date(2026, 1, 12), (squat, "low", 80), (fly, "high", 10))
    train(date(2026, 1, 12), (squat, "medium", 70))
    w = train(date(2026, 1, 19), (squat, "low", 82.5))
    training.log(db, w.entries[0], "low", 3, 82.5, 95)
    db.commit()
    page = client.get(f"/stats?exercise={squat.id}").text.split('id="weight"')[1]
    dots = {key: len(re.findall("data-day", part)) for key, part in
            re.findall(r'<g class="line-(\w+)">(.*?)</g></g>', page, re.S)}
    assert dots == {"medium": 1, "low": 2, "1rm": 1}
    assert client.get(f"/stats?exercise={fly.id}").text.split('id="weight"')[1].count("data-day=") == 1
    assert "Bench press</option>" not in page
    assert client.get("/stats?exercise=999").status_code == client.get("/stats?exercise=x").status_code == 200
    days = call(client, "get_weight_history", exercise_id=squat.id)["days"]
    assert days == [{"date": "2026-01-12", "max_weight_kg": {"low": 80, "medium": 70}, "one_rep_max_kg": None},
                    {"date": "2026-01-19", "max_weight_kg": {"low": 82.5}, "one_rep_max_kg": 95}]


@pytest.mark.parametrize("weights", [[0], [2.5], [60, 60], [60, 62.5], [100, 101.25, 97.5], [0, 1000], [20, 180, 95],
                                     [-12.5, 0, 3], [-5, -5], [0, 399900]])
def test_everything_fits_on_the_graph(weights):
    g = _graph([{"date": date(2026, 1, 1) + timedelta(days=n * 3), "kg": {"low": w, "1rm": w + 5}} for n, w in enumerate(weights)], "kg", str)
    assert 2 <= len(g["lines"]) <= 7
    assert all(g["left"] <= x <= g["right"] and g["top"] <= y <= g["bottom"] for dots in g["ranges"].values() for _, x, y in dots)


def test_an_area_moves_by_its_average_change(client, db, gym, train):
    bench, fly, squat = gym["Bench press"], gym["Fly"], gym["Squat"]
    day = lambda n: date(2026, 1, n)
    percents = lambda: [d["percent"] for d in training.progress(db, training.lifted(db)["Chest"])]
    train(day(1), (bench, "low", 100), (fly, "low", 10), (squat, "low", 50))
    train(day(2), (bench, "low", 121))                        # up 21%, and the fly wasn't done
    assert percents() == [{"low": 0}, {"low": 10}]
    train(day(3), (bench, "low", 100), (fly, "high", 8))      # back down, and a range's first day
    train(day(4), (fly, "low", 0))                            # body weight
    assert percents()[2:] == [{"low": 0, "high": 0}]
    dip = training.save_exercise(db, None, "Dip", ["Chest"])
    train(day(5), (dip, "low", 200))                          # a new one doesn't move it
    train(day(6), (bench, "low", 80), (fly, "low", 8), (dip, "low", 160))
    assert percents()[3:] == [{"low": 0}, {"low": -20}]

    assert list(training.lifted(db)) == ["Chest", "Legs"]     # the bench is a chest exercise, not arms
    page = client.get(f"/stats?area=Legs&exercise={fly.id}").text
    assert "<option selected>Legs" in page and f'name="exercise" value="{fly.id}"' in page
    assert "−20%" in client.get("/stats?area=Nope").text
    assert call(client, "get_area_progress", area="chest")["days"][-1] == {"date": "2026-01-06", "percent_since_start": {"low": -20}}
    assert "Areas with some: Chest, Legs" in call(client, "get_area_progress", area="Core")
