"""Alembic, run by tracker.db.migrate (at every start) and `flask --app wsgi new-migration`."""
from alembic import context

from tracker.db import Base
from tracker import models  # noqa: F401  (registers the tables)

connection = context.config.attributes["connection"]
# SQLite can't alter most columns in place, so changes are made by copying the table ("batch").
context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True)
with context.begin_transaction():
    context.run_migrations()
