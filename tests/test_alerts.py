"""The "Rest done" alert a phone gets when it's locked or in another app."""
import base64
import json
import time

import http_ece
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from tracker import alerts, training
from tracker.models import Device

APPLE = "https://web.push.apple.com/abc123"
b64 = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class Phone:
    def __init__(self, endpoint=APPLE):
        self.key, self.auth, self.endpoint = ec.generate_private_key(ec.SECP256R1()), b"a" * 16, endpoint
        point = self.key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        self.sub = {"endpoint": endpoint, "expirationTime": None, "keys": {"p256dh": b64(point), "auth": b64(self.auth)}}

    def read(self, body):
        return json.loads(http_ece.decrypt(body, private_key=self.key, auth_secret=self.auth, version="aes128gcm"))


class Answer:
    def __init__(self, status):
        self.status_code, self.reason, self.text, self.headers = status, "", "", {}


@pytest.fixture
def push(monkeypatch):
    """Stands in for Apple: keeps what's posted and answers with push.status."""
    class Push(list):
        status = 201
    sent = Push()

    def post(url, data=None, headers=None, **_):
        sent.append((url, data, headers))
        return Answer(sent.status)
    monkeypatch.setattr("requests.post", post)
    yield sent
    for _, timer in alerts._timers.values():
        if timer:
            timer.cancel()
    alerts._timers.clear()


@pytest.fixture
def phone(client, push):
    phone = Phone()
    assert client.post("/alerts/on", json=phone.sub).json == {"on": True}
    return phone


@pytest.fixture
def working(db, gym):
    w = training.start(db, [gym["Fly"].id])
    db.commit()
    return w


def ask(client, seconds, asked=1, endpoint=APPLE):
    return client.post("/alerts/rest", json={"endpoint": endpoint, "seconds": seconds, "asked": asked}).status_code


def test_it_arrives_encrypted_and_on_time(client, push, phone, working):
    assert ask(client, 0.3) == 200
    assert not push
    time.sleep(0.8)
    [(url, body, headers)] = push
    assert url == APPLE and headers["Urgency"] == "high" and headers["ttl"] == "60"
    assert headers["Authorization"].startswith("vapid t=") and alerts.public_key(alerts.get_db()) in headers["Authorization"]
    assert b"Rest done" not in body
    told = phone.read(body)
    assert told["web_push"] == 8030 and told["notification"]["title"] == "Rest done"
    assert told["notification"]["navigate"] == f"http://localhost:8020/workout/{working.id}"


def test_stopping_and_adding_time(client, push, phone, working):
    ask(client, 0.3, asked=1)
    ask(client, 0, asked=2)
    ask(client, 0.3, asked=1)   # arrived late, so the stop still counts
    time.sleep(0.6)
    assert not push
    ask(client, 0.2, asked=3)
    ask(client, 0.8, asked=4)
    time.sleep(0.5)
    assert not push
    time.sleep(0.6)
    assert len(push) == 1


def test_nothing_after_finishing_or_turning_off(client, push, phone, working, db):
    ask(client, 0.2)
    training.log(db, working.entries[0], "low", 3, 20, None)
    training.finish(db, working)
    db.commit()
    time.sleep(0.5)
    assert not push
    assert client.post("/alerts/off", json=phone.sub).json == {"on": False}
    assert db.query(Device).count() == 0 and ask(client, 5, asked=9) == 404


def test_a_phone_that_turned_them_off_is_forgotten(client, push, phone, working, db):
    push.status = 410
    ask(client, 0.1)
    time.sleep(0.5)
    db.expire_all()
    assert len(push) == 1 and db.query(Device).count() == 0


def test_only_real_phones_and_rests(client, push, phone):
    for endpoint in ("https://10.0.0.1/x", "http://web.push.apple.com/x", "https://web.push.apple.com.example.com/x",
                     "https://example.com/push.apple.com", "https://web.push.apple.com:8443/x", "https://a@web.push.apple.com/x", 5, None):
        assert client.post("/alerts/on", json={**phone.sub, "endpoint": endpoint}).status_code == 422
    for wrong in ({}, [], {"endpoint": APPLE}, {"endpoint": APPLE, "keys": {"p256dh": "x", "auth": "y"}}):
        assert client.post("/alerts/on", json=wrong).status_code == 422
    for seconds in (-1, 4000, "5", None, True):
        assert ask(client, seconds) == 422


def test_it_needs_a_sign_in(app, push):
    app.config["DEV_LOGIN"] = False
    for path in ("on", "off", "rest"):
        assert app.test_client().post(f"/alerts/{path}", json={}).status_code in (302, 401, 403)


def test_the_key_stays_the_same(client, db):
    key = alerts.public_key(db)
    assert len(key) == 87 and f'data-alerts="{key}"' in client.get("/rest").text and alerts.public_key(db) == key
