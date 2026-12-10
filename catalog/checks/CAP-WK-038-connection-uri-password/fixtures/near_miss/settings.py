"""Shapes that look like a credential-bearing URI and are not one."""

import os

# A username with no password in the userinfo.
NO_PASSWORD = "postgres://svc_reader@db.internal:5432/app"

# Interpolated credentials, in the forms a settings module writes them.
INTERPOLATED = f"postgres://{os.environ['DB_USER']}:{os.environ['DB_PASSWORD']}@db.internal:5432/app"
TEMPLATED = "postgres://${DB_USER}:${DB_PASSWORD}@db.internal:5432/app"

# Documented placeholders a reader is meant to replace.
PLACEHOLDER = "postgres://USER:PASSWORD@db.internal:5432/app"
PLACEHOLDER_LOWER = "mysql://user:password@mysql.internal:3306/app"

# No userinfo at all, and an empty password.
NO_USERINFO = "redis://cache.internal:6379/0"
EMPTY_PASSWORD = "postgres://svc_reader:@db.internal:5432/app"
