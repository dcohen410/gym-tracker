"""One person's sign-in: a username and a password (only its scrypt hash is in the settings).

Wrong guesses lock sign-in for a while, and a new password ends old sessions. On this computer
only, DEV_LOGIN=1 skips it.
"""
import hashlib
import hmac
import re
import threading
import time
from datetime import timedelta

from flask import Blueprint, abort, current_app, redirect, render_template, request, session, url_for

from .passwords import check_password

bp = Blueprint("auth", __name__)
OPEN_ENDPOINTS = {"static", "healthz", "service_worker", "auth.login", "mcp.endpoint",   # /mcp checks its own token
                  "connect.resource_metadata", "connect.server_metadata", "connect.register", "connect.token"}

LOCK_WINDOW = 15 * 60
MAX_PER_ADDRESS = 5
MAX_OVERALL = 20
_fails: list[tuple[float, str]] = []
_lock = threading.Lock()


def password_mark() -> str:
    """Changes when the password does."""
    return hashlib.sha256(current_app.config["LOGIN_PASSWORD_HASH"].encode()).hexdigest()[:16]


def signed_in() -> bool:
    cfg = current_app.config
    if cfg["DEV_LOGIN"] and request.remote_addr in ("127.0.0.1", "::1"):
        return True
    return bool(cfg["LOGIN_PASSWORD_HASH"]) and session.get("pw") == password_mark()


def _locked(address: str) -> bool:
    now = time.monotonic()
    with _lock:
        _fails[:] = [f for f in _fails if now - f[0] < LOCK_WINDOW]
        return len(_fails) >= MAX_OVERALL or sum(a == address for _, a in _fails) >= MAX_PER_ADDRESS


def _safe_next(target: str | None) -> str:
    """Only the tracker's own pages. Browsers drop tabs and new lines from an address, so "/<tab>/evil.example" is another site."""
    if target and re.fullmatch(r"/(?!/)[^\\\x00-\x20\x7f]*", target):
        return target
    return url_for("pages.home")


@bp.route("/login", methods=["GET", "POST"])
def login():
    cfg = current_app.config
    if signed_in():
        return redirect(url_for("pages.home"))
    if not cfg["LOGIN_PASSWORD_HASH"]:
        abort(403)
    error = None
    if request.method == "POST":
        address = request.remote_addr or "?"
        if _locked(address):
            error = "Too many wrong tries. Wait 15 minutes, then try again."
        else:
            # Both are always checked, so a wrong username takes as long as a wrong password.
            password_ok = check_password(request.form.get("password", ""), cfg["LOGIN_PASSWORD_HASH"])
            user = request.form.get("username", "").strip().lower()
            if hmac.compare_digest(user.encode(), cfg["LOGIN_USER"].encode()) and password_ok:
                session.clear()
                session.permanent = True
                session["pw"] = password_mark()
                return redirect(_safe_next(request.args.get("next")))
            with _lock:
                _fails.append((time.monotonic(), address))
            error = "That username and password don't match. Check them and try again."
    return render_template("login.html", error=error), (401 if error else 200)


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


def init_app(app) -> None:
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=90)   # the phone stays signed in
    app.register_blueprint(bp)

    @app.before_request
    def _require_sign_in():
        if request.endpoint in OPEN_ENDPOINTS or signed_in():
            return None
        return redirect(url_for("auth.login", next=request.full_path.rstrip("?") if request.method == "GET" else None))
