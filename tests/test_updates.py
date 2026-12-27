import time

import pytest

from tracker import create_app

from .conftest import TOKEN
from .test_mcp import call


@pytest.fixture
def nas(tmp_path):
    """The folder the server reports in, and a client for an app that has it."""
    (tmp_path / "status").mkdir()
    app = create_app({"TESTING": True, "DATABASE_PATH": str(tmp_path / "tracker.db"), "PUBLIC_URL": "http://localhost:8020",
                      "DEV_LOGIN": True, "MCP_TOKEN": TOKEN, "WTF_CSRF_ENABLED": False,
                      "UPDATES_PATH": str(tmp_path / "status")})
    return tmp_path, app.test_client()


def test_asking_for_an_update(nas):
    folder, client = nas
    asked = folder / "update-requested"
    assert "isn't checking" in call(client, "update_app") and not asked.exists()
    (folder / "status/watcher").write_text(f"{int(time.time()) - 60}\n")
    (folder / "status/version").write_text("abc1234 2026-12-27 feat: a <new> page\nabc1233 2026-12-26 fix: a bug\n")
    page = client.get("/updates").text
    assert "Update now" in page and "A &lt;new&gt; page" in page

    now = call(client, "update_app")
    assert now["state"] == "waiting" and asked.exists() and now["updates_page"] == "http://localhost:8020/updates"
    assert now["changes"][1] == {"commit": "abc1233", "date": "2026-12-26", "change": "A bug"}
    assert "asked for" in call(client, "update_app")
    assert "data-updating" in client.get("/updates").text

    asked.unlink()
    (folder / "status/state").write_text(f"running {int(time.time())}\n")
    client.post("/updates")
    assert not asked.exists()
    (folder / "status/state").write_text(f"ok {int(time.time())}\n")
    assert client.post("/updates").location == "/updates" and asked.exists()


def test_an_update_that_died_counts_as_failed(nas):
    folder, client = nas
    (folder / "status/state").write_text("running 1700000000\n")
    assert call(client, "get_update_status")["state"] == "failed"
    (folder / "status/state").write_text("nonsense\n")
    assert call(client, "get_update_status")["state"] == ""


def test_elsewhere_it_says_updates_are_not_set_up(client):
    assert "isn't checking" in client.get("/updates").text
    assert call(client, "get_update_status")["ready"] is False
    assert 'href="/updates"' in client.get("/extra").text
