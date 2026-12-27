"""Exercise Tracker."""
import hashlib
import os
from datetime import datetime

import click
from flask import Flask, redirect, render_template, request
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

from . import auth, db, training
from .config import load_config
from .models import RANGES, REPS

csrf = CSRFProtect()

# No inline scripts or styles anywhere: everything comes from /static.
CSP = ("default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; "
       "frame-ancestors 'none'; form-action 'self'")

ERRORS = {
    400: ("Something wasn't right with that request", "Go to Workouts and try again from there."),
    403: ("You're not signed in", "Set LOGIN_USER and LOGIN_PASSWORD_HASH, or DEV_LOGIN on this computer."),
    404: ("Page not found", "It may have been deleted."),
    405: ("That page can't be opened this way", "Go back and use the button on the page."),
    500: ("Something went wrong", "Your last change may not have saved. Try again in a minute."),
}


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.update(load_config(overrides))
    https = app.config["HTTPS"]
    app.config.update(
        CSP=CSP,
        SESSION_COOKIE_NAME="__Host-tracker" if https else "tracker",
        SESSION_COOKIE_SECURE=https,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        WTF_CSRF_TIME_LIMIT=None,   # a workout page can stay open for hours
        MAX_CONTENT_LENGTH=1024 * 1024,
    )
    if https:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=0)

        @app.before_request
        def _https_only():
            """A password typed on a plain http page could be read on the way. The health check stays on http."""
            if not request.is_secure and request.endpoint != "healthz":
                return redirect(app.config["PUBLIC_URL"] + request.full_path.rstrip("?"), 308)

    db.init_app(app)
    csrf.init_app(app)
    auth.init_app(app)

    from . import alerts, connect, mcp, pages, updates
    app.register_blueprint(pages.bp)
    app.register_blueprint(mcp.bp)
    app.register_blueprint(connect.bp)
    app.register_blueprint(updates.bp)
    app.register_blueprint(alerts.bp)
    csrf.exempt(mcp.bp)   # the bearer token is its protection; there's no cookie to ride on
    csrf.exempt(connect.register)
    csrf.exempt(connect.token)

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.get("/sw.js")
    def service_worker():
        """At the top so it covers every page. The version changes with the files, which makes phones fetch them again."""
        files = {}
        for name in ("sw.js", "app.js", "app.css", "offline.html"):
            with open(os.path.join(app.static_folder, name), encoding="utf-8") as f:
                files[name] = f.read()
        version = hashlib.sha256("".join(files.values()).encode()).hexdigest()[:12]
        return app.response_class(f'const VERSION = "{version}";\n{files["sw.js"]}', mimetype="text/javascript",
                                  headers={"Cache-Control": "no-store"})

    @app.after_request
    def _headers(response):
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if https:
            response.headers["Strict-Transport-Security"] = "max-age=63072000"
        if response.mimetype in ("text/html", "application/json"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.url_defaults
    def _static_version(endpoint, values):
        """Browsers and Cloudflare keep /static for hours, so a changed file needs a new address."""
        if endpoint == "static":
            try:
                values["v"] = int(os.path.getmtime(os.path.join(app.static_folder, values["filename"])))
            except OSError:
                pass

    @app.errorhandler(CSRFError)
    def _csrf(_e):
        return render_template("error.html", title="This page had expired",
                               message="Go to Workouts and try again from there."), 400

    for code, (title, message) in ERRORS.items():
        app.register_error_handler(code, lambda _e, t=title, m=message, c=code: (
            render_template("error.html", title=t, message=m), c))

    app.jinja_env.globals["RANGES"] = RANGES
    app.jinja_env.globals["REPS"] = REPS
    app.jinja_env.globals["THEMES"] = training.THEMES

    @app.template_filter("kg")
    def kg(weight):
        return "" if weight is None else f"{weight:g}"

    @app.template_filter("clock")
    def clock(seconds):
        return f"{seconds // 60}:{seconds % 60:02}"

    @app.template_filter("day")
    def day(d):
        year = "" if d.year == training.today().year else f" {d.year}"
        return f"{d:%a} {d.day} {d:%b}{year}"

    @app.template_filter("when")
    def when(seconds):
        return day(datetime.fromtimestamp(seconds, training.TZ))

    @app.template_filter("moment")
    def moment(seconds):
        at = datetime.fromtimestamp(seconds, training.TZ)
        return f"{day(at)}, {at.hour % 12 or 12}:{at:%M %p}".replace("AM", "am").replace("PM", "pm")

    @app.cli.command("backup")
    def backup():
        """Copies the database to a backups folder beside it, keeping the last 10 and one a day for 30 days."""
        click.echo(f"Saved {db.backup(app)}")

    @app.cli.command("new-migration")
    @click.argument("message")
    def new_migration(message):
        """Writes a migration for changes to tracker/models.py. Read it before committing."""
        from alembic import command
        with db.make_engine(":memory:").begin() as conn:
            cfg = db.alembic_config(conn)
            command.upgrade(cfg, "head")
            command.revision(cfg, message=message, autogenerate=True)

    return app
