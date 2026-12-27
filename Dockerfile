# Exercise Tracker: one container, run as a non-root user, with the database on a mounted folder.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=UTC DATABASE_PATH=/app/data/tracker.db
WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt && useradd --create-home --uid 10001 tracker \
 && mkdir -p /app/data && chown tracker:tracker /app/data

COPY tracker ./tracker
COPY wsgi.py ./
USER tracker
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"

# One worker, so the count of wrong sign-ins is in one place. The access log shows the visitor's address from Cloudflare.
CMD ["gunicorn", "--workers", "1", "--threads", "8", "--bind", "0.0.0.0:8000", "--no-control-socket", \
     "--access-logfile", "-", "--access-logformat", "%({cf-connecting-ip}i)s %(t)s \"%(m)s %(U)s\" %(s)s %(L)s", \
     "wsgi:app"]
