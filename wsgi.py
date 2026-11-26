"""Entry point for production servers:  gunicorn wsgi:app   (also used by PythonAnywhere)."""
from app import create_app

app = create_app()
