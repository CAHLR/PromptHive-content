"""Gunicorn/Lambda Web Adapter entrypoint. Does not import the legacy Flask app."""
from .serverless_api import create_app
app = create_app()
