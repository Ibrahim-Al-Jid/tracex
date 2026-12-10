"""The same connection, with the password read from the environment instead of written into the file."""

import os

DATABASE_URL = "postgres://app_user:" + os.environ["DB_PASSWORD"] + "@db.internal:5432/app"
