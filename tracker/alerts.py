"""Tells a phone its rest is done while it's locked or in another app.

A web page can't do that by itself, so the server keeps time too and sends the alert through the phone's own push
service (Apple's, for an iPhone). It only says "Rest done". The timers are in memory: a restart forgets them.
"""
import base64
import json
import re
import threading
from urllib.parse import urlparse

from cryptography.hazmat.primitives.asymmetric import ec
from flask import Blueprint, current_app, request
from pywebpush import WebPushException, webpush
from sqlalchemy import select

from . import training
from .db import get_db
from .models import Device, Setting

bp = Blueprint("alerts", __name__, url_prefix="/alerts")

# The server posts to the address a phone gives it, so only to the push services of Apple, Google, Mozilla and Microsoft.
SERVICES = re.compile(r"([\w-]+\.)*(push\.apple\.com|fcm\.googleapis\.com|push\.services\.mozilla\.com|notify\.windows\.com)")
LONGEST = 60 * 60
LATE = 60   # seconds a push service may hold an alert: a late one is no use

_timers: dict[str, tuple[int, threading.Timer | None]] = {}   # address: (when the phone asked, timer). One process.
_lock = threading.Lock()


def _text(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _bytes(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _private_key(db) -> str:
    """Proves alerts come from this tracker. Made once, as phones are tied to it."""
    saved = db.get(Setting, "alert_key")
    if saved is None:
        number = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value
        saved = Setting(name="alert_key", value=_text(number.to_bytes(32, "big")))
        db.add(saved)
        db.commit()
    return saved.value


def public_key(db) -> str:
    n = ec.derive_private_key(int.from_bytes(_bytes(_private_key(db)), "big"), ec.SECP256R1()).public_key().public_numbers()
    return _text(b"\x04" + n.x.to_bytes(32, "big") + n.y.to_bytes(32, "big"))


def _sent() -> dict:
    sent = request.get_json(silent=True)
    return sent if isinstance(sent, dict) else {}


def _device(db, sent) -> Device | None:
    endpoint = sent.get("endpoint")
    return db.scalar(select(Device).where(Device.endpoint == endpoint)) if isinstance(endpoint, str) else None


@bp.post("/on")
def on():
    sent, db = _sent(), get_db()
    keys = sent.get("keys") if isinstance(sent.get("keys"), dict) else {}
    try:
        endpoint, p256dh, auth = sent["endpoint"], keys["p256dh"], keys["auth"]
        url = urlparse(endpoint)
        good = (len(endpoint) <= 1000 and url.scheme == "https" and url.port in (None, 443) and not url.username
                and SERVICES.fullmatch(url.hostname or "") and len(_bytes(p256dh)) == 65 and len(_bytes(auth)) == 16)
    except (KeyError, TypeError, ValueError, AttributeError):
        good = False
    if not good:
        return {"error": "This phone's alerts can't be used."}, 422
    device = _device(db, sent) or Device(endpoint=endpoint)
    device.p256dh, device.auth = p256dh, auth
    db.add(device)
    db.commit()
    return {"on": True}


@bp.post("/off")
def off():
    db = get_db()
    device = _device(db, _sent())
    if device:
        _set(device.endpoint, 0)
        db.delete(device)
        db.commit()
    return {"on": False}


@bp.post("/rest")
def rest():
    """Starts, moves or (with 0 seconds) cancels a phone's timer. `asked` is its clock, as requests can swap places."""
    sent = _sent()
    seconds, asked = sent.get("seconds"), sent.get("asked")
    if type(seconds) not in (int, float) or type(asked) is not int or not 0 <= seconds <= LONGEST:
        return {"error": "That isn't a rest."}, 422
    device = _device(get_db(), sent)
    if device is None:
        return {"error": "Alerts are off for this phone."}, 404
    _set(device.endpoint, seconds, asked)
    return {"ok": True}


def _set(endpoint: str, seconds: float, asked: int | None = None) -> None:
    app = current_app._get_current_object()
    with _lock:
        before, timer = _timers.get(endpoint, (0, None))
        if asked is not None and asked < before:
            return
        if timer:
            timer.cancel()
        timer = None
        if seconds:
            timer = threading.Timer(seconds, _ring, (app, endpoint))
            timer.daemon = True
            timer.start()
        _timers[endpoint] = (asked or before, timer)


def _ring(app, endpoint: str) -> None:
    with app.app_context():
        db = get_db()
        device, workout = _device(db, {"endpoint": endpoint}), training.active(db)
        if device is None or workout is None:   # turned off, or the workout's finished
            return
        site = app.config["PUBLIC_URL"]
        # iOS 18.4 and later shows this layout by itself. Anything else hands it to sw.js.
        message = {"web_push": 8030, "notification": {
            "title": "Rest done", "body": "Time for your next set.", "tag": "rest", "silent": True,
            "navigate": f"{site}/workout/{workout.id}"}}
        try:
            webpush({"endpoint": endpoint, "keys": {"p256dh": device.p256dh, "auth": device.auth}}, json.dumps(message),
                    vapid_private_key=_private_key(db), vapid_claims={"sub": f"https://{urlparse(site).hostname}"}, ttl=LATE,
                    headers={"Urgency": "high"}, timeout=10)
        except WebPushException as e:
            status = e.response.status_code if e.response is not None else None
            if status in (404, 410):   # the phone turned them off
                db.delete(device)
                db.commit()
            else:
                app.logger.warning("A rest alert wasn't accepted: %s", status)
        except Exception as e:   # no connection, say. The bar in the app still flashes
            app.logger.warning("A rest alert didn't send: %s", type(e).__name__)
