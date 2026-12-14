# Development image for the Django site (docker compose service "web").
# Settings still come from backend/.env; docker-compose.yml points DB_HOST at the
# mysql service. The source is bind-mounted at /app, so edits reload without a rebuild;
# rebuild (`docker compose up --build`) only after pyproject.toml / uv.lock change.
FROM python:3.12-slim

# mysqlclient compiles against the MySQL/MariaDB client library.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential pkg-config default-libmysqlclient-dev \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /usr/local/bin/uv

# The virtualenv lives outside /app so the bind mount (and the host's macOS .venv)
# never hides or replaces it.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project
COPY . .

EXPOSE 8000
# --insecure serves static files when DJANGO_DEBUG=false (demo mode, README "Run the site").
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000", "--insecure"]
