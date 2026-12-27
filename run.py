"""Run the tracker on this computer: .venv/bin/python run.py, then open http://localhost:8020"""
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv()

from tracker import create_app  # noqa: E402

app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=urlparse(app.config["PUBLIC_URL"]).port or 8020)
