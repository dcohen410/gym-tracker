"""Updating the tracker from the Updates page or Claude.

The app can't update itself: it has no Docker and no root, on purpose. It leaves update-requested beside the
database. On the server, deploy/nas/watch.sh sees that within 5 minutes and runs update.sh. They report back in UPDATES_PATH, a
folder the app can only read:
  watcher   when watch.sh last looked
  state     running, ok or failed, and since when
  version   the commit the app is running, then the ones before it, newest first
"""
import os
import re
import time

from flask import Blueprint, current_app, flash, redirect, render_template, url_for

from .db import database_path
from .training import Problem

bp = Blueprint("updates", __name__)
LATE = 30 * 60   # seconds: the server has stopped looking, or an update has died
WORDS = {
    "waiting": "Update asked for. The server starts it within 5 minutes.",
    "running": "Updating now. The tracker restarts at the end, so it's away for a minute.",
    "failed": "The last update didn't work. The reason is in the server's logs folder.",
    "ok": "The last update worked.",
    "": "No updates recorded yet.",
}


def _request_file() -> str:
    return os.path.join(os.path.dirname(database_path(current_app)), "update-requested")


def _read(name: str) -> str:
    folder = current_app.config["UPDATES_PATH"]
    try:
        with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as f:
            return f.read(20000) if folder else ""
    except OSError:
        return ""


def _seconds(text: str) -> int | None:
    return int(text) if re.fullmatch(r"\d{1,11}", text) else None


def _change(line: str) -> dict:
    commit, day, words = (line.split(" ", 2) + ["", ""])[:3]
    words = re.sub(r"^\w+(\([^)]*\))?: ", "", words)   # "feat: "
    return {"commit": commit, "date": day, "change": words[:1].upper() + words[1:]}


def status() -> dict:
    seen = _seconds(_read("watcher").strip())
    state, _, since = _read("state").strip().partition(" ")
    since = _seconds(since)
    if state == "running" and time.time() - (since or 0) > LATE:
        state = "failed"
    if state != "running" and current_app.config["UPDATES_PATH"] and os.path.exists(_request_file()):
        state = "waiting"
    state = state if state in WORDS else ""
    return {"state": state, "since": since if state != "waiting" else None, "message": WORDS[state],
            "ready": seen is not None and time.time() - seen < LATE,
            "changes": [_change(line) for line in _read("version").splitlines() if line.strip()]}


def ask() -> None:
    now = status()
    if now["state"] in ("waiting", "running"):
        raise Problem(now["message"])
    if not now["ready"]:
        raise Problem("The server isn't checking for update requests, so nothing was asked for. "
                      "Update it there instead: docs/nas.md or the README says how.")
    with open(_request_file(), "w", encoding="utf-8") as f:
        f.write(f"{int(time.time())}\n")


@bp.get("/updates")
def page():
    return render_template("updates.html", now=status())


@bp.post("/updates")
def start():
    try:
        ask()
    except Problem as e:
        flash(str(e), "bad")
    return redirect(url_for("updates.page"))
