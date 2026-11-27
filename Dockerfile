# CoreBase POC — one container: Flask API + static web app + in-process job runner (ADR-017).
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000
WORKDIR /app
COPY server/requirements.txt server/requirements.txt
RUN pip install --no-cache-dir -r server/requirements.txt
COPY server server
COPY web web
RUN useradd --create-home --uid 10001 corebase && mkdir -p /app/server/data && chown -R corebase /app
USER corebase
WORKDIR /app/server
EXPOSE 8000
# One worker keeps exactly one job runner; threads serve concurrent requests.
CMD ["sh", "-c", "exec gunicorn --workers 1 --threads 8 --timeout 300 --bind 0.0.0.0:${PORT} --access-logfile - wsgi:app"]
