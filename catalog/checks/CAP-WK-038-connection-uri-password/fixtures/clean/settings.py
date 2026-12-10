"""Application settings with no connection URI in them at all: the host and the database name are separate values."""

DEBUG = False
TIME_ZONE = "UTC"
CACHE_BACKEND = "redis"
CACHE_HOST = "cache.internal"
CACHE_PORT = 6379
DATABASE_HOST = "db.internal"
DATABASE_PORT = 5432
DATABASE_NAME = "app"
