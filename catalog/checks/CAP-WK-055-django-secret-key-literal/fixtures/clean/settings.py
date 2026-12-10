from pathlib import Path

SECRET_KEY = Path("/run/secrets/django_secret_key").read_text().strip()
