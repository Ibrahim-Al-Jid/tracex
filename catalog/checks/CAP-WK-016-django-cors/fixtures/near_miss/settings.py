import os

CORS_ALLOW_ALL_ORIGINS = os.environ.get("CORS_ALLOW_ALL", "False") == "True"
CORS_ALLOW_CREDENTIALS = True
