"""For a server: gunicorn wsgi:app. Also what flask --app wsgi <command> loads."""
from dotenv import load_dotenv

load_dotenv()

from tracker import create_app  # noqa: E402

app = create_app()
