"""Gunicorn entry point: `gunicorn wsgi:app`."""
from corebase import create_app

app = create_app()
