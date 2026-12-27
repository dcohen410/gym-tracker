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
    page = client.get(f"/stats?exercise={squat.id}").text
    dots = {key: len(re.findall("data-day", part)) for key, part in
            re.findall(r'<g class="line-(\w+)">(.*?)</g></g>', page, re.S)}
    assert dots == {"medium": 1, "low": 2, "1rm": 1}
    assert client.get(f"/stats?exercise={fly.id}").text.count("data-day=") == 1
    assert "Bench press</option>" not in page
    assert client.get("/stats?exercise=999").status_code == client.get("/stats?exercise=x").status_code == 200
    days = call(client, "get_weight_history", exercise_id=squat.id)["days"]
    assert days == [{"date": "2026-01-12", "max_weight_kg": {"low": 80, "medium": 70}, "one_rep_max_kg": None},
                    {"date": "2026-01-19", "max_weight_kg": {"low": 82.5}, "one_rep_max_kg": 95}]


@pytest.mark.parametrize("weights", [[0], [2.5], [60, 60], [60, 62.5], [100, 101.25, 97.5], [0, 1000], [20, 180, 95]])
def test_everything_fits_on_the_graph(weights):
    g = _graph([{"date": date(2026, 1, 1) + timedelta(days=n * 3), "kg": {"low": w, "1rm": w + 5}} for n, w in enumerate(weights)])
    assert 2 <= len(g["lines"]) <= 7
    assert all(g["left"] <= x <= g["right"] and g["top"] <= y <= g["bottom"] for dots in g["ranges"].values() for _, x, y in dots)
