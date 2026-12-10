MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "accounts.middleware.CustomAuthenticationMiddleware",
    "django.middleware.common.CommonMiddleware",
]
