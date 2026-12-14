"""Django settings for the cruise backend. Values come from backend/.env."""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Real environment variables win over .env (override=False), so the Makefile can set
# DJANGO_DB_ROLE=migrator for one command without editing the file.
load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "django-insecure-dev-only-change-me")
DEBUG = env_bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = [h.strip() for h in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
# Extra origins allowed to POST forms, e.g. an HTTPS tunnel such as ngrok in front of
# the dev server: "https://*.ngrok-free.app". Empty by default.
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]

# Demo mode (`make demo`): run like production (DEBUG off, so visitors see the site's own
# 404/500 pages) on a laptop over plain http://localhost. It only relaxes what needs
# HTTPS or a mail server: cookies are not marked HTTPS-only and emails print in the
# terminal. Local addresses only; never set it on a real deployment.
LOCAL_HTTP = env_bool("DJANGO_LOCAL_HTTP", default=False)
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]"}
if LOCAL_HTTP and not set(ALLOWED_HOSTS) <= _LOCAL_HOSTS:
    raise ImproperlyConfigured(
        "DJANGO_LOCAL_HTTP is for local demos only: DJANGO_ALLOWED_HOSTS must contain only "
        f"{', '.join(sorted(_LOCAL_HOSTS))}."
    )


INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "accounts",
    "schema",
    "core",
    "cruises",
    "bookings",
    "payments",
    "administration",
]

# Must be set before the first migrate; Django cannot swap user models afterwards.
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["accounts.backends.UsernameOrEmailBackend"]
LOGIN_URL = "/accounts/login/"

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Friendly error page for DomainError raised by HTML views (not /api/).
    "core.middleware.DomainErrorPageMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.template.context_processors.media",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.portal",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# MySQL. Django connects as one of two least-privilege accounts (docs/02 D5 item 6):
#   app      - the website (default): data access only, payments/audit append-only
#   migrator - migrations, seed loading and tests
DB_ROLE = os.getenv("DJANGO_DB_ROLE", "app").strip().lower()
if DB_ROLE not in {"app", "migrator"}:
    raise ImproperlyConfigured("DJANGO_DB_ROLE must be 'app' or 'migrator'.")

DB_NAME = os.getenv("MYSQL_DATABASE", "cruise")

# Same strict mode as database/01_schema.sql. Session settings are applied on every
# connection: UTC, strict SQL, and a 10-second row-lock wait (the MySQL equivalent of
# Oracle FOR UPDATE WAIT 10, docs/04 O3).
DB_SQL_MODE = (
    "STRICT_TRANS_TABLES,ONLY_FULL_GROUP_BY,NO_ZERO_IN_DATE,NO_ZERO_DATE,"
    "ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION"
)

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": DB_NAME,
        "USER": os.getenv(f"DB_{DB_ROLE.upper()}_USER", ""),
        "PASSWORD": os.getenv(f"DB_{DB_ROLE.upper()}_PASSWORD", ""),
        "HOST": os.getenv("DB_HOST", "127.0.0.1"),
        "PORT": os.getenv("DB_PORT", "3306"),
        # A fresh connection per request: a named lock (GET_LOCK) that is accidentally
        # left held is released when the connection closes (docs/04 O4).
        "CONN_MAX_AGE": 0,
        "OPTIONS": {
            "charset": "utf8mb4",
            "isolation_level": "read committed",
            "init_command": (
                "SET SESSION time_zone = '+00:00', "
                f"SESSION sql_mode = '{DB_SQL_MODE}', "
                "SESSION innodb_lock_wait_timeout = 10"
            ),
        },
        "TEST": {
            "NAME": f"test_{DB_NAME}",
            "CHARSET": "utf8mb4",
            "COLLATION": "utf8mb4_0900_ai_ci",
        },
    }
}


AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
# One shared stylesheet for every page (docs/07_UI_STYLE_GUIDE.md); no CSS framework.
STATICFILES_DIRS = [BASE_DIR / "static"]

# Uploaded photos (cruises, room types): files under backend/media/, not in git. The
# database stores only the path relative to MEDIA_ROOT (core/images.py, schema 0010).
MEDIA_ROOT = BASE_DIR / "media"
MEDIA_URL = "/media/"

# Django messages render as .notice boxes in base.html (docs/07).
from django.contrib.messages import constants as message_constants  # noqa: E402

MESSAGE_TAGS = {
    message_constants.DEBUG: "",
    message_constants.INFO: "",
    message_constants.SUCCESS: "good",
    message_constants.WARNING: "warn",
    message_constants.ERROR: "bad",
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


if DEBUG or LOCAL_HTTP:
    # Password reset / verification emails are printed to the console in development.
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = os.getenv("DJANGO_DEFAULT_FROM_EMAIL", "CARE Cruise Line <no-reply@carecruiseline.com>")
# Base URL used in emailed links. Configured, never taken from the request Host header.
APP_BASE_URL = os.getenv("APP_BASE_URL", "http://localhost:8000").rstrip("/")
# Password-reset and email-verification links expire after one hour.
PASSWORD_RESET_TIMEOUT = 60 * 60

# Session-based login (docs/05 T4). The session cookie is never readable by JavaScript;
# the CSRF cookie must be, so the client can echo it in the X-CSRFToken header.
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 12  # 12 hours
if not DEBUG:
    SECURE_CONTENT_TYPE_NOSNIFF = True
    if not LOCAL_HTTP:  # demo mode serves plain HTTP, where HTTPS-only cookies are never sent
        SESSION_COOKIE_SECURE = True
        CSRF_COOKIE_SECURE = True

# Print request errors (with the full traceback) and "Not Found" warnings in the terminal
# running the server, also when DEBUG is off. Django's default would only email crash
# reports to ADMINS, of which there are none, so with DEBUG off errors would vanish.
# The browser still gets the friendly 404.html / 500.html pages.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}


# Pages are server-rendered templates; DRF is only for small JSON endpoints and uses the
# same login session (with CSRF), never token auth (docs/05 T1).
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "EXCEPTION_HANDLER": "core.api.exception_handler",
    # Per-IP limits on the auth endpoints that attackers hammer (docs/05 T4). Counters
    # live in Django's cache (in-process memory by default; fine for one dev server).
    "DEFAULT_THROTTLE_RATES": {
        "auth_login": "10/min",
        "auth_register": "10/hour",
        "auth_password_reset": "5/hour",
        "auth_token": "20/hour",
        "auth_verify_resend": "5/hour",
        # HTML account pages (accounts/views.py) count separately from the API.
        "page_login": "10/min",
        "page_register": "10/hour",
        "page_password_reset": "5/hour",
        "page_token": "20/hour",
        "page_verify_resend": "5/hour",
        "page_password_change": "10/hour",
    },
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
        *(["rest_framework.renderers.BrowsableAPIRenderer"] if DEBUG else []),
    ],
}
