"""SQLite, one session per request. Alembic brings the layout up to date at every start."""
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from flask import current_app, g
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


def make_engine(path: str):
    if path == ":memory:":
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    else:
        engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False, "timeout": 30})

    @event.listens_for(engine, "connect")
    def _pragmas(conn, _record):
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")

    return engine


def alembic_config(conn) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    cfg.attributes["connection"] = conn
    return cfg


def database_path(app) -> str:
    return app.config["DATABASE_PATH"] or os.path.join(app.instance_path, "tracker.db")


def init_app(app) -> None:
    if not app.config["DATABASE_PATH"]:
        os.makedirs(app.instance_path, exist_ok=True)
    engine = make_engine(database_path(app))
    with engine.begin() as conn:
        command.upgrade(alembic_config(conn), "head")
    app.extensions["db_sessions"] = sessionmaker(engine, expire_on_commit=False)
    app.teardown_appcontext(_close)


def backup(app, recent: int = 10, days: int = 30) -> str:
    """Copies the database safely, even while it's in use, to a backups folder beside it. Keeps the most recent copies,
    and the last one from each day further back: every update makes one, so a busy day mustn't push out last week."""
    path = database_path(app)
    folder = os.path.join(os.path.dirname(path), "backups")
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, f"tracker-{datetime.now():%Y-%m-%d-%H%M%S}.db")
    with closing(sqlite3.connect(path)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)
    copies = sorted(f for f in os.listdir(folder) if f.startswith("tracker-") and f.endswith(".db"))
    daily = list({name[:len("tracker-2027-03-31")]: name for name in copies}.values())
    for old in set(copies) - set(copies[-recent:]) - set(daily[-days:]):
        os.remove(os.path.join(folder, old))
    return target


def get_db() -> Session:
    if "db" not in g:
        g.db = current_app.extensions["db_sessions"]()
    return g.db


def _close(_exc) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()   # rolls back anything not committed
