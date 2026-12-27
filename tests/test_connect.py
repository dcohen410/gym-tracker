import base64
import hashlib
from urllib.parse import parse_qs, urlsplit

import pytest

from tracker import connect, create_app
from tracker.passwords import hash_password

from .test_mcp import rpc
from .test_pages import SERVER

CALLBACK = connect.CALLBACKS[0]
VERIFIER = "v" * 50
ASK = {"client_id": "claude", "redirect_uri": CALLBACK, "response_type": "code", "state": "s&1",
       "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode(),
       "code_challenge_method": "S256", "resource": "http://localhost:8020/mcp"}


@pytest.fixture
def now(monkeypatch):
    """Moves the clock: now(seconds)."""
    real, moved = connect.time.time, [0]
    monkeypatch.setattr(connect.time, "time", lambda: real() + moved[0])
    return lambda seconds: moved.__setitem__(0, moved[0] + seconds)


def approve(client, **changes):
    r = client.post("/connect", data={**ASK, "answer": "allow", **changes})
    return {k: v[0] for k, v in parse_qs(urlsplit(r.location).query).items()}


def swap(client, code, **changes):
    return client.post("/connect/token", data={"grant_type": "authorization_code", "client_id": "claude", "code": code,
                                               "redirect_uri": CALLBACK, "code_verifier": VERIFIER, **changes})


def renew(client, refresh):
    return client.post("/connect/token", data={"grant_type": "refresh_token", "client_id": "claude",
                                               "refresh_token": refresh})


def works(client, token):
    return rpc(client, "ping", token=token).status_code == 200


def test_claude_finds_its_way_connects_and_renews(client, now):
    where = rpc(client, "ping", token="wrong").headers["WWW-Authenticate"].split('"')[1]
    resource = client.get(urlsplit(where).path).json
    assert resource["resource"] == "http://localhost:8020/mcp"
    server = client.get("/.well-known/oauth-authorization-server").json
    assert server["issuer"] == resource["authorization_servers"][0]
    made = client.post(urlsplit(server["registration_endpoint"]).path, json={"redirect_uris": [CALLBACK]})
    assert made.status_code == 201 and made.json["client_id"] == "claude"

    page = client.get("/connect", query_string=ASK)
    assert "Allow" in page.text and "https://claude.ai" in page.headers["Content-Security-Policy"]
    back = approve(client)
    assert back["state"] == "s&1" and back["iss"] == server["issuer"]
    first = swap(client, back["code"]).json
    assert works(client, first["access_token"])
    now(connect.TOKEN_LASTS + 1)
    assert not works(client, first["access_token"])
    second = renew(client, first["refresh_token"]).json
    assert works(client, second["access_token"])

    assert "Disconnect" in client.get("/connections").text
    client.post("/connections/1/disconnect")
    assert not works(client, second["access_token"]) and renew(client, second["refresh_token"]).status_code == 400


def test_a_code_works_once_for_its_own_verifier_and_briefly(client, now):
    code = approve(client)["code"]
    assert swap(client, code).status_code == 200
    assert swap(client, code).json == {"error": "invalid_grant"}
    for wrong in ({"code_verifier": "w" * 50}, {"redirect_uri": connect.CALLBACKS[1]}):
        assert swap(client, approve(client)["code"], **wrong).status_code == 400
    code = approve(client)["code"]
    now(connect.CODE_LASTS + 1)
    assert swap(client, code).status_code == 400


def test_refresh_tokens_can_be_retried_but_not_reused(client, now):
    first = swap(client, approve(client)["code"]).json
    renew(client, first["refresh_token"])
    third = renew(client, first["refresh_token"]).json   # the answer was lost, so Claude asked again
    assert works(client, third["access_token"])
    fourth = renew(client, third["refresh_token"]).json
    now(connect.RETRY_GRACE + 1)
    assert renew(client, third["refresh_token"]).status_code == 400
    assert not works(client, fourth["access_token"])     # the whole connection ends
    fifth = swap(client, approve(client)["code"]).json
    now(connect.UNUSED_LASTS + 1)
    assert renew(client, fifth["refresh_token"]).status_code == 400


def test_only_claude_is_ever_sent_a_code(client):
    evil = "https://evil.example/api/mcp/auth_callback"
    assert client.post("/connect/register", json={"redirect_uris": [evil]}).status_code == 400
    assert client.post("/connect/register", json=[]).status_code == 400
    r = client.post("/connect", data={**ASK, "redirect_uri": evil, "answer": "allow"})
    assert r.status_code == 400 and not r.location
    assert approve(client, answer="no")["error"] == "access_denied"
    assert approve(client, code_challenge_method="plain")["error"] == "invalid_request"
    assert approve(client, resource="https://other.example/mcp")["error"] == "invalid_target"


def test_connecting_takes_the_password_and_a_new_password_ends_it(tmp_path):
    settings = {**SERVER, "DATABASE_PATH": str(tmp_path / "t.db"), "WTF_CSRF_ENABLED": False}
    ask = {**ASK, "resource": "https://exercise.example.com/mcp"}
    client = create_app(settings).test_client()
    client.environ_base["HTTP_X_FORWARDED_PROTO"] = "https"
    assert "/login" in client.post("/connect", data={**ask, "answer": "allow"}).location
    asked = client.get("/connect", query_string=ask)
    done = client.post(asked.location, data={"username": "sam", "password": "a long phrase"})
    assert done.location.startswith("/connect?") and "Connect Claude" in client.get(done.location).text
    token = swap(client, approve(client, resource=ask["resource"])["code"]).json
    assert works(client, token["access_token"])

    changed = create_app({**settings, "LOGIN_PASSWORD_HASH": hash_password("another phrase")}).test_client()
    changed.environ_base["HTTP_X_FORWARDED_PROTO"] = "https"
    assert not works(changed, token["access_token"]) and renew(changed, token["refresh_token"]).status_code == 400
