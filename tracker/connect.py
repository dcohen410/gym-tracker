"""Lets Claude connect from the web and the phone: OAuth 2.1 with PKCE, with the tracker as its own sign-in.

Claude reads the /.well-known addresses, registers, then opens /connect in the person's browser. They sign in
and press Allow, and Claude swaps a one-time code for a token at /connect/token. A token lasts an hour and
Claude renews it itself. A connection ends when it's disconnected, unused for 90 days or the password changes.
"""
import base64
import hashlib
import hmac
import re
import secrets
import threading
import time
from urllib.parse import urlencode

from flask import (Blueprint, abort, current_app, flash, make_response, redirect, render_template, request,
                   url_for)
from sqlalchemy import or_, select

from .auth import password_mark
from .db import get_db
from .models import Connection

bp = Blueprint("connect", __name__)

# The only places a connection is ever handed to. Claude on the web, desktop and phone all use the first.
CALLBACKS = ("https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback")
CLIENT_ID = "claude"   # every copy of Claude is the same client, so registering has nothing to store
CODE_LASTS = 60
TOKEN_LASTS = 60 * 60
UNUSED_LASTS = 90 * 24 * 60 * 60
RETRY_GRACE = 60       # Claude may not have received a renewal and ask again with the old refresh token

_codes: dict[str, tuple[str, str, float]] = {}   # hash: (challenge, callback, ends). The app is one process.
_lock = threading.Lock()


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _base() -> str:
    return current_app.config["PUBLIC_URL"]   # never the request's own Host header


def challenge_header() -> str:
    """Sent with a 401 from /mcp, so Claude knows where to sign in."""
    return f'Bearer resource_metadata="{_base()}/.well-known/oauth-protected-resource/mcp"'


def allows(token: str) -> bool:
    """Whether this is a live connection's token."""
    row = get_db().scalar(select(Connection).where(Connection.access_hash == _hash(token)))
    return row is not None and row.access_ends > time.time() and row.password_mark == password_mark()


# ---------- where things are ----------

@bp.get("/.well-known/oauth-protected-resource")
@bp.get("/.well-known/oauth-protected-resource/mcp")
def resource_metadata():
    return {"resource": f"{_base()}/mcp", "authorization_servers": [_base()], "bearer_methods_supported": ["header"],
            "resource_name": "Exercise Tracker"}


@bp.get("/.well-known/oauth-authorization-server")
def server_metadata():
    return {"issuer": _base(), "authorization_endpoint": f"{_base()}/connect",
            "token_endpoint": f"{_base()}/connect/token", "registration_endpoint": f"{_base()}/connect/register",
            "response_types_supported": ["code"], "grant_types_supported": ["authorization_code", "refresh_token"],
            "scopes_supported": ["offline_access"], "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "authorization_response_iss_parameter_supported": True}


@bp.post("/connect/register")
def register():
    body = request.get_json(silent=True)
    uris = body.get("redirect_uris") if isinstance(body, dict) else None
    if not isinstance(uris, list) or not uris or any(u not in CALLBACKS for u in uris):
        return {"error": "invalid_redirect_uri", "error_description": "Only Claude can connect to this tracker."}, 400
    return {"client_id": CLIENT_ID, "client_name": "Claude", "redirect_uris": uris, "response_types": ["code"],
            "grant_types": ["authorization_code", "refresh_token"], "token_endpoint_auth_method": "none"}, 201


# ---------- the person allows it ----------

@bp.route("/connect", methods=["GET", "POST"])
def allow():
    asked = {k: request.values.get(k, "") for k in ("client_id", "redirect_uri", "response_type", "code_challenge",
                                                    "code_challenge_method", "state", "resource")}
    callback = asked["redirect_uri"]
    if asked["client_id"] != CLIENT_ID or callback not in CALLBACKS:
        return render_template("error.html", title="This didn't come from Claude",
                               message="Nothing was connected. Start again from Claude's connectors."), 400

    def back(**params):
        if asked["state"]:
            params["state"] = asked["state"]
        return redirect(f"{callback}?{urlencode({**params, 'iss': _base()})}", 303)

    if asked["response_type"] != "code":
        return back(error="unsupported_response_type")
    if asked["code_challenge_method"] != "S256" or not re.fullmatch(r"[A-Za-z0-9_-]{43}", asked["code_challenge"]):
        return back(error="invalid_request", error_description="PKCE with S256 is needed")
    if asked["resource"] and asked["resource"].rstrip("/") not in (_base(), f"{_base()}/mcp"):
        return back(error="invalid_target")
    if request.method == "POST":
        if request.form.get("answer") != "allow":
            return back(error="access_denied")
        code, now = secrets.token_urlsafe(32), time.time()
        with _lock:
            for old in [k for k, v in _codes.items() if v[2] < now]:
                del _codes[old]
            _codes[_hash(code)] = (asked["code_challenge"], callback, now + CODE_LASTS)
        return back(code=code)
    page = make_response(render_template("connect.html", asked=asked))
    # Allow sends the browser on to Claude, and browsers check that against form-action.
    page.headers["Content-Security-Policy"] = current_app.config["CSP"].replace(
        "form-action 'self'", "form-action 'self' https://claude.ai https://claude.com")
    return page


# ---------- Claude collects and renews its token ----------

def _refused(error: str, status: int = 400):
    return {"error": error}, status


def _issue(row: Connection):
    access, refresh, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), int(time.time())
    row.access_hash, row.access_ends = _hash(access), now + TOKEN_LASTS
    row.old_refresh_hash, row.refresh_hash, row.renewed = row.refresh_hash, _hash(refresh), now
    get_db().commit()
    return {"access_token": access, "token_type": "Bearer", "expires_in": TOKEN_LASTS, "refresh_token": refresh}


@bp.post("/connect/token")
def token():
    form = request.form
    if form.get("client_id") != CLIENT_ID:
        return _refused("invalid_client", 401)
    if form.get("grant_type") == "authorization_code":
        with _lock:
            known = _codes.pop(_hash(form.get("code", "")), None)   # spent, whatever happens next
        proof = base64.urlsafe_b64encode(hashlib.sha256(form.get("code_verifier", "").encode()).digest())
        if (known is None or known[2] < time.time() or known[1] != form.get("redirect_uri")
                or not hmac.compare_digest(proof.rstrip(b"="), known[0].encode())):
            return _refused("invalid_grant")
        row = Connection(created=int(time.time()), password_mark=password_mark())
        get_db().add(row)
        return _issue(row)
    if form.get("grant_type") == "refresh_token":
        db, sent, now = get_db(), _hash(form.get("refresh_token", "")), time.time()
        row = db.scalar(select(Connection).where(or_(Connection.refresh_hash == sent,
                                                     Connection.old_refresh_hash == sent)))
        if row is None:
            return _refused("invalid_grant")
        reused = row.refresh_hash != sent and row.renewed < now - RETRY_GRACE   # a copy may have been taken
        if reused or row.renewed < now - UNUSED_LASTS or row.password_mark != password_mark():
            db.delete(row)
            db.commit()
            return _refused("invalid_grant")
        return _issue(row)
    return _refused("unsupported_grant_type")


# ---------- the person's connections ----------

def _live():
    return [c for c in get_db().scalars(select(Connection).order_by(Connection.created.desc()))
            if c.password_mark == password_mark() and c.renewed > time.time() - UNUSED_LASTS]


@bp.get("/connections")
def connections():
    return render_template("connections.html", connections=_live(), address=f"{_base()}/mcp")


@bp.post("/connections/<int:connection_id>/disconnect")
def disconnect(connection_id):
    row = get_db().get(Connection, connection_id) or abort(404)
    get_db().delete(row)
    get_db().commit()
    flash("Disconnected. Claude can't use that connection any more.")
    return redirect(url_for("connect.connections"))
