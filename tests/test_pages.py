import csv
import io
import re

import pytest

from tracker import auth, create_app, training
from tracker.config import ConfigError
from tracker.passwords import hash_password

from .conftest import TOKEN


def test_every_page_opens_empty_and_full(client, gym, train, db):
    pages = ["/", "/workout/new", "/history", "/records", "/records/choose", "/stats", "/exercises", "/exercises/new",
             "/exercises/increments", "/extra", "/workouts.csv", "/connections"]
    for page in pages:
        assert client.get(page).status_code == 200, page
    w = train(training.today(), (gym["Squat"], "low", 102.5))
    for page in pages + [f"/workout/{w.id}", f"/workout/{w.id}/exercises", f"/history/{w.id}",
                         f"/workout/new?from={w.id}", f"/exercises/{gym['Squat'].id}"]:
        assert client.get(page).status_code == 200, page
    assert client.get("/history/999").status_code == 404


def test_a_whole_workout(client, gym, db):
    r = client.post("/workout/new", data={"focus": ["Chest"], "exercise": [gym["Fly"].id, gym["Bench press"].id]})
    w = training.active(db)
    assert r.location == f"/workout/{w.id}" and w.focus == "Chest"
    body = {"rep_range": "low", "sets": 4, "weight": 62.5, "one_rep_max": None}
    r = client.post(f"/entries/{w.entries[0].id}", json=body)
    assert r.json == {"new_best": False, "done": True, "bests": {"low": 62.5},
                      "now": {"rep_range": "low", "weight": 62.5, "one_rep_max": None}}
    assert client.post(f"/entries/{w.entries[0].id}", json={**body, "sets": 99}).status_code == 422
    assert client.post(f"/entries/{w.entries[0].id}", json=[1]).status_code == 400
    assert client.post(f"/workout/{w.id}/finish").location == f"/history/{w.id}"
    page = client.get(f"/history/{w.id}").text
    assert "62.5 kg" in page and "Bench press" not in page
    assert client.post(f"/workout/{w.id}/delete").location == "/history"


def test_the_menu_starts_or_continues_a_workout(client, gym, db):
    saved = training.save_workout(db, None, "Push", "Chest", [gym["Fly"].id])
    db.commit()
    page = client.get("/stats").text
    assert "Start a workout" in page and f'href="/workout/new?saved={saved.id}"' in page
    w = training.start(db, [gym["Fly"].id])
    db.commit()
    page = client.get("/stats").text
    assert "</span>Continue</a>" in page and f'href="/workout/{w.id}"' in page and "Start a workout" not in page


def test_changing_exercises_keeps_what_is_logged(client, gym, db):
    w = training.start(db, [gym["Fly"].id, gym["Squat"].id])
    training.log(db, w.entries[0], "high", 3, 10, None)
    db.commit()
    client.post(f"/workout/{w.id}/exercises", data={"exercise": [gym["Bench press"].id]})
    db.expire_all()
    assert [e.exercise.name for e in w.entries] == ["Fly", "Bench press"]


def test_records_show_the_chosen_exercises(client, gym, train):
    train(training.today(), (gym["Squat"], "low", 140), (gym["Fly"], "high", 12))
    client.post("/records/choose", data={"exercise": [gym["Squat"].id]})
    page = client.get("/records").text
    assert "Squat" in page and "140" in page and "Fly" not in page


def test_an_exercise_can_have_several_muscle_groups(client, db):
    assert client.get("/exercises/new").text.count('name="group"') == len(training.MUSCLES)
    client.post("/exercises/new", data={"name": "Bench press", "group": ["Chest", "Triceps"], "new_groups": "front delts, chest"})
    exercise = training.exercises(db)[0][0]
    assert [g.name for g in exercise.groups] == ["Chest", "front delts", "Triceps"]
    page = client.get(f"/exercises/{exercise.id}").text
    assert set(re.findall(r'value="([^"]+)" checked', page)) == {"Chest", "Triceps", "front delts"}


def test_each_exercise_has_its_own_weight_increment(client, gym, db):
    fly = gym["Fly"]
    where, form = f"/exercises/{fly.id}", {"name": "Fly", "group": ["Chest"]}
    assert 'value="2.5"' in client.get(where).text
    client.post(where, data={**form, "increment": "1,25"})
    for bad in ("", "lots", "0", "nan", "99"):
        assert "increment" in client.post(where, data={**form, "increment": bad}).text
    db.expire_all()
    assert fly.increment == 1.25
    w = training.start(db, [fly.id, gym["Squat"].id])
    db.commit()
    page = client.get(f"/workout/{w.id}").text
    assert page.count('data-step="1.25"') == 2 and page.count('data-step="2.5"') == 2


def test_all_the_weight_increments_on_one_page(client, gym, db):
    fly, squat = gym["Fly"], gym["Squat"]
    where = "/exercises/increments"
    assert where in client.get("/extra").text and "Squat" in client.get(where).text
    page = client.post(where, data={f"increment-{fly.id}": "1,25", f"increment-{squat.id}": "lots"}).text
    assert "Nothing was saved" in page and 'value="lots"' in page and 'value="1,25"' in page
    db.expire_all()
    assert fly.increment == 2.5
    client.post(where, data={f"increment-{fly.id}": "1,25", f"increment-{squat.id}": "5"})
    db.expire_all()
    assert (fly.increment, squat.increment) == (1.25, 5)


def test_downloading_workouts(client, gym, train, db):
    gym["Fly"].name = "=1+1"
    w = train(training.today(), (gym["Fly"], "low", 62.5), (gym["Squat"], "high", None))
    training.log_cardio(db, w, "Walk", 10)
    db.commit()
    r = client.get("/workouts.csv")
    rows = list(csv.reader(io.StringIO(r.data.decode("utf-8-sig"))))
    assert r.mimetype == "text/csv" and "attachment" in r.headers["Content-Disposition"]
    assert rows[1][3:] == ["Walk", "10", "'=1+1", "Low", "3", "62.5", ""]
    assert rows[2][5:] == ["Squat", "High", "3", "", ""]


def test_changed_styles_get_a_new_address(client):
    page = client.get("/").text
    for name in ("app.css", "app.js"):
        address = re.search(rf"/static/{re.escape(name)}\?v=\d+", page).group()
        assert client.get(address).status_code == 200


def test_names_are_escaped(client, db):
    client.post("/exercises/new", data={"name": "<b>\"x' </b>", "new_groups": "<i>'\""})
    for page in ("/exercises", "/workout/new"):
        text = client.get(page).text
        assert "<b>" not in text and "<i>" not in text


SERVER = {"PUBLIC_URL": "https://exercise.example.com", "DATABASE_PATH": ":memory:", "SECRET_KEY": "k" * 32,
          "DEV_LOGIN": False, "MCP_TOKEN": TOKEN, "LOGIN_USER": "sam", "LOGIN_PASSWORD_HASH": hash_password("a long phrase")}


def test_server_needs_its_settings():
    for change in ({"SECRET_KEY": ""}, {"LOGIN_PASSWORD_HASH": ""}, {"DEV_LOGIN": True}, {"MCP_TOKEN": "short"},
                   {"PUBLIC_URL": "http://exercise.example.com"}):
        with pytest.raises(ConfigError):
            create_app({**SERVER, **change})


def test_plain_http_goes_to_https():
    client = create_app(SERVER).test_client()
    assert client.get("/login?next=/stats").location == "https://exercise.example.com/login?next=/stats"
    assert client.get("/healthz").status_code == 200
    assert client.get("/login", headers={"X-Forwarded-Proto": "https"}).status_code == 200


@pytest.mark.parametrize("after, lands", [("/stats?exercise=2", "/stats?exercise=2"), ("//evil.example", "/"), ("/\t/evil.example", "/"),
                                          ("/\n/evil.example", "/"), ("/\\evil.example", "/"), ("https://evil.example", "/"), (None, "/")])
def test_signing_in_never_leads_to_another_site(app, after, lands):
    with app.test_request_context():
        assert auth._safe_next(after) == lands


def test_sign_in(monkeypatch):
    monkeypatch.setattr(auth, "_fails", [])
    client = create_app(SERVER).test_client()
    https = {"base_url": "https://exercise.example.com", "headers": {"Referer": "https://exercise.example.com/login"}}

    def sign_in(password, where="/login"):
        token = re.search(r'name="csrf_token" value="([^"]+)', client.get(where, **https).text)[1]
        return client.post(where, data={"csrf_token": token, "username": "Sam", "password": password}, **https)

    assert client.get("/stats", **https).location == "/login?next=/stats"
    assert client.post("/entries/1", json={}, **https).status_code == 400   # no CSRF token
    assert sign_in("wrong").status_code == 401
    assert sign_in("a long phrase", "/login?next=//evil.example").location == "/"
    assert client.get("/stats", **https).status_code == 200
    client.delete_cookie("__Host-tracker", domain="exercise.example.com")
    client = create_app(SERVER).test_client()
    for _ in range(4):
        sign_in("wrong")
    assert "Too many" in sign_in("a long phrase").text
